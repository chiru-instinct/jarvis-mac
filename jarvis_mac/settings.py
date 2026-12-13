"""Settings on disk (~/.jarvis-mac/settings.json). API keys live in the macOS Keychain, never in the file."""
import json
import os
import threading

DIR = os.path.join(os.path.expanduser("~"), ".jarvis-mac")
FILE = os.path.join(DIR, "settings.json")
ACTION_LOG = os.path.join(DIR, "actions.log")
ROUTINES = os.path.join(DIR, "routines.json")
SHORTCUTS = os.path.join(DIR, "shortcuts.json")
SERVICE = "jarvis-mac"

DEFAULTS = {
    "gemini_model": "gemini-4-live",
    "gemini_vision_model": "gemini-2.5-flash",
    "voice": "Kore",
    "deepseek_model": "deepseek-chat",
    "deepseek_base": "https://api.deepseek.com",
    "shortcut_mode": "hold",       # hold | toggle
    "ask_before_destructive": True,
    "learn_shortcuts": True,
    "watch_continuously": False,   # allow "watch my screen" (a frame every second until you stop it)
    "remote_enabled": False,       # control and view this Mac from your iPhone over Tailscale (Settings > Phone)
    "remote_bind": "tailscale",    # tailscale | lan
    "remote_port": 8765,
    "transcribe_model": "gemini-3.5-flash-lite",   # turns phone voice recordings into text (falls back to 2.5 flash-lite, 2.5 flash)
    "remote_screen": True,         # allow the phone to view the screen
    "browser_cdp": False,         # let Jarvis drive the browser through the Chrome DevTools port (Settings > Browser)
    "browser_app": "Brave Browser",  # Brave Browser | Google Chrome | Microsoft Edge
    "browser_profile": "real",    # real = one of your own profiles | jarvis = Jarvis's own profile folder
    "browser_profile_app": "",    # which browser owns that profile; empty = browser_app
    "browser_profile_dir": "",    # its folder inside the browser, e.g. "Profile 1"; empty = find it by name
    "browser_profile_name": "Chiranjeevi",  # display name to look for when the folder is not set
    "browser_profile_mode": "copy",  # copy = drive a snapshot Jarvis owns | direct = attach to the real profile
    "browser_port": 9222,         # debug port, 127.0.0.1 only
    "show_overlay": True,
    "overlay_corner": "top-left",
    "headphones": "auto",          # auto | yes | no
    "echo_cancel": "auto",        # auto = macOS echo cancellation when it starts, else the plain mic | off
    "mic_gate": True,             # turn quiet frames into silence so music and room noise are not sent as speech
    "mic_sensitivity": 65,        # 0 = only a clear, close voice | 100 = anything
    "user_name": "",
    "memory_on": True,             # keep a short local record of finished tasks (Settings > Memory)
    "hud": True,                  # arc-reactor card with CPU, battery and running tasks
}
_lock = threading.RLock()


def _migrate(stored: dict) -> bool:
    """0.6.6 moved browser control onto your own profile (a copy of it). Older files said "jarvis" or "mine"."""
    if "browser_profile_mode" in stored:
        return False
    old = stored.get("browser_profile")
    stored["browser_profile"] = "real"
    stored["browser_profile_mode"] = "direct" if old == "mine" else "copy"
    return True


def load() -> dict:
    data = dict(DEFAULTS)
    try:
        with open(FILE) as f:
            stored = json.load(f)
    except Exception:
        return data
    if isinstance(stored, dict):
        if _migrate(stored):
            try:
                with _lock:
                    os.makedirs(DIR, exist_ok=True)
                    with open(FILE, "w") as f:
                        json.dump(stored, f, indent=2)
            except Exception:
                pass
        data.update(stored)
    return data


def save(patch: dict):
    with _lock:
        data = load()
        for k, v in patch.items():
            if k in DEFAULTS:
                data[k] = v
        os.makedirs(DIR, exist_ok=True)
        with open(FILE, "w") as f:
            json.dump(data, f, indent=2)
        os.chmod(FILE, 0o600)


def _keyring():
    import keyring
    return keyring


def get_key(name: str) -> str:
    env = {"gemini": "GEMINI_API_KEY", "deepseek": "DEEPSEEK_API_KEY"}[name]
    if os.environ.get(env):
        return os.environ[env]
    if name == "gemini" and os.environ.get("GOOGLE_API_KEY"):
        return os.environ["GOOGLE_API_KEY"]
    try:
        return _keyring().get_password(SERVICE, name) or ""
    except Exception:
        return ""


def set_key(name: str, value: str):
    value = value.strip()
    if value:
        _keyring().set_password(SERVICE, name, value)
    else:
        try:
            _keyring().delete_password(SERVICE, name)
        except Exception:
            pass


def log_action(kind: str, detail: str, outcome: str = ""):
    import time
    try:
        os.makedirs(DIR, exist_ok=True)
        with open(ACTION_LOG, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{kind}\t{outcome}\t{detail[:600]}\n")
    except Exception:
        pass


def read_log(n: int = 80) -> list:
    try:
        with open(ACTION_LOG) as f:
            lines = f.readlines()[-n:]
    except Exception:
        return []
    out = []
    for ln in lines:
        p = ln.rstrip("\n").split("\t", 3)
        if len(p) == 4:
            out.append({"time": p[0], "kind": p[1], "outcome": p[2], "detail": p[3]})
    return out[::-1]


def read_json(path: str, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path: str, data):
    os.makedirs(DIR, exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
