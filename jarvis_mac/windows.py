"""Overlay and settings windows run as small child processes (pywebview), so the menu bar keeps the main thread."""
import subprocess
import sys
import time

_procs = {}

QUIET_AFTER_TOUCH = 25.0   # a click or a keystroke keeps the card up this long


def should_hide(keep: bool, live: bool, listening: bool, phase: str, pending, card_busy: bool,
                touched_at: float, now: float = None) -> bool:
    """The one place that decides whether the card may disappear.

    A click or a keystroke in the card always wins: the card may only go when nothing is
    happening, nobody is talking, and nobody has touched it for a while.
    """
    now = time.time() if now is None else now
    if keep or live or listening or pending or card_busy:
        return False
    if phase != "idle":
        return False
    if now - (touched_at or 0.0) < QUIET_AFTER_TOUCH:
        return False
    return True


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
    if prev in ("Jarvis", "Python", "python3", "Electron"):
        prev = ""
    # The window process hands the keyboard back to prev itself, 1.3 s after showing,
    # and only when nobody has clicked or typed in the card.
    _procs[kind] = subprocess.Popen([sys.executable, "-m", "jarvis_mac.window", kind, url, prev])


def show_overlay(url: str, restore: bool = True):
    _spawn("overlay", url, restore)


def hide_overlay():
    p = _procs.pop("overlay", None)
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
