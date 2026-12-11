"""Shared live state the overlay and menu read."""
import threading
import time

_lock = threading.Lock()
S = {
    "phase": "idle",       # idle | listening | thinking | working | speaking
    "you": "",
    "jarvis": "",
    "steps": [],           # [{text, status}]
    "progress": "",       # one line while a task runs, e.g. "Step 7 · 12 actions"
    "confirm": None,       # {id, title, detail}
    "error": "",
    "live": False,         # continuous conversation on
    "connected": False,
    "level": 0.0,
    "stamp": time.time(),
    "needs_setup": True,
    "seeing": "",          # "" | "a look" | "watching"
    "jobs": 0,             # background tasks running
    "job_list": [],        # short summaries for the card
    "cpu": None,           # HUD, filled while Jarvis is busy
    "battery": None,
}


def get() -> dict:
    with _lock:
        return dict(S, steps=list(S["steps"]))


def update(**kw):
    with _lock:
        S.update(kw)
        S["stamp"] = time.time()


def add_step(text: str, status: str = "run") -> int:
    with _lock:
        S["steps"].append({"text": text[:160], "status": status})
        S["stamp"] = time.time()
        return len(S["steps"]) - 1


def set_step(i: int, status: str):
    with _lock:
        if 0 <= i < len(S["steps"]):
            S["steps"][i]["status"] = status
        S["stamp"] = time.time()


def reset_turn():
    with _lock:
        S.update(you="", jarvis="", steps=[], error="", progress="", stamp=time.time())
