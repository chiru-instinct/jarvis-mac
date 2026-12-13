import json
import os
import sys
import tempfile
import unittest
from unittest import mock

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


class FakeProc:
    def __init__(self, rc=None):
        self.rc = rc

    def poll(self):
        return self.rc


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dir = os.path.join(self.tmp, ".jarvis-mac")
        os.makedirs(self.dir)
        self.apps = {
            "Brave Browser": self._app("Brave Browser", {"Default": "Person 1", "Profile 1": "Chiranjeevi"}),
            "Google Chrome": self._app("Google Chrome", {"Default": "Work"}),
            "Microsoft Edge": {"exe": os.path.join(self.tmp, "nope"), "data": os.path.join(self.tmp, "nope-data")},
        }
        self._saved = (browser.APPS, settings.DIR, settings.ACTION_LOG, settings.FILE, settings.load)
        browser.APPS = self.apps
        settings.DIR = self.dir
        settings.ACTION_LOG = os.path.join(self.dir, "actions.log")
        settings.FILE = os.path.join(self.dir, "settings.json")
        self.config = dict(settings.DEFAULTS)
        settings.load = lambda: dict(self.config)

    def tearDown(self):
        browser.APPS, settings.DIR, settings.ACTION_LOG, settings.FILE, settings.load = self._saved

    def _app(self, app, profiles):
        exe = os.path.join(self.tmp, "Applications", app + ".app", "MacOS", app)
        data = os.path.join(self.tmp, "Application Support", app)
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        open(exe, "w").close()
        for d in profiles:
            os.makedirs(os.path.join(data, d), exist_ok=True)
        with open(os.path.join(data, "Local State"), "w") as f:
            json.dump({"profile": {"last_used": list(profiles)[0],
                                   "info_cache": {d: {"name": n, "user_name": "varma@example.com"} for d, n in profiles.items()}}}, f)
        return {"exe": exe, "data": data}

    def cfg(self, **kw):
        self.config = dict(settings.DEFAULTS, **kw)


class T(Base):
    # ---- config ----
    def test_off_by_default(self):
        self.assertFalse(settings.DEFAULTS["browser_cdp"])
        self.assertEqual(settings.DEFAULTS["browser_profile"], "real")
        self.assertEqual(settings.DEFAULTS["browser_profile_mode"], "copy")
        self.assertEqual(settings.DEFAULTS["browser_profile_name"], "Chiranjeevi")
        self.assertEqual(settings.DEFAULTS["browser_port"], 9222)

    def test_profiles_are_separate(self):
        self.cfg(browser_profile="real", browser_profile_app="Brave Browser", browser_profile_dir="Profile 1", browser_profile_mode="direct")
        direct = browser.resolve()
        self.cfg(browser_profile_mode="copy")
        copied = browser.resolve()
        self.cfg(browser_profile="jarvis")
        jarvis = browser.resolve()
        dirs = {direct["data_dir"], copied["data_dir"], jarvis["data_dir"]}
        self.assertEqual(len(dirs), 3)
        self.assertEqual(direct["data_dir"], self.apps["Brave Browser"]["data"])
        self.assertIn(".jarvis-mac", copied["data_dir"])
        self.assertIn(".jarvis-mac", jarvis["data_dir"])

    def test_command_line_is_loopback(self):
        self.cfg(browser_profile="jarvis")
        cmd = browser.command_line(browser.resolve())
        self.assertIn("--remote-debugging-port=9222", cmd)
        self.assertIn("--user-data-dir=", cmd)
        self.assertIn("Brave Browser", cmd)
        self.assertNotIn("--remote-debugging-address", cmd)

    def test_disabled_tools_say_how_to_turn_it_on(self):
        self.cfg(browser_cdp=False)
        for fn, args in [(browser.browser_tabs, {}), (browser.browser_read, {}), (browser.browser_click, {"target": "1"})]:
            r = fn(**args)
            self.assertIn("error", r)
            self.assertIn("Settings > Browser", r["error"])

    # ---- finding his profile ----
    def test_reads_profile_names_from_local_state(self):
        found = browser.profiles()
        triples = [{k: p[k] for k in ("app", "dir", "name")} for p in found]
        self.assertIn({"app": "Brave Browser", "dir": "Profile 1", "name": "Chiranjeevi"}, triples)
        self.assertEqual([p["app"] for p in found].count("Brave Browser"), 2)
        self.assertNotIn("Microsoft Edge", [p["app"] for p in found])      # not installed
        self.assertTrue(found[0]["last_used"])                            # last used comes first

    def test_finds_chiranjeevi_by_name(self):
        hit = browser.find_profile("Chiranjeevi")
        self.assertEqual((hit["app"], hit["dir"]), ("Brave Browser", "Profile 1"))
        self.assertEqual(browser.find_profile("chiranjeevi", "Google Chrome")["app"], "Brave Browser")   # searches other browsers too
        self.assertIsNone(browser.find_profile("Nobody"))

    def test_resolve_names_the_profiles_it_can_see_when_the_name_is_missing(self):
        self.cfg(browser_profile="real", browser_profile_name="Nobody")
        t = browser.resolve()
        self.assertFalse(t["ok"])
        self.assertIn("Nobody", t["error"])
        self.assertIn("Chiranjeevi", t["error"])
        self.assertIn("Settings > Browser", t["error"])

    def test_direct_mode_passes_the_profile_folder(self):
        self.cfg(browser_profile="real", browser_profile_dir="Profile 1", browser_profile_app="Brave Browser", browser_profile_mode="direct")
        t = browser.resolve()
        self.assertEqual(t["label"], "Chiranjeevi profile, attached directly (Brave Browser)")
        self.assertIn('--profile-directory="Profile 1"', browser.command_line(t))
        self.assertIn(self.apps["Brave Browser"]["data"], browser.command_line(t))

    def test_copy_mode_uses_its_own_folder(self):
        self.cfg(browser_profile="real", browser_profile_dir="Profile 1", browser_profile_app="Brave Browser", browser_profile_mode="copy")
        t = browser.resolve()
        self.assertEqual(t["how"], "copy")
        self.assertNotIn("--profile-directory", browser.command_line(t))
        self.assertIn("copy-brave-browser-profile-1", t["data_dir"])

    def test_old_mine_setting_still_means_attach_directly(self):
        self.cfg(browser_profile="mine")
        t = browser.resolve()
        self.assertEqual(t["how"], "direct")
        self.assertEqual(t["data_dir"], self.apps["Brave Browser"]["data"])

    def test_settings_migration_moves_old_default_to_his_profile(self):
        settings.load = REAL_LOAD
        with open(settings.FILE, "w") as f:
            json.dump({"browser_profile": "jarvis", "browser_cdp": True}, f)
        cfg = settings.load()
        self.assertEqual(cfg["browser_profile"], "real")
        self.assertEqual(cfg["browser_profile_mode"], "copy")
        self.assertTrue(cfg["browser_cdp"])                       # nothing else touched
        with open(settings.FILE) as f:
            self.assertEqual(json.load(f)["browser_profile"], "real")   # written back once

    # ---- launching ----
    def test_direct_mode_never_quits_the_browser_without_being_told(self):
        self.cfg(browser_cdp=True, browser_profile="real", browser_profile_dir="Profile 1", browser_profile_mode="direct")
        with mock.patch.object(browser, "connected", return_value=False), \
             mock.patch.object(browser, "_running", return_value=True), \
             mock.patch.object(browser.subprocess, "Popen", side_effect=AssertionError("must not launch")), \
             mock.patch.object(browser.macos, "_run", side_effect=AssertionError("must not quit")):
            r = browser.launch()
        self.assertFalse(r["ok"])
        self.assertIn("is open", r["message"])
        self.assertIn("Cmd-Q", r["message"])

    def test_quits_first_when_told_and_says_so_if_it_will_not_close(self):
        self.cfg(browser_cdp=True, browser_profile="real", browser_profile_dir="Profile 1", browser_profile_mode="direct")
        with mock.patch.object(browser, "connected", return_value=False), \
             mock.patch.object(browser, "_running", return_value=True), \
             mock.patch.object(browser.macos, "_run", return_value=(0, "", "")) as ran, \
             mock.patch.object(browser.time, "sleep", return_value=None), \
             mock.patch.object(browser.subprocess, "Popen", side_effect=AssertionError("must not launch")):
            r = browser.launch(quit_first=True)
        self.assertFalse(r["ok"])
        self.assertIn("did not quit", r["message"])
        self.assertIn("will not force-quit", r["message"])
        self.assertTrue(ran.called)

    def test_refuses_to_use_a_port_held_by_another_profile(self):
        self.cfg(browser_cdp=True, browser_profile="real", browser_profile_dir="Profile 1", browser_profile_mode="copy")
        owner = {"pid": "9", "user_data_dir": "/somewhere/else", "profile_dir": "Default"}
        with mock.patch.object(browser, "connected", return_value=True), \
             mock.patch.object(browser, "_port_owner", return_value=owner):
            r = browser.launch()
        self.assertFalse(r["ok"])
        self.assertIn("already held by another browser", r["message"])
        self.assertNotIn("Connected", r["message"])

    def test_chrome_136_refusal_is_explained_not_hidden(self):
        self.cfg(browser_cdp=True, browser_profile="real", browser_profile_dir="Profile 1", browser_profile_mode="direct")
        err = "[ERROR] DevTools remote debugging requires a non-default data directory. Specify this using --user-data-dir.\n"
        log = os.path.join(self.dir, "browser-launch.log")
        with open(log, "w") as f:
            f.write(err)
        with mock.patch.object(browser, "connected", return_value=False), \
             mock.patch.object(browser, "_running", return_value=False), \
             mock.patch.object(browser.subprocess, "Popen", return_value=FakeProc(rc=1)), \
             mock.patch.object(browser.time, "sleep", return_value=None):
            r = browser.launch()
        self.assertFalse(r["ok"])
        self.assertIn("refused the debug port", r["message"])
        self.assertIn("developer.chrome.com/blog/remote-debugging-port", r["message"])
        self.assertIn("copy", r["message"].lower())
        self.assertNotIn("Connected", r["message"])
        self.assertIn("--profile-directory", r["command"])
        # the profile choice is left alone: no quiet switch to the Jarvis profile
        self.assertEqual(settings.load()["browser_profile"], "real")
        self.assertEqual(settings.load()["browser_profile_mode"], "direct")

    def test_copy_mode_will_not_launch_before_the_copy_exists(self):
        self.cfg(browser_cdp=True, browser_profile="real", browser_profile_dir="Profile 1", browser_profile_mode="copy")
        with mock.patch.object(browser, "connected", return_value=False), \
             mock.patch.object(browser.subprocess, "Popen", side_effect=AssertionError("must not launch")):
            r = browser.launch()
        self.assertFalse(r["ok"])
        self.assertIn("has not been made yet", r["message"])

    def test_launch_succeeds_on_the_copy_and_says_which_profile(self):
        self.cfg(browser_cdp=True, browser_profile="real", browser_profile_dir="Profile 1", browser_profile_mode="copy")
        t = browser.resolve()
        os.makedirs(t["data_dir"])
        settings.write_json(os.path.join(t["data_dir"], ".jarvis-copy.json"), {"built_at": "2026-12-13 19:00:00", "bytes": 10})
        with mock.patch.object(browser, "connected", return_value=True), \
             mock.patch.object(browser, "_port_owner", return_value={"pid": "5", "user_data_dir": t["data_dir"], "profile_dir": ""}), \
             mock.patch.object(browser, "listening_loopback_only", return_value=True), \
             mock.patch.object(browser.subprocess, "Popen", return_value=FakeProc()):
            r = browser.launch()
        self.assertTrue(r["ok"])
        self.assertIn("Chiranjeevi", r["message"])

    def test_ensure_does_not_switch_profiles_when_the_copy_is_missing(self):
        self.cfg(browser_cdp=True, browser_profile="real", browser_profile_dir="Profile 1", browser_profile_mode="copy")
        with mock.patch.object(browser, "connected", return_value=False):
            msg = browser.ensure()
        self.assertIn("Settings > Browser", msg)
        self.assertIn("Chiranjeevi", msg)

    def test_ensure_refuses_a_browser_that_is_not_the_right_profile(self):
        self.cfg(browser_cdp=True, browser_profile="real", browser_profile_dir="Profile 1", browser_profile_mode="copy")
        owner = {"pid": "9", "user_data_dir": "/somewhere/else", "profile_dir": "Default"}
        with mock.patch.object(browser, "connected", return_value=True), \
             mock.patch.object(browser, "_port_owner", return_value=owner):
            msg = browser.ensure()
        self.assertIn("not Chiranjeevi", msg)
        self.assertIn("wrong profile", msg)

    # ---- the copy ----
    def test_copy_keeps_logins_and_skips_caches(self):
        self.cfg(browser_profile="real", browser_profile_dir="Profile 1", browser_profile_app="Brave Browser", browser_profile_mode="copy")
        src = os.path.join(self.apps["Brave Browser"]["data"], "Profile 1")
        os.makedirs(os.path.join(src, "Network"))
        os.makedirs(os.path.join(src, "Cache"))
        for rel in ("Cookies", os.path.join("Network", "Cookies"), os.path.join("Cache", "data_0"), "Preferences"):
            with open(os.path.join(src, rel), "w") as f:
                f.write("x" * 10)
        with open(os.path.join(src, "big.bin"), "w") as f:
            f.write("x" * 5000)
        with mock.patch.object(browser, "_running", return_value=False), \
             mock.patch.object(browser, "MAX_FILE", 1000):
            r = browser.copy_profile()
        self.assertTrue(r["ok"], r)
        dst = browser.resolve()["data_dir"]
        self.assertTrue(os.path.isfile(os.path.join(dst, "Default", "Cookies")))
        self.assertTrue(os.path.isfile(os.path.join(dst, "Default", "Network", "Cookies")))
        self.assertTrue(os.path.isfile(os.path.join(dst, "Default", "Preferences")))
        self.assertFalse(os.path.exists(os.path.join(dst, "Default", "Cache")))
        self.assertFalse(os.path.exists(os.path.join(dst, "Default", "big.bin")))
        info = browser.copy_info()
        self.assertTrue(info["exists"])
        self.assertEqual(info["name"], "Chiranjeevi")

    def test_copy_asks_before_quitting_the_browser(self):
        self.cfg(browser_profile="real", browser_profile_dir="Profile 1", browser_profile_app="Brave Browser", browser_profile_mode="copy")
        with mock.patch.object(browser, "_running", return_value=True), \
             mock.patch.object(browser.macos, "_run", side_effect=AssertionError("must not quit")):
            r = browser.copy_profile()
        self.assertFalse(r["ok"])
        self.assertIn("Quit Brave Browser first", r["message"])

    def test_delete_copy_leaves_the_real_profile_alone(self):
        self.cfg(browser_profile="real", browser_profile_dir="Profile 1", browser_profile_app="Brave Browser", browser_profile_mode="copy")
        dst = browser.resolve()["data_dir"]
        os.makedirs(dst)
        settings.write_json(os.path.join(dst, ".jarvis-copy.json"), {"built_at": "x"})
        r = browser.delete_copy()
        self.assertTrue(r["ok"])
        self.assertFalse(os.path.exists(dst))
        self.assertTrue(os.path.isdir(os.path.join(self.apps["Brave Browser"]["data"], "Profile 1")))

    def test_status_reports_the_target_and_the_profiles(self):
        self.cfg(browser_cdp=True, browser_profile="real", browser_profile_dir="Profile 1", browser_profile_mode="copy")
        with mock.patch.object(browser, "connected", return_value=False):
            st = browser.status()
        self.assertEqual(st["label"], "Chiranjeevi profile, copy (Brave Browser)")
        self.assertEqual(st["target"]["dir"], "Profile 1")
        self.assertTrue(any(p["name"] == "Chiranjeevi" for p in st["profiles"]))
        self.assertFalse(st["copy"]["exists"])
        self.assertIn("--user-data-dir", st["command"])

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
