"""Jarvis menu-bar app: menu, global shortcut (hold Ctrl+Option+Space), engine, local UI server."""
import fcntl
import os
import sys
import threading

import rumps
from pynput import keyboard

from . import settings, state, windows
from .live import Engine
from .server import Server

ICON = {"idle": "◎", "listening": "●", "thinking": "◌", "working": "◐", "speaking": "◉"}


class Combo:
    """Ctrl + Option + Space."""

    def __init__(self, on_down, on_up):
        self.down = set()
        self.active = False
        self.on_down, self.on_up = on_down, on_up

    @staticmethod
    def _k(key):
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            return "ctrl"
        if key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, getattr(keyboard.Key, "alt_gr", None)):
            return "alt"
        if key == keyboard.Key.space:
            return "space"
        return None

    def press(self, key):
        k = self._k(key)
        if not k:
            return
        self.down.add(k)
        if not self.active and self.down >= {"ctrl", "alt", "space"}:
            self.active = True
            self.on_down()

    def release(self, key):
        k = self._k(key)
        if not k:
            return
        self.down.discard(k)
        if self.active and not self.down >= {"ctrl", "alt", "space"}:
            self.active = False
            self.on_up()


class JarvisApp(rumps.App):
    def __init__(self):
        super().__init__("Jarvis", title=ICON["idle"], quit_button=None)
        self.engine = Engine()
        self.server = Server(self.engine)
        self.engine.overlay_url = self.server.page("overlay.html")
        self.status = rumps.MenuItem("Ready")
        self.talk = rumps.MenuItem("Talk (hold ⌃⌥Space)", callback=lambda _: self.engine.toggle())
        self.live = rumps.MenuItem("Live conversation", callback=self.toggle_live)
        self.menu = [self.status, None, self.talk, self.live,
                     rumps.MenuItem("Stop everything", callback=lambda _: self.engine.stop()), None,
                     rumps.MenuItem("Settings…", callback=lambda _: self.open_settings()),
                     rumps.MenuItem("Action log", callback=lambda _: os.system(f'open -R "{settings.ACTION_LOG}" 2>/dev/null || open "{settings.DIR}"')),
                     None, rumps.MenuItem("Quit Jarvis", callback=self.quit)]
        self.timer = rumps.Timer(self.tick, 0.4)
        self.timer.start()
        state.update(needs_setup=not (settings.get_key("gemini") and settings.get_key("deepseek")))
        self.combo = Combo(self.hotkey_down, self.hotkey_up)
        self.listener = keyboard.Listener(on_press=self.combo.press, on_release=self.combo.release)
        self.listener.daemon = True
        self.listener.start()
        if state.get()["needs_setup"]:
            threading.Timer(1.0, self.open_settings).start()

    def open_settings(self):
        windows.open_settings(self.server.page("settings.html"))

    def hotkey_down(self):
        if state.get()["needs_setup"]:
            self.open_settings()
            return
        if settings.load()["shortcut_mode"] == "toggle":
            self.engine.toggle()
        else:
            self.engine.press()

    def hotkey_up(self):
        if settings.load()["shortcut_mode"] == "hold":
            self.engine.release()

    def toggle_live(self, item):
        item.state = not item.state
        self.engine.set_live(bool(item.state))

    def tick(self, _):
        s = state.get()
        self.title = ICON.get(s["phase"], ICON["idle"])
        self.status.title = ("Setup needed: open Settings" if s["needs_setup"] else
                             s["error"][:60] if s["error"] else
                             {"idle": "Ready", "listening": "Listening…", "thinking": "Thinking…", "working": "Working…",
                              "speaking": "Speaking…"}[s["phase"]])
        self.live.state = bool(s["live"])

    def quit(self, _):
        self.engine.stop()
        windows.close_all()
        rumps.quit_application()


def main():
    os.makedirs(settings.DIR, exist_ok=True)
    lock = open(os.path.join(settings.DIR, "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("Jarvis is already running (look for ◎ in the menu bar).")
        sys.exit(0)
    JarvisApp().run()
