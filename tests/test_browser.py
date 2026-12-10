import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from jarvis_mac import browser, macos, settings  # noqa: E402

REAL_LOAD = settings.load


class FakeWS:
    """Stands in for a websocket connection: records sends, replays canned replies."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []
        self.closed = False

    def send(self, raw):
        self.sent.append(json.loads(raw))

    def recv(self):
        return json.dumps(self.replies.pop(0))

    def settimeout(self, _t):
        pass

    def close(self):
        self.closed = True


def session_with(replies):
    s = browser.Session.__new__(browser.Session)
    s.ws = FakeWS(replies)
    s.i = 0
    return s


class T(unittest.TestCase):
    def setUp(self):
        settings.load = lambda: dict(settings.DEFAULTS)

    def tearDown(self):
        settings.load = REAL_LOAD

    # ---- config ----
    def test_off_by_default(self):
        self.assertFalse(settings.DEFAULTS["browser_cdp"])
        self.assertEqual(settings.DEFAULTS["browser_profile"], "jarvis")
        self.assertEqual(settings.DEFAULTS["browser_port"], 9222)

    def test_profiles_are_separate(self):
        mine = browser._data_dir("Brave Browser", "mine")
        jarvis = browser._data_dir("Brave Browser", "jarvis")
        self.assertIn("BraveSoftware/Brave-Browser", mine)
        self.assertIn(".jarvis-mac", jarvis)
        self.assertNotEqual(mine, jarvis)
        chrome = browser._data_dir("Google Chrome", "jarvis")
        self.assertNotEqual(chrome, jarvis)

    def test_command_line_is_loopback(self):
        cmd = browser.command_line("Brave Browser", "jarvis")
        self.assertIn("--remote-debugging-port=9222", cmd)
        self.assertIn("--user-data-dir=", cmd)
        self.assertIn("Brave Browser", cmd)
        self.assertNotIn("--remote-debugging-address", cmd)

    def test_disabled_tools_say_how_to_turn_it_on(self):
        settings.load = lambda: dict(settings.DEFAULTS, browser_cdp=False)
        for fn, args in [(browser.browser_tabs, {}), (browser.browser_read, {}), (browser.browser_click, {"target": "1"})]:
            r = fn(**args)
            self.assertIn("error", r)
            self.assertIn("Settings > Browser", r["error"])

    # ---- delete-style clicks ask first ----
    def test_danger_targets_confirm(self):
        for t in ["Delete", "Remove from list", "Erase all", "Cancel subscription", "Close account", "Empty Trash", "Clear all"]:
            self.assertEqual(macos.classify("browser_click", {"target": t}).kind, "confirm", t)
            self.assertEqual(macos.classify("browser_fill", {"target": t, "text": "x"}).kind, "confirm", t)

    def test_normal_targets_do_not_confirm(self):
        for t in ["1", "Sign in", "Search", "Next page", "Add to cart", "Compose"]:
            self.assertEqual(macos.classify("browser_click", {"target": t}).kind, "ok", t)

    def test_other_browser_tools_never_confirm(self):
        for name, args in [("browser_read", {}), ("browser_tabs", {}), ("browser_open", {"url": "https://example.com"}),
                           ("browser_nav", {"action": "back"}), ("browser_wait", {"text": "done"})]:
            self.assertEqual(macos.classify(name, args).kind, "ok", name)

    # ---- the protocol client ----
    def test_cmd_matches_reply_and_skips_events(self):
        s = session_with([{"method": "Page.loadEventFired"}, {"id": 1, "result": {"ok": True}}])
        self.assertEqual(s.cmd("Page.enable"), {"ok": True})
        self.assertEqual(s.ws.sent[0]["method"], "Page.enable")
        self.assertEqual(s.ws.sent[0]["id"], 1)

    def test_eval_returns_value(self):
        s = session_with([{"id": 1, "result": {"result": {"type": "string", "value": "hello"}}}])
        self.assertEqual(s.eval("1+1"), "hello")
        self.assertEqual(s.ws.sent[0]["params"]["returnByValue"], True)

    def test_eval_raises_on_page_exception(self):
        s = session_with([{"id": 1, "result": {"exceptionDetails": {"text": "boom"}}}])
        with self.assertRaises(RuntimeError):
            s.eval("bad()")

    def test_cmd_raises_on_protocol_error(self):
        s = session_with([{"id": 1, "error": {"message": "no such target"}}])
        with self.assertRaises(RuntimeError):
            s.cmd("Page.navigate", {"url": "x"})

    # ---- tools are registered and named for the model ----
    def test_tools_registered(self):
        for name in ["browser_tabs", "browser_open", "browser_switch", "browser_close_tab", "browser_nav", "browser_read",
                     "browser_click", "browser_fill", "browser_wait", "browser_eval"]:
            self.assertIn(name, macos.TOOLS)
            self.assertFalse(macos.TOOLS[name][3], name)   # never learned into a shortcut
        schema = macos.TOOLS["browser_click"][2]
        self.assertEqual(schema["required"], ["target"])
        self.assertEqual(macos.TOOLS["browser_open"][2]["required"], ["url"])


if __name__ == "__main__":
    unittest.main()
