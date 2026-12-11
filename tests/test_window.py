"""The card has to be draggable and the text box has to take the keyboard.

These are static checks on the pieces that make that work, so a later edit cannot
quietly remove the drag handle or the focus handling without a test going red.
"""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


class T(unittest.TestCase):
    def test_card_has_a_drag_handle(self):
        html = read("jarvis_mac", "ui", "overlay.html")
        self.assertIn('id="grip"', html)
        self.assertIn("drag_start", html)
        self.assertIn("drag_to", html)
        self.assertIn("pointerdown", html)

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
        self.assertIn('d == "typing"', read("jarvis_mac", "server.py"))

    def test_enter_sends_through_the_same_loop(self):
        html = read("jarvis_mac", "ui", "overlay.html")
        self.assertIn("api('/say',{text:t})", html)
        srv = read("jarvis_mac", "server.py")
        self.assertIn('if path == "/say":', srv)
        self.assertIn("e.say(", srv)


if __name__ == "__main__":
    unittest.main()
