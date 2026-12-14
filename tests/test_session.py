"""The session record: follow-ups like "make it full screen" must land on the thing just opened."""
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

from jarvis_mac import brain, browser, macos, session, settings, state  # noqa: E402

REAL = {"load": settings.load, "get_key": settings.get_key, "log_action": settings.log_action,
        "run_tool": macos.run_tool, "post": brain._post, "ensure": browser.ensure}


def call(name, args=None, cid="c1"):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args or {})}}


def reply(tcs=None, content=None):
    m = {"role": "assistant", "content": content}
    if tcs:
        m["tool_calls"] = tcs
    return {"choices": [{"message": m}]}


class T(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(settings.DEFAULTS, learn_shortcuts=False, ask_before_destructive=True)
        settings.load = lambda: dict(self.cfg)
        settings.get_key = lambda name: "test-key"
        settings.log_action = lambda *a, **k: None
        macos.CANCEL["flag"] = False
        session.clear()
        state.reset_turn()
        self.results = {}
        macos.run_tool = lambda name, args, cb, ask=True: dict(self.results.get(name, {"ok": True}))

    def tearDown(self):
        settings.load = REAL["load"]
        settings.get_key = REAL["get_key"]
        settings.log_action = REAL["log_action"]
        macos.run_tool = REAL["run_tool"]
        brain._post = REAL["post"]
        browser.ensure = REAL["ensure"]
        session.clear()

    # ---- the record itself ----
    def test_record_keeps_order_and_targets(self):
        session.note("play the saaho trailer in youtube in brave browser",
                     ["app Brave Browser", "page Saaho Trailer - YouTube (https://youtube.com/watch?v=1)"])
        session.note("make it full screen", ["video Saaho Trailer"])
        rows = session.recent()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["request"], "make it full screen")
        self.assertIn("video Saaho Trailer", session.last_target())
        text = session.for_prompt()
        self.assertIn("1. \"play the saaho trailer", text)
        self.assertIn("2. \"make it full screen\" -> video Saaho Trailer", text)

    def test_record_is_capped(self):
        for i in range(session.MAX + 8):
            session.note("command %d" % i, ["app X"])
        rows = session.recent(session.MAX)
        self.assertEqual(len(rows), session.MAX)
        self.assertEqual(rows[-1]["request"], "command %d" % (session.MAX + 7))
        self.assertNotIn("command 0\"", session.for_prompt(3))

    def test_empty_record_gives_nothing(self):
        self.assertEqual(session.for_prompt(), "")
        self.assertEqual(session.last_target(), "")

    # ---- a follow-up carries the earlier target into the prompt ----
    def test_follow_up_prompt_carries_the_last_target(self):
        payloads = []

        def fake(cfg, key, payload, timeout=90):
            payloads.append(json.loads(json.dumps(payload["messages"])))
            n = len(payloads)
            if n == 1:
                return reply([call("browser_open", {"url": "https://www.youtube.com/watch?v=1"}, cid="a")])
            if n == 2:
                return reply(content="Playing the Saaho trailer.")
            if n == 3:
                return reply([call("browser_video", {"action": "fullscreen"}, cid="b")])
            return reply(content="Full screen.")
        brain._post = fake
        self.results["browser_open"] = {"url": "https://www.youtube.com/watch?v=1", "title": "Saaho Trailer - YouTube"}
        self.results["browser_video"] = {"title": "Saaho Trailer", "fullscreen": True, "src": "https://youtu.be/1"}

        first = brain.run_task("play the saaho trailer in youtube in brave browser", lambda t, d: True, dict(self.cfg))
        self.assertEqual(first["said"], "Playing the Saaho trailer.")
        self.assertEqual(len(session.recent()), 1)
        self.assertIn("Saaho Trailer", session.last_target())

        second = brain.run_task("make it full screen", lambda t, d: True, dict(self.cfg))
        self.assertEqual(second["said"], "Full screen.")
        prompt = payloads[-1][1]["content"]
        self.assertIn("This session so far", prompt)
        self.assertIn("play the saaho trailer", prompt)
        self.assertIn("page Saaho Trailer - YouTube", prompt)
        self.assertIn("browser_video", payloads[-1][0]["content"])  # the video rule is in the system prompt
        self.assertEqual(second["calls"][0]["name"], "browser_video")
        self.assertIn("video Saaho Trailer", session.last_target())

    def test_targets_from_results(self):
        self.assertEqual(brain._target("open_app", {"name": "Brave Browser"}, {}), "app Brave Browser")
        self.assertEqual(brain._target("browser_read", {"tab": ""}, {"title": "Saaho - YouTube", "url": "https://y/1"}),
                         "page Saaho - YouTube (https://y/1)")
        self.assertEqual(brain._target("browser_video", {"action": "info"}, {"title": "Saaho", "src": "https://y/1"}),
                         "video Saaho https://y/1")
        self.assertEqual(brain._target("open_app", {"name": "X"}, {"error": "no"}), "")
        self.assertEqual(brain._target("unknown_tool", {}, {}), "")

    # ---- the video tool exists and fails politely without a browser ----
    def test_video_tool_is_registered(self):
        self.assertIn("browser_video", macos.TOOLS)
        self.assertIn("full screen", macos.TOOLS["browser_video"][1].lower())

    def test_video_tool_without_a_browser(self):
        browser.ensure = lambda: "the browser is not connected"
        out = browser.browser_video("fullscreen")
        self.assertIn("error", out)
        self.assertIn("not connected", out["error"])


if __name__ == "__main__":
    unittest.main()
