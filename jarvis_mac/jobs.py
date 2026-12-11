"""Background jobs: "research X and tell me when you are done" while the user keeps working.

A job is a request run on its own thread. Its state lives here so the card, the Settings > Tasks page and the menu can
all show what is running, what finished and what it said. Finished jobs are also written to memory.
"""
import threading
import time
import uuid

from . import memory, settings, state

_lock = threading.Lock()
JOBS = []
MAX = 25


def _summary(j: dict) -> dict:
    return {k: j.get(k) for k in ("id", "request", "status", "started", "finished", "said", "error")}


def _publish():
    with _lock:
        running = sum(1 for j in JOBS if j["status"] == "running")
        rows = [_summary(j) for j in JOBS]
    state.update(jobs=running, job_list=rows[:8])


def active() -> int:
    with _lock:
        return sum(1 for j in JOBS if j["status"] == "running")


def start(request: str, runner, on_done=None) -> dict:
    """Run runner(request) in the background. on_done(job) is called on the job thread when it finishes."""
    job = {"id": "job-" + uuid.uuid4().hex[:8], "request": str(request or "")[:300], "status": "running",
           "started": time.time(), "finished": None, "said": "", "error": ""}
    with _lock:
        JOBS.insert(0, job)
        del JOBS[MAX:]
    _publish()

    def work():
        try:
            r = runner(job["request"]) or {}
            job["said"] = str(r.get("said") or "")[:800]
            job["error"] = str(r.get("error") or "")[:400]
            job["status"] = "failed" if (r.get("error") or job["error"]) else "done"
        except Exception as e:
            job["status"] = "failed"
            job["error"] = str(e)[:400]
        finally:
            job["finished"] = time.time()
            _publish()
            try:
                if settings.load().get("memory_on", True):
                    memory.note_task(job["request"], job["said"] or job["error"], failed=job["status"] == "failed")
            except Exception:
                pass
            if on_done:
                try:
                    on_done(job)
                except Exception:
                    pass

    threading.Thread(target=work, name=job["id"], daemon=True).start()
    return job


def list_jobs(limit: int = 20) -> list:
    with _lock:
        return [_summary(j) for j in JOBS[:limit]]


def get(job_id: str = "", query: str = "") -> dict:
    with _lock:
        for j in JOBS:
            if job_id and j["id"] == job_id:
                return _summary(j)
        if query:
            q = query.lower()
            for j in JOBS:
                if q in j["request"].lower():
                    return _summary(j)
    return {}


def clear_finished() -> int:
    global JOBS
    with _lock:
        before = len(JOBS)
        JOBS = [j for j in JOBS if j["status"] == "running"]
        n = before - len(JOBS)
    _publish()
    return n


def cancel_all() -> int:
    """Jobs cannot be killed mid-tool, but this stops the ones not started and marks the rest."""
    n = 0
    with _lock:
        for j in JOBS:
            if j["status"] == "running":
                j["status"] = "stopped"
                j["finished"] = time.time()
                n += 1
    _publish()
    return n
