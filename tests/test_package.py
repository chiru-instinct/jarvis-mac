"""The packaged app starts its own windows: the frozen engine re-enters itself with --window."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from jarvis_mac import windows  # noqa: E402


class T(unittest.TestCase):
    def test_checkout_uses_python_dash_m(self):
        cmd = windows._window_cmd("overlay", "http://127.0.0.1:1/overlay.html")
        self.assertEqual(cmd[1:], ["-m", "jarvis_mac.window", "overlay", "http://127.0.0.1:1/overlay.html"])
        self.assertEqual(cmd[0], sys.executable)

    def test_frozen_engine_re_enters_itself(self):
        real = getattr(sys, "frozen", None)
        sys.frozen = True
        try:
            cmd = windows._window_cmd("settings", "http://127.0.0.1:1/settings.html")
        finally:
            if real is None:
                del sys.frozen
            else:
                sys.frozen = real
        self.assertEqual(cmd[1:], ["--window", "settings", "http://127.0.0.1:1/settings.html"])
        self.assertEqual(cmd[0], sys.executable)

    def test_engine_entry_point_dispatches_window(self):
        here = os.path.dirname(__file__)
        src = open(os.path.join(here, "..", "package", "engine_main.py")).read()
        self.assertIn('sys.argv[1] == "--window"', src)
        self.assertIn("jarvis_mac.window", src)
        self.assertIn("jarvis_mac.app", src)


if __name__ == "__main__":
    unittest.main()
