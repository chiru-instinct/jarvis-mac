"""The tool loop runs until the request is done. It never stops just because it took many steps."""
import json
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
for _n in ["sounddevice", "rumps", "webview", "pynput", "pynput.keyboard", "pynput.mouse", "Quartz", "AppKit",
           "Foundation", "objc", "keyring"]:
    sys.modules.setdefault(_n, types.ModuleType(_n))
sys.modules.setdefault("google", types.ModuleType("google"))
sys.modules.setdefault("google.genai", types.ModuleType("google.genai"))

from jarvis_mac import brain, macos, safety, settings, state  # noqa: E402

REAL = {"load": settings.load, "get_key": settings.get_key, "log_action": settings.log_action,
        "classify": macos.classify, "run_tool": macos.run_tool, "post": brain._post,
        "budget": brain.STEP_BUDGET}


def call(name="fake_step", args=None, cid="c1"):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args or {"n": 1})}}


def reply(tcs=None, content=None):
    m = {"role": "assistant", "content": content}
    if tcs:
        m["tool_calls"] = tcs
    return {"choices": [{"message": m}]}


class Loop(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(settings.DEFAULTS, learn_shortcuts=False, ask_before_destructive=True)
        settings.load = lambda: dict(self.cfg)
        settings.get_key = lambda name: "test-key"
        settings.log_action = lambda *a, **k: None
        macos.CANCEL["flag"] = False
        self.results = {}
        macos.run_tool = lambda name, args, cb, ask=True: dict(self.results.get(name, {"ok": True}))
        state.reset_turn()
        self.script = []

    def tearDown(self):
        settings.load = REAL["load"]
        settings.get_key = REAL["get_key"]
        settings.log_action = REAL["log_action"]
        macos.classify = REAL["classify"]
        macos.run_tool = REAL["run_tool"]
        brain._post = REAL["post"]
        brain.STEP_BUDGET = REAL["budget"]

    def posts(self, script):
        """Answer each _post call from the script; the last entry repeats."""
        it = iter(script)

        def fake(cfg, key, payload, timeout=90):
            return next(it, script[-1])
        brain._post = fake

    def run_it(self, request="sort out the whole project", **kw):
        return brain.run_task(request, lambda t, d: True, dict(self.cfg), **kw)

    # ---- it keeps going ----
    def test_sixty_steps_still_finishes(self):
        script = [reply([call(args={"n": i}, cid="c%d" % i)]) for i in range(60)] + [reply(content="All 60 done.")]
        self.posts(script)
        r = self.run_it()
        self.assertEqual(r["said"], "All 60 done.")
        self.assertEqual(len(r["calls"]), 60)
        self.assertNotIn("stop", r)
        self.assertNotIn("too many steps", r["said"].lower())

    def test_a_long_stretch_is_nudged_and_continues(self):
        brain.STEP_BUDGET = 3
        script = [reply([call(args={"n": i}, cid="c%d" % i)]) for i in range(7)] + [reply(content="Finished it.")]
        self.posts(script)
        r = self.run_it()
        self.assertEqual(r["said"], "Finished it.")
        self.assertEqual(len(r["calls"]), 7)
        texts = [s["text"] for s in state.get()["steps"]]
        self.assertTrue(any(t.startswith("Still working") for t in texts), texts)

    def test_asking_to_continue_is_nudged_not_ended(self):
        script = [reply(content="I've done the first part. Want me to continue?"),
                  reply([call()]),
                  reply(content="All done.")]
        self.posts(script)
        r = self.run_it()
        self.assertEqual(r["said"], "All done.")
        self.assertEqual(len(r["calls"]), 1)
        texts = [s["text"] for s in state.get()["steps"]]
        self.assertIn("Told it to keep going", texts)

    def test_progress_shows_while_it_runs_and_clears_after(self):
        seen = []
        state.update(progress="")

        def fake(cfg, key, payload, timeout=90):
            seen.append(state.get()["progress"])
            return reply(content="Done.")
        brain._post = fake
        r = self.run_it()
        self.assertEqual(r["said"], "Done.")
        self.assertTrue(seen[0].startswith("Step 1"), seen)
        self.assertEqual(state.get()["progress"], "")

    # ---- the only reasons to stop early ----
    def test_blocked_tool_stops_and_says_why(self):
        self.results["sudo_it"] = {"error": "Blocked for safety: sudo is blocked. Do not try to work around this. Tell the user it is not allowed."}
        self.posts([reply([call("sudo_it")])])
        r = self.run_it()
        self.assertEqual(r["stop"], "blocked")
        self.assertIn("sudo is blocked", r["said"])
        self.assertIn("not allowed", r["said"])

    def test_user_saying_no_stops_and_names_the_action(self):
        macos.run_tool = REAL["run_tool"]
        macos.classify = lambda name, args: safety.Decision("confirm", "deletes something")
        self.posts([reply([call("shell", {"command": "rm ~/notes.txt"})])])
        r = brain.run_task("clean up my notes", lambda t, d: False, dict(self.cfg))
        self.assertEqual(r["stop"], "declined")
        self.assertIn("You said no to", r["said"])
        self.assertIn("rm", r["said"])

    def test_same_action_failing_twice_stops(self):
        self.results["bad_step"] = {"error": "no window called Finder"}
        self.posts([reply([call("bad_step", cid="a")]), reply([call("bad_step", cid="b")])])
        r = self.run_it()
        self.assertEqual(r["stop"], "failed twice")
        self.assertIn("bad step failed twice", r["said"])
        self.assertIn("no window called Finder", r["said"])

    def test_one_failure_then_a_different_action_continues(self):
        self.results["bad_step"] = {"error": "no window called Finder"}
        self.posts([reply([call("bad_step", cid="a")]),
                    reply([call("good_step", {"n": 2}, cid="b")]),
                    reply(content="Worked around it.")])
        r = self.run_it()
        self.assertEqual(r["said"], "Worked around it.")
        self.assertNotIn("stop", r)

    def test_going_in_circles_stops(self):
        self.posts([reply([call(cid="c%d" % i)]) for i in range(3)])
        r = self.run_it()
        self.assertEqual(r["stop"], "going in circles")
        self.assertIn("same result", r["said"])

    def test_step_limit_stops_with_a_plain_report(self):
        self.posts([reply([call(args={"n": i}, cid="c%d" % i)]) for i in range(9)])
        r = self.run_it(max_steps=3)
        self.assertEqual(r["stop"], "step limit")
        self.assertIn("Tell me if you want me to carry on", r["said"])

    def test_time_limit_stops_with_a_plain_report(self):
        self.posts([reply([call()])])
        r = self.run_it(wall_clock=0)
        self.assertEqual(r["stop"], "time limit")
        self.assertIn("Tell me if you want me to carry on", r["said"])


    def test_a_very_long_task_fits_the_context_window(self):
        # 60 tool results of ~6k chars would blow past DeepSeek's window; older ones get trimmed.
        self.results["big_step"] = {"blob": "x" * 6000}
        payloads = []

        def fake(cfg, key, payload, timeout=90):
            payloads.append([dict(m) for m in payload["messages"]])
            n = len(payloads)
            if n <= 60:
                return reply([call("big_step", {"n": n}, cid="c%d" % n)])
            return reply(content="Finished the long one.")
        brain._post = fake
        r = self.run_it()
        self.assertEqual(r["said"], "Finished the long one.")
        last = payloads[-1]
        self.assertLessEqual(sum(len(str(m.get("content") or "")) for m in last), brain.CONTEXT_CHARS)
        self.assertEqual(last[1]["content"].startswith("sort out the whole project"), True)
        self.assertTrue(last[0]["content"].startswith("You are the hands of Jarvis"))
        self.assertTrue(any("older output trimmed" in str(m.get("content") or "") for m in last))
        # every tool message still answers a tool_call, or DeepSeek rejects the whole payload
        ids = [tc["id"] for m in last for tc in (m.get("tool_calls") or [])]
        for m in last:
            if m.get("role") == "tool":
                self.assertIn(m["tool_call_id"], ids)

    # ---- safety is untouched ----
    def test_safety_module_is_not_weakened(self):
        self.assertEqual(safety.check_shell("sudo ls").kind, "block")
        self.assertEqual(safety.check_shell("rm ~/notes.txt").kind, "confirm")
        self.assertEqual(safety.check_shell("ls -la").kind, "ok")


if __name__ == "__main__":
    unittest.main()
