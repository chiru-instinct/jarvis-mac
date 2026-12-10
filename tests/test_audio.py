import math
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from jarvis_mac import audio, settings, state  # noqa: E402

REAL_LOAD = settings.load
FRAME = audio.FRAME


def tone(level, n=audio.CHUNK):
    """A frame whose RMS is about `level`."""
    v = int(max(-32768, min(32767, level)))
    return b"".join(int(v).to_bytes(2, "little", signed=True) for _ in range(n))


QUIET = tone(20)
ROOM = tone(120)
VOICE = tone(1500)


class T(unittest.TestCase):
    def setUp(self):
        settings.load = lambda: dict(settings.DEFAULTS, echo_cancel="auto", mic_gate=True, mic_sensitivity=50)
        self.sent = []
        settings.log_action = lambda *a, **k: None

    def tearDown(self):
        settings.load = REAL_LOAD

    # ---- levels ----
    def test_rms(self):
        self.assertEqual(audio.rms(b""), 0.0)
        self.assertEqual(audio.rms(bytes(FRAME)), 0.0)
        self.assertAlmostEqual(audio.rms(VOICE), 1500, delta=1)

    def test_threshold_follows_sensitivity(self):
        low = audio.threshold(0)
        mid = audio.threshold(50)
        high = audio.threshold(100)
        self.assertGreater(low, mid)
        self.assertGreater(mid, high)
        self.assertLess(high, audio.rms(VOICE))
        self.assertGreater(low, audio.rms(ROOM))

    def test_speakers_ask_for_more_unless_echo_cancelled(self):
        self.assertGreater(audio.threshold(50, speakers=True, aec=False), audio.threshold(50))
        self.assertEqual(audio.threshold(50, speakers=True, aec=True), audio.threshold(50))

    # ---- gate ----
    def test_gate_blocks_room_noise_and_passes_voice(self):
        g = audio.Gate(50)
        for _ in range(20):
            self.assertFalse(g.feed(ROOM))
        self.assertTrue(g.feed(VOICE))

    def test_gate_hangs_over_so_words_are_not_cut(self):
        g = audio.Gate(50, hangover=5)
        self.assertTrue(g.feed(VOICE))
        for i in range(5):
            self.assertTrue(g.feed(QUIET), i)
        self.assertFalse(g.feed(QUIET))

    def test_gate_can_be_switched_off(self):
        g = audio.Gate(50, enabled=False)
        self.assertTrue(g.feed(QUIET))

    def test_gate_level_is_reported(self):
        g = audio.Gate(50)
        g.feed(VOICE)
        self.assertAlmostEqual(g.level, 1500, delta=1)

    # ---- the mic ----
    def test_quiet_frames_become_silence(self):
        got = []
        m = audio.Mic(got.append)
        m.gate = audio.Gate(50)
        m._emit(ROOM)
        self.assertEqual(got, [bytes(FRAME)])
        m._emit(VOICE)
        self.assertEqual(got[-1], VOICE)

    def test_silence_can_be_switched_off(self):
        got = []
        m = audio.Mic(got.append)
        m.gate = audio.Gate(50)
        m.silence_when_closed = False
        m._emit(ROOM)
        self.assertEqual(got, [])

    def test_level_is_reported_to_the_orb(self):
        levels = []
        m = audio.Mic(lambda d: None, levels.append)
        m.gate = audio.Gate(50)
        m._emit(VOICE)
        self.assertAlmostEqual(levels[-1], 1500, delta=1)

    def test_falls_back_to_the_plain_mic_when_echo_cancellation_fails(self):
        m = audio.Mic(lambda d: None)
        m._start_aec = lambda: (_ for _ in ()).throw(RuntimeError("no voice processing"))
        m._start_plain = lambda: (setattr(m, "backend", "plain"), True)[1]
        self.assertTrue(m.start())
        self.assertEqual(m.backend, "plain")

    def test_echo_cancellation_off_goes_straight_to_the_plain_mic(self):
        settings.load = lambda: dict(settings.DEFAULTS, echo_cancel="off")
        m = audio.Mic(lambda d: None)
        called = []
        m._start_aec = lambda: called.append("aec") or True
        m._start_plain = lambda: (setattr(m, "backend", "plain"), True)[1]
        self.assertTrue(m.start())
        self.assertEqual(called, [])
        self.assertEqual(m.backend, "plain")

    def test_no_audio_from_echo_cancellation_falls_back(self):
        m = audio.Mic(lambda d: None)
        m._aec = {"state": {"got": 0.0}}
        m.stop = lambda: None
        used = []
        m._start_plain = lambda: used.append(True) or True
        m._aec_watchdog()
        self.assertEqual(used, [True])

    def test_watchdog_leaves_a_working_engine_alone(self):
        m = audio.Mic(lambda d: None)
        m._aec = {"state": {"got": 1.0}}
        used = []
        m._start_plain = lambda: used.append(True) or True
        m._aec_watchdog()
        self.assertEqual(used, [])

    def test_playback_falls_back_without_the_engine(self):
        m = audio.Mic(lambda d: None)
        self.assertFalse(m.speak(b"\x00" * 100))
        m._aec = {"player": object(), "engine": types.SimpleNamespace(isRunning=lambda: False), "AVF": types.SimpleNamespace()}
        self.assertFalse(m.speak(b"\x00" * 100))

    def test_gate_settings_reach_the_mic(self):
        settings.load = lambda: dict(settings.DEFAULTS, echo_cancel="off", mic_gate=True, mic_sensitivity=10)
        m = audio.Mic(lambda d: None)
        m._start_plain = lambda: (setattr(m, "backend", "plain"), True)[1]
        m.start()
        self.assertAlmostEqual(m.gate.thr, audio.threshold(10), delta=0.01)
        settings.load = lambda: dict(settings.DEFAULTS, echo_cancel="off", mic_gate=False, mic_sensitivity=10)
        m2 = audio.Mic(lambda d: None)
        m2._start_plain = lambda: True
        m2.start()
        self.assertFalse(m2.gate.enabled)


if __name__ == "__main__":
    unittest.main()
