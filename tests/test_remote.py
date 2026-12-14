import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from jarvis_mac import remote, settings, state  # noqa: E402

REAL_TRANSCRIBE = remote.transcribe


class FakeEngine:
    pending = None
    last_calls = []

    def _show(self):
        pass

    def _hide_later(self, s):
        pass

    def answer(self, cid, yes):
        if self.pending and self.pending["id"] == cid:
            self.pending["answer"] = yes
            self.pending["event"].set()

    def stop(self):
        pass


def call(port, path, body=None, tok="secret", raw=None, ctype=None):
    h = {"X-Token": tok}
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    if ctype:
        h["Content-Type"] = ctype
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=h, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        settings.FILE = os.path.join(self.tmp, "s.json")
        settings.DIR = self.tmp
        settings.ACTION_LOG = os.path.join(self.tmp, "a.log")
        settings.save({"remote_enabled": True, "remote_port": 18765})
        remote.get_token = lambda: "secret"
        remote.tailscale_ip = lambda: ""
        self.eng = FakeEngine()
        self.r = remote.Remote(self.eng)
        self.r.sync()
        self.assertTrue(self.r.httpd, self.r.error)

    def tearDown(self):
        self.r.stop()


    # ----- the native shell: token file and a loopback listener that is always on -----
    def test_token_file_for_the_shell(self):
        path = os.path.join(self.tmp, "token")
        self.assertTrue(os.path.exists(path), "the shell reads this file")
        with open(path) as f:
            self.assertEqual(f.read(), "secret")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_loopback_listener_runs_with_the_phone_link_off(self):
        settings.save({"remote_enabled": False, "remote_port": 18766})
        r = remote.Remote(self.eng)
        try:
            r.sync()
            self.assertTrue(r.local, r.local_error)
            self.assertEqual(r.local_bound, "127.0.0.1:18766")
            self.assertFalse(r.httpd)
            self.assertEqual(call(18766, "/api/status", tok="nope")[0], 403)
            self.assertEqual(call(18766, "/api/status")[0], 200)
        finally:
            r.shutdown()

    def test_phone_link_off_keeps_the_loopback_after_a_stop(self):
        settings.save({"remote_enabled": False, "remote_port": 18767})
        r = remote.Remote(self.eng)
        try:
            r.sync()
            self.assertTrue(r.local, r.local_error)
            r.sync()
            self.assertTrue(r.local)
            self.assertEqual(call(18767, "/api/status")[0], 200)
        finally:
            r.shutdown()


    def test_status_carries_what_the_native_card_shows(self):
        state.reset_turn()
        state.update(phase="working", jarvis="", progress="Step 3 · 2 actions")
        state.add_step("Open Finder", "done")
        state.add_step("Run: ls ~/Downloads", "run")
        j = json.loads(call(18765, "/api/status")[1])
        self.assertEqual(j["phase"], "working")
        self.assertEqual(j["progress"], "Step 3 · 2 actions")
        self.assertEqual([s["text"] for s in j["steps"]], ["Open Finder", "Run: ls ~/Downloads"])
        self.assertEqual(j["steps"][0]["status"], "done")
        self.assertIn("jarvis", j)

    def test_auth(self):
        self.assertEqual(call(18765, "/api/status", tok="nope")[0], 403)
        self.assertEqual(call(18765, "/api/status")[0], 200)
        self.assertEqual(call(18765, "/")[0], 200)

    def test_lockout(self):
        for _ in range(8):
            call(18765, "/api/status", tok="bad")
        self.assertEqual(call(18765, "/api/status")[0], 403)

    def test_command_and_text(self):
        remote.brain.run_task = lambda t, cb, cfg: {"said": "Did " + t, "ai": True}
        c, b = call(18765, "/api/command", {"text": "hello"})
        self.assertEqual(json.loads(b)["said"], "Did hello")
        remote.transcribe = lambda raw, cfg: "open notes"
        c, b = call(18765, "/api/voice?format=text", raw=b"x" * 2000, ctype="audio/m4a")
        self.assertEqual(b.decode(), "Did open notes")

    def test_command_text_forms(self):
        f = remote.command_text
        self.assertEqual(f(b'{"text": "open notes"}', "application/json", {}), "open notes")
        self.assertEqual(f(b"open notes", "text/plain", {}), "open notes")
        self.assertEqual(f(b"text=open+notes", "application/x-www-form-urlencoded", {}), "open notes")
        self.assertEqual(f(b"", "", {"text": ["open notes"]}), "open notes")
        self.assertEqual(f(b'"open notes"', "application/json", {}), "open notes")
        self.assertEqual(f(b"", "", {}), "")

    def test_multipart(self):
        body = b'--XX\r\nContent-Disposition: form-data; name="file"; filename="a.m4a"\r\nContent-Type: audio/m4a\r\n\r\n' + b"A" * 900 + b"\r\n--XX--\r\n"
        self.assertEqual(remote.parse_multipart("multipart/form-data; boundary=XX", body), b"A" * 900)

    def test_confirm_from_phone(self):
        def slow(t, cb, cfg):
            ok = cb("Delete a file", "rm x")
            return {"said": "Deleted" if ok else "Cancelled"}
        remote.brain.run_task = slow
        c, b = call(18765, "/api/command", {"text": "delete x"})
        j = json.loads(b)
        self.assertEqual(j["status"], "needs_ok")
        cid = state.get()["confirm"]["id"]
        call(18765, "/api/confirm", {"id": cid, "yes": True})
        for _ in range(30):
            s = json.loads(call(18765, "/api/status")[1])
            if s["jobs"][0]["status"] != "running":
                break
            time.sleep(0.2)
        self.assertEqual(s["jobs"][0]["said"], "Deleted")

    def test_transcribe_fallback_and_message(self):
        remote.to_wav = lambda raw: b"wav"
        remote.settings.get_key = lambda n: "k"
        calls = []

        def gen(model, parts):
            calls.append(model)
            if model in ("gemini-3.5-flash-lite",):
                raise Exception("429 RESOURCE_EXHAUSTED quota exceeded")
            return types.SimpleNamespace(text="open notes")
        cfg = settings.load()
        self.assertEqual(REAL_TRANSCRIBE(b"x", cfg, generate=gen, sleep=lambda s: None), "open notes")
        self.assertEqual(calls, ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"])

        def bad(model, parts):
            raise Exception("429 RESOURCE_EXHAUSTED")
        with self.assertRaises(RuntimeError) as c:
            REAL_TRANSCRIBE(b"x", cfg, generate=bad, sleep=lambda s: None)
        self.assertIn("quota exceeded (429)", str(c.exception))
        self.assertIn("gemini-3.5-flash-lite", str(c.exception))

    def test_screen(self):
        p = os.path.join(self.tmp, "x.jpg")
        open(p, "wb").write(b"\xff\xd8jpeg")
        remote.macos.screenshot_file = lambda side: p
        c, b = call(18765, "/api/screen.jpg")
        self.assertEqual((c, b[:2]), (200, b"\xff\xd8"))
        settings.save({"remote_screen": False})
        self.assertEqual(call(18765, "/api/screen.jpg")[0], 403)


if __name__ == "__main__":
    unittest.main()
