"""Microphone input for Jarvis.

Two things keep Jarvis from hearing the Mac's own speakers:
- Echo cancellation: macOS voice processing (AVAudioEngine with voice processing on) removes the sound coming out of
  your speakers from the microphone signal. It is used when it starts cleanly; if it does not, Jarvis falls back to the
  plain microphone within a few seconds.
- A voice-activity gate: frames quieter than a threshold become silence, so music, videos and room noise are not sent to
  Gemini as if you were talking. The threshold follows Settings > Voice > Sensitivity.

Nothing here ever blocks the voice loop: the gate and the fallback run on their own threads.
"""
import ctypes
import math
import threading
import time

import numpy as np

from . import settings, state

IN_RATE, CHUNK = 16000, 1024
FRAME = CHUNK * 2                    # bytes of one int16 mono frame
SILENT = bytes(FRAME)


def rms(data: bytes) -> float:
    """Root-mean-square level of an int16 mono frame (0-32768)."""
    if not data:
        return 0.0
    a = np.frombuffer(data, dtype=np.int16).astype(np.float32)
    if not a.size:
        return 0.0
    return float(math.sqrt(float(np.mean(a * a))))


def threshold(sensitivity: int = 50, speakers: bool = False, aec: bool = False) -> float:
    """Level a frame must reach to count as your voice. 0 = only a clear, close voice; 100 = anything.
    On speakers without echo cancellation Jarvis asks for a clearer voice, because the speakers are feeding the mic."""
    s = max(0, min(100, int(sensitivity or 0)))
    thr = 40.0 * (30.0 ** (1.0 - s / 100.0))      # 1200 at 0, 219 at 50, 40 at 100
    if speakers and not aec:
        thr *= 2.5      # no echo cancellation and open speakers: ask for a voice that stands out from the speakers
    return thr


class Gate:
    """Opens on a loud enough frame and stays open a moment after the voice stops, so words are not cut."""

    def __init__(self, sensitivity: int = 50, speakers: bool = False, aec: bool = False, hangover: int = 12, enabled: bool = True):
        self.hangover = max(0, int(hangover))
        self.enabled = bool(enabled)
        self.level = 0.0
        self.open = False
        self._left = 0
        self.set(sensitivity, speakers, aec)

    def set(self, sensitivity: int = 50, speakers: bool = False, aec: bool = False):
        self.sensitivity, self.speakers, self.aec = sensitivity, speakers, aec
        self.thr = threshold(sensitivity, speakers, aec)

    def feed(self, data: bytes) -> bool:
        self.level = rms(data)
        if not self.enabled:
            self.open = True
            return True
        if self.level >= self.thr:
            self._left = self.hangover + 1   # this frame plus hangover more
        elif self._left > 0:
            self._left -= 1
        self.open = self.level >= self.thr or self._left > 0
        return self.open


class Mic:
    """Microphone. start() returns True when a microphone is running. Frames reach on_frame as 16 kHz mono int16."""

    def __init__(self, on_frame, on_level=None, speakers: bool = False):
        self.on_frame = on_frame
        self.on_level = on_level
        self.speakers = speakers
        self.gate = Gate(50, speakers, aec=False)
        self.backend = "off"
        self.silence_when_closed = True
        self._plain = None
        self._aec = None
        self._lock = threading.Lock()
        self._frames_seen = 0

    # ----- lifecycle -----
    def start(self) -> bool:
        cfg = settings.load()
        mode = str(cfg.get("echo_cancel") or "auto").lower()
        self.gate = Gate(cfg.get("mic_sensitivity", 50), self.speakers, aec=(mode != "off"), enabled=bool(cfg.get("mic_gate", True)))
        if mode != "off":
            try:
                if self._start_aec():
                    return True
            except Exception as e:
                settings.log_action("mic", "Mac echo cancellation unavailable, using the plain microphone: " + str(e)[:160], "fallback")
        return self._start_plain()

    def stop(self):
        aec, self._aec = self._aec, None
        if aec:
            try:
                aec["node"].removeTapOnBus_(0)
            except Exception:
                pass
            try:
                aec["engine"].stop()
            except Exception:
                pass
        plain, self._plain = self._plain, None
        if plain:
            try:
                plain.stop()
                plain.close()
            except Exception:
                pass
        self.backend = "off"

    # ----- plain microphone (PortAudio through sounddevice) -----
    def _start_plain(self) -> bool:
        import sounddevice as sd
        def cb(indata, frames, t, status):
            self._emit(bytes(indata))
        try:
            self._plain = sd.RawInputStream(samplerate=IN_RATE, channels=1, dtype="int16", blocksize=CHUNK, callback=cb)
            self._plain.start()
            self.backend = "plain"
            return True
        except Exception as e:
            self._plain = None
            self.backend = "off"
            state.update(error="Microphone failed: " + str(e)[:150] + ". Allow Microphone for Jarvis in System Settings > Privacy & Security.")
            return False

    # ----- macOS echo cancellation -----
    def _start_aec(self) -> bool:
        import AVFoundation as AVF
        engine = AVF.AVAudioEngine.alloc().init()
        node = engine.inputNode()
        ok, err = node.setVoiceProcessingEnabled_error_(True, None)
        if not ok:
            raise RuntimeError(str(err or "voice processing refused"))
        fmt = node.outputFormatForBus_(0)
        if fmt is None or fmt.sampleRate() <= 0:
            raise RuntimeError("no microphone format")
        target = AVF.AVAudioFormat.alloc().initWithCommonFormat_sampleRate_channels_interleaved_(3, float(IN_RATE), 1, True)
        if target is None:
            raise RuntimeError("cannot describe a 16 kHz mono format")
        conv = AVF.AVAudioConverter.alloc().initFromFormat_toFormat_(fmt, target)
        if conv is None:
            raise RuntimeError("cannot convert %s to 16 kHz mono" % fmt)
        st = {"buf": bytearray(), "got": 0.0}
        mic = self

        def tap(buf, when):
            try:
                out = AVF.AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(target, IN_RATE)
                if out is None:
                    return
                done = {"v": False}

                def supply(_n, _status):
                    if done["v"]:
                        return (1, None)          # NoDataNow
                    done["v"] = True
                    return (0, buf)               # HaveData

                conv.convertToBuffer_error_withInputFromBlock_(out, None, supply)
                n = int(out.frameLength())
                if n <= 0:
                    return
                raw = bytes(ctypes.string_at(out.int16ChannelData()[0], n * 2))
            except Exception:
                return
            with mic._lock:
                st["buf"] += raw
                st["got"] = time.monotonic()
                while len(st["buf"]) >= FRAME:
                    frame = bytes(st["buf"][:FRAME])
                    del st["buf"][:FRAME]
                    mic._emit(frame)

        # Jarvis's own voice plays through this same engine, because voice processing needs the audio it is cancelling
        # to be the audio it is playing. Without that the echo canceller has nothing to subtract.
        player = AVF.AVAudioPlayerNode.alloc().init()
        play_fmt = AVF.AVAudioFormat.alloc().initWithCommonFormat_sampleRate_channels_interleaved_(3, 24000.0, 1, True)
        engine.attachNode_(player)
        engine.connect_to_format_(player, engine.mainMixerNode(), play_fmt)

        # nil format: the tap must use the node own format; the converter above turns it into 16 kHz mono.
        node.installTapOnBus_bufferSize_format_block_(0, CHUNK, None, tap)
        engine.prepare()
        ok, err = engine.startAndReturnError_(None)
        if not ok:
            try:
                node.removeTapOnBus_(0)
            except Exception:
                pass
            raise RuntimeError(str(err or "engine did not start"))
        player.play()
        self._aec = {"engine": engine, "node": node, "conv": conv, "target": target, "state": st,
                     "player": player, "play_fmt": play_fmt, "AVF": AVF}
        self.backend = "aec"
        threading.Timer(3.0, self._aec_watchdog).start()
        return True

    def _aec_watchdog(self):
        """No audio from the echo-cancelled path? Switch to the plain microphone so the mic is never dead."""
        aec = self._aec
        if not aec or aec["state"]["got"]:
            return
        settings.log_action("mic", "Mac echo cancellation gave no audio, using the plain microphone", "fallback")
        self.stop()
        self._start_plain()

    # ----- playback (through the echo-cancelling engine when it is running) -----
    def speak(self, data: bytes) -> bool:
        """Play 24 kHz mono int16 PCM. False means the caller should use its own output instead."""
        aec = self._aec
        if not aec or not aec.get("player"):
            return False
        try:
            n = len(data) // 2
            if n <= 0:
                return False
            if not aec["engine"].isRunning():
                return False
            AVF = aec["AVF"]
            buf = AVF.AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(aec["play_fmt"], n)
            if buf is None:
                return False
            ctypes.memmove(buf.int16ChannelData()[0], data, n * 2)
            buf.setFrameLength_(n)
            aec["player"].scheduleBuffer_completionHandler_(buf, None)
            return True
        except Exception:
            return False

    # ----- one frame -----
    def _emit(self, frame: bytes):
        self._frames_seen += 1
        try:
            loud = self.gate.feed(frame)
        except Exception:
            loud = True
        if self.on_level:
            try:
                self.on_level(self.gate.level)
            except Exception:
                pass
        if loud:
            self.on_frame(frame)
        elif self.silence_when_closed:
            self.on_frame(bytes(len(frame)))
