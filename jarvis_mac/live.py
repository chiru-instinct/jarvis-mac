"""Gemini Live: realtime voice in and out. Hold the shortcut to talk, or turn on Live conversation.
Gemini talks; for anything on the Mac it calls do_task(), which DeepSeek carries out (brain.py)."""
import asyncio
import json
import re
import subprocess
import threading
import time
import uuid

import numpy as np
import sounddevice as sd

from . import brain, draw, macos, settings, state, windows

IN_RATE, OUT_RATE, CHUNK = 16000, 24000, 1024
TAIL = 0.6
HEADPHONE_RE = re.compile(r"airpods|headphone|headset|buds|earphone|earbud|beats", re.I)
YES_RE = re.compile(r"\b(yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|confirm|proceed)\b", re.I)
NO_RE = re.compile(r"\b(no|nope|don'?t|cancel|stop|never ?mind|abort)\b", re.I)

SYSTEM = """You are Jarvis, a warm, quick voice assistant living in the user's Mac menu bar.{name}
Speak in short, natural sentences. No lists, no markdown. Match the user's language.
For ANYTHING to do on the Mac (open or quit apps, arrange windows, files, calendar, reminders, notes, music, browser, typing, clicking, shell tasks), call do_task with the user's request in plain words, then say the result in one short sentence. Do not announce what you are about to do first. For big jobs that take a while, set background=true and keep chatting.
To see the screen, call look_at_screen; the picture then arrives and you can answer. set_vision(true) streams the screen until you turn it off; only turn it on when the user asks you to watch.
If a tool says an action is blocked or the user said no, accept it and tell them plainly. Never try to get around a block.
When the system tells you the user must confirm something, ask them out loud in one short question, then call answer_confirmation with their yes or no.
To show where something is or teach a task on the screen, call do_task, for example "point at the Night Shift toggle" or "teach me how to turn on Night Shift step by step". Read each step's caption aloud briefly. When the user says next, call next_step. When they say clear or got it, call clear_drawing.
Routines: when the user says 'when I say X do Y', call save_routine. When they say the name, call run_routine.
Answer simple questions yourself without tools."""

DECLS = [
    {"name": "do_task", "description": "Do something on the user's Mac. Pass the request in plain words.",
     "parameters": {"type": "OBJECT", "properties": {"request": {"type": "STRING"}, "background": {"type": "BOOLEAN"}}, "required": ["request"]}},
    {"name": "look_at_screen", "description": "Capture the screen once so you can see it.", "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "set_vision", "description": "Turn continuous screen watching on or off.",
     "parameters": {"type": "OBJECT", "properties": {"on": {"type": "BOOLEAN"}}, "required": ["on"]}},
    {"name": "save_routine", "description": "Save a routine. steps are plain-language requests in order. Leave steps empty to save exactly what the last task did.",
     "parameters": {"type": "OBJECT", "properties": {"name": {"type": "STRING"}, "steps": {"type": "ARRAY", "items": {"type": "STRING"}}}, "required": ["name"]}},
    {"name": "run_routine", "description": "Run a saved routine by name.", "parameters": {"type": "OBJECT", "properties": {"name": {"type": "STRING"}}, "required": ["name"]}},
    {"name": "list_routines", "description": "List saved routines.", "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "answer_confirmation", "description": "Give the user's yes or no to a pending confirmation.",
     "parameters": {"type": "OBJECT", "properties": {"yes": {"type": "BOOLEAN"}}, "required": ["yes"]}},
    {"name": "next_step", "description": "Go to the next step of an on-screen walkthrough when the user says next or done.", "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "clear_drawing", "description": "Remove the drawing from the screen.", "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "stop_everything", "description": "Stop all running actions now.", "parameters": {"type": "OBJECT", "properties": {}}},
]


class Engine:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.session = None
        self.session_fut = None
        self.ready = threading.Event()
        self.mic = None
        self.speaker = None
        self.mic_q = None
        self.out_q = None
        self.listening = False
        self.live = False
        self.vision = False
        self.mute_until = 0.0
        self.headphones = False
        self.last_calls = []
        self.pending = None   # {"id", "event", "answer"}
        self.hide_timer = None
        self.overlay_url = ""
        self.lock = threading.Lock()
        self.turn_text = {"you": "", "jarvis": ""}

    # ----- public, called from any thread -----
    def press(self):
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._press()))

    def release(self):
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._release()))

    def toggle(self):
        if self.listening and not self.live:
            self.release()
        elif self.listening:
            self.set_live(False)
        else:
            self.press()

    def set_live(self, on: bool):
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._set_live(on)))

    def say(self, text: str):
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._say(text)))

    def stop(self):
        draw.clear()
        self.vision = False
        state.update(seeing="")
        macos.stop_all()
        self._resolve(False)
        self.loop.call_soon_threadsafe(self._flush_audio)
        state.update(phase="idle")

    def answer(self, cid: str, yes: bool):
        if self.pending and self.pending["id"] == cid:
            self._resolve(yes)

    # ----- confirmation (called from worker threads) -----
    def confirm(self, title: str, detail: str) -> bool:
        cid = uuid.uuid4().hex[:8]
        ev = threading.Event()
        self.pending = {"id": cid, "event": ev, "answer": False}
        state.update(confirm={"id": cid, "title": title, "detail": detail}, phase="working")
        self._show()
        q = f"Okay to {title.lower()}?"
        subprocess.Popen(["say", "-r", "190", q])
        self._send_text_threadsafe(f"SYSTEM: The user must confirm: {title} ({detail}). Ask them out loud, then call answer_confirmation.")
        ev.wait(90)
        ans = bool(self.pending and self.pending["answer"]) if ev.is_set() else False
        self.pending = None
        state.update(confirm=None)
        return ans

    def _resolve(self, yes: bool):
        p = self.pending
        if p:
            p["answer"] = yes
            p["event"].set()

    def _send_text_threadsafe(self, text):
        if self.session:
            asyncio.run_coroutine_threadsafe(self._safe_send_text(text), self.loop)

    async def _safe_send_text(self, text):
        try:
            await self.session.send_realtime_input(text=text)
        except Exception:
            pass

    # ----- overlay -----
    def _show(self):
        if settings.load()["show_overlay"] and self.overlay_url:
            windows.show_overlay(self.overlay_url)
        if self.hide_timer:
            self.hide_timer.cancel()
            self.hide_timer = None

    def _hide_later(self, secs=7):
        if self.hide_timer:
            self.hide_timer.cancel()
        if self.live or self.listening:
            return
        self.hide_timer = threading.Timer(secs, lambda: (None if (self.live or self.listening or state.get()["phase"] != "idle" or self.pending) else windows.hide_overlay()))
        self.hide_timer.daemon = True
        self.hide_timer.start()

    # ----- session -----
    async def _ensure_session(self):
        if self.session_fut is None or self.session_fut.done():
            self.ready.clear()
            self.session_fut = asyncio.ensure_future(self._run_session())
        if not self.ready.is_set():
            for _ in range(150):
                if self.ready.is_set() or self.session_fut.done():
                    break
                await asyncio.sleep(0.1)
        return self.ready.is_set()

    async def _run_session(self):
        from google import genai
        from google.genai import types
        cfg = settings.load()
        key = settings.get_key("gemini")
        if not key:
            state.update(error="Add your Gemini key in Settings (menu bar > Settings).", phase="idle")
            return
        client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
        name = f" The user's name is {cfg['user_name']}." if cfg["user_name"] else ""
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=SYSTEM.format(name=name),
            tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**d) for d in DECLS])],
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=cfg["voice"]))),
            input_audio_transcription={}, output_audio_transcription={},
            context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
        )
        h = cfg["headphones"]
        if h == "auto":
            try:
                self.headphones = bool(HEADPHONE_RE.search(sd.query_devices(kind="output")["name"]))
            except Exception:
                self.headphones = False
        else:
            self.headphones = h == "yes"
        self.mic_q = asyncio.Queue(maxsize=200)
        self.out_q = asyncio.Queue()
        try:
            async with client.aio.live.connect(model=cfg["gemini_model"], config=config) as session:
                self.session = session
                self.speaker = sd.RawOutputStream(samplerate=OUT_RATE, channels=1, dtype="int16")
                self.speaker.start()
                state.update(connected=True, error="")
                self.ready.set()
                tasks = [asyncio.ensure_future(c) for c in (self._send_mic(), self._receive(), self._play(), self._frames())]
                try:
                    await asyncio.gather(*tasks)
                finally:
                    for t in tasks:
                        t.cancel()
        except Exception as e:
            msg = str(e)
            if "API key" in msg or "403" in msg or "401" in msg:
                msg = "Gemini rejected the key. Check it in Settings."
            state.update(error=("Voice connection failed: " + msg[:200]), phase="idle")
        finally:
            self.session = None
            self.vision = False
            state.update(connected=False, seeing="")
            self.ready.clear()
            self._stop_mic()
            try:
                if self.speaker:
                    self.speaker.stop()
                    self.speaker.close()
            except Exception:
                pass
            self.speaker = None

    # ----- mic / speaker -----
    def _start_mic(self):
        if self.mic:
            return
        loop = self.loop

        def cb(indata, frames, t, status):
            data = bytes(indata)
            try:
                a = np.frombuffer(data, dtype=np.int16).astype(np.float32)
                state.S["level"] = float(min(1.0, np.sqrt(np.mean(a * a)) / 6000))
            except Exception:
                pass
            q = self.mic_q
            if q is not None:
                loop.call_soon_threadsafe(lambda: q.put_nowait(data) if not q.full() else None)

        try:
            self.mic = sd.RawInputStream(samplerate=IN_RATE, channels=1, dtype="int16", blocksize=CHUNK, callback=cb)
            self.mic.start()
        except Exception as e:
            self.mic = None
            state.update(error="Microphone failed: " + str(e)[:150] + ". Allow Microphone for Jarvis in System Settings > Privacy & Security.")

    def _stop_mic(self):
        m, self.mic = self.mic, None
        state.S["level"] = 0.0
        if m:
            try:
                m.stop()
                m.close()
            except Exception:
                pass

    def _flush_audio(self):
        q = self.out_q
        if q is not None:
            while not q.empty():
                q.get_nowait()
        self.mute_until = 0.0

    async def _send_mic(self):
        from google.genai import types
        while True:
            chunk = await self.mic_q.get()
            if not self.listening:
                continue
            if not self.headphones and time.monotonic() < self.mute_until:
                continue
            await self.session.send_realtime_input(audio=types.Blob(data=chunk, mime_type=f"audio/pcm;rate={IN_RATE}"))

    async def _play(self):
        loop = asyncio.get_running_loop()
        while True:
            data = await self.out_q.get()
            self.mute_until = max(self.mute_until, time.monotonic() + len(data) / 2 / OUT_RATE + TAIL)
            if self.speaker:
                await loop.run_in_executor(None, self.speaker.write, data)
            self.mute_until = max(self.mute_until, time.monotonic() + TAIL)

    async def _frames(self):
        from google.genai import types
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(1.0)
            if not self.vision:
                continue
            try:
                jpg = await loop.run_in_executor(None, self._grab, 1280)
                await self.session.send_realtime_input(video=types.Blob(data=jpg, mime_type="image/jpeg"))
            except Exception as e:
                state.update(error="Screen capture failed: " + str(e)[:120])
                self.vision = False

    @staticmethod
    def _grab(side=1280):
        import os
        p = macos.screenshot_file(side)
        try:
            with open(p, "rb") as f:
                return f.read()
        finally:
            os.unlink(p)

    # ----- control -----
    async def _press(self):
        state.reset_turn()
        self._flush_audio()
        self._show()
        state.update(phase="listening", confirm=None if not self.pending else state.get()["confirm"])
        self.listening = True
        self._start_mic()
        if not await self._ensure_session():
            self.listening = False
            self._stop_mic()
            state.update(phase="idle")

    async def _release(self):
        if self.live or not self.listening:
            return
        await asyncio.sleep(0.35)
        self.listening = False
        self._stop_mic()
        state.update(phase="thinking")
        try:
            if self.session:
                await self.session.send_realtime_input(audio_stream_end=True)
        except Exception:
            pass

    async def _set_live(self, on):
        self.live = on
        state.update(live=on)
        if on:
            self._show()
            self.listening = True
            state.update(phase="listening")
            self._start_mic()
            if not await self._ensure_session():
                self.live = False
                self.listening = False
                self._stop_mic()
                state.update(live=False, phase="idle")
        else:
            self.listening = False
            self._stop_mic()
            state.update(phase="idle")
            self._hide_later()

    async def _say(self, text):
        state.reset_turn()
        state.update(you=text, phase="thinking")
        self._show()
        if await self._ensure_session():
            await self.session.send_realtime_input(text=text)

    # ----- receive -----
    async def _receive(self):
        loop = asyncio.get_running_loop()
        while True:
            async for msg in self.session.receive():
                if msg.tool_call:
                    asyncio.ensure_future(self._tool_call(msg.tool_call))
                sc = msg.server_content
                if not sc:
                    continue
                if sc.interrupted:
                    self._flush_audio()
                    continue
                if sc.input_transcription and sc.input_transcription.text:
                    t = sc.input_transcription.text
                    if self.turn_text["jarvis"]:
                        self.turn_text = {"you": "", "jarvis": ""}
                        state.update(jarvis="", steps=[])
                    self.turn_text["you"] += t
                    state.update(you=self.turn_text["you"])
                    if self.pending:
                        if NO_RE.search(t):
                            self._resolve(False)
                        elif YES_RE.search(t):
                            self._resolve(True)
                if sc.output_transcription and sc.output_transcription.text:
                    self.turn_text["jarvis"] += sc.output_transcription.text
                    state.update(jarvis=self.turn_text["jarvis"], phase="speaking")
                if sc.model_turn:
                    for p in sc.model_turn.parts:
                        if p.inline_data and p.inline_data.data:
                            self.out_q.put_nowait(p.inline_data.data)
                            if state.S["phase"] != "speaking":
                                state.update(phase="speaking")
                if sc.turn_complete:
                    asyncio.ensure_future(self._turn_done())

    async def _turn_done(self):
        while self.out_q is not None and (not self.out_q.empty() or time.monotonic() < self.mute_until - TAIL + 0.1):
            await asyncio.sleep(0.15)
        self.turn_text = {"you": "", "jarvis": self.turn_text["jarvis"]}
        if not self.listening and not self.pending:
            state.update(phase="idle")
            self._hide_later()
        elif self.live:
            state.update(phase="listening")

    async def _tool_call(self, tc):
        from google.genai import types
        loop = asyncio.get_running_loop()
        out = []
        for fc in tc.function_calls or []:
            a = dict(fc.args or {})
            try:
                res = await self._dispatch(fc.name, a, loop)
            except Exception as e:
                res = {"error": str(e)[:300]}
            out.append(types.FunctionResponse(id=fc.id, name=fc.name, response=res if isinstance(res, dict) else {"result": res}))
        try:
            await self.session.send_tool_response(function_responses=out)
        except Exception:
            pass

    async def _dispatch(self, name, a, loop):
        cfg = settings.load()
        if name == "do_task":
            req = a.get("request", "")
            state.update(phase="working")
            if a.get("background"):
                def job():
                    r = self._do(req, cfg)
                    macos.notify("Jarvis", r.get("said", "Done")[:120])
                    self._send_text_threadsafe(f"SYSTEM: background job '{req[:60]}' finished: {r.get('said', '')}. Tell the user briefly.")
                threading.Thread(target=job, daemon=True).start()
                return {"status": "started in the background"}
            r = await loop.run_in_executor(None, self._do, req, cfg)
            state.update(phase="thinking")
            return {"result": r.get("said", ""), "error": r.get("error", False)}
        if name == "look_at_screen":
            from google.genai import types
            state.update(seeing="a look")
            jpg = await loop.run_in_executor(None, self._grab, 1600)
            await self.session.send_realtime_input(video=types.Blob(data=jpg, mime_type="image/jpeg"))
            if not self.vision:
                threading.Timer(4.0, lambda: None if self.vision else state.update(seeing="")).start()
            return {"status": "Screen frame sent. Describe or answer from it now."}
        if name == "set_vision":
            want = bool(a.get("on"))
            if want and not cfg.get("watch_continuously"):
                return {"error": "Continuous screen watching is switched off in Jarvis Settings. Use look_at_screen for a single look, or tell the user they can turn on watching in Settings > Safety."}
            self.vision = want
            state.update(seeing="watching" if want else "")
            return {"vision": "on, a frame arrives about every second" if want else "off"}
        if name == "save_routine":
            steps = a.get("steps") or []
            if steps:
                brain.save_routine(a["name"], [{"request": s} for s in steps])
            elif self.last_calls:
                brain.save_routine(a["name"], self.last_calls)
            else:
                return {"error": "nothing to save yet"}
            return {"saved": a["name"]}
        if name == "run_routine":
            return await loop.run_in_executor(None, lambda: brain.run_routine(a.get("name", ""), self.confirm, cfg))
        if name == "list_routines":
            return {"routines": [v["name"] for v in brain.routines().values()]}
        if name == "answer_confirmation":
            self._resolve(bool(a.get("yes")))
            return {"ok": True}
        if name == "next_step":
            return await loop.run_in_executor(None, draw.next_step)
        if name == "clear_drawing":
            return draw.clear()
        if name == "stop_everything":
            self.stop()
            return {"stopped": True}
        return {"error": f"unknown tool {name}"}

    def _do(self, req, cfg):
        try:
            r = brain.run_task(req, self.confirm, cfg)
            if r.get("calls"):
                self.last_calls = r["calls"]
            return r
        except Exception as e:
            return {"said": "That failed: " + str(e)[:160], "error": True}
