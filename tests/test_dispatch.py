"""The voice tools for memory and background jobs, without Gemini or a Mac."""
import asyncio
import os
import sys
import tempfile
import time
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
for _n in ["sounddevice", "rumps", "webview", "pynput", "pynput.keyboard", "pynput.mouse", "Quartz", "AppKit",
           "Foundation", "objc", "keyring"]:
    sys.modules.setdefault(_n, types.ModuleType(_n))
sys.modules.setdefault("google", types.ModuleType("google"))
sys.modules.setdefault("google.genai", types.ModuleType("google.genai"))

from jarvis_mac import jobs, live, memory, settings  # noqa: E402

REAL_LOAD = settings.load


def engine():
    e = live.Engine.__new__(live.Engine)
    e.session = None
    e.last_calls = []
    return e


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.real_path = memory._path
        memory._path = lambda: os.path.join(self.tmp, "memory.json")
        settings.load = lambda: dict(settings.DEFAULTS)
        jobs.JOBS = []
        self.e = engine()

    def tearDown(self):
        memory._path = self.real_path
        settings.load = REAL_LOAD
        jobs.JOBS = []

    def ask(self, name, args):
        return asyncio.run(self.e._dispatch(name, args, None))

    # ---- prompt ----
    def test_system_prompt_has_memory_block(self):
        memory.add("prefers Brave over Chrome")
        text = live.SYSTEM.format(name=" The user's name is Chiru.", memory="What you remember:\n- prefers Brave")
        self.assertIn("prefers Brave", text)
        self.assertIn("BROWSER RULE" if "BROWSER RULE" in text else "Mac menu bar", text)
        self.assertNotIn("{memory}", text)

    def test_system_prompt_teaches_memory_and_jobs(self):
        for word in ("remember", "recall", "background=true", "list_jobs"):
            self.assertIn(word, live.SYSTEM)

    def test_tools_are_declared(self):
        names = {d["name"] for d in live.DECLS}
        for n in ("remember", "recall", "forget", "list_jobs", "job_result", "do_task"):
            self.assertIn(n, names)

    # ---- memory tools ----
    def test_remember_then_recall(self):
        self.assertEqual(self.ask("remember", {"text": "prefers tea over coffee"})["saved"], "prefers tea over coffee")
        got = self.ask("recall", {"query": "does he prefer coffee or tea"})
        self.assertIn("prefers tea over coffee", got["found"])

    def test_remember_empty_is_refused(self):
        self.assertIn("error", self.ask("remember", {"text": "  "}))

    def test_recall_with_nothing_saved(self):
        got = self.ask("recall", {"query": "my dentist"})
        self.assertEqual(got["found"], [])
        self.assertIn("nothing saved", got["note"])

    def test_forget(self):
        self.ask("remember", {"text": "works at Infosys"})
        self.assertEqual(self.ask("forget", {"match": "works at Infosys"})["forgotten"], 1)
        # only that it is gone: a background job from an earlier test may still be writing its note
        self.assertFalse([i for i in memory.all_items() if "Infosys" in i.get("text", "")])

    def test_forget_without_a_match_says_so(self):
        got = self.ask("forget", {"match": "nothing like this"})
        self.assertEqual(got["forgotten"], 0)
        self.assertIn("note", got)

    # ---- job tools ----
    def test_list_jobs_empty(self):
        self.assertEqual(self.ask("list_jobs", {})["jobs"], [])

    def test_list_jobs_and_job_result(self):
        j = jobs.start("research standing desks", lambda r: {"said": "Three good options."})
        for _ in range(200):
            if jobs.get(j["id"])["status"] == "done":
                break
            time.sleep(0.01)
        listed = self.ask("list_jobs", {})["jobs"]
        self.assertEqual(listed[0]["id"], j["id"])
        self.assertEqual(listed[0]["status"], "done")
        self.assertEqual(self.ask("job_result", {"query": "standing desks"})["said"], "Three good options.")

    def test_job_result_unknown(self):
        self.assertIn("error", self.ask("job_result", {"id": "job-nope"}))

    # ---- finished work lands in memory ----
    def test_do_records_the_request_in_memory(self):
        import jarvis_mac.brain as brain
        real = brain.run_task
        brain.run_task = lambda req, cb, cfg=None, **k: {"said": "Opened Downloads.", "calls": []}
        try:
            self.e._do("open my downloads folder", dict(settings.DEFAULTS))
        finally:
            brain.run_task = real
        texts = [i["text"] for i in memory.all_items()]
        self.assertTrue(any("downloads" in t.lower() for t in texts), texts)

    def test_memory_switch_off_stops_recording(self):
        import jarvis_mac.brain as brain
        real = brain.run_task
        brain.run_task = lambda req, cb, cfg=None, **k: {"said": "Done.", "calls": []}
        try:
            self.e._do("open my downloads folder", dict(settings.DEFAULTS, memory_on=False))
        finally:
            brain.run_task = real
        self.assertEqual(memory.all_items(), [])


if __name__ == "__main__":
    unittest.main()
