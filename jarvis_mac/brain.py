"""The brain: DeepSeek plans and calls Mac tools. Gemini Live only talks and calls do_task()."""
import json
import os
import re
import time
import urllib.error
import urllib.request

from . import browser, macos, memory, settings, state  # browser registers the browser_* tools on macos.TOOLS

SYSTEM = """You are the hands of Jarvis, a voice assistant on the user's Mac. You receive one request and do it with tools.
Rules:
- Act, don't explain. Use the fewest tool calls. Check the result of each call before the next.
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


def run_task(request: str, confirm_cb, cfg=None, max_steps=14) -> dict:
    """Run one request to the end. Returns {said, ai, calls}."""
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
    msgs = [{"role": "system", "content": SYSTEM.format(today=time.strftime("%A %Y-%m-%d %H:%M"))},
            {"role": "user", "content": user_msg}]
    calls, acted, asked_confirm = [], [], [False]

    def cb(title, detail):
        asked_confirm[0] = True
        return confirm_cb(title, detail)

    tools = _schemas()
    for step in range(max_steps):
        if macos.CANCEL["flag"]:
            return {"said": "Stopped.", "ai": True}
        data = _post(cfg, key, {"model": cfg["deepseek_model"], "messages": msgs, "tools": tools, "temperature": 0.2})
        msg = data["choices"][0]["message"]
        msgs.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls") and v is not None})
        tcs = msg.get("tool_calls") or []
        if not tcs:
            said = (msg.get("content") or "Done.").strip()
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
            ok = "error" not in res
            state.set_step(i, "done" if ok else "fail")
            calls.append({"name": fn, "args": args})
            if ok and fn in macos.TOOLS and macos.TOOLS[fn][3]:
                acted.append({"name": fn, "args": args})
            msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(res)[:6000]})
    return {"said": "I took too many steps and stopped. Tell me if you want me to continue.", "ai": True, "calls": calls}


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
