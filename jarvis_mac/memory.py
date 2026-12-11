"""Local memory: what Jarvis knows about you, so you stop repeating yourself.

Stored in ~/.jarvis-mac/memory.json. Two kinds of entry:
- fact: something you told Jarvis to remember, or that it learned about you ("prefers Brave over Chrome").
- task: a short record of a finished request ("open my Downloads folder" -> "Opened Downloads.").

Everything stays on this Mac. You can see, delete and clear it in Settings > Memory, and the whole file is capped
(DEFAULTS: memory_items 400) so it cannot grow without bound.
"""
import json
import os
import re
import threading
import time
import uuid

from . import settings

_lock = threading.Lock()
CAP = 400
STOP = {"the", "and", "for", "that", "with", "this", "from", "into", "about", "what", "when", "your", "you", "are",
        "was", "were", "have", "has", "had", "not", "but", "all", "any", "can", "will", "would", "should", "please",
        "jarvis", "just", "then", "them", "they", "his", "her", "its", "our", "out", "get", "got", "let", "now"}


def _path() -> str:
    return os.path.join(settings.DIR, "memory.json")


def _read() -> list:
    try:
        with open(_path()) as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else data
        return [i for i in items if isinstance(i, dict) and i.get("text")] if isinstance(items, list) else []
    except Exception:
        return []


def _write(items: list):
    os.makedirs(settings.DIR, exist_ok=True)
    tmp = _path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"items": items}, f, indent=1)
    os.replace(tmp, _path())
    try:
        os.chmod(_path(), 0o600)
    except OSError:
        pass


def words(text: str) -> list:
    return [w for w in re.findall(r"[a-z0-9']{3,}", (text or "").lower()) if w not in STOP]


def add(text: str, kind: str = "fact", source: str = "", cap: int = CAP) -> dict:
    """Save one entry. The same text is not stored twice; the newest copy wins."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()[:400]
    if not text:
        return {}
    kind = kind if kind in ("fact", "task") else "fact"
    item = {"id": "mem-" + uuid.uuid4().hex[:10], "ts": time.time(), "kind": kind, "text": text, "source": source[:60]}
    with _lock:
        items = [i for i in _read() if i.get("text", "").lower() != text.lower()]
        items.insert(0, item)
        items = prune(items, cap)
        _write(items)
    return item


def prune(items: list, cap: int = CAP) -> list:
    """Keep the newest `cap` entries, dropping old task records before old facts."""
    if len(items) <= cap:
        return items
    keep = list(items)
    for kind in ("task", "fact"):
        i = len(keep) - 1
        while len(keep) > cap and i >= 0:
            if keep[i].get("kind") == kind:
                del keep[i]
            i -= 1
    return keep[:cap]


def all_items() -> list:
    return sorted(_read(), key=lambda i: i.get("ts", 0), reverse=True)


def search(query: str, limit: int = 8) -> list:
    """Simple, predictable ranking: shared words first, then how recent the entry is."""
    q = set(words(query))
    now = time.time()
    scored = []
    for it in _read():
        w = set(words(it.get("text", "")))
        overlap = len(q & w)
        age_days = max(0.0, (now - float(it.get("ts") or 0)) / 86400.0)
        score = overlap * 10 + (2 if it.get("kind") == "fact" else 0) + max(0.0, 6.0 - age_days) / 3.0
        if q and overlap == 0:
            continue
        scored.append((score, it))
    scored.sort(key=lambda p: p[0], reverse=True)
    return [it for _, it in scored[:max(1, limit)]]


def forget(match: str) -> int:
    """Delete entries whose text matches (exact id, or the words of `match`). Returns how many went."""
    m = (match or "").strip()
    if not m:
        return 0
    with _lock:
        items = _read()
        if m.startswith("mem-"):
            keep = [i for i in items if i.get("id") != m]
        else:
            q = set(words(m))
            keep = [i for i in items if not (q and q <= set(words(i.get("text", ""))))]
        gone = len(items) - len(keep)
        if gone:
            _write(keep)
    return gone


def clear() -> int:
    with _lock:
        n = len(_read())
        _write([])
    return n


def info() -> dict:
    items = all_items()
    try:
        size = os.path.getsize(_path())
    except OSError:
        size = 0
    return {"items": items[:300], "count": len(items), "bytes": size, "cap": CAP,
            "facts": sum(1 for i in items if i.get("kind") == "fact")}


def for_prompt(request: str = "", limit: int = 10) -> str:
    """A short block for the model: the facts that matter, plus what is recent."""
    items = all_items()
    facts = [i for i in items if i.get("kind") == "fact"][:8]
    picked = {i["id"]: i for i in facts}
    for i in search(request, limit) if request else []:
        picked.setdefault(i["id"], i)
    recent = [i for i in items if i.get("kind") == "task"][:4]
    lines = []
    for i in list(picked.values())[:limit]:
        lines.append("- " + i.get("text", "")[:160])
    if recent:
        lines.append("Recent things you did: " + "; ".join(i.get("text", "")[:70] for i in recent))
    return "\n".join(lines)


def note_task(request: str, said: str, failed: bool = False):
    """Keep a one-line record of a finished request so later recall works."""
    req = re.sub(r"\s+", " ", str(request or "")).strip()
    if len(req) < 4:
        return
    out = re.sub(r"\s+", " ", str(said or "")).strip()
    text = f'"{req[:120]}" -> ' + (("failed: " + out[:100]) if failed else (out[:120] or "done"))
    add(text, kind="task", source="task")
