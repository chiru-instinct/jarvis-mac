"""Browser control for Brave, Chrome and Edge through the Chrome DevTools Protocol (CDP), the same protocol the
MCP browser servers (chrome-devtools-mcp, Playwright MCP) use. Jarvis talks to it directly, so no Node or npx is needed.

Profiles (Settings > Browser). Jarvis can drive three things, and it always says which one it is using:
- "My own profile", copy: a snapshot copy of one of your browser profiles (Chiranjeevi, say) into a data folder Jarvis
  owns. Chrome and Brave 136 and later refuse the debug port on your everyday data folder on purpose, to keep your
  cookies away from debug sessions (developer.chrome.com/blog/remote-debugging-port), so a copy is the only way to
  drive a profile that already has your logins.
- "My own profile", direct: your real data folder with --profile-directory=<yours>. Expected to be refused on current
  Chrome and Brave for the same reason. Jarvis then says exactly why, on the card and in the action log, and never
  quietly switches to another profile or reports success it did not get.
- "Jarvis profile": its own data folder (~/.jarvis-mac/browser-profile/...). Sign in once there.

Safety:
- Off by default (Settings > Browser). Only ever connects to 127.0.0.1.
- Anything that can read the debug port can drive that browser, so use it only on a Mac you trust. The AppleScript tools
  (browser_js, page_text) stay as the fallback.
"""
import json
import os
import re
import shutil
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
BLOCKED_136 = ("Chrome and Brave 136 and later ignore --remote-debugging-port when the data folder is your everyday one, on "
               "purpose, so debug sessions cannot reach your cookies (developer.chrome.com/blog/remote-debugging-port).")

# Profile folders a copy leaves out: caches and bulk that would only make the copy big and slow, never more useful.
SKIP_DIRS = {"Cache", "Code Cache", "GPUCache", "GrShaderCache", "ShaderCache", "GraphiteDawnCache", "DawnCache",
             "DawnGraphiteCache", "DawnWebGPUCache", "Service Worker", "CacheStorage", "ScriptCache", "Media Cache",
             "blob_storage", "File System", "Sessions", "Session Storage", "Crashpad", "BrowserMetrics", "Safe Browsing",
             "OptimizationHints", "segmentation_platform", "component_crx_cache", "extensions_crx_cache", "Extensions",
             "Extension Rules", "Extension Scripts", "Extension State", "Sync App Settings", "Sync Data", "GCM Store",
             "BudgetDatabase", "AutofillStrikeDatabase", "Feature Engagement Tracker", "PersistentOriginTrials",
             "Shared Dictionary", "Storage", "Platform Notifications", "WebStorage"}
SKIP_FILES = {"SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile", "History", "Favicons", "Top Sites",
              "Visited Links", "Current Session", "Current Tabs", "Last Session", "Last Tabs", "QuotaManager-journal"}
MAX_FILE = 200 * 1024 * 1024
MAX_TOTAL = 1500 * 1024 * 1024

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


# ---------- profiles ----------

def _slug(s: str) -> str:
    return re.sub(r"\W+", "-", (s or "").strip().lower()).strip("-") or "default"


def _local_state(app: str) -> dict:
    """A browser's own Local State file: it lists every profile with its display name and account."""
    try:
        with open(os.path.join(APPS[app]["data"], "Local State")) as f:
            return json.load(f) or {}
    except Exception:
        return {}


def profiles(app: str = "") -> list:
    """Every profile Jarvis can see in the installed browsers, from each browser's Local State."""
    out = []
    for name in ([app] if app else list(APPS)):
        if name not in APPS or not os.path.exists(APPS[name]["exe"]):
            continue
        state = _local_state(name)
        prof = state.get("profile") or {}
        cache = prof.get("info_cache") or {}
        last = prof.get("last_used") or ""
        for d, info in cache.items():
            if not isinstance(info, dict):
                continue
            out.append({"app": name, "dir": d, "name": (info.get("name") or d).strip(),
                        "user_name": (info.get("user_name") or "").strip(), "last_used": d == last})
    out.sort(key=lambda p: (not p["last_used"], p["app"], p["dir"]))
    return out


def find_profile(name: str = "", app: str = ""):
    """The profile whose display name matches, in `app` first and then in any other browser."""
    want = (name or "").strip().lower()
    if not want:
        return None
    seen = profiles(app)
    for group in (seen, [p for p in profiles() if p not in seen]):
        for p in group:
            if p["name"].strip().lower() == want:
                return p
        for p in group:
            if want in p["name"].lower():
                return p
    return None


def _copy_dir(app: str, profile_dir: str) -> str:
    return os.path.join(settings.DIR, "browser-profile", "copy-" + _slug(app) + "-" + _slug(profile_dir))


def resolve() -> dict:
    """What Settings > Browser points at right now: which browser, which profile, which data folder."""
    cfg = settings.load()
    mode = (cfg.get("browser_profile") or "jarvis").strip().lower()
    if mode == "mine":                       # settings written before 0.6.6
        mode = "real"
        cfg = dict(cfg, browser_profile_mode="direct")
    if mode == "jarvis":
        app = (cfg.get("browser_app") or "Brave Browser")
        info = APPS.get(app) or APPS["Brave Browser"]
        return {"ok": True, "mode": "jarvis", "how": "jarvis", "app": app, "name": "Jarvis profile", "dir": "",
                "data_dir": os.path.join(settings.DIR, "browser-profile", _slug(app)), "profile_dir": "",
                "exe": info["exe"], "label": f"Jarvis profile ({app})"}
    how = (cfg.get("browser_profile_mode") or "copy").strip().lower()
    if how not in ("copy", "direct"):
        how = "copy"
    app = (cfg.get("browser_profile_app") or "").strip()
    want_name = (cfg.get("browser_profile_name") or "Chiranjeevi").strip()
    want_dir = (cfg.get("browser_profile_dir") or "").strip()
    hit = None
    if want_dir:
        owner = app or (cfg.get("browser_app") or "Brave Browser")
        hit = {"app": owner, "dir": want_dir, "name": want_name or want_dir, "user_name": ""}
        for p in profiles(owner):
            if p["dir"] == want_dir:
                hit = p
                break
    else:
        hit = find_profile(want_name, app or (cfg.get("browser_app") or ""))
    if not hit:
        seen = profiles()
        listing = "; ".join(f'{p["app"]}: {p["name"]} ({p["dir"]})' for p in seen[:8]) or "none found"
        return {"ok": False, "mode": "real", "how": how, "app": app, "name": want_name, "dir": want_dir,
                "error": (f'No browser profile named "{want_name}" found. Jarvis can see: {listing}. Pick yours in Settings > '
                          f'Browser; it will not use a different profile in the meantime.'),
                "profiles": seen}
    app = hit["app"]
    info = APPS[app]
    if how == "direct":
        data, pdir = info["data"], hit["dir"]
        label = f'{hit["name"]} profile, attached directly ({app})'
    else:
        data, pdir = _copy_dir(app, hit["dir"]), ""
        label = f'{hit["name"]} profile, copy ({app})'
    return {"ok": True, "mode": "real", "how": how, "app": app, "name": hit["name"], "dir": hit["dir"],
            "data_dir": data, "profile_dir": pdir, "exe": info["exe"], "label": label}


def copy_info(target: dict = None) -> dict:
    t = target or resolve()
    if t.get("how") != "copy" or not t.get("data_dir"):
        return {"exists": False, "path": t.get("data_dir") or ""}
    meta = settings.read_json(os.path.join(t["data_dir"], ".jarvis-copy.json"), {}) or {}
    return {"exists": bool(meta), "path": t["data_dir"], "built_at": meta.get("built_at", ""),
            "bytes": int(meta.get("bytes") or 0), "files": int(meta.get("files") or 0),
            "source": meta.get("source_dir", ""), "name": meta.get("source_name") or t.get("name", "")}


def command_line(target: dict = None) -> str:
    t = target or resolve()
    if not t.get("ok"):
        return ""
    parts = [f'"{t["exe"]}"', f"--remote-debugging-port={_port()}", f'--user-data-dir="{t["data_dir"]}"']
    if t.get("profile_dir"):
        parts.append(f'--profile-directory="{t["profile_dir"]}"')
    return " ".join(parts)


def _pids(app: str) -> list:
    exe = APPS.get(app, {}).get("exe", "")
    if not exe:
        return []
    try:
        r = subprocess.run(["/usr/bin/pgrep", "-f", exe], capture_output=True, text=True, timeout=5)
    except Exception:
        return []
    return [int(x) for x in r.stdout.split() if x.isdigit()]


def _running(app: str) -> bool:
    return bool(_pids(app))


def _port_owner() -> dict:
    """Which process is holding the debug port, and on which profile. {} when nothing is."""
    port = _port()
    try:
        out = subprocess.run(["/bin/ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return {}
    for ln in out.splitlines():
        if f"--remote-debugging-port={port}" not in ln:
            continue
        m = re.search(r"--user-data-dir=(?:\"([^\"]+)\"|(\S+))", ln)
        d = re.search(r"--profile-directory=(?:\"([^\"]+)\"|(\S+))", ln)
        return {"pid": ln.strip().split(None, 1)[0],
                "user_data_dir": (m.group(1) or m.group(2)) if m else "",
                "profile_dir": (d.group(1) or d.group(2)) if d else ""}
    return {}


def _same_target(owner: dict, t: dict) -> bool:
    if not owner or not owner.get("user_data_dir") or not t.get("data_dir"):
        return False
    if os.path.realpath(owner["user_data_dir"]) != os.path.realpath(t["data_dir"]):
        return False
    want = (t.get("profile_dir") or "Default").strip() or "Default"
    got = (owner.get("profile_dir") or "Default").strip() or "Default"
    return got == want


def _tail(path: str, n: int = 1500) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - n))
            return f.read().decode("utf-8", "replace")
    except Exception:
        return ""


def _why(t: dict, rc, err: str) -> str:
    """The plain reason the debug port did not open. Never a guess dressed up as success."""
    app, name, how = t["app"], t["name"], t["how"]
    low = (err or "").lower()
    if "non-default" in low or "remote debugging" in low or "devtools" in low:
        return (f"{app} refused the debug port on your real {name} profile. {BLOCKED_136} No Jarvis setting changes that. "
                f'Use the copy instead: Settings > Browser, pick "{name}", set "How to use it" to "Drive a copy of it", tap '
                f'"Copy my profile", then "Open browser for Jarvis". The Jarvis profile still works too.')
    if rc is not None:
        last = err.strip().splitlines()[-1][:200] if err.strip() else ""
        return (f"{app} started and exited (code {rc}) without opening the debug port" + (f": {last}" if last else "") +
                f". If {app} is already open, quit it fully and tap again; otherwise run the command below by hand to see what it says.")
    return (f"{app} is running but nothing answered on 127.0.0.1:{_port()} after 25 seconds. Another {app} window may be "
            f"holding the profile. Quit {app} fully and tap again, or run the command below by hand.")


def status() -> dict:
    cfg = settings.load()
    t = resolve()
    st = {"enabled": enabled(), "app": t.get("app") or cfg.get("browser_app"), "profile": cfg.get("browser_profile"),
          "how": t.get("how"), "port": _port(), "connected": False, "tabs": 0,
          "target": {"label": t.get("label") or "", "app": t.get("app") or "", "dir": t.get("dir") or "",
                     "name": t.get("name") or "", "how": t.get("how") or "", "data_dir": t.get("data_dir") or ""},
          "label": t.get("label") or "", "error": t.get("error") or "",
          "profiles": profiles(), "copy": copy_info(t), "command": command_line(t)}
    if connected():
        st["connected"] = True
        try:
            st["tabs"] = len(_pages())
            ver = _http("/json/version")
            st["browser"] = ver.get("Browser", "") if isinstance(ver, dict) else ""
        except Exception:
            pass
        st["loopback_only"] = listening_loopback_only()
        owner = _port_owner()
        st["port_owner"] = owner
        st["matches_target"] = bool(t.get("ok")) and _same_target(owner, t)
    return st


def launch(app: str = "", profile: str = "", quit_first: bool = False) -> dict:
    """Open the browser with the debug port on 127.0.0.1, on the profile Settings points at. Returns {ok, message}."""
    if not enabled():
        return {"ok": False, "message": NOT_ON}
    t = resolve()
    if not t.get("ok"):
        settings.log_action("browser", "launch refused: " + t["error"], "blocked")
        return {"ok": False, "message": t["error"]}
    label = t["label"]
    if connected():
        owner = _port_owner()
        if _same_target(owner, t):
            return {"ok": True, "message": f"Already connected to {label}."}
        where = owner.get("user_data_dir") or "an unidentified browser"
        return {"ok": False, "message": (f"Port {_port()} is already held by another browser ({where}), which is not {label}. "
                                         f"Jarvis will not drive that one and will not pretend it did. Close it, or change the "
                                         f"debug port in Settings, then tap again.")}
    info = APPS.get(t["app"]) or {}
    if not info or not os.path.exists(info.get("exe", "")):
        return {"ok": False, "message": f'{t["app"]} is not installed in /Applications.'}
    if t["how"] == "copy" and not copy_info(t)["exists"]:
        return {"ok": False, "message": (f'The copy of your {t["name"]} profile has not been made yet. In Settings > Browser tap '
                                         f'"Copy my profile" once. Jarvis will not use a different profile instead.')}
    if t["how"] == "direct" and _running(t["app"]):
        if not quit_first:
            return {"ok": False, "message": (f'{t["app"]} is open. {t["name"]} can only get the debug port if the browser starts '
                                             f'with it, so quit {t["app"]} first (Cmd-Q), then tap again. Jarvis only quits it when '
                                             f'you tap the button that says it will.')}
        settings.log_action("browser", f'quitting {t["app"]} so the debug port can attach to {t["name"]}', "ok")
        macos._run(["osascript", "-e", f'tell application "{t["app"]}" to quit'], timeout=20)
        for _ in range(25):
            if not _running(t["app"]):
                break
            time.sleep(0.4)
        if _running(t["app"]):
            return {"ok": False, "message": (f'{t["app"]} did not quit (a save dialog or a stuck window can block it). Quit it '
                                             f'yourself, then tap again. Jarvis will not force-quit it.')}
    data = t["data_dir"]
    if t["how"] != "direct":
        os.makedirs(data, exist_ok=True)
    args = [info["exe"], f"--remote-debugging-port={_port()}", f"--user-data-dir={data}"]
    if t["profile_dir"]:
        args.append(f"--profile-directory={t['profile_dir']}")
    args += ["--no-first-run", "--no-default-browser-check"]
    log = os.path.join(settings.DIR, "browser-launch.log")
    try:
        os.makedirs(settings.DIR, exist_ok=True)
        errfh = open(log, "ab")
    except Exception:
        errfh = subprocess.DEVNULL
    try:
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=errfh, start_new_session=True)
    finally:
        try:
            errfh.close()
        except Exception:
            pass
    deadline = time.time() + 25
    while time.time() < deadline:
        time.sleep(0.4)
        if connected():
            owner = _port_owner()
            ok_local = listening_loopback_only()
            msg = f"Connected to {label}."
            if owner and not _same_target(owner, t):
                msg += f" Careful: the browser answering on the port is not {label}."
            if not ok_local:
                msg += " WARNING: the debug port is not limited to this Mac. Close the browser."
            settings.log_action("browser", f"{label}: debug port open on 127.0.0.1:{_port()}", "ok")
            return {"ok": True, "message": msg, "loopback_only": ok_local}
        if proc.poll() is not None:
            break
    err = _tail(log)
    rc = proc.poll()
    settings.log_action("browser", f'{label}: debug port did not open ({t["how"]}): {err.strip()[-300:] or "no output"}', "failed")
    return {"ok": False, "message": _why(t, rc, err), "command": command_line(t), "log": err[-600:]}


def _copy_tree(src: str, dst: str) -> tuple:
    files = 0
    size = 0
    for root, dirs, names in os.walk(src):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = os.path.relpath(root, src)
        out = dst if rel == "." else os.path.join(dst, rel)
        try:
            os.makedirs(out, exist_ok=True)
        except Exception:
            continue
        for n in names:
            if n in SKIP_FILES:
                continue
            sp = os.path.join(root, n)
            try:
                st = os.stat(sp)
            except Exception:
                continue
            if not os.path.isfile(sp) or st.st_size > MAX_FILE or size + st.st_size > MAX_TOTAL:
                continue
            try:
                shutil.copy2(sp, os.path.join(out, n))
                files += 1
                size += st.st_size
            except Exception:
                continue
    return files, size


def copy_profile(quit_first: bool = False) -> dict:
    """Copy the selected real profile into a data folder Jarvis owns, so the debug port is allowed to drive it."""
    t = resolve()
    if not t.get("ok"):
        return {"ok": False, "message": t["error"]}
    if t.get("how") != "copy":
        return {"ok": False, "message": ('Settings > Browser is set to attach to the real profile. Set "How to use it" to '
                                         '"Drive a copy of it" first; Chrome and Brave refuse the debug port on the real one.')}
    app, pdir, name = t["app"], t["dir"], t["name"]
    src = os.path.join(APPS[app]["data"], pdir)
    if not os.path.isdir(src):
        return {"ok": False, "message": f'{app} profile folder "{pdir}" is not there ({src}). Pick the profile again in Settings.'}
    if _running(app):
        if not quit_first:
            return {"ok": False, "message": (f"Quit {app} first: a copy taken while it is open can be incomplete, and its cookie "
                                             f"database may be mid-write. Save your work, quit {app} (Cmd-Q), then tap again.")}
        settings.log_action("browser", f"quitting {app} to copy the {name} profile", "ok")
        macos._run(["osascript", "-e", f'tell application "{app}" to quit'], timeout=20)
        for _ in range(25):
            if not _running(app):
                break
            time.sleep(0.4)
        if _running(app):
            return {"ok": False, "message": f"{app} did not quit. Quit it yourself and tap again; Jarvis will not force-quit it."}
    dst = t["data_dir"]
    if os.path.isdir(dst):
        shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst, exist_ok=True)
    files, size = _copy_tree(src, os.path.join(dst, "Default"))
    meta = {"source_app": app, "source_dir": pdir, "source_name": name, "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "bytes": size, "files": files}
    settings.write_json(os.path.join(dst, ".jarvis-copy.json"), meta)
    mb = size / (1024 * 1024)
    settings.log_action("browser", f"copied {name} profile ({app}/{pdir}) to {dst}: {files} files, {mb:.0f} MB", "ok")
    return {"ok": True, "files": files, "bytes": size, "path": dst,
            "message": (f"Copied your {name} profile: {files} files, {mb:.0f} MB. Sign-in cookies, saved passwords and site "
                        f'sessions came along; extensions and history did not. Tap "Open browser for Jarvis" to use it, and run '
                        f"the copy again whenever you sign in to something new.")}


def delete_copy() -> dict:
    t = resolve()
    if not t.get("ok") or t.get("how") != "copy":
        return {"ok": False, "message": "There is no copy to delete."}
    dst = t["data_dir"]
    if not os.path.isdir(dst):
        return {"ok": True, "message": "There was no copy."}
    shutil.rmtree(dst, ignore_errors=True)
    settings.log_action("browser", f"deleted the copy of the {t['name']} profile at {dst}", "ok")
    return {"ok": True, "message": f"Deleted the copy of your {t['name']} profile. Your real profile was not touched."}


def ensure() -> str:
    """'' when connected to the right profile, else a plain error. Opens the browser by itself only when that is safe."""
    if not enabled():
        return NOT_ON
    t = resolve()
    if connected():
        if t.get("ok") and not _same_target(_port_owner(), t):
            return (f'The browser on the debug port is not {t["label"]}, and Jarvis will not drive the wrong profile. Open '
                    f'Settings > Browser and tap "Open browser for Jarvis".')
        return ""
    if not t.get("ok"):
        return t["error"] + " " + NOT_ON
    if t["how"] in ("jarvis", "copy") and (t["how"] == "jarvis" or copy_info(t)["exists"]):
        r = launch()
        return "" if r.get("ok") else r["message"] + " " + NOT_ON
    return (f'{t["label"]} is not open with the debug port. Open Jarvis Settings > Browser and tap "Open browser for Jarvis"'
            + (f' (it has to quit {t["app"]} first).' if t["how"] == "direct" else "."))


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


VIDEO_JS = """(() => {
  const v = document.querySelector('video');
  if (!v) return JSON.stringify({error: 'no video on this page'});
  return JSON.stringify({title: v.title || document.title || '', playing: !v.paused && !v.ended,
    src: (v.currentSrc || v.src || '').slice(0, 160), fullscreen: !!document.fullscreenElement,
    w: v.videoWidth || 0, h: v.videoHeight || 0});
})()"""

VIDEO_FS_JS = """(() => {
  const v = document.querySelector('video');
  if (!v) return JSON.stringify({error: 'no video on this page'});
  if (document.fullscreenElement) return JSON.stringify({fullscreen: true, how: 'already full screen', title: v.title || document.title || ''});
  let how = '';
  try {
    if (v.requestFullscreen) { v.requestFullscreen(); how = 'video.requestFullscreen'; }
    else if (v.webkitEnterFullscreen) { v.webkitEnterFullscreen(); how = 'video.webkitEnterFullscreen'; }
  } catch (e) { how = 'the video refused full screen: ' + ((e && e.message) ? e.message : e); }
  if (!document.fullscreenElement) {
    const b = document.querySelector('.ytp-fullscreen-button, button[aria-label*="ull screen"], button[title*="ull screen"]');
    if (b) { b.click(); how = (how ? how + ' then ' : '') + 'the page fullscreen button'; }
  }
  return JSON.stringify({fullscreen: !!document.fullscreenElement, how: how, title: v.title || document.title || ''});
})()"""

VIDEO_PLAY_JS = """(() => { const v = document.querySelector('video');
  if (!v) return JSON.stringify({error: 'no video on this page'});
  const p = v.play(); if (p && p.catch) p.catch(function () {});
  return JSON.stringify({playing: true, title: v.title || document.title || ''}); })()"""

VIDEO_PAUSE_JS = """(() => { const v = document.querySelector('video');
  if (!v) return JSON.stringify({error: 'no video on this page'});
  v.pause();
  return JSON.stringify({playing: false, title: v.title || document.title || ''}); })()"""

VIDEO_EXIT_JS = """(() => { if (document.fullscreenElement && document.exitFullscreen) { document.exitFullscreen(); }
  return JSON.stringify({fullscreen: false}); })()"""


def browser_video(action: str = "info", tab: str = ""):
    """The video on the page, and full screen that goes to the video rather than the browser window."""
    e = ensure()
    if e:
        return {"error": e}
    a = (action or "info").strip().lower().replace("-", "_").replace(" ", "_")
    s = _open(tab)
    try:
        if a in ("", "info", "status"):
            raw = s.eval(VIDEO_JS)
        elif a in ("play", "resume"):
            raw = s.eval(VIDEO_PLAY_JS)
        elif a in ("pause", "stop"):
            raw = s.eval(VIDEO_PAUSE_JS)
        elif a in ("fullscreen", "full_screen", "full", "maximise", "maximize"):
            s.eval(VIDEO_FS_JS)
            time.sleep(0.7)
            raw = s.eval(VIDEO_JS)
        elif a in ("exit_fullscreen", "exit", "windowed", "restore"):
            raw = s.eval(VIDEO_EXIT_JS)
        else:
            return {"error": "unknown action '" + a + "'. Use info, play, pause, fullscreen or exit_fullscreen."}
        try:
            out = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except Exception:
            out = {"result": str(raw)[:200]}
        if isinstance(out, dict) and out.get("error"):
            return {"error": str(out["error"]) + ". Call browser_read to see what is on the page."}
        if isinstance(out, dict):
            out["action"] = a
        return out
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
    "browser_video": (browser_video, "The video on the page: info | play | pause | fullscreen | exit_fullscreen. Use this for 'full screen', 'pause', 'play' when a video is open (YouTube and the like): it full-screens the video itself, never the browser window.", P(action=S, tab=S), False),
    "browser_eval": (browser_eval, "Run JavaScript in a tab through the debug port and return the result.", P(js=S, tab=S, _req=["js"]), False),
}
macos.TOOLS.update(TOOLS)
