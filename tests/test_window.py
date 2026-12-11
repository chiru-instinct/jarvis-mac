"""The card has to be draggable, typeable, and it must never disappear under his hands.

The hide rule is tested for real; the drag handle, the keyboard and the menu items are
checked in the source so a later edit cannot quietly remove them.
"""
import os
import sys
import threading
import time
import types
import unittest

# live.py imports sounddevice at module level; the tests only need the hide logic.
sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))

from jarvis_mac import live as livemod  # noqa: E402
from jarvis_mac import state, windows  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


class Fake(livemod.Engine):
    """Engine with the networking and the audio left out: only the hide decision is real."""

    def __init__(self, touched=0.0):
        self.live = False
        self.listening = False
        self.pending = None
        self.card_touch = touched
        self.hide_timer = None


class ShouldHide(unittest.TestCase):
    def test_quiet_idle_card_may_go(self):
        self.assertTrue(windows.should_hide(keep=False, live=False, listening=False, phase="idle",
                                            pending=None, card_busy=False, touched_at=time.time() - 100))

    def test_never_touched_may_go(self):
        self.assertTrue(windows.should_hide(keep=False, live=False, listening=False, phase="idle",
                                            pending=None, card_busy=False, touched_at=0.0))

    def test_a_click_holds_it(self):
        self.assertFalse(windows.should_hide(keep=False, live=False, listening=False, phase="idle",
                                             pending=None, card_busy=False, touched_at=time.time()))

    def test_typing_holds_it(self):
        self.assertFalse(windows.should_hide(keep=False, live=False, listening=False, phase="idle",
                                             pending=None, card_busy=True, touched_at=time.time() - 100))

    def test_keep_switch_holds_it(self):
        self.assertFalse(windows.should_hide(keep=True, live=False, listening=False, phase="idle",
                                             pending=None, card_busy=False, touched_at=time.time() - 100))

    def test_work_in_progress_holds_it(self):
        for kw in ({"live": True}, {"listening": True}, {"pending": {"id": "x"}}, {"phase": "thinking"}):
            args = dict(keep=False, live=False, listening=False, phase="idle", pending=None,
                        card_busy=False, touched_at=time.time() - 100)
            args.update(kw)
            self.assertFalse(windows.should_hide(**args), kw)


class HideTimer(unittest.TestCase):
    def setUp(self):
        self.hidden = []
        self._hide = windows.hide_overlay
        self._load = livemod.settings.load
        windows.hide_overlay = lambda: self.hidden.append(1)
        state.update(phase="idle", card_busy=False)

    def tearDown(self):
        windows.hide_overlay = self._hide
        livemod.settings.load = self._load
        state.update(phase="idle", card_busy=False)

    def test_clicked_card_is_not_hidden(self):
        f = Fake(touched=time.time())
        f._maybe_hide()
        self.assertEqual(self.hidden, [])
        self.assertIsNotNone(f.hide_timer)      # looks again once he has been quiet
        f.hide_timer.cancel()

    def test_quiet_card_is_hidden(self):
        Fake(touched=time.time() - 100)._maybe_hide()
        self.assertEqual(self.hidden, [1])

    def test_typing_card_is_not_hidden(self):
        state.update(card_busy=True)
        Fake(touched=time.time() - 100)._maybe_hide()
        self.assertEqual(self.hidden, [])

    def test_keep_switch_stops_the_timer(self):
        livemod.settings.load = lambda: {"keep_card": True}
        f = Fake(touched=time.time() - 100)
        f._hide_later(7)
        self.assertIsNone(f.hide_timer)
        f._maybe_hide()
        self.assertEqual(self.hidden, [])

    def test_losing_focus_does_not_hide_soon(self):
        f = Fake(touched=time.time())
        f.hold(False)
        self.assertIsNotNone(f.hide_timer)
        self.assertGreaterEqual(f.hide_timer.interval, 6)   # a blur used to arm a 4 s hide
        f.hide_timer.cancel()

    def test_touch_cancels_a_pending_hide(self):
        f = Fake(touched=0.0)
        f.hide_timer = threading.Timer(60, lambda: None)
        f.hide_timer.start()
        f.touch()
        self.assertIsNone(f.hide_timer)
        self.assertGreater(f.card_touch, time.time() - 2)


class Card(unittest.TestCase):
    def test_card_has_a_drag_handle(self):
        html = read("jarvis_mac", "ui", "overlay.html")
        self.assertIn('id="grip"', html)
        self.assertIn("drag_start", html)
        self.assertIn("drag_to", html)
        self.assertIn("pointerdown", html)

    def test_a_click_tells_the_app_he_is_using_it(self):
        html = read("jarvis_mac", "ui", "overlay.html")
        self.assertIn("do:'touch'", html)
        self.assertNotIn("window.addEventListener('blur'", html)   # spurious blurs blurred the box
        self.assertIn('d == "touch"', read("jarvis_mac", "server.py"))
        self.assertIn("card_busy=on", read("jarvis_mac", "server.py"))

    def test_card_can_take_the_keyboard(self):
        w = read("jarvis_mac", "window.py")
        self.assertIn("native.focus = True", w)  # pywebview: canBecomeKeyWindow returns self.focus
        self.assertIn("makeKeyAndOrderFront_", w)
        self.assertIn("def grab", w)

    def test_focus_goes_back_only_when_untouched(self):
        w = read("jarvis_mac", "window.py")
        self.assertIn("if api.touched:", w)
        self.assertIn("isKeyWindow", w)

    def test_typed_turn_keeps_the_keyboard(self):
        live = read("jarvis_mac", "live.py")
        self.assertIn("self._show(restore=False)", live)
        self.assertIn("def hold(", live)

    def test_menu_can_show_and_hide_the_card(self):
        app = read("jarvis_mac", "app.py")
        self.assertIn("Show the card", app)
        self.assertIn("Hide the card", app)
        self.assertIn("def show_card", read("jarvis_mac", "live.py"))

    def test_keep_card_switch_exists(self):
        self.assertIn('"keep_card"', read("jarvis_mac", "settings.py"))
        self.assertIn('id="keep_card"', read("jarvis_mac", "ui", "settings.html"))

    def test_enter_sends_through_the_same_loop(self):
        html = read("jarvis_mac", "ui", "overlay.html")
        self.assertIn("api('/say',{text:t})", html)
        srv = read("jarvis_mac", "server.py")
        self.assertIn('if path == "/say":', srv)
        self.assertIn("e.say(", srv)

    def test_hides_are_logged(self):
        self.assertIn("card.log", read("jarvis_mac", "live.py"))
        self.assertIn("card.log", read("jarvis_mac", "window.py"))


if __name__ == "__main__":
    unittest.main()
