"""Hands-free wake word ("Hey Jarvis"), detected entirely on this Mac.

Audio goes to a small local model (openWakeWord, ONNX). Nothing is recorded, saved or sent anywhere until the
wake word is heard. Only then does the normal Jarvis turn start and the mic audio go to Gemini, exactly as when
you hold the shortcut. The turn ends by itself when you stop talking.
The only network use is a one-time download of the small model files from the openWakeWord GitHub releases.
"""
import threading
import time

import numpy as np

from . import settings, state

RATE = 16000
FRAME = 1280            # 80 ms, what the model wants
THRESHOLD = 0.3         # default; Settings > Hands-free sensitivity changes it
LOG_SCORE = 0.15      # log near-misses to the Action log so tuning is possible
SILENT_SECS = 4.0     # all-zero audio this long means the mic is blocked
MODEL = "hey_jarvis"
SPEECH = 0.05           # state level (0-1) that counts as talking
QUIET = 0.025
END_SILENCE = 1.3       # seconds of quiet after speech ends the turn
NO_SPEECH = 5.0         # nobody spoke after the wake word: give up
MAX_TURN = 25.0
COOLDOWN = 1.5


def ensure_model():
    """Download the model files once (into the openWakeWord package folder)."""
    import openwakeword
    from openwakeword import utils
    utils.download_models([MODEL])
    return openwakeword


def make_model():
    ensure_model()
    from openwakeword.model import Model
    return Model(wakeword_models=[MODEL], inference_framework="onnx")


def threshold() -> float:
    """Detection threshold from the sensitivity setting (0.1 to 0.95; higher sensitivity = lower threshold)."""
    try:
        sens = float(settings.load().get("hotword_sensitivity", 0.7))
    except Exception:
        sens = 0.7
    sens = min(0.95, max(0.1, sens))
    return round(1.0 - sens, 2)


def score_of(pred: dict) -> float:
    return max([float(v) for v in pred.values()] or [0.0])


class Watcher:
    def __init__(self, engine, model_factory=make_model):
        self.engine = engine
        self.factory = model_factory
        self.stop_ev = threading.Event()
        self.thread = None
        self.failed = False

    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self):
        if self.running() or self.failed:
            return
        self.stop_ev.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_ev.set()

    def status(self, text: str, error: bool = False):
        state.update(wake=text)
        settings.log_action("hotword", text, "error" if error else "")
        if error:
            state.update(error="Hey Jarvis: " + text)
            try:
                self.engine._show()
                self.engine._hide_later(15)
            except Exception:
                pass

    def _idle(self) -> bool:
        e = self.engine
        return state.get()["phase"] == "idle" and not e.listening and not e.live and not state.get().get("needs_setup")

    def _open(self, sd):
        """Open the mic at 16 kHz; if the device refuses, take 48 kHz and keep every 3rd sample."""
        try:
            st = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME)
            st.start()
            return st, 1
        except Exception as e1:
            try:
                st = sd.InputStream(samplerate=48000, channels=1, dtype="int16", blocksize=FRAME * 3)
                st.start()
                return st, 3
            except Exception as e2:
                raise RuntimeError(str(e1)[:80])

    def _loop(self):
        self.status("starting (loading the model, first time downloads it)")
        try:
            import sounddevice as sd
            model = self.factory()
        except Exception as e:
            self.failed = True
            self.status("could not start: " + type(e).__name__ + " " + str(e)[:110] + ". Check your internet for the one-time model download, then toggle it off and on.", True)
            return
        stream, dec = None, 1
        silent_since = None
        last_log = 0.0
        thr = threshold()
        n = 0
        best = 0.0
        rms = 0.0
        t_report = time.monotonic()
        t_start = time.monotonic()
        t_dbg = 0.0
        try:
            while not self.stop_ev.is_set():
                if not self._idle():
                    if stream is not None:
                        stream.stop()
                        stream.close()
                        stream = None
                    time.sleep(0.3)
                    continue
                if stream is None:
                    try:
                        stream, dec = self._open(sd)
                        model.reset()
                        silent_since = None
                        self.status("listening for \"Hey Jarvis\"")
                    except Exception as e:
                        stream = None
                        self.status("cannot open the microphone: " + str(e) + ". Allow Microphone for Jarvis in System Settings > Privacy & Security > Microphone.", True)
                        time.sleep(8)
                        continue
                data, _ = stream.read(FRAME * dec)
                x = np.ascontiguousarray(data[::dec, 0])
                if not x.any():
                    silent_since = silent_since or time.monotonic()
                    if time.monotonic() - silent_since > SILENT_SECS:
                        self.status("the microphone gives only silence. Allow Microphone for Jarvis in System Settings > Privacy & Security > Microphone, then restart Jarvis.", True)
                        silent_since = time.monotonic() + 600
                else:
                    silent_since = None
                sc = score_of(model.predict(x))
                n += 1
                if n % 25 == 0:
                    thr = threshold()
                best = max(best, sc)
                rms = max(rms, float(np.sqrt(np.mean(x.astype(np.float32) ** 2))) / 6000)
                now = time.monotonic()
                if sc >= LOG_SCORE and now - last_log > 2:
                    last_log = now
                    settings.log_action("hotword", "score %.2f (needs %.2f)" % (sc, thr), "near" if sc < thr else "heard")
                if now - t_report >= 2.0:
                    state.update(wake="listening (best score %.2f, needs %.2f, mic %.2f)" % (best, thr, min(rms, 1.0)))
                    if now - t_start < 180 and now - t_dbg >= 5.0:
                        t_dbg = now
                        settings.log_action("hotword", "last window: best score %.2f, needs %.2f, mic level %.2f" % (best, thr, min(rms, 1.0)), "debug")
                    t_report, best, rms = now, 0.0, 0.0
                if sc >= thr:
                    self.engine.press()      # open the real mic first so the query right after the phrase is not lost
                    stream.stop()
                    stream.close()
                    stream = None
                    self.status("heard it, listening to you")
                    self.heard(started=True)
                    time.sleep(COOLDOWN)
        except Exception as e:
            self.failed = True
            self.status("stopped: " + type(e).__name__ + " " + str(e)[:110], True)
        finally:
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass
            if self.stop_ev.is_set():
                state.update(wake="")

    def heard(self, started=False):
        """Wake word heard: run one hands-free turn, ending when the user stops talking."""
        e = self.engine
        if not started:
            e.press()
        t0 = time.monotonic()
        spoke = False
        quiet_since = None
        peak = 0.0
        time.sleep(0.4)
        while not self.stop_ev.is_set():
            time.sleep(0.1)
            now = time.monotonic()
            lvl = state.S.get("level", 0.0)
            if lvl >= SPEECH:
                spoke, quiet_since = True, None
                peak = max(peak, lvl)
            elif lvl <= max(QUIET, peak * 0.25) and spoke and quiet_since is None:
                quiet_since = now
            if spoke and quiet_since and now - quiet_since >= END_SILENCE:
                break
            if not spoke and now - t0 > NO_SPEECH:
                break
            if now - t0 > MAX_TURN:
                break
            if not e.listening:
                return
        e.release()
