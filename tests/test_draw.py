import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from jarvis_mac import draw  # noqa: E402


class T(unittest.TestCase):
    def test_clean(self):
        s = draw.clean_shapes([{"type": "ring", "box": [-5, 100, 2000, 300]}, {"type": "arrow", "from": [0, 0], "to": [500, 500], "text": "x"},
                               {"type": "label", "at": [10, 10], "text": "hi"}, {"type": "bad"}, {"type": "ring", "box": [1]}, "nope"])
        self.assertEqual([x["type"] for x in s], ["ring", "arrow", "label"])
        self.assertEqual(s[0]["box"][0], 0)
        self.assertEqual(s[0]["box"][2], 1000)

    def test_target(self):
        sh = draw.target_shapes([400, 400, 450, 500], "Click here")
        self.assertEqual([x["type"] for x in sh], ["ring", "pointer", "label"])
        self.assertTrue(0 <= sh[2]["at"][1] <= 1000)


if __name__ == "__main__":
    unittest.main()
