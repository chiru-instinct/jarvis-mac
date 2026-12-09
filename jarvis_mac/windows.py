"""Overlay and settings windows run as small child processes (pywebview), so the menu bar keeps the main thread."""
import subprocess
import sys
import threading
import time

_procs = {}


def _front_app() -> str:
    try:
        return subprocess.run(["osascript", "-e", 'tell application "System Events" to name of first process whose frontmost is true'],
                              capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        return ""


def _spawn(kind: str, url: str, restore_focus: bool):
    p = _procs.get(kind)
    if p and p.poll() is None:
        return
    prev = _front_app() if restore_focus else ""
    _procs[kind] = subprocess.Popen([sys.executable, "-m", "jarvis_mac.window", kind, url])
    if prev and prev not in ("Jarvis", "Python", "python3"):
        def back():
            time.sleep(1.3)
            subprocess.run(["osascript", "-e", f'tell application "{prev}" to activate'], capture_output=True)
        threading.Thread(target=back, daemon=True).start()


def show_overlay(url: str):
    _spawn("overlay", url, True)


def hide_overlay():
    p = _procs.pop("overlay", None)
    if p and p.poll() is None:
        p.terminate()


def show_draw(url: str):
    _spawn("draw", url, True)


def hide_draw():
    p = _procs.pop("draw", None)
    if p and p.poll() is None:
        p.terminate()


def open_settings(url: str):
    p = _procs.get("settings")
    if p and p.poll() is None:
        p.terminate()
        time.sleep(0.3)
    _spawn("settings", url, False)


def close_all():
    for p in list(_procs.values()):
        if p.poll() is None:
            p.terminate()
