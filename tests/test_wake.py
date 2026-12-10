import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from jarvis_mac import wake  # noqa: E402


class T(unittest.TestCase):
    def test_score(self):
        self.assertEqual(wake.score_of({"a": 0.2, "b": 0.7}), 0.7)
        self.assertEqual(wake.score_of({}), 0.0)

    def test_heard_ends_on_silence(self):
        eng = mock.Mock(listening=True)
        w = wake.Watcher(eng)
        seq = iter([0.0, 0.2, 0.2, 0.0] + [0.0] * 50)
        wake.state.S["level"] = 0.0
        wake.END_SILENCE = 0.3
        orig = wake.time.sleep

        def fake_sleep(t):
            wake.state.S["level"] = next(seq, 0.0)
            orig(min(t, 0.05))
        with mock.patch.object(wake.time, "sleep", fake_sleep):
            w.heard()
        eng.press.assert_called_once()
        eng.release.assert_called_once()


if __name__ == "__main__":
    unittest.main()
