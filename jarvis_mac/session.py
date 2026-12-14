"""What has happened in this session, so a follow-up like "make it full screen" has a target.

Every command runs as a fresh DeepSeek conversation, so on its own the engine has no idea what "it"
means. This keeps a short rolling record of the last commands and what each one acted on: which app,
which page, which video, which file. The next command gets that record in its prompt, so "it", "that"
and "the same one" resolve to the thing that was just opened instead of to whatever window is in front.

Kept in memory only: a restart starts a new session. Nothing leaves this Mac.
"""
import threading
import time

MAX = 14            # commands kept
PROMPT_N = 6        # commands shown to the model
LINE = 240          # characters per record line

_lock = threading.Lock()
LOG = []            # [{"ts": float, "request": str, "targets": [str], "said": str}]


def note(request: str, targets: list, said: str = ""):
    """Record one finished command and what it acted on."""
    req = (request or "").strip()[:300]
    if not req:
        return
    clean = []
    for t in targets or []:
        t = str(t).strip()
        if t and t not in clean:
            clean.append(t[:160])
    with _lock:
        LOG.append({"ts": time.time(), "request": req, "targets": clean[:6], "said": (said or "")[:200]})
        del LOG[:-MAX]


def recent(n: int = PROMPT_N) -> list:
    with _lock:
        return list(LOG[-n:])


def last_target() -> str:
    for row in reversed(recent(MAX)):
        if row["targets"]:
            return row["targets"][-1]
    return ""


def for_prompt(n: int = PROMPT_N) -> str:
    """The record as a few compact lines for the model, oldest first."""
    rows = recent(n)
    if not rows:
        return ""
    out = []
    for i, row in enumerate(rows, 1):
        line = str(i) + ". \"" + row["request"][:140] + "\""
        if row["targets"]:
            line += " -> " + "; ".join(row["targets"])
        out.append(line[:LINE])
    return "\n".join(out)


def clear():
    with _lock:
        del LOG[:]
