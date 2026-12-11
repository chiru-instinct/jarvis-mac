import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from jarvis_mac import jobs, memory, state  # noqa: E402


def wait_for(pred, secs=3.0):
    end = time.time() + secs
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


class T(unittest.TestCase):
    def setUp(self):
        jobs.JOBS = []
        self.tmp = tempfile.mkdtemp()
        self.real = memory._path
        memory._path = lambda: os.path.join(self.tmp, "memory.json")

    def tearDown(self):
        memory._path = self.real
        jobs.JOBS = []

    def test_job_runs_and_reports(self):
        j = jobs.start("open my downloads folder", lambda req: {"said": "Opened Downloads."})
        self.assertTrue(j["id"].startswith("job-"))
        self.assertTrue(wait_for(lambda: jobs.get(j["id"])["status"] == "done"))
        got = jobs.get(j["id"])
        self.assertEqual(got["said"], "Opened Downloads.")
        self.assertIsNotNone(got["finished"])

    def test_failure_is_recorded(self):
        j = jobs.start("install the printer", lambda req: {"error": "no printer found"})
        self.assertTrue(wait_for(lambda: jobs.get(j["id"])["status"] == "failed"))
        self.assertIn("printer", jobs.get(j["id"])["error"])

    def test_exception_is_recorded(self):
        def boom(req):
            raise RuntimeError("tool exploded")
        j = jobs.start("do the thing", boom)
        self.assertTrue(wait_for(lambda: jobs.get(j["id"])["status"] == "failed"))
        self.assertIn("exploded", jobs.get(j["id"])["error"])

    def test_active_count_and_state(self):
        hold = threading.Event()
        jobs.start("long job", lambda req: (hold.wait(2), {"said": "done"})[1])
        self.assertEqual(jobs.active(), 1)
        self.assertEqual(state.get()["jobs"], 1)
        hold.set()
        self.assertTrue(wait_for(lambda: jobs.active() == 0))
        self.assertEqual(state.get()["jobs"], 0)

    def test_finished_job_is_written_to_memory(self):
        j = jobs.start("summarise my notes", lambda req: {"said": "Three notes about Tokyo."})
        self.assertTrue(wait_for(lambda: jobs.get(j["id"])["status"] == "done"))
        self.assertTrue(wait_for(lambda: any("Tokyo" in i["text"] for i in memory.all_items())))

    def test_on_done_callback_runs(self):
        seen = []
        j = jobs.start("tell me when done", lambda req: {"said": "finished"}, on_done=seen.append)
        self.assertTrue(wait_for(lambda: seen))
        self.assertEqual(seen[0]["id"], j["id"])

    def test_lookup_by_id_and_by_text(self):
        j = jobs.start("research standing desks", lambda req: {"said": "done"})
        self.assertTrue(wait_for(lambda: jobs.get(j["id"])["status"] == "done"))
        self.assertEqual(jobs.get(query="standing desks")["id"], j["id"])
        self.assertEqual(jobs.get(job_id="job-nope"), {})

    def test_clear_finished_keeps_running(self):
        done = jobs.start("quick", lambda req: {"said": "ok"})
        self.assertTrue(wait_for(lambda: jobs.get(done["id"])["status"] == "done"))
        hold = threading.Event()
        running = jobs.start("slow", lambda req: (hold.wait(2), {"said": "ok"})[1])
        self.assertEqual(jobs.clear_finished(), 1)
        self.assertEqual([j["id"] for j in jobs.list_jobs()], [running["id"]])
        hold.set()
        self.assertTrue(wait_for(lambda: jobs.active() == 0))

    def test_jobs_are_capped(self):
        old = jobs.MAX
        jobs.MAX = 3
        try:
            for i in range(6):
                jobs.start("job %d" % i, lambda req: {"said": "ok"})
            self.assertLessEqual(len(jobs.list_jobs(50)), 3)
        finally:
            jobs.MAX = old

    def test_list_is_newest_first(self):
        a = jobs.start("first", lambda req: {"said": "ok"})
        b = jobs.start("second", lambda req: {"said": "ok"})
        self.assertEqual([j["id"] for j in jobs.list_jobs()][:2], [b["id"], a["id"]])


if __name__ == "__main__":
    unittest.main()
