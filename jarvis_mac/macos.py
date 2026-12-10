"""Mac actions. Every tool goes through run_tool(), which applies the safety rules."""
import ast
import json
import operator
import os
import re
import shutil
import subprocess
import tempfile
import time

from . import safety, settings

HOME = os.path.expanduser("~")
MAX_OUT = 6000
CANCEL = {"flag": False}   # set by "stop everything"
_procs = []


def _clip(s, n=MAX_OUT):
    s = (s or "").strip()
    return s if len(s) <= n else s[:n] + f"\n...[{len(s) - n} more characters]"


def _run(args, timeout=60, input_=None):
    p = subprocess.Popen(args, stdin=subprocess.PIPE if input_ is not None else None, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    _procs.append(p)
    try:
        out, err = p.communicate(input_, timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
        return 124, out or "", (err or "") + "\n[timed out]"
    finally:
        if p in _procs:
            _procs.remove(p)
    return p.returncode, out or "", err or ""


def stop_all():
    CANCEL["flag"] = True
    n = 0
    for p in list(_procs):
        try:
            p.kill()
            n += 1
        except Exception:
            pass
    return {"stopped_processes": n}


def osa(script: str, *argv, timeout=30) -> str:
    code, out, err = _run(["osascript", "-e", script] + list(argv) if not argv else ["osascript", "-"] + list(argv),
                          timeout=timeout, input_=script if argv else None)
    if code != 0:
        raise RuntimeError(_clip(err or out, 800) or f"osascript exit {code}")
    return out.strip()


def _q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------- tools ----------

def shell(command: str, timeout: int = 60):
    code, out, err = _run(["/bin/zsh", "-lc", command], timeout=min(int(timeout), 300))
    return {"exit": code, "output": _clip(out + (("\n[stderr] " + err) if err.strip() else ""))}


def applescript(script: str):
    return {"result": _clip(osa(script, timeout=60))}


def open_app(name: str):
    code, _, err = _run(["open", "-a", name])
    if code != 0:
        raise RuntimeError(f"cannot open {name}: {err.strip()}")
    return {"opened": name}


def quit_app(name: str):
    osa(f"tell application {_q(name)} to quit")
    return {"quit": name}


def open_url(url: str, app: str = ""):
    if not re.match(r"^(https?://|spotify:|mailto:|tel:|facetime:|maps:|x-apple\.|file://)", url):
        url = "https://" + url
    _run(["open"] + (["-a", app] if app else []) + [url])
    return {"opened": url}


def list_windows():
    script = '''
tell application "System Events"
  set out to ""
  repeat with p in (every process whose background only is false)
    try
      repeat with w in (windows of p)
        set out to out & (name of p) & " | " & (name of w) & " | " & (position of w as string) & " | " & (size of w as string) & linefeed
      end repeat
    end try
  end repeat
  return out
end tell'''
    return {"windows": _clip(osa(script, timeout=30))}


def _screens():
    try:
        from AppKit import NSScreen
        scr = NSScreen.screens()
        H = scr[0].frame().size.height
        out = []
        for s in scr:
            vf = s.visibleFrame()
            out.append((int(vf.origin.x), int(H - (vf.origin.y + vf.size.height)), int(vf.size.width), int(vf.size.height)))
        return out
    except Exception:
        w, h = 1440, 900
        return [(0, 25, w, h - 25)]


POS = {
    "left": (0, 0, .5, 1), "right": (.5, 0, .5, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5),
    "maximize": (0, 0, 1, 1), "full": (0, 0, 1, 1), "fullscreen": (0, 0, 1, 1), "center": (.15, .1, .7, .8),
    "top-left": (0, 0, .5, .5), "top-right": (.5, 0, .5, .5), "bottom-left": (0, .5, .5, .5), "bottom-right": (.5, .5, .5, .5),
    "left-third": (0, 0, 1 / 3, 1), "middle-third": (1 / 3, 0, 1 / 3, 1), "right-third": (2 / 3, 0, 1 / 3, 1),
    "left-two-thirds": (0, 0, 2 / 3, 1), "right-two-thirds": (1 / 3, 0, 2 / 3, 1),
}


def arrange_windows(layout: list):
    """layout: [{app, position, display?}]  position is one of POS, display is 1 (main) or 2..."""
    screens = _screens()
    done, errors = [], []
    for item in layout:
        app = item.get("app", "")
        pos = str(item.get("position", "maximize")).lower().replace(" ", "-")
        pos = {"upper-left": "top-left", "upper-right": "top-right", "lower-left": "bottom-left",
               "lower-right": "bottom-right", "middle": "center", "max": "maximize"}.get(pos, pos)
        if pos not in POS:
            errors.append(f"{app}: unknown position {pos}")
            continue
        d = int(item.get("display", 1) or 1)
        x0, y0, w0, h0 = screens[min(max(d, 1), len(screens)) - 1]
        fx, fy, fw, fh = POS[pos]
        x, y, w, h = int(x0 + fx * w0), int(y0 + fy * h0), int(fw * w0), int(fh * h0)
        script = f'''
tell application {_q(app)} to activate
delay 0.25
tell application "System Events"
  tell process {_q(app)}
    if (count of windows) = 0 then error "no window"
    set position of window 1 to {{{x}, {y}}}
    set size of window 1 to {{{w}, {h}}}
  end tell
end tell'''
        try:
            osa(script, timeout=20)
            done.append(f"{app} -> {pos}" + (f" on display {d}" if d > 1 else ""))
        except Exception as e:
            errors.append(f"{app}: {e}")
    return {"arranged": done, "errors": errors}


def finder_context():
    """Where the user is in Finder right now: front window folder and selection."""
    script = r'''
tell application "System Events" to set frontApp to name of first application process whose frontmost is true
tell application "Finder"
  set out to "FRONT_APP=" & frontApp & linefeed
  if (count of Finder windows) > 0 then
    try
      set t to (target of front Finder window) as alias
      set out to out & "FOLDER=" & POSIX path of t & linefeed
    on error
      set out to out & "FOLDER=" & linefeed
    end try
    try
      repeat with i in (selection as alias list)
        set out to out & "SEL=" & POSIX path of i & linefeed
      end repeat
    end try
  else
    set out to out & "NOWINDOW=1" & linefeed
  end if
end tell
return out
'''
    raw = osa(script, timeout=15)
    info = {"folder": "", "selection": [], "finder_window_open": True, "front_app": ""}
    for ln in raw.splitlines():
        k, _, v = ln.partition("=")
        if k == "FRONT_APP":
            info["front_app"] = v
        elif k == "FOLDER":
            info["folder"] = v
        elif k == "SEL":
            info["selection"].append(v)
        elif k == "NOWINDOW":
            info["finder_window_open"] = False
    info["selection"] = info["selection"][:20]
    if info["finder_window_open"] and not info["folder"]:
        info["note"] = "Front Finder window has no folder path (e.g. Recents or AirDrop). Use ask_screen to see where the user is."
    if not info["finder_window_open"]:
        info["note"] = "No Finder window is open. Use ask_screen to look at the screen, or the Desktop if the user means the desktop."
    return info


def search_files(query: str, folder: str = ""):
    args = ["mdfind"] + (["-onlyin", os.path.expanduser(folder)] if folder else []) + [query]
    code, out, err = _run(args, timeout=25)
    lines = [ln for ln in out.splitlines() if "/Library/" not in ln][:25]
    return {"matches": lines}


def read_file(path: str):
    p = os.path.expanduser(path)
    with open(p, "r", errors="replace") as f:
        return {"path": p, "text": _clip(f.read(30000), 12000)}


def write_file(path: str, content: str):
    p = os.path.expanduser(path)
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "w") as f:
        f.write(content)
    return {"wrote": p, "bytes": len(content)}


def trash(path: str):
    p = os.path.expanduser(path)
    if not os.path.exists(p):
        raise RuntimeError("no such path")
    osa(f'tell application "Finder" to delete POSIX file {_q(p)}')
    return {"moved_to_trash": p}


def volume(level: int):
    level = max(0, min(100, int(level)))
    osa(f"set volume output volume {level}")
    return {"volume": level}


def notify(title: str, message: str = ""):
    osa(f"display notification {_q(message)} with title {_q(title)}")
    return {"ok": True}


def clipboard(action: str = "get", text: str = ""):
    if action == "set":
        _run(["pbcopy"], input_=text)
        return {"set": len(text)}
    return {"text": _clip(_run(["pbpaste"])[1], 4000)}


def type_text(text: str):
    """Types via the clipboard so any language works, then restores the clipboard."""
    old = _run(["pbpaste"])[1]
    _run(["pbcopy"], input_=text)
    osa('tell application "System Events" to keystroke "v" using command down')
    time.sleep(0.3)
    _run(["pbcopy"], input_=old)
    return {"typed": len(text)}


KEYCODES = {"return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "escape": 53, "esc": 53,
            "left": 123, "right": 124, "down": 125, "up": 126, "home": 115, "end": 119, "pageup": 116, "pagedown": 121}


def press_key(key: str, modifiers: list = None):
    mods = [m.lower() for m in (modifiers or [])]
    using = ", ".join({"cmd": "command down", "command": "command down", "shift": "shift down", "alt": "option down",
                       "option": "option down", "ctrl": "control down", "control": "control down"}[m] for m in mods
                      if m in ("cmd", "command", "shift", "alt", "option", "ctrl", "control"))
    suffix = f" using {{{using}}}" if using else ""
    k = key.lower()
    if k in KEYCODES:
        osa(f'tell application "System Events" to key code {KEYCODES[k]}{suffix}')
    else:
        osa(f'tell application "System Events" to keystroke {_q(key)}{suffix}')
    return {"pressed": ("+".join(mods) + "+" if mods else "") + key}


def click(x: int, y: int, double: bool = False, right: bool = False):
    import Quartz as Q
    pt = (float(x), float(y))
    down, up, btn = ((Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp, Q.kCGMouseButtonRight) if right
                     else (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp, Q.kCGMouseButtonLeft))
    Q.CGWarpMouseCursorPosition(pt)
    for i in range(2 if double else 1):
        for t in (down, up):
            e = Q.CGEventCreateMouseEvent(None, t, pt, btn)
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventClickState, i + 1)
            Q.CGEventPost(Q.kCGHIDEventTap, e)
            time.sleep(0.03)
    return {"clicked": [x, y]}


def ui_dump(app: str = ""):
    target = f"process {_q(app)}" if app else "(first process whose frontmost is true)"
    script = f'''
tell application "System Events"
  set p to {target}
  set out to "app: " & (name of p) & linefeed
  try
    set els to entire contents of window 1 of p
    set n to 0
    repeat with e in els
      try
        set r to role description of e
        set nm to ""
        try
          set nm to name of e
        end try
        if nm is missing value then set nm to ""
        set ds to ""
        try
          set ds to description of e
        end try
        if ds is missing value then set ds to ""
        set pos to ""
        try
          set pos to (position of e as string)
        end try
        if nm & ds is not "" then
          set out to out & r & " | " & nm & " | " & ds & " | " & pos & linefeed
          set n to n + 1
        end if
        if n > 120 then exit repeat
      end try
    end repeat
  end try
  return out
end tell'''
    return {"ui": _clip(osa(script, timeout=45), 8000)}


def ui_click(app: str, name: str):
    script = f'''
tell application "System Events"
  tell process {_q(app)}
    set frontmost to true
    set els to entire contents of window 1
    repeat with e in els
      try
        if (name of e) is {_q(name)} or (description of e) is {_q(name)} then
          click e
          return "clicked"
        end if
      end try
    end repeat
  end tell
end tell
error "nothing named that"'''
    return {"result": osa(script, timeout=45)}


def menu_click(app: str, path: str):
    parts = [p.strip() for p in path.split(">") if p.strip()]
    if len(parts) < 2:
        raise RuntimeError("path looks like: File > New Window")
    expr = f"menu item {_q(parts[-1])} of "
    for i in range(len(parts) - 2, 0, -1):
        expr += f"menu 1 of menu item {_q(parts[i])} of "
    expr += f"menu 1 of menu bar item {_q(parts[0])} of menu bar 1"
    osa(f'tell application "System Events" to tell process {_q(app)} to click {expr}')
    return {"clicked": path}


def _as_date(var: str, iso: str) -> str:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", iso)
    if not m:
        raise RuntimeError("date must look like 2026-12-10T16:30")
    y, mo, d, h, mi = map(int, m.groups())
    return (f"set {var} to current date\nset day of {var} to 1\nset year of {var} to {y}\nset month of {var} to {mo}\n"
            f"set day of {var} to {d}\nset hours of {var} to {h}\nset minutes of {var} to {mi}\nset seconds of {var} to 0\n")


def calendar_list(days: int = 3):
    script = f'''
set t0 to current date
set hours of t0 to 0
set minutes of t0 to 0
set seconds of t0 to 0
set t1 to t0 + ({int(days)} * days)
set out to ""
tell application "Calendar"
  repeat with c in calendars
    try
      repeat with e in (every event of c whose start date >= t0 and start date < t1)
        set out to out & (summary of e) & " | " & ((start date of e) as string) & " | " & ((end date of e) as string) & linefeed
      end repeat
    end try
  end repeat
end tell
return out'''
    return {"events": _clip(osa(script, timeout=60)) or "no events"}


def calendar_add(title: str, start: str, end: str = "", notes: str = ""):
    if not end:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})", start)
        h = int(m.group(2)) + 1 if m else 1
        end = f"{m.group(1)}T{min(h, 23):02d}:{m.group(3)}" if m else start
    script = _as_date("s", start) + _as_date("e", end) + f'''
tell application "Calendar"
  set cal to first calendar whose writable is true
  make new event at end of events of cal with properties {{summary:{_q(title)}, start date:s, end date:e, description:{_q(notes)}}}
end tell
return "added"'''
    osa(script, timeout=30)
    return {"added": title, "start": start, "end": end}


def calendar_move(title: str, old_start: str, new_start: str, new_end: str = ""):
    script = _as_date("o", old_start) + _as_date("n", new_start) + f'''
set dur to 3600
tell application "Calendar"
  repeat with c in calendars
    try
      set hits to (every event of c whose summary contains {_q(title)} and start date >= (o - 1 * days) and start date <= (o + 1 * days))
      if (count of hits) > 0 then
        set ev to item 1 of hits
        set dur to (end date of ev) - (start date of ev)
        set start date of ev to n
        set end date of ev to n + dur
        return "moved"
      end if
    end try
  end repeat
end tell
error "no matching event"'''
    osa(script, timeout=45)
    return {"moved": title, "to": new_start}


def calendar_delete(title: str, start: str):
    script = _as_date("o", start) + f'''
tell application "Calendar"
  repeat with c in calendars
    try
      set hits to (every event of c whose summary contains {_q(title)} and start date >= (o - 1 * days) and start date <= (o + 1 * days))
      if (count of hits) > 0 then
        delete item 1 of hits
        return "deleted"
      end if
    end try
  end repeat
end tell
error "no matching event"'''
    osa(script, timeout=45)
    return {"deleted": title}


def reminders_add(title: str, due: str = ""):
    d = _as_date("d", due) if due else ""
    props = f"name:{_q(title)}" + (", due date:d" if due else "")
    osa(d + f'tell application "Reminders" to make new reminder with properties {{{props}}}\nreturn "ok"')
    return {"added": title}


def notes_create(title: str, body: str):
    html = "<h1>" + title.replace("&", "&amp;").replace("<", "&lt;") + "</h1>" + body.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>")
    osa(f'tell application "Notes" to make new note with properties {{body:{_q(html)}}}\nreturn "ok"')
    return {"created": title}


def spotify(action: str, query: str = ""):
    a = action.lower()
    if a == "search" or (a == "play" and query):
        _run(["open", f"spotify:search:{query}"])
        time.sleep(1.5)
        osa('tell application "Spotify" to activate')
        return {"opened_search": query, "note": "Spotify opened the search. Press play on the first result."}
    cmd = {"play": "play", "pause": "pause", "next": "next track", "previous": "previous track", "toggle": "playpause"}.get(a)
    if not cmd:
        raise RuntimeError("action: play, pause, next, previous, toggle, search")
    osa(f'tell application "Spotify" to {cmd}')
    return {"spotify": a}


BROWSERS = ("Brave Browser", "Google Chrome", "Microsoft Edge", "Arc", "Chromium", "Vivaldi", "Opera")


def front_browser() -> str:
    """The browser that is in front, so Brave is used when Brave is the front app."""
    try:
        name = (osa('tell application "System Events" to get name of first application process whose frontmost is true') or "").strip()
        for b in BROWSERS:
            if name.lower() == b.lower():
                return b
    except Exception:
        pass
    try:
        from . import settings as _st
        b = _st.load().get("browser_app") or "Google Chrome"
        if b in BROWSERS:
            return b
    except Exception:
        pass
    return "Google Chrome"


def browser_js(js: str, app: str = ""):
    """Run JavaScript in the front tab. Uses the browser debug port when it is on, AppleScript otherwise."""
    from . import browser
    if browser.enabled() and browser.connected():
        return browser.browser_eval(js)
    app = app or front_browser()
    osa_s = f'tell application {_q(app)} to return (execute (active tab of front window) javascript {_q(js)})'
    return {"result": _clip(osa(osa_s, timeout=30))}


def page_text(app: str = ""):
    return browser_js("document.body.innerText.slice(0, 12000)", app)


def screenshot_file(max_side: int = 1600) -> str:
    fd, path = tempfile.mkstemp(suffix=".jpg", prefix="jarvis-shot-")
    os.close(fd)
    code, _, err = _run(["screencapture", "-x", "-t", "jpg", path], timeout=15)
    if code != 0 or os.path.getsize(path) < 1000:
        raise RuntimeError("screenshot failed. Turn on Screen Recording for Jarvis in System Settings > Privacy & Security.")
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        im.thumbnail((max_side, max_side))
        im.save(path, "JPEG", quality=80)
    except Exception:
        pass
    return path


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.Mod: operator.mod}


def calc(expr: str):
    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(b) > 100:
                raise ValueError("exponent too big")
            return _OPS[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        raise ValueError("not a plain calculation")
    return {"result": ev(ast.parse(expr.replace("x", "*").replace("^", "**"), mode="eval").body)}


# ---------- registry ----------
# name -> (function, description, parameter schema, learnable)
def P(**props):
    return {"type": "object", "properties": {k: v for k, v in props.items() if k != "_req"},
            "required": props.get("_req", [])}


S = {"type": "string"}
N = {"type": "integer"}
B = {"type": "boolean"}
TOOLS = {
    "shell": (shell, "Run a zsh command on the Mac. Hard-blocked commands are refused; deleting asks the user first. Everything else just runs.",
              P(command=S, timeout=N, _req=["command"]), False),
    "applescript": (applescript, "Run AppleScript to control Mac apps (Finder, Mail, Safari, Messages, Music...).",
                    P(script=S, _req=["script"]), False),
    "open_app": (open_app, "Open or switch to an app by name.", P(name=S, _req=["name"]), True),
    "quit_app": (quit_app, "Quit an app.", P(name=S, _req=["name"]), True),
    "open_url": (open_url, "Open a URL (optionally in a named browser app).", P(url=S, app=S, _req=["url"]), True),
    "list_windows": (list_windows, "List open windows with app, title, position and size.", P(), False),
    "arrange_windows": (arrange_windows, "Move and size windows. layout is a list of {app, position, display}. Positions: left, right, top, bottom, "
                        "maximize, center, top-left, top-right, bottom-left, bottom-right, left-third, middle-third, right-third, "
                        "left-two-thirds, right-two-thirds. display 1 is the main screen.",
                        P(layout={"type": "array", "items": P(app=S, position=S, display=N, _req=["app", "position"])}, _req=["layout"]), True),
    "finder_context": (finder_context, "ALWAYS call this first for any Finder or file or folder task. Returns the folder of the front Finder window, "
                       "the selected items and the front app. Work in that folder (cd into it for shell commands, use full paths).", P(), False),
    "search_files": (search_files, "Find files by name or content with Spotlight.", P(query=S, folder=S, _req=["query"]), False),
    "read_file": (read_file, "Read a text file.", P(path=S, _req=["path"]), False),
    "write_file": (write_file, "Write a text file (asks first if it already exists).", P(path=S, content=S, _req=["path", "content"]), False),
    "trash": (trash, "Move a file or folder to the Trash (asks first).", P(path=S, _req=["path"]), False),
    "volume": (volume, "Set output volume 0-100.", P(level=N, _req=["level"]), True),
    "notify": (notify, "Show a macOS notification.", P(title=S, message=S, _req=["title"]), False),
    "clipboard": (clipboard, "Get or set the clipboard text.", P(action={"type": "string", "enum": ["get", "set"]}, text=S), False),
    "type_text": (type_text, "Type text into the focused field of the front app.", P(text=S, _req=["text"]), False),
    "press_key": (press_key, "Press a key with optional modifiers (cmd, shift, alt, ctrl).",
                  P(key=S, modifiers={"type": "array", "items": S}, _req=["key"]), False),
    "click": (click, "Click at screen coordinates (points). Get coordinates from ui_dump.", P(x=N, y=N, double=B, right=B, _req=["x", "y"]), False),
    "ui_dump": (ui_dump, "List the UI elements (buttons, fields, text) of an app's front window with positions. Use before clicking.", P(app=S), False),
    "ui_click": (ui_click, "Click a button or element by its exact name or description in an app's front window.", P(app=S, name=S, _req=["app", "name"]), False),
    "menu_click": (menu_click, "Click a menu item, path like 'File > New Window'.", P(app=S, path=S, _req=["app", "path"]), False),
    "calendar_list": (calendar_list, "List calendar events for the next N days.", P(days=N), False),
    "calendar_add": (calendar_add, "Add a calendar event. Times are local, like 2026-12-10T16:30.", P(title=S, start=S, end=S, notes=S, _req=["title", "start"]), False),
    "calendar_move": (calendar_move, "Move an existing event.", P(title=S, old_start=S, new_start=S, _req=["title", "old_start", "new_start"]), False),
    "calendar_delete": (calendar_delete, "Delete an existing event (asks first, like all deletes).", P(title=S, start=S, _req=["title", "start"]), False),
    "reminders_add": (reminders_add, "Add a reminder, optional due like 2026-12-10T16:30.", P(title=S, due=S, _req=["title"]), False),
    "notes_create": (notes_create, "Create an Apple Note.", P(title=S, body=S, _req=["title", "body"]), False),
    "spotify": (spotify, "Control Spotify: play, pause, next, previous, toggle, or search with a query.", P(action=S, query=S, _req=["action"]), True),
    "browser_js": (browser_js, "Fallback: run JavaScript in the front tab through AppleScript. The browser_* tools are the primary way; use this only when they say the browser is not connected.", P(js=S, app=S, _req=["js"]), False),
    "page_text": (page_text, "Fallback: read the visible text of the front browser tab through AppleScript. Prefer browser_read.", P(app=S), False),
    "calc": (calc, "Do arithmetic.", P(expr=S, _req=["expr"]), False),
}


def classify(name: str, args: dict) -> safety.Decision:
    if name == "shell":
        return safety.check_shell(args.get("command", ""))
    if name == "applescript":
        return safety.check_applescript(args.get("script", ""))
    if name == "trash":
        return safety.check_path_delete(args.get("path", ""))
    if name == "write_file":
        p = os.path.expanduser(args.get("path", ""))
        if os.path.exists(p):
            return safety.Decision("confirm", f"overwrites {p}")
        return safety.OK
    if name == "calendar_delete":
        return safety.Decision("confirm", f"deletes your calendar event '{args.get('title', '')}'")
    if name in ("browser_click", "browser_fill"):
        from . import browser
        target = str(args.get("target", ""))
        if browser.DANGER.search(target):
            return safety.Decision("confirm", f"looks like it deletes something: {target[:60]}")
        return safety.OK
    return safety.OK


def describe(name: str, args: dict) -> str:
    a = {k: v for k, v in args.items() if v not in ("", None)}
    if name == "shell":
        return "Run: " + a.get("command", "")[:120]
    if name == "arrange_windows":
        return "Arrange: " + ", ".join(f"{i.get('app')} {i.get('position')}" for i in a.get("layout", []))[:120]
    if name in ("open_app", "quit_app"):
        return f"{'Open' if name == 'open_app' else 'Quit'} {a.get('name')}"
    if name == "open_url":
        return "Open " + a.get("url", "")
    if name == "browser_click":
        return "Click " + str(a.get("target", ""))[:80]
    if name == "browser_fill":
        return "Type in " + str(a.get("target", ""))[:60]
    return name.replace("_", " ") + (": " + json.dumps(a)[:100] if a else "")


def run_tool(name: str, args: dict, confirm_cb, ask_before: bool = True) -> dict:
    """Run one tool with safety. confirm_cb(title, detail) -> bool blocks until the user answers."""
    if name not in TOOLS:
        return {"error": f"unknown tool {name}"}
    if CANCEL["flag"]:
        return {"error": "stopped by the user"}
    fn = TOOLS[name][0]
    d = classify(name, args)
    label = describe(name, args)
    if d.kind == "block":
        settings.log_action(name, label + " :: " + json.dumps(args)[:400], "BLOCKED " + d.reason)
        return {"error": f"Blocked for safety: {d.reason}. Do not try to work around this. Tell the user it is not allowed."}
    if d.kind == "confirm" and ask_before:
        settings.log_action(name, label, "asked")
        if not confirm_cb(label, d.reason):
            settings.log_action(name, label, "DECLINED")
            return {"error": "The user said no. Do not do it."}
    try:
        res = fn(**args)
        settings.log_action(name, label + " :: " + json.dumps(args, default=str)[:400], "ok")
        return res if isinstance(res, dict) else {"result": res}
    except TypeError as e:
        return {"error": f"bad arguments: {e}"}
    except Exception as e:
        settings.log_action(name, label, "ERROR " + str(e)[:200])
        return {"error": str(e)[:800]}
