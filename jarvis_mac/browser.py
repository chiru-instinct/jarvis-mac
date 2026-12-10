"""Browser control for Brave, Chrome and Edge through the Chrome DevTools Protocol (CDP), the same protocol the
MCP browser servers (chrome-devtools-mcp, Playwright MCP) use. Jarvis talks to it directly, so no Node or npx is needed.

Safety:
- Off by default (Settings > Browser). Only ever connects to 127.0.0.1.
- Jarvis opens the browser with the debug port using its own profile folder (~/.jarvis-mac/browser-profile). You sign in to
  your sites once there. Using your everyday profile is a separate opt-in: current Chromium versions often ignore the debug
  port on the everyday profile on purpose (it protects your cookies), so that may not work.
- Anything that can read the debug port can control that browser, so use it only on a Mac you trust. The AppleScript tools
  (browser_js, page_text) stay as the fallback.
"""
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

from . import macos, settings

HOME = os.path.expanduser("~")
APPS = {
    "Brave Browser": {"exe": "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
                      "data": f"{HOME}/Library/Application Support/BraveSoftware/Brave-Browser"},
    "Google Chrome": {"exe": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                      "data": f"{HOME}/Library/Application Support/Google/Chrome"},
    "Microsoft Edge": {"exe": "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                       "data": f"{HOME}/Library/Application Support/Microsoft Edge"},
}
KNOWN_FRONT = ["Brave Browser", "Google Chrome", "Microsoft Edge", "Arc", "Chromium", "Vivaldi", "Opera", "Safari"]
DANGER = re.compile(r"\b(delete|remove|erase|trash|destroy|deactivate|close (my )?account|cancel (my )?(subscription|plan|membership)|clear all|empty (the )?(trash|bin))\b", re.I)
NOT_ON = ("Browser control is off or not connected. Open Jarvis Settings > Browser, turn it on and tap 'Open browser for Jarvis'. "
          "For now use the AppleScript fallback tools page_text and browser_js.")

LIST_JS = r"""(() => {
  const sel = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=switch],[role=option],[contenteditable=""],[contenteditable=true],[onclick]';
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none' && r.bottom > -50 && r.top < innerHeight * 3; };
  const label = e => (e.getAttribute('aria-label') || e.innerText || e.value || e.placeholder || e.title || e.alt || e.name || (e.labels && e.labels[0] && e.labels[0].innerText) || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const els = [...document.querySelectorAll(sel)].filter(vis).slice(0, 150);
  window.__jv = els;
  return els.map((e, i) => ({ n: i + 1, tag: e.tagName.toLowerCase(), type: e.type || e.getAttribute('role') || '', label: label(e), href: e.tagName === 'A' ? (e.getAttribute('href') || '').slice(0, 80) : '' }));
})()"""

FIND_JS = r"""((target, wantInput) => {
  if (!window.__jv || !window.__jv.length || !/^\d+$/.test(target)) { %LIST% }
  const label = e => (e.getAttribute('aria-label') || e.innerText || e.value || e.placeholder || e.title || e.alt || e.name || (e.labels && e.labels[0] && e.labels[0].innerText) || '').replace(/\s+/g, ' ').trim();
  let el = null;
  if (/^\d+$/.test(target)) { el = window.__jv[parseInt(target, 10) - 1]; if (el && !el.isConnected) el = null; }
  else {
    const t = target.toLowerCase().trim();
    let c = window.__jv.filter(e => !wantInput || /^(input|textarea|select)$/i.test(e.tagName) || e.isContentEditable);
    el = c.find(e => label(e).toLowerCase() === t) || c.find(e => label(e).toLowerCase().includes(t)) ||
         c.find(e => ((e.name || '') + ' ' + (e.id || '') + ' ' + (e.placeholder || '')).toLowerCase().includes(t));
  }
  if (!el) return null;
  el.scrollIntoView({ block: 'center', inline: 'center' });
  if (wantInput) { try { el.focus({ preventScroll: true }); if (el.select) el.select(); } catch (e) {} }
  const r = el.getBoundingClientRect();
  return { x: r.left + r.width / 2, y: r.top + r.height / 2, label: label(el).slice(0, 80), tag: el.tagName.toLowerCase(), type: el.type || '' };
})"""
FIND_JS = FIND_JS.replace("%LIST%", "(" + LIST_JS.replace("\n", " ") + ");")


def _port() -> int:
    try:
        return int(settings.load().get("browser_port") or 9222)
    except Exception:
        return 9222


def _base() -> str:
    return f"http://127.0.0.1:{_port()}"


def _http(path: str, method: str = "GET", timeout: float = 4.0):
    req = urllib.request.Request(_base() + path, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except Exception:
        return raw


def enabled() -> bool:
    return bool(settings.load().get("browser_cdp"))


def connected() -> bool:
    try:
        return bool(_http("/json/version", timeout=1.5))
    except Exception:
        return False


def listening_loopback_only() -> bool:
    """True when the debug port listens only on 127.0.0.1 / ::1 (checked with lsof)."""
    try:
        out = subprocess.run(["/usr/sbin/lsof", "-nP", f"-iTCP:{_port()}", "-sTCP:LISTEN"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return True
    names = [ln.split()[-2] if ln.rstrip().endswith("(LISTEN)") else "" for ln in out.splitlines()[1:]]
    return all(n.startswith(("127.0.0.1:", "[::1]:", "localhost:")) for n in names if n)


def status() -> dict:
    cfg = settings.load()
    st = {"enabled": enabled(), "app": cfg.get("browser_app"), "profile": cfg.get("browser_profile"), "port": _port(), "connected": False, "tabs": 0}
    if connected():
        st["connected"] = True
        try:
            st["tabs"] = len(_pages())
            ver = _http("/json/version")
            st["browser"] = ver.get("Browser", "") if isinstance(ver, dict) else ""
        except Exception:
            pass
        st["loopback_only"] = listening_loopback_only()
    st["command"] = command_line()
    return st


def command_line(app: str = "", profile: str = "") -> str:
    cfg = settings.load()
    app = app or cfg.get("browser_app") or "Brave Browser"
    info = APPS.get(app, APPS["Brave Browser"])
    data = _data_dir(app, profile or cfg.get("browser_profile"))
    return f'"{info["exe"]}" --remote-debugging-port={_port()} --user-data-dir="{data}"'


def _data_dir(app: str, profile: str) -> str:
    if profile == "mine":
        return APPS.get(app, APPS["Brave Browser"])["data"]
    return os.path.join(settings.DIR, "browser-profile", re.sub(r"\W+", "-", app.lower()))


def _running(app: str) -> bool:
    exe = APPS.get(app, {}).get("exe", "")
    if not exe:
        return False
    r = subprocess.run(["/usr/bin/pgrep", "-f", exe], capture_output=True, text=True)
    return bool(r.stdout.strip())


def launch(app: str = "", profile: str = "", quit_first: bool = False):
    """Open the browser with the debug port on 127.0.0.1. Returns {ok, message}."""
    cfg = settings.load()
    app = app or cfg.get("browser_app") or "Brave Browser"
    profile = profile or cfg.get("browser_profile") or "jarvis"
    info = APPS.get(app)
    if not info or not os.path.exists(info["exe"]):
        return {"ok": False, "message": f"{app} is not installed in /Applications."}
    if connected():
        return {"ok": True, "message": "The browser is already connected."}
    data = _data_dir(app, profile)
    if profile == "mine" and _running(app):
        if not quit_first:
            return {"ok": False, "message": f"{app} is already open. To use your everyday profile it must restart with the debug port. Quit it (Cmd-Q) and try again, or choose the Jarvis profile."}
        macos._run(["osascript", "-e", f'tell application "{app}" to quit'], timeout=15)
        time.sleep(3)
    os.makedirs(data, exist_ok=True)
    args = [info["exe"], f"--remote-debugging-port={_port()}", f"--user-data-dir={data}", "--no-first-run", "--no-default-browser-check"]
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(40):
        time.sleep(0.4)
        if connected():
            settings.log_action("browser", f"{app} opened with the debug port on 127.0.0.1:{_port()} ({profile} profile)", "ok")
            ok_local = listening_loopback_only()
            return {"ok": True, "message": "Connected." + ("" if ok_local else " WARNING: the debug port is not limited to this Mac. Close the browser."),
                    "loopback_only": ok_local}
    msg = f"{app} opened but the debug port {_port()} did not answer."
    if profile == "mine":
        msg += " This browser version ignores the debug port on your everyday profile. Choose the Jarvis profile instead."
    return {"ok": False, "message": msg}


def ensure() -> str:
    """'' when connected, else a plain error. Opens the Jarvis-profile browser by itself when allowed."""
    if not enabled():
        return NOT_ON
    if connected():
        return ""
    cfg = settings.load()
    if cfg.get("browser_profile", "jarvis") == "jarvis":
        r = launch()
        if r.get("ok"):
            return ""
        return r["message"] + " " + NOT_ON
    return "The browser is not open with the debug port. Open Jarvis Settings > Browser and tap 'Open browser for Jarvis'."


# ---------- CDP ----------

def _pages() -> list:
    out = _http("/json/list")
    return [t for t in out if isinstance(t, dict) and t.get("type") == "page"]


class Session:
    def __init__(self, ws_url: str):
        import websocket
        self.ws = websocket.create_connection(ws_url, timeout=20, suppress_origin=True)
        self.i = 0

    def cmd(self, method: str, params: dict = None, timeout: float = 20.0):
        self.i += 1
        want = self.i
        self.ws.send(json.dumps({"id": want, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while time.time() < end:
            self.ws.settimeout(max(0.5, end - time.time()))
            msg = json.loads(self.ws.recv())
            if msg.get("id") == want:
                if "error" in msg:
                    raise RuntimeError(msg["error"].get("message", "browser error"))
                return msg.get("result", {})
        raise RuntimeError("browser did not answer in time")

    def eval(self, js: str, timeout: float = 20.0):
        r = self.cmd("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": True}, timeout)
        if "exceptionDetails" in r:
            ex = r["exceptionDetails"]
            raise RuntimeError((ex.get("exception", {}).get("description") or ex.get("text") or "script error")[:300])
        return r.get("result", {}).get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def _pick(tab=None) -> dict:
    pages = _pages()
    if not pages:
        raise RuntimeError("no open tabs. Use browser_open to open a page.")
    if tab in (None, "", 0, "current"):
        return pages[0]
    t = str(tab)
    if t.isdigit() and 1 <= int(t) <= len(pages):
        return pages[int(t) - 1]
    for p in pages:
        if p.get("id") == t:
            return p
    low = t.lower()
    for p in pages:
        if low in (p.get("title", "") + " " + p.get("url", "")).lower():
            return p
    raise RuntimeError(f"no tab matches '{tab}'. Call browser_tabs to see them.")


def _open(tab=None) -> Session:
    p = _pick(tab)
    return Session(p["webSocketDebuggerUrl"])


def _wait_load(s: Session, secs: float = 15.0, text: str = ""):
    end = time.time() + secs
    while time.time() < end:
        try:
            st = s.eval("document.readyState", 5)
            ok = st == "complete"
            if text:
                ok = ok and bool(s.eval("document.body && document.body.innerText.toLowerCase().includes(%s)" % json.dumps(text.lower()), 5))
            if ok:
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


# ---------- tools ----------

def browser_tabs():
    e = ensure()
    if e:
        return {"error": e}
    return {"tabs": [{"n": i + 1, "id": p["id"][:8], "title": p.get("title", "")[:80], "url": p.get("url", "")[:140]} for i, p in enumerate(_pages())],
            "note": "tab 1 is the one in front. Use the number or part of the title with the other browser tools."}


def browser_open(url: str, new_tab: bool = True):
    e = ensure()
    if e:
        return {"error": e}
    if not re.match(r"^(https?://|file://|about:)", url):
        url = "https://" + url
    if new_tab or not _pages():
        from urllib.parse import quote
        try:
            t = _http("/json/new?" + quote(url, safe=":/?&=%#"), "PUT")
        except Exception:
            t = _http("/json/new?" + quote(url, safe=":/?&=%#"))
        try:
            _http("/json/activate/" + t["id"])
        except Exception:
            pass
        tab = t["id"]
    else:
        s = _open()
        s.cmd("Page.navigate", {"url": url})
        s.close()
        tab = None
    s = _open(tab)
    _wait_load(s)
    title = s.eval("document.title")
    s.close()
    return {"opened": url, "title": title}


def browser_switch(tab: str):
    e = ensure()
    if e:
        return {"error": e}
    p = _pick(tab)
    _http("/json/activate/" + p["id"])
    return {"switched_to": p.get("title", "")[:80], "url": p.get("url", "")[:140]}


def browser_close_tab(tab: str = ""):
    e = ensure()
    if e:
        return {"error": e}
    p = _pick(tab)
    _http("/json/close/" + p["id"])
    return {"closed": p.get("title", "")[:80]}


def browser_nav(action: str, tab: str = ""):
    e = ensure()
    if e:
        return {"error": e}
    js = {"back": "history.back()", "forward": "history.forward()", "reload": "location.reload()"}.get(action)
    if not js:
        return {"error": "action must be back, forward or reload"}
    s = _open(tab)
    s.eval(js)
    time.sleep(0.6)
    _wait_load(s)
    r = {"done": action, "url": s.eval("location.href"), "title": s.eval("document.title")}
    s.close()
    return r


def browser_read(tab: str = "", max_chars: int = 5000):
    """Page text plus a numbered list of things to click or fill."""
    e = ensure()
    if e:
        return {"error": e}
    s = _open(tab)
    _wait_load(s, 8)
    text = s.eval("document.body ? document.body.innerText : ''") or ""
    items = s.eval(LIST_JS) or []
    r = {"title": s.eval("document.title"), "url": s.eval("location.href"), "text": macos._clip(text, int(max_chars)),
         "elements": [f"[{i['n']}] {i['tag']}{('/' + i['type']) if i['type'] else ''} {i['label']}" + (f" -> {i['href']}" if i["href"] else "") for i in items[:100]],
         "note": "Click or fill with browser_click / browser_fill using the number in brackets or the visible text."}
    s.close()
    return r


def _locate(s: Session, target: str, want_input: bool):
    pos = s.eval("(%s)(%s, %s)" % (FIND_JS, json.dumps(str(target)), "true" if want_input else "false"))
    if not pos:
        raise RuntimeError(f"found nothing matching '{target}'. Call browser_read to see the numbered elements.")
    return pos


def _mouse(s: Session, x: float, y: float):
    s.cmd("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    s.cmd("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
    s.cmd("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})


def browser_click(target: str, tab: str = ""):
    e = ensure()
    if e:
        return {"error": e}
    s = _open(tab)
    try:
        pos = _locate(s, target, False)
        _mouse(s, pos["x"], pos["y"])
        time.sleep(0.5)
        _wait_load(s, 10)
        return {"clicked": pos["label"] or pos["tag"], "now_at": s.eval("location.href")}
    finally:
        s.close()


def browser_fill(target: str, text: str, submit: bool = False, tab: str = ""):
    e = ensure()
    if e:
        return {"error": e}
    s = _open(tab)
    try:
        pos = _locate(s, target, True)
        if pos["tag"] == "select":
            picked = s.eval("""((t, v) => { const e = window.__jv ? [...window.__jv].find(x => x.tagName === 'SELECT' && Math.abs(x.getBoundingClientRect().left + x.getBoundingClientRect().width / 2 - t.x) < 2 && Math.abs(x.getBoundingClientRect().top + x.getBoundingClientRect().height / 2 - t.y) < 2) : null;
              if (!e) return '';
              const o = [...e.options].find(o => (o.text || '').toLowerCase().includes(v.toLowerCase())) || [...e.options].find(o => (o.value || '').toLowerCase() === v.toLowerCase());
              if (!o) return '';
              e.value = o.value; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); return o.text; })(%s, %s)""" % (json.dumps({"x": pos["x"], "y": pos["y"]}), json.dumps(text)))
            if not picked:
                return {"error": "no option matching '%s' in that dropdown. Call browser_read to see the page." % text}
            return {"selected": picked}
        _mouse(s, pos["x"], pos["y"])
        focused = s.eval("""(() => { const el = document.activeElement; if (!el || el === document.body) return false; if (el.select) el.select(); else document.execCommand('selectAll'); return true; })()""")
        if not focused:
            _locate(s, target, True)
            s.eval("""(() => { const el = document.activeElement; if (el && el.select) el.select(); })()""")
        if text:
            s.cmd("Input.insertText", {"text": text})
        else:
            s.cmd("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
            s.cmd("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
        if submit:
            s.cmd("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "text": "\r", "windowsVirtualKeyCode": 13})
            s.cmd("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
            time.sleep(0.6)
            _wait_load(s, 10)
        return {"filled": pos["label"] or pos["tag"], "submitted": bool(submit)}
    finally:
        s.close()


def browser_wait(text: str = "", seconds: int = 15, tab: str = ""):
    e = ensure()
    if e:
        return {"error": e}
    s = _open(tab)
    try:
        ok = _wait_load(s, min(60, max(1, int(seconds))), text)
        return {"ready": ok, "url": s.eval("location.href")}
    finally:
        s.close()


def browser_eval(js: str, tab: str = ""):
    e = ensure()
    if e:
        return {"error": e}
    s = _open(tab)
    try:
        v = s.eval(js)
        return {"result": macos._clip(v if isinstance(v, str) else json.dumps(v, default=str), 4000)}
    finally:
        s.close()


def P(**props):
    return macos.P(**props)


S, N, B = macos.S, macos.N, macos.B
TOOLS = {
    "browser_tabs": (browser_tabs, "List the open browser tabs (Brave/Chrome) with number, title and URL. Primary browser tool. Tab 1 is in front.", P(), False),
    "browser_open": (browser_open, "Open a URL in the browser, in a new tab by default, and wait for it to load.", P(url=S, new_tab=B, _req=["url"]), False),
    "browser_switch": (browser_switch, "Bring a tab to the front by number or part of its title.", P(tab=S, _req=["tab"]), False),
    "browser_close_tab": (browser_close_tab, "Close a tab by number or part of its title (front tab if empty).", P(tab=S), False),
    "browser_nav": (browser_nav, "Go back, forward or reload in a tab. action: back | forward | reload.", P(action=S, tab=S, _req=["action"]), False),
    "browser_read": (browser_read, "Read a page: its text plus a numbered list of links, buttons and fields. Call this before clicking or filling.", P(tab=S, max_chars=N), False),
    "browser_click": (browser_click, "Click an element by its number from browser_read or by its visible text. Waits for the page to load.", P(target=S, tab=S, _req=["target"]), False),
    "browser_fill": (browser_fill, "Type into a field by its number or label/placeholder (replaces what is there). submit=true presses Enter. Also picks an option in a dropdown by text.", P(target=S, text=S, submit=B, tab=S, _req=["target", "text"]), False),
    "browser_wait": (browser_wait, "Wait for the page to finish loading, optionally until some text appears (max 60 seconds).", P(text=S, seconds=N, tab=S), False),
    "browser_eval": (browser_eval, "Run JavaScript in a tab through the debug port and return the result.", P(js=S, tab=S, _req=["js"]), False),
}
macos.TOOLS.update(TOOLS)
