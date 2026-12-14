"""Remote control from your iPhone, over your private Tailscale network. Off by default.

A second, separate web server (the local one used by the overlay never leaves 127.0.0.1). It binds only to your
Tailscale address (or 127.0.0.1 when Tailscale is not running), and every API call needs the secret token from
Settings > Phone. There is no telemetry, no cloud relay and no account: your phone talks straight to your Mac.
Commands run through the same DeepSeek loop as everything else, so the hard blocks and the delete confirmations apply.

Separately from that switch, one listener always runs on 127.0.0.1:8765 for the native shell on this Mac (swift/).
It never leaves the machine, it needs the same token on every call, and it is the only thing that runs when the phone
link is off. The token is also written to ~/.jarvis-mac/token with 0600 permissions for the shell; the Keychain stays
the long-term store.
"""
import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import brain, macos, settings, state

UI = os.path.join(os.path.dirname(__file__), "ui")
MAX_BODY = 25 * 1024 * 1024
WAIT_REPLY = 25          # seconds a phone request waits for the answer before saying "still working"
CONFIRM_WAIT = 300
TS_RE = re.compile(r"inet (100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+)")


def tailscale_ip() -> str:
    """The Mac's Tailscale IPv4 address, or '' when Tailscale is not running."""
    try:
        out = subprocess.run(["/sbin/ifconfig"], capture_output=True, text=True, timeout=5).stdout
        m = TS_RE.search(out)
        if m:
            return m.group(1)
    except Exception:
        pass
    for exe in ("/Applications/Tailscale.app/Contents/MacOS/Tailscale", "tailscale", "/opt/homebrew/bin/tailscale", "/usr/local/bin/tailscale"):
        try:
            out = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
            if out and out[0].startswith("100."):
                return out[0]
        except Exception:
            continue
    return ""


def get_token() -> str:
    try:
        import keyring
        return keyring.get_password(settings.SERVICE, "remote") or ""
    except Exception:
        return ""


def new_token() -> str:
    t = secrets.token_urlsafe(32)
    import keyring
    keyring.set_password(settings.SERVICE, "remote", t)
    return t


TOKEN_FILE = os.path.join(settings.DIR, "token")


def write_token_file(tok: str):
    """Write the token to ~/.jarvis-mac/token (owner only) so the native shell can read it.

    The Keychain stays the only place it is stored long term; this file is a 0600 copy for the
    Swift menu-bar shell, which cannot ask the Keychain without the user typing a password.
    """
    if not tok:
        return
    try:
        os.makedirs(settings.DIR, exist_ok=True)
        path = os.path.join(settings.DIR, "token")
        try:
            with open(path) as f:
                if f.read().strip() == tok:
                    os.chmod(path, 0o600)
                    return
        except Exception:
            pass
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(tok)
        os.chmod(path, 0o600)
    except Exception:
        pass


def parse_multipart(ctype: str, body: bytes):
    """First file part of a multipart/form-data body, or None."""
    m = re.search(r'boundary="?([^";]+)"?', ctype or "")
    if not m:
        return None
    sep = b"--" + m.group(1).encode()
    for part in body.split(sep):
        if b"\r\n\r\n" not in part:
            continue
        head, _, data = part.partition(b"\r\n\r\n")
        if b"filename=" in head or b"audio" in head.lower() or b"octet-stream" in head.lower():
            return data[:-2] if data.endswith(b"\r\n") else data
    return None


def command_text(raw: bytes, ctype: str, q: dict) -> str:
    """The command from a phone request. Accepts JSON {"text": ...} (also "command" or "request"), a plain-text body,
    a form body text=..., or ?text=... in the address. Shortcuts can send any of these."""
    t = (q.get("text") or [""])[0]
    body = raw.decode("utf-8", "replace").strip() if raw else ""
    if not t and body:
        try:
            j = json.loads(body)
            if isinstance(j, dict):
                t = str(j.get("text") or j.get("command") or j.get("request") or "")
            elif isinstance(j, str):
                t = j
        except Exception:
            if "x-www-form-urlencoded" in (ctype or "") or (body.startswith("text=") and "\n" not in body):
                t = (parse_qs(body).get("text") or [""])[0]
            else:
                t = body
    return t.strip()[:2000]


def to_wav(raw: bytes) -> bytes:
    """Convert whatever the iPhone recorded (m4a, caf, wav) to 16 kHz mono WAV with macOS afconvert."""
    d = tempfile.mkdtemp(prefix="jarvis-voice-")
    src, dst = os.path.join(d, "in.audio"), os.path.join(d, "out.wav")
    try:
        with open(src, "wb") as f:
            f.write(raw)
        r = subprocess.run(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", src, dst],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0 or not os.path.exists(dst):
            raise RuntimeError("could not read the recording: " + (r.stderr or "")[:120])
        with open(dst, "rb") as f:
            return f.read()
    finally:
        for p in (src, dst):
            try:
                os.unlink(p)
            except OSError:
                pass
        try:
            os.rmdir(d)
        except OSError:
            pass


FALLBACK_MODELS = ["gemini-2.5-flash-lite", "gemini-2.5-flash"]


def models_to_try(cfg: dict) -> list:
    out = []
    for m in [cfg.get("transcribe_model") or ""] + FALLBACK_MODELS + [cfg.get("gemini_vision_model") or ""]:
        m = m.strip()
        if m and m not in out:
            out.append(m)
    return out


def _kind(e: Exception) -> str:
    s = str(e)
    if "429" in s or "RESOURCE_EXHAUSTED" in s or "quota" in s.lower():
        return "quota"
    if "404" in s or "NOT_FOUND" in s or "not found" in s.lower():
        return "missing"
    if "API key" in s or "401" in s or "403" in s or "PERMISSION" in s:
        return "key"
    return "other"


def _retry_secs(e: Exception) -> float:
    m = re.search(r"retry(?:Delay)?\D{0,12}(\d+(?:\.\d+)?)\s*s", str(e), re.I)
    return min(6.0, float(m.group(1))) if m else 2.0


def transcribe(raw: bytes, cfg: dict, generate=None, sleep=time.sleep) -> str:
    """Audio to text with Gemini. On a 429 quota error: wait briefly and retry once, then try the next model.
    Raises RuntimeError with a plain message that names the model and the quota problem."""
    from google.genai import types
    key = settings.get_key("gemini")
    if not key:
        raise RuntimeError("no Gemini key (add it in Jarvis Settings)")
    wav = to_wav(raw)
    if generate is None:
        from google import genai
        client = genai.Client(api_key=key)

        def generate(model, parts):
            return client.models.generate_content(model=model, contents=parts)
    parts = [types.Part.from_bytes(data=wav, mime_type="audio/wav"),
             "Transcribe this short voice command exactly. Output only the words spoken, nothing else. If there is no speech, output NOSPEECH."]
    problems = []
    for model in models_to_try(cfg):
        for attempt in (1, 2):
            try:
                r = generate(model, parts)
                text = (r.text or "").strip()
                if model != models_to_try(cfg)[0]:
                    settings.log_action("remote", "transcribed with fallback model " + model, "ok")
                return "" if text.upper().startswith("NOSPEECH") else text
            except Exception as e:
                k = _kind(e)
                if k == "quota" and attempt == 1:
                    sleep(_retry_secs(e))
                    continue
                problems.append((model, k, str(e)[:160]))
                settings.log_action("remote", f"transcription with {model} failed ({k}): {str(e)[:200]}", "error")
                break
            
    quota = [m for m, k, _ in problems if k == "quota"]
    if quota and len(quota) == len(problems):
        raise RuntimeError("Gemini quota exceeded (429) for " + ", ".join(quota) + ". Your free-tier limit for speech-to-text is used up or is zero for these models. "
                           "Wait a minute, pick another model in Jarvis Settings > Phone, or check Google AI Studio > your API key > usage and billing.")
    if problems and problems[0][1] == "key":
        raise RuntimeError("Gemini rejected the key. Check it in Jarvis Settings.")
    raise RuntimeError("; ".join(f"{m}: {k}" for m, k, _ in problems[:3]) + ". See Jarvis Settings > Action log.")


class Remote:
    def __init__(self, engine):
        self.engine = engine
        self.httpd = None
        self.bound = ""
        self.error = ""
        self.token = ""
        self.local = None        # loopback listener for the native shell, always on
        self.local_bound = ""
        self.local_error = ""
        self.jobs = deque(maxlen=20)
        self.run_lock = threading.Lock()
        self.fails = {}          # ip -> [count, blocked_until]
        self.last_shot = 0.0
        self.view_timer = None

    # ----- lifecycle -----
    def sync(self):
        """Start, stop or rebind to match Settings. Called every few seconds from the app."""
        cfg = settings.load()
        port = int(cfg.get("remote_port") or 8765)
        if not self.token:
            self.token = get_token() or new_token()
        write_token_file(self.token)
        if cfg.get("remote_enabled"):
            mode = cfg.get("remote_bind", "tailscale")
            host = "0.0.0.0" if mode == "lan" else (tailscale_ip() or "127.0.0.1")
            want = f"{host}:{port}"
            if not (self.httpd and self.bound == want):
                if self.httpd:
                    self.stop()
                try:
                    self.httpd = ThreadingHTTPServer((host, port), self._handler())
                    self.bound = want
                    self.error = ""
                    threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
                    settings.log_action("remote", "phone server on " + want, "started")
                except Exception as e:
                    self.httpd = None
                    self.bound = ""
                    self.error = f"cannot listen on {want}: {str(e)[:80]}"
        elif self.httpd:
            self.stop()
            self.error = ""
        # The native shell on this Mac always gets a loopback listener. The token is still required.
        if self.httpd and (self.bound.startswith("0.0.0.0:") or self.bound.startswith("127.0.0.1:")):
            self._drop_local()
        else:
            self._ensure_local(port)

    def _ensure_local(self, port: int):
        """One listener on 127.0.0.1 only, for the Swift shell. Never leaves this Mac."""
        want = f"127.0.0.1:{port}"
        if self.local and self.local_bound == want:
            return
        self._drop_local()
        try:
            self.local = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        except Exception as e:
            self.local = None
            self.local_error = f"cannot listen on {want}: {str(e)[:80]}"
            return
        self.local_bound = want
        self.local_error = ""
        threading.Thread(target=self.local.serve_forever, daemon=True).start()

    def _drop_local(self):
        h, self.local = self.local, None
        self.local_bound = ""
        if h:
            try:
                h.shutdown()
                h.server_close()
            except Exception:
                pass

    def shutdown(self):
        self._drop_local()
        self.stop()

    def stop(self):
        h, self.httpd = self.httpd, None
        self.bound = ""
        if h:
            try:
                h.shutdown()
                h.server_close()
            except Exception:
                pass
            settings.log_action("remote", "phone server stopped", "stopped")

    def regenerate(self):
        self.token = new_token()
        write_token_file(self.token)
        settings.log_action("remote", "token replaced", "ok")

    def info(self) -> dict:
        cfg = settings.load()
        ts = tailscale_ip()
        host = ts or "127.0.0.1"
        if cfg.get("remote_bind") == "lan":
            host = ts or "your-mac-ip"
        port = int(cfg.get("remote_port") or 8765)
        tok = get_token()
        return {"enabled": bool(cfg.get("remote_enabled")), "running": bool(self.httpd), "bound": self.bound,
                "tailscale_ip": ts, "error": self.error, "port": port,
                "token": tok if cfg.get("remote_enabled") else "",
                "page": f"http://{host}:{port}/#{tok}" if (tok and cfg.get("remote_enabled")) else "",
                "api": f"http://{host}:{port}",
                "local": f"http://127.0.0.1:{port}", "local_running": bool(self.local),
                "local_error": self.local_error, "token_file": os.path.join(settings.DIR, "token")}

    # ----- confirmation (phone or Mac card, no voice) -----
    def confirm(self, title: str, detail: str) -> bool:
        e = self.engine
        cid = uuid.uuid4().hex[:8]
        ev = threading.Event()
        e.pending = {"id": cid, "event": ev, "answer": False}
        state.update(confirm={"id": cid, "title": title, "detail": detail}, phase="working")
        try:
            e._show()
        except Exception:
            pass
        ev.wait(CONFIRM_WAIT)
        ans = bool(e.pending and e.pending["answer"]) if ev.is_set() else False
        e.pending = None
        state.update(confirm=None)
        return ans

    # ----- running commands -----
    def start_job(self, heard: str, via: str) -> dict:
        job = {"id": uuid.uuid4().hex[:8], "heard": heard, "said": "", "status": "running", "ts": time.time(), "via": via}
        self.jobs.appendleft(job)
        settings.log_action("remote", heard[:300], "from phone")

        def run():
            with self.run_lock:
                e = self.engine
                try:
                    state.reset_turn()
                    state.update(you=heard, phase="working")
                    try:
                        e._show()
                    except Exception:
                        pass
                    r = brain.run_task(heard, self.confirm, settings.load())
                    job["said"] = r.get("said", "Done.")
                    job["status"] = "error" if r.get("error") else "done"
                    if r.get("calls"):
                        e.last_calls = r["calls"]
                except Exception as ex:
                    job["said"] = "That failed: " + str(ex)[:160]
                    job["status"] = "error"
                state.update(jarvis=job["said"], phase="idle")
                try:
                    e._hide_later(8)
                except Exception:
                    pass
        threading.Thread(target=run, daemon=True).start()
        return job

    def wait_job(self, job: dict, secs: float = WAIT_REPLY) -> dict:
        end = time.monotonic() + secs
        while job["status"] == "running" and time.monotonic() < end:
            c = state.get().get("confirm")
            if c:
                return {"status": "needs_ok", "id": job["id"],
                        "said": f"I need your OK to {c['title'].lower()}. Open the Jarvis page on your phone and tap Yes, or answer on the Mac."}
            time.sleep(0.2)
        if job["status"] == "running":
            return {"status": "working", "id": job["id"], "said": "Still working on it. Check the Jarvis page for the result."}
        return {"status": job["status"], "id": job["id"], "said": job["said"], "heard": job["heard"]}

    def viewing(self):
        state.update(seeing="your phone is viewing this screen")
        if self.view_timer:
            self.view_timer.cancel()
        self.view_timer = threading.Timer(6.0, lambda: state.update(seeing="") if state.get().get("seeing", "").startswith("your phone") else None)
        self.view_timer.daemon = True
        self.view_timer.start()

    # ----- http -----
    def _handler(self):
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, body, ctype="application/json", code=200):
                if not isinstance(body, (bytes, bytearray)):
                    body = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _auth(self) -> bool:
                ip = self.client_address[0]
                rec = outer.fails.get(ip)
                if rec and rec[1] > time.time():
                    return False
                h = self.headers.get("Authorization", "")
                t = h[7:] if h.lower().startswith("bearer ") else self.headers.get("X-Token", "")
                tok = outer.token
                ok = bool(tok) and secrets.compare_digest(t.strip(), tok)
                if not ok:
                    rec = outer.fails.setdefault(ip, [0, 0])
                    rec[0] += 1
                    if rec[0] >= 8:
                        rec[0], rec[1] = 0, time.time() + 120
                        settings.log_action("remote", "too many wrong tokens from " + ip, "blocked 2 min")
                else:
                    outer.fails.pop(ip, None)
                return ok

            def do_GET(self):
                u = urlparse(self.path)
                if u.path in ("/", "/index.html", "/phone.html"):
                    with open(os.path.join(UI, "phone.html"), "rb") as f:
                        return self._send(f.read(), "text/html; charset=utf-8")
                if not u.path.startswith("/api/"):
                    return self._send({"error": "not found"}, code=404)
                if not self._auth():
                    return self._send({"error": "bad token"}, code=403)
                if u.path == "/api/status":
                    s = state.get()
                    return self._send({"ok": True, "phase": s["phase"], "confirm": s["confirm"], "error": s["error"],
                                       "you": s["you"], "jarvis": s["jarvis"],
                                       "steps": s["steps"][-12:], "progress": s.get("progress", ""),
                                       "screen": bool(settings.load().get("remote_screen", True)),
                                       "jobs": list(outer.jobs)[:10], "version": _version()})
                if u.path == "/api/screen.jpg":
                    if not settings.load().get("remote_screen", True):
                        return self._send({"error": "screen view is off in Jarvis Settings > Phone"}, code=403)
                    if time.time() - outer.last_shot < 0.4:
                        time.sleep(0.4)
                    q = parse_qs(u.query)
                    side = min(2000, max(400, int((q.get("w") or ["1100"])[0])))
                    try:
                        outer.viewing()
                        p = macos.screenshot_file(side)
                        outer.last_shot = time.time()
                        with open(p, "rb") as f:
                            data = f.read()
                        os.unlink(p)
                    except Exception as e:
                        return self._send({"error": str(e)[:200]}, code=500)
                    return self._send(data, "image/jpeg")
                self._send({"error": "not found"}, code=404)

            def do_POST(self):
                u = urlparse(self.path)
                if not self._auth():
                    return self._send({"error": "bad token"}, code=403)
                n = int(self.headers.get("Content-Length", 0) or 0)
                if n > MAX_BODY:
                    return self._send({"error": "too big"}, code=413)
                raw = self.rfile.read(n) if n else b""
                ctype = self.headers.get("Content-Type", "")
                q = parse_qs(u.query)
                text_out = (q.get("format") or [""])[0] == "text"

                def reply(r):
                    if text_out:
                        return self._send((r.get("said") or "").encode(), "text/plain; charset=utf-8")
                    return self._send(r)

                if u.path == "/api/command":
                    text = command_text(raw, ctype, q)
                    if not text:
                        return reply({"status": "error", "said": "I got no text."})
                    return reply(outer.wait_job(outer.start_job(text, "text")))
                if u.path == "/api/voice":
                    audio = raw
                    if "multipart" in ctype:
                        audio = parse_multipart(ctype, raw) or b""
                    if len(audio) < 800:
                        return reply({"status": "error", "said": "I did not get any audio."})
                    try:
                        heard = transcribe(audio, settings.load())
                    except Exception as e:
                        return reply({"status": "error", "said": "I could not hear that: " + str(e)[:120]})
                    if not heard:
                        return reply({"status": "error", "said": "I did not hear anything."})
                    r = outer.wait_job(outer.start_job(heard, "voice"))
                    r["heard"] = heard
                    return reply(r)
                if u.path == "/api/confirm":
                    try:
                        body = json.loads(raw or b"{}")
                    except Exception:
                        body = {}
                    outer.engine.answer(str(body.get("id", "")), bool(body.get("yes")))
                    return self._send({"ok": True})
                if u.path == "/api/stop":
                    outer.engine.stop()
                    return self._send({"ok": True})
                self._send({"error": "not found"}, code=404)

        return H


def _version():
    try:
        from . import __version__
        return __version__
    except Exception:
        return ""
