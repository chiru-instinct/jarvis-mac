"""Point and draw on screen: Jarvis circles what it is talking about, draws arrows and labels, and walks through steps.
Coordinates are 0-1000 on both axes (x left to right, y top to bottom), so they fit any display size.
Idea credit: atticus-mac (MIT). Written from scratch."""
import json
import os
import threading
import uuid

from . import macos, settings, state, windows

URL = ""            # set by the app: the draw.html page URL
AUTO_CLEAR = 30     # seconds before a drawing disappears by itself
_lock = threading.Lock()
_timer = None
_steps = []
_idx = 0


def _num(v, lo=0, hi=1000):
    return max(lo, min(hi, float(v)))


def clean_shapes(shapes):
    out = []
    for s in (shapes or [])[:30]:
        if not isinstance(s, dict):
            continue
        t = s.get("type")
        try:
            if t in ("box", "ring", "pointer"):
                b = s.get("box")
                if b and len(b) == 4:
                    ymin, xmin, ymax, xmax = [_num(x) for x in b]
                    out.append({"type": t, "box": [ymin, xmin, max(ymax, ymin + 4), max(xmax, xmin + 4)], "text": str(s.get("text", ""))[:80]})
            elif t in ("arrow", "line"):
                a, b = s.get("from"), s.get("to")
                if a and b:
                    out.append({"type": t, "from": [_num(a[0]), _num(a[1])], "to": [_num(b[0]), _num(b[1])], "text": str(s.get("text", ""))[:80]})
            elif t in ("label", "text"):
                at = s.get("at")
                if at and s.get("text"):
                    out.append({"type": "label", "at": [_num(at[0]), _num(at[1])], "text": str(s["text"])[:140]})
        except (TypeError, ValueError, IndexError):
            continue
    return out


def _enabled():
    return settings.load().get("draw_on_screen", True)


def _show(shapes, caption="", step=0, of=0):
    global _timer
    with _lock:
        if _timer:
            _timer.cancel()
        state.update(drawing={"id": uuid.uuid4().hex[:8], "shapes": shapes, "caption": caption[:200], "step": step, "of": of})
        windows.show_draw(URL)
        _timer = threading.Timer(AUTO_CLEAR, clear)
        _timer.daemon = True
        _timer.start()


def clear():
    global _timer, _steps, _idx
    with _lock:
        if _timer:
            _timer.cancel()
            _timer = None
        _steps, _idx = [], 0
    state.update(drawing=None)
    windows.hide_draw()
    return {"cleared": True}


def locate(what: str) -> dict:
    """Ask Gemini vision where something is on the screen. Returns {found, box, description}."""
    from google import genai
    from google.genai import types
    key = settings.get_key("gemini")
    if not key:
        return {"found": False, "error": "no Gemini key"}
    cfg = settings.load()
    state.update(seeing="a look")
    path = macos.screenshot_file(1600)
    try:
        with open(path, "rb") as f:
            jpg = f.read()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    try:
        client = genai.Client(api_key=key)
        prompt = ('This is a screenshot of a Mac screen. Find: "' + what + '". Reply with JSON only: '
                  '{"found": true or false, "box_2d": [ymin, xmin, ymax, xmax] with each value 0-1000 relative to the image, '
                  'tight around that one element, "description": "what it is, in five words"}. '
                  'If it is not visible, found is false. If several match, choose the most likely one.')
        r = client.models.generate_content(
            model=cfg["gemini_vision_model"],
            contents=[types.Part.from_bytes(data=jpg, mime_type="image/jpeg"), prompt],
            config=types.GenerateContentConfig(response_mime_type="application/json"))
        data = json.loads(r.text)
        if isinstance(data, list):
            data = data[0] if data else {}
    finally:
        state.update(seeing="")
    box = data.get("box_2d")
    if not data.get("found", bool(box)) or not box or len(box) != 4:
        return {"found": False}
    return {"found": True, "box": [_num(x) for x in box], "description": str(data.get("description", what))[:80]}


def target_shapes(box, label):
    ymin, xmin, ymax, xmax = box
    pad = 8
    ring = [max(0, ymin - pad), max(0, xmin - pad), min(1000, ymax + pad), min(1000, xmax + pad)]
    shapes = [{"type": "ring", "box": ring}, {"type": "pointer", "box": ring}]
    if label:
        ly = ring[2] + 24 if ring[2] < 900 else ring[0] - 24
        shapes.append({"type": "label", "at": [min(max((ring[1] + ring[3]) / 2, 120), 880), ly], "text": label})
    return shapes


# ---------- tools (registered into macos.TOOLS) ----------
def point_at(what: str, label: str = ""):
    if not _enabled():
        return {"error": "Draw on screen is switched off in Jarvis Settings."}
    loc = locate(what)
    if not loc.get("found"):
        return {"error": f"I could not see '{what}' on the screen. Ask the user to bring it into view, or describe it differently."}
    _show(target_shapes(loc["box"], label or ""), label or "")
    return {"pointed_at": loc["description"], "note": "The drawing clears itself after about 30 seconds, or when the user says clear."}


def draw_on_screen(shapes: list, caption: str = ""):
    if not _enabled():
        return {"error": "Draw on screen is switched off in Jarvis Settings."}
    cs = clean_shapes(shapes)
    if not cs:
        return {"error": "no valid shapes. Use box/ring/pointer with box [ymin,xmin,ymax,xmax], arrow/line with from/to [x,y], label with at [x,y] and text. All values 0-1000."}
    _show(cs, caption)
    return {"drawn": len(cs)}


def clear_drawing():
    return clear()


def _run_step():
    st = _steps[_idx]
    cap = st.get("caption", "")
    loc = {"found": False}
    if st.get("what"):
        try:
            loc = locate(st["what"])
        except Exception:
            loc = {"found": False}
    if loc.get("found"):
        shapes = target_shapes(loc["box"], cap)
    else:
        shapes = [{"type": "label", "at": [500, 60], "text": cap or st.get("what", "")}]
    _show(shapes, cap, _idx + 1, len(_steps))
    return {"step": _idx + 1, "of": len(_steps), "caption": cap, "pointed": bool(loc.get("found"))}


def teach_steps(steps: list):
    """Walk the user through steps one at a time. Each step is {what, caption}: what to point at and what to say."""
    global _steps, _idx
    if not _enabled():
        return {"error": "Draw on screen is switched off in Jarvis Settings."}
    good = [s for s in (steps or []) if isinstance(s, dict) and (s.get("what") or s.get("caption"))][:12]
    if not good:
        return {"error": "give steps like [{what: 'the Wi-Fi icon', caption: 'Click here'}]"}
    _steps, _idx = good, 0
    r = _run_step()
    r["note"] = "Say the caption out loud briefly. When the user says next, call next_step."
    return r


def next_step():
    global _idx
    if not _steps:
        return {"error": "no steps in progress"}
    _idx += 1
    if _idx >= len(_steps):
        clear()
        return {"done": True}
    return _run_step()


def _p(**props):
    req = props.pop("_req", [])
    return {"type": "object", "properties": props, "required": req}


_S = {"type": "string"}
_SHAPE = _p(type=_S, box={"type": "array", "items": {"type": "number"}}, **{"from": {"type": "array", "items": {"type": "number"}}},
            to={"type": "array", "items": {"type": "number"}}, at={"type": "array", "items": {"type": "number"}}, text=_S)
TOOLS = {
    "point_at": (point_at, "Circle and point at something on the user's screen with an arrow and optional label. Describe it as it looks "
                 "(e.g. 'the red Send button', 'Night Shift toggle'). Use for 'where is', 'show me', 'what is this'.",
                 _p(what=_S, label=_S, _req=["what"]), False),
    "draw_on_screen": (draw_on_screen, "Draw shapes over the screen. Coordinates 0-1000 (x right, y down). box/ring/pointer take box [ymin,xmin,ymax,xmax]; "
                       "arrow/line take from [x,y] and to [x,y]; label takes at [x,y] and text.",
                       _p(shapes={"type": "array", "items": _SHAPE}, caption=_S, _req=["shapes"]), False),
    "teach_steps": (teach_steps, "Walk the user through a task one step at a time on their screen. steps: [{what, caption}] where what is the thing "
                    "to point at in that step and caption is a short instruction.",
                    _p(steps={"type": "array", "items": _p(what=_S, caption=_S)}, _req=["steps"]), False),
    "next_step": (next_step, "Go to the next step of a teach_steps walkthrough.", _p(), False),
    "clear_drawing": (clear_drawing, "Remove everything Jarvis drew on the screen.", _p(), False),
}
macos.TOOLS.update(TOOLS)
