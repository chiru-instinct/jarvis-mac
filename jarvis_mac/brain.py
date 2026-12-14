"""The brain: DeepSeek plans and calls Mac tools. Gemini Live only talks and calls do_task()."""
import json
import os
import re
import time
import urllib.error
import urllib.request

from . import browser, macos, memory, session, settings, state  # browser registers the browser_* tools on macos.TOOLS

SYSTEM = """You are the hands of Jarvis, a voice assistant on the user's Mac. You receive one request and do it with tools.
Rules:
- Act, don't explain. Use the fewest tool calls. Check the result of each call before the next.
- SESSION RULE: you are given the last commands of this session and what each one acted on. Words like "it", "that", "this one", "the same", "make it full screen", "pause it" mean the most recent target in that record, not the app window around it. Use the record; do not ask which one.
- VIDEO RULE: if the record or the page you just opened is a video (YouTube and the like), "full screen", "pause", "play", "mute", "skip" are about the video. Use browser_video. Never send a window full-screen key for that, and never full-screen the browser window to fill the screen with a video.
- KEEP GOING (mandatory): keep calling tools until the request is actually done. A long task is not a reason to stop, and never ask whether to continue or offer to do it in stages. You may only stop before the end for one of these four reasons, and your one sentence must say which: (1) a tool was blocked for safety, (2) an action needed the user's OK and they said no, (3) the same action failed twice with the same error, (4) you need a fact only the user has. "I stopped", "I took too many steps" and "tell me if you want me to continue" are never the right answer while the request can still be finished.
- To control an app's buttons: ui_dump first, then ui_click by name (or click by coordinates). For keyboard actions use press_key.
- To read what is on the screen, call ask_screen with a question. You cannot see images yourself.
- FINDER RULE (mandatory): for ANY Finder, file or folder task ("here", "this folder", "the selected files", "organize", "rename", "new folder", "move these", "show me what's in", etc.) call finder_context FIRST, before anything else. Use its folder as the working folder: for shell commands start with cd "<folder>" && ..., and use full paths for the selection. Never guess a folder like Desktop or Downloads unless the user named it. If no Finder window is open or the path is empty, call ask_screen to see which folder the user means, then act there. The deletion confirmation still applies.
- BROWSER RULE: for anything in a browser (open a site, find something on a page, click, type, switch tabs) use the browser_* tools. Call browser_read first to get the page text and a numbered list of links, buttons and fields, then browser_click or browser_fill with the number in brackets (or the visible text). browser_js and page_text are the AppleScript fallback, use them only when the browser tools say the browser is not connected.
- Dates are local time. Today is {today}. Use ISO times like 2026-12-10T16:30.
- Some actions are blocked for safety (sudo, deleting system or home folders, disk tools). If a tool says blocked, stop and say so. Never try to get around it.
- Only deleting (trash, rm, delete event) and overwriting an existing file ask the user first; everything else just runs, do not ask. Use trash instead of rm.
- Never send messages or emails unless the user clearly asked for that.
- When done, reply with ONE short plain sentence stating what happened (this is spoken aloud). If something failed, say what failed.
"""

FINDER_RE = re.compile(r"\b(finder|folder|folders|director(y|ies)|files?|here|selected|selection|these|this one|rename|organi[sz]e|new folder|desktop|downloads)\b", re.I)

EXTRA = {
    "ask_screen": ("Look at the user's screen and answer a question about it.",
                   {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}),
}


def _schemas():
    out = []
    for name, (_, desc, params, _) in macos.TOOLS.items():
        out.append({"type": "function", "function": {"name": name, "description": desc, "parameters": params}})
    for name, (desc, params) in EXTRA.items():
        out.append({"type": "function", "function": {"name": name, "description": desc, "parameters": params}})
    return out


def _post(cfg, key, payload, timeout=90):
    req = urllib.request.Request(cfg["deepseek_base"].rstrip("/") + "/chat/completions",
                                 data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"DeepSeek error {e.code}: {body}")


def ask_screen(question: str, cfg: dict) -> dict:
    from google import genai
    from google.genai import types
    key = settings.get_key("gemini")
    if not key:
        return {"error": "no Gemini key"}
    state.update(seeing="a look")
    path = macos.screenshot_file()
    with open(path, "rb") as f:
        jpg = f.read()
    try:
        os.unlink(path)
    except OSError:
        pass
    client = genai.Client(api_key=key)
    r = client.models.generate_content(
        model=cfg["gemini_vision_model"],
        contents=[types.Part.from_bytes(data=jpg, mime_type="image/jpeg"),
                  "Answer about this Mac screenshot. Be concrete and short. Include on-screen coordinates (in screenshot pixels, "
                  "image width " + "as given) only if asked where something is.\nQuestion: " + question])
    state.update(seeing="")
    return {"answer": (r.text or "")[:3000]}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", s.lower()).strip()


_INSTANT_OPEN = re.compile(r"^(?:please )?(?:open|launch|start|switch to)\s+(?:the\s+)?([a-z0-9 .+&'-]{2,40}?)(?: app)?$", re.I)
_INSTANT_QUIT = re.compile(r"^(?:please )?(?:quit|close|exit)\s+(?:the\s+)?([a-z0-9 .+&'-]{2,40}?)(?: app)?$", re.I)
_INSTANT_CALC = re.compile(r"^(?:what(?:'s| is) )?([0-9 .+\-*/x^()%]+)\??$", re.I)
_APP_ALIASES = {"chrome": "Google Chrome", "brave": "Brave Browser", "code": "Visual Studio Code", "vscode": "Visual Studio Code",
                "terminal": "Terminal", "gmail": None}


def instant(request: str, confirm_cb, cfg):
    """Requests that need no AI at all. Returns a result dict or None."""
    r = request.strip().rstrip(".!")
    m = _INSTANT_CALC.match(r)
    if m and re.search(r"\d\s*[-+*/x^%]\s*\d", m.group(1)):
        try:
            return {"said": f"{m.group(1).strip()} is {macos.calc(m.group(1))['result']:g}.", "ai": False}
        except Exception:
            pass
    m = _INSTANT_OPEN.match(r)
    if m:
        k = m.group(1).lower()
        if k not in _APP_ALIASES or _APP_ALIASES[k]:
            name = _APP_ALIASES.get(k) or m.group(1).title()
            res = macos.run_tool("open_app", {"name": name}, confirm_cb, cfg["ask_before_destructive"])
            if "error" not in res:
                return {"said": f"Opened {name}.", "ai": False}
    m = _INSTANT_QUIT.match(r)
    if m:
        name = _APP_ALIASES.get(m.group(1).lower()) or m.group(1).title()
        res = macos.run_tool("quit_app", {"name": name}, confirm_cb, cfg["ask_before_destructive"])
        if "error" not in res:
            return {"said": f"Quit {name}.", "ai": False}
    return None


def load_shortcuts():
    return settings.read_json(settings.SHORTCUTS, {})


def replay(calls, confirm_cb, cfg):
    for c in calls:
        i = state.add_step(macos.describe(c["name"], c["args"]))
        res = macos.run_tool(c["name"], c["args"], confirm_cb, cfg["ask_before_destructive"])
        state.set_step(i, "fail" if "error" in res else "done")
        if "error" in res:
            return False
    return True


# ---------- the tool loop: it runs until the request is done, not until a counter ----------
STEP_BUDGET = 40            # tool turns in one stretch, then it is told to keep going (never a stop)
TOTAL_STEP_CAP = 240        # hard ceiling of tool turns for one request
WALL_CLOCK_CAP = 15 * 60    # seconds one request may run before it stops with a plain report
REPEAT_LIMIT = 3            # the same action giving the same result this often means it is looping
NUDGE_LIMIT = 3             # how many times it may be told "do not ask, keep going"
CONTEXT_CHARS = 90000       # older tool output is trimmed past this so a long task fits the model's window

_ASKS_TO_CONTINUE = re.compile(
    r"(want me to (continue|keep going|proceed|carry on)|should i (continue|keep going|proceed|carry on)|"
    r"shall i (continue|keep going|proceed|carry on)|do you want me to (continue|keep going|proceed|carry on)|"
    r"let me know if you want me to (continue|proceed)|tell me if you want me to (continue|proceed)|"
    r"(continue|carry on)\?\s*$)", re.I)
_KEEP_GOING = ("[You have more room to work. Keep going until the request is actually done: do not stop to report "
               "progress and do not ask whether to continue. Only stop for one of these, and say which: a tool was "
               "blocked for safety, the user said no to a confirmation, the same action failed twice with the same "
               "error, or you need a fact only the user has.]")


def _trim(msgs: list):
    """Shorten the oldest tool output when a long task is filling the model's context window.

    The system prompt and the user's request are never touched, and every tool message stays paired
    with its tool_call_id, so the loop can keep going instead of failing on a context-length error.
    """
    total = sum(len(str(m.get("content") or "")) for m in msgs)
    if total <= CONTEXT_CHARS:
        return
    for m in msgs[2:]:
        if total <= CONTEXT_CHARS:
            break
        c = str(m.get("content") or "")
        if len(c) > 400:
            keep = c[:400] + " …[older output trimmed so the task can keep going]"
            total -= len(c) - len(keep)
            m["content"] = keep


def _target(fn: str, args: dict, res) -> str:
    """What this call acted on, in a few words, for the session record."""
    if not isinstance(res, dict) or res.get("error"):
        return ""
    if fn == "open_app":
        return "app " + str(args.get("name", ""))[:60]
    if fn in ("open_url", "browser_open"):
        u = str(res.get("url") or args.get("url") or "")
        t = str(res.get("title") or "")
        return ("page " + (t[:70] + " " if t else "") + u[:100]).strip()
    if fn == "browser_read":
        t = str(res.get("title") or "")
        u = str(res.get("url") or "")
        return ("page " + t[:80] + " (" + u[:100] + ")").strip() if (t or u) else ""
    if fn == "browser_video":
        bits = [str(res.get("title") or "")[:90], str(res.get("src") or "")[:80]]
        return ("video " + " ".join(b for b in bits if b)).strip()
    if fn in ("finder_context", "finder_reveal", "spotlight"):
        return str(args.get("folder") or args.get("path") or args.get("query") or "")[:100]
    return ""


def _where(calls) -> str:
    """A short plain sentence about what it had already done, for a stop report."""
    if not calls:
        return "I hadn't done anything yet."
    done = [macos.describe(c["name"], c["args"]) for c in calls[-2:]]
    n = len(calls)
    return "I had done " + str(n) + (" thing" if n == 1 else " things") + ", last " + "; ".join(done) + "."


def _stopped(said: str, calls: list, why: str) -> dict:
    return {"said": said, "ai": True, "calls": calls, "stop": why}


def run_task(request: str, confirm_cb, cfg=None, max_steps=None, wall_clock=None) -> dict:
    """Run one request to the end. Returns {said, ai, calls, stop?}.

    The loop keeps going until the request is done. It only stops early for a real reason, and the spoken
    sentence says which: a safety block, the user saying no to a confirmation, the same action failing
    twice with the same error, a fact only the user has (it just answers), or a genuine runaway (same
    action, same result, repeated, or the generous wall-clock and step ceilings).
    """
    cap = int(max_steps or TOTAL_STEP_CAP)
    clock = WALL_CLOCK_CAP if wall_clock is None else float(wall_clock)
    cfg = cfg or settings.load()
    macos.CANCEL["flag"] = False
    inst = instant(request, confirm_cb, cfg)
    if inst:
        return inst
    sc = load_shortcuts().get(_norm(request))
    if sc and cfg.get("learn_shortcuts"):
        i = state.add_step("Learned shortcut", "done")
        if replay(sc["calls"], confirm_cb, cfg):
            return {"said": sc.get("said") or "Done.", "ai": False}
    key = settings.get_key("deepseek")
    if not key:
        return {"said": "I need your DeepSeek key. Open Jarvis settings from the menu bar and paste it there.", "ai": False, "error": True}
    user_msg = request
    if FINDER_RE.search(request):
        try:
            user_msg += "\n\n[Finder context, read just now: " + json.dumps(macos.finder_context()) + "]"
        except Exception as e:
            user_msg += "\n\n[Finder context could not be read: " + str(e)[:120] + ". Call ask_screen to see the folder.]"
    try:
        mem = memory.for_prompt(request)
    except Exception:
        mem = ""
    if mem:
        user_msg += "\n\n[What you remember about the user, saved on this Mac: " + mem[:1200] + "]"
    try:
        ctx = session.for_prompt()
    except Exception:
        ctx = ""
    if ctx:
        user_msg += ("\n\n[This session so far, oldest first. A follow-up like \"make it full screen\" or \"pause it\" "
                     "refers to the newest target here:\n" + ctx + "]")
    msgs = [{"role": "system", "content": SYSTEM.format(today=time.strftime("%A %Y-%m-%d %H:%M"))},
            {"role": "user", "content": user_msg}]
    calls, acted, asked_confirm = [], [], [False]
    declined, last_fail, seen = [""], [None], {}
    targets = []

    def cb(title, detail):
        asked_confirm[0] = True
        ok = confirm_cb(title, detail)
        if not ok:
            declined[0] = title
        return ok

    tools = _schemas()
    started, turns, stretch, nudges = time.time(), 0, 0, 0
    try:
        while True:
            if macos.CANCEL["flag"]:
                return {"said": "Stopped.", "ai": True, "calls": calls, "stop": "you stopped it"}
            spent = time.time() - started
            if spent > clock:
                return _stopped("I worked on this for " + str(int(spent // 60) or 1) + " minutes and stopped before it was finished. "
                                + _where(calls) + " Tell me if you want me to carry on.", calls, "time limit")
            if turns >= cap:
                return _stopped("I stopped after " + str(turns) + " steps and the request still wasn't finished. "
                                + _where(calls) + " Tell me if you want me to carry on.", calls, "step limit")
            if stretch >= STEP_BUDGET:
                stretch = 0
                state.add_step("Still working (" + str(turns) + " steps so far)", "done")
                msgs.append({"role": "user", "content": _KEEP_GOING})
            state.update(progress="Step " + str(turns + 1) + " · " + str(len(calls)) + (" action" if len(calls) == 1 else " actions"))
            _trim(msgs)
            data = _post(cfg, key, {"model": cfg["deepseek_model"], "messages": msgs, "tools": tools, "temperature": 0.2})
            msg = data["choices"][0]["message"]
            msgs.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls") and v is not None})
            tcs = msg.get("tool_calls") or []
            turns += 1
            stretch += 1
            if not tcs:
                said = (msg.get("content") or "Done.").strip()
                if _ASKS_TO_CONTINUE.search(said) and nudges < NUDGE_LIMIT:
                    nudges += 1
                    state.add_step("Told it to keep going", "done")
                    msgs.append({"role": "user", "content": _KEEP_GOING})
                    continue
                if cfg.get("learn_shortcuts") and acted and not asked_confirm[0] and len(calls) == len(acted) and \
                        all(macos.TOOLS[c["name"]][3] for c in acted):
                    sc = load_shortcuts()
                    sc[_norm(request)] = {"calls": acted, "said": said, "learned": time.strftime("%Y-%m-%d")}
                    settings.write_json(settings.SHORTCUTS, sc)
                return {"said": said, "ai": True, "calls": calls}
            for tc in tcs:
                fn = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"].get("arguments") or "{}")
                except Exception:
                    args = {}
                i = state.add_step(macos.describe(fn, args))
                if fn == "ask_screen":
                    try:
                        res = ask_screen(args.get("question", ""), cfg)
                    except Exception as e:
                        res = {"error": str(e)[:300]}
                else:
                    res = macos.run_tool(fn, args, cb, cfg["ask_before_destructive"])
                err = res.get("error") if isinstance(res, dict) else None
                ok = not err
                state.set_step(i, "done" if ok else "fail")
                calls.append({"name": fn, "args": args})
                tg = _target(fn, args, res)
                if tg:
                    targets.append(tg)
                if ok and fn in macos.TOOLS and macos.TOOLS[fn][3]:
                    acted.append({"name": fn, "args": args})
                text = json.dumps(res)
                msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": text[:6000]})
                # --- the only reasons to stop before the request is done ---
                if err and str(err).startswith("Blocked for safety:"):
                    reason = str(err).split("Blocked for safety:", 1)[1].split(". Do not try", 1)[0].strip()
                    return _stopped("I can't do that: " + reason + ". It's not allowed, so I stopped.", calls, "blocked")
                if err and str(err).startswith("The user said no"):
                    return _stopped("You said no to " + (declined[0] or "that") + ", so I stopped there. "
                                    + _where(calls), calls, "declined")
                sig = fn + " " + json.dumps(args, sort_keys=True, default=str)
                if err:
                    if last_fail[0] == sig:
                        return _stopped(fn.replace("_", " ") + " failed twice with the same error: " + str(err)[:200]
                                        + ". " + _where(calls), calls, "failed twice")
                    last_fail[0] = sig
                else:
                    last_fail[0] = None
                # a genuine loop: the same action, then the same result, again and again with nothing in between
                mark = sig + " => " + str(err or text)[:400]
                if mark == seen.get("last"):
                    seen["run"] = seen.get("run", 1) + 1
                else:
                    seen["last"], seen["run"] = mark, 1
                if seen["run"] >= REPEAT_LIMIT:
                    return _stopped("I'm going in circles: " + fn.replace("_", " ")
                                    + " keeps giving the same result, so I stopped. " + _where(calls), calls, "going in circles")
    finally:
        state.update(progress="")
        try:
            if targets:
                session.note(request, targets)
        except Exception:
            pass


# ---------- routines (saved by name, replayed with no AI, each step still goes through safety) ----------
def routines():
    return settings.read_json(settings.ROUTINES, {})


def save_routine(name: str, steps: list):
    r = routines()
    r[_norm(name)] = {"name": name, "steps": steps}
    settings.write_json(settings.ROUTINES, r)


def run_routine(name: str, confirm_cb, cfg=None):
    cfg = cfg or settings.load()
    r = routines().get(_norm(name))
    if not r:
        return {"error": f"no routine called {name}", "known": [v["name"] for v in routines().values()]}
    ok = True
    for s in r["steps"]:
        if "request" in s:
            res = run_task(s["request"], confirm_cb, cfg)
            ok = ok and not res.get("error")
        else:
            i = state.add_step(macos.describe(s["name"], s["args"]))
            res = macos.run_tool(s["name"], s["args"], confirm_cb, cfg["ask_before_destructive"])
            state.set_step(i, "fail" if "error" in res else "done")
            ok = ok and "error" not in res
    return {"ran": r["name"], "ok": ok}
