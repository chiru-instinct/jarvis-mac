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
THRESHOLD = 0.5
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

    def _idle(self) -> bool:
        e = self.engine
        return state.get()["phase"] == "idle" and not e.listening and not e.live and not state.get().get("needs_setup")

    def _loop(self):
        try:
            import sounddevice as sd
            model = self.factory()
        except Exception as e:
            self.failed = True
            state.update(error="Hey Jarvis could not start: " + str(e)[:120] + ". Turn it off in Settings, or check your internet for the one-time model download.")
            return
        stream = None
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
                        stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME)
                        stream.start()
                        model.reset()
                    except Exception as e:
                        stream = None
                        state.update(error="Hey Jarvis cannot use the microphone: " + str(e)[:100])
                        time.sleep(5)
                        continue
                data, _ = stream.read(FRAME)
                pred = model.predict(np.ascontiguousarray(data[:, 0]))
                if score_of(pred) >= THRESHOLD:
                    stream.stop()
                    stream.close()
                    stream = None
                    self.heard()
                    time.sleep(COOLDOWN)
        except Exception as e:
            state.update(error="Hey Jarvis stopped: " + str(e)[:120])
        finally:
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass

    def heard(self):
        """Wake word heard: run one hands-free turn, ending when the user stops talking."""
        e = self.engine
        e.press()
        t0 = time.monotonic()
        spoke = False
        quiet_since = None
        time.sleep(0.4)
        while not self.stop_ev.is_set():
            time.sleep(0.1)
            now = time.monotonic()
            lvl = state.S.get("level", 0.0)
            if lvl >= SPEECH:
                spoke, quiet_since = True, None
            elif lvl <= QUIET and spoke and quiet_since is None:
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
