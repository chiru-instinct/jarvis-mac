"""Local-only HTTP server for the overlay and settings pages. Every request needs the random token."""
import json
import mimetypes
import os
import secrets
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import brain, browser, jobs, memory, settings, state, windows

UI = os.path.join(os.path.dirname(__file__), "ui")


class Server:
    def __init__(self, engine):
        self.engine = engine
        self.token = secrets.token_urlsafe(24)
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _ok(self, body, ctype="application/json", code=200):
                if not isinstance(body, (bytes, bytearray)):
                    body = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _auth(self):
                host = self.headers.get("Host", "")
                if not host.startswith(("127.0.0.1", "localhost")):
                    return False
                q = parse_qs(urlparse(self.path).query)
                t = (q.get("t") or [""])[0] or self.headers.get("X-Token", "")
                return secrets.compare_digest(t, outer.token)

            def do_GET(self):
                path = urlparse(self.path).path
                if path in ("/state", "/settings", "/log", "/remote", "/browser", "/memory", "/jobs") and not self._auth():
                    return self._ok({"error": "no"}, code=403)
                if path == "/state":
                    return self._ok(state.get())
                if path == "/settings":
                    cfg = settings.load()
                    cfg["has_gemini_key"] = bool(settings.get_key("gemini"))
                    cfg["has_deepseek_key"] = bool(settings.get_key("deepseek"))
                    cfg["routines"] = [v["name"] for v in brain.routines().values()]
                    cfg["shortcuts"] = list(brain.load_shortcuts().keys())
                    from . import __version__
                    cfg["version"] = __version__
                    return self._ok(cfg)
                if path == "/log":
                    return self._ok(settings.read_log())
                if path == "/memory":
                    return self._ok(memory.info())
                if path == "/jobs":
                    return self._ok({"jobs": jobs.list_jobs(), "active": jobs.active()})
                if path == "/browser":
                    return self._ok(browser.status())
                if path == "/remote":
                    r = getattr(outer.engine, "remote", None)
                    return self._ok(r.info() if r else {"enabled": False, "error": "not ready"})
                name = "overlay.html" if path in ("/", "") else path.lstrip("/")
                f = os.path.normpath(os.path.join(UI, name))
                if f.startswith(UI) and os.path.isfile(f):
                    with open(f, "rb") as fh:
                        return self._ok(fh.read(), mimetypes.guess_type(f)[0] or "text/plain")
                self._ok({"error": "not found"}, code=404)

            def do_POST(self):
                if not self._auth():
                    return self._ok({"error": "no"}, code=403)
                n = int(self.headers.get("Content-Length", 0) or 0)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except Exception:
                    body = {}
                path = urlparse(self.path).path
                e = outer.engine
                if path == "/settings":
                    for k in ("gemini_key", "deepseek_key"):
                        if k in body and body[k]:
                            settings.set_key(k.split("_")[0], body.pop(k))
                        else:
                            body.pop(k, None)
                    if body.pop("clear_gemini", False):
                        settings.set_key("gemini", "")
                    if body.pop("clear_deepseek", False):
                        settings.set_key("deepseek", "")
                    settings.save(body)
                    state.update(needs_setup=not (settings.get_key("gemini") and settings.get_key("deepseek")))
                    return self._ok({"ok": True})
                if path == "/confirm":
                    e.answer(body.get("id", ""), bool(body.get("yes")))
                    return self._ok({"ok": True})
                if path == "/say":
                    e.say(str(body.get("text", ""))[:2000])
                    return self._ok({"ok": True})
                if path == "/control":
                    d = body.get("do")
                    if d == "talk":
                        e.toggle()
                    elif d == "live":
                        e.set_live(not state.get()["live"])
                    elif d == "stop":
                        e.stop()
                    elif d == "settings":
                        getattr(e, "open_settings", lambda: None)()
                    elif d == "close":
                        windows.hide_overlay()
                    elif d == "typing":
                        on = bool(body.get("on"))
                        state.update(card_busy=on)
                        getattr(e, "hold", lambda on: None)(on)
                    elif d == "touch":
                        getattr(e, "touch", lambda: None)()
                    elif d == "show_card":
                        getattr(e, "show_card", lambda: None)()
                    elif d == "open_permissions":
                        pane = body.get("pane", "Privacy_Microphone")
                        subprocess.Popen(["open", f"x-apple.systempreferences:com.apple.preference.security?{pane}"])
                    elif d == "delete_routine":
                        r = brain.routines()
                        r.pop(brain._norm(body.get("name", "")), None)
                        settings.write_json(settings.ROUTINES, r)
                    elif d == "forget_shortcuts":
                        settings.write_json(settings.SHORTCUTS, {})
                    elif d == "remote_new_token":
                        r = getattr(e, "remote", None)
                        if r:
                            r.regenerate()
                    elif d == "memory_add":
                        item = memory.add(str(body.get("text", "")), kind="fact", source="settings")
                        return self._ok({"ok": bool(item), "item": item})
                    elif d == "memory_delete":
                        return self._ok({"ok": True, "deleted": memory.forget(str(body.get("id", "")))})
                    elif d == "memory_clear":
                        return self._ok({"ok": True, "cleared": memory.clear()})
                    elif d == "jobs_clear":
                        return self._ok({"ok": True, "cleared": jobs.clear_finished()})
                    elif d == "browser_launch":
                        return self._ok(browser.launch(quit_first=bool(body.get("quit"))))
                    elif d == "open_log":
                        subprocess.Popen(["open", "-R", settings.ACTION_LOG])
                    return self._ok({"ok": True})
                self._ok({"error": "not found"}, code=404)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def page(self, name):
        return f"{self.url}/{name}?t={self.token}"
