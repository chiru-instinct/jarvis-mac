import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from jarvis_mac import memory  # noqa: E402


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "memory.json")
        self.real = memory._path
        memory._path = lambda: self.path

    def tearDown(self):
        memory._path = self.real

    def test_add_and_read(self):
        memory.add("prefers Brave over Chrome")
        items = memory.all_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["kind"], "fact")
        self.assertTrue(items[0]["id"].startswith("mem-"))

    def test_same_text_is_not_stored_twice(self):
        memory.add("works on the Jarvis Mac app")
        memory.add("Works on the Jarvis Mac app")
        self.assertEqual(len(memory.all_items()), 1)

    def test_empty_text_is_ignored(self):
        self.assertEqual(memory.add("   "), {})
        self.assertEqual(memory.all_items(), [])

    def test_file_is_private(self):
        memory.add("likes filter coffee")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_search_ranks_shared_words(self):
        memory.add("prefers Brave over Chrome")
        memory.add("works at Infosys in Bangalore")
        hits = memory.search("which browser does he prefer, Brave or Chrome")
        self.assertTrue(hits)
        self.assertIn("Brave", hits[0]["text"])

    def test_search_with_no_match_is_empty(self):
        memory.add("prefers Brave over Chrome")
        self.assertEqual(memory.search("dentist appointment"), [])

    def test_forget_by_words_and_by_id(self):
        a = memory.add("prefers Brave over Chrome")
        memory.add("likes filter coffee")
        self.assertEqual(memory.forget("filter coffee"), 1)
        self.assertEqual(memory.forget(a["id"]), 1)
        self.assertEqual(memory.all_items(), [])

    def test_forget_needs_all_the_words(self):
        memory.add("likes filter coffee")
        self.assertEqual(memory.forget("coffee ice cream"), 0)
        self.assertEqual(len(memory.all_items()), 1)

    def test_clear(self):
        memory.add("one thing")
        memory.add("another thing")
        self.assertEqual(memory.clear(), 2)
        self.assertEqual(memory.all_items(), [])

    def test_cap_drops_old_tasks_before_facts(self):
        items = [{"id": "mem-%d" % i, "ts": i, "kind": "fact" if i % 2 else "task", "text": "x%d" % i} for i in range(10)]
        kept = memory.prune(items, cap=4)
        self.assertEqual(len(kept), 4)
        self.assertTrue(all(i["kind"] == "fact" for i in kept), kept)

    def test_cap_keeps_newest(self):
        items = [{"id": "mem-%d" % i, "ts": i, "kind": "fact", "text": "x%d" % i} for i in range(6)]
        kept = memory.prune(items, cap=3)
        self.assertEqual([i["text"] for i in kept], ["x0", "x1", "x2"])

    def test_add_respects_the_cap(self):
        for i in range(6):
            memory.add("fact number %d" % i, cap=3)
        self.assertEqual(len(memory.all_items()), 3)

    def test_prompt_block_has_facts_and_recent_work(self):
        memory.add("prefers Brave over Chrome")
        memory.note_task("open my downloads folder", "Opened Downloads.")
        block = memory.for_prompt("which browser")
        self.assertIn("Brave", block)
        self.assertIn("Recent things you did", block)

    def test_task_note_skips_trivial_requests(self):
        memory.note_task("ok", "Done.")
        self.assertEqual(memory.all_items(), [])

    def test_task_note_records_failure(self):
        memory.note_task("install the printer", "no printer found", failed=True)
        self.assertIn("failed", memory.all_items()[0]["text"])

    def test_info_reports_size(self):
        memory.add("likes filter coffee")
        info = memory.info()
        self.assertEqual(info["count"], 1)
        self.assertEqual(info["facts"], 1)
        self.assertGreater(info["bytes"], 10)

    def test_broken_file_does_not_crash(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        self.assertEqual(memory.all_items(), [])
        memory.add("still works")
        self.assertEqual(len(memory.all_items()), 1)

    def test_stopwords_are_ignored_in_matching(self):
        self.assertEqual(memory.words("please remember that the thing"), ["remember", "thing"])


if __name__ == "__main__":
    unittest.main()
