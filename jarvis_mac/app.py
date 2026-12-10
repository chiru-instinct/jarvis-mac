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

ICON = {"idle": "", "listening": " ●", "thinking": " ◌", "working": " ◐", "speaking": " ◉"}
SIGNAL = os.path.join(settings.DIR, "open-settings")


def make_menubar_icon() -> str:
    """A small template image (black ring and dot, macOS tints it) so the icon shows in any menu bar."""
    path = os.path.join(settings.DIR, "menubar.png")
    try:
        from PIL import Image, ImageDraw
        S = 72
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse((6, 6, S - 7, S - 7), outline=(0, 0, 0, 255), width=7)
        d.ellipse((24, 24, S - 25, S - 25), fill=(0, 0, 0, 255))
        im.save(path)
        return path
    except Exception:
        return ""


class Combo:
    """Ctrl + Option + Space."""

    def __init__(self, on_down, on_up, on_settings=None):
        self.down = set()
        self.active = False
        self.on_down, self.on_up, self.on_settings = on_down, on_up, on_settings

    @staticmethod
    def _k(key):
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            return "ctrl"
        if key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, getattr(keyboard.Key, "alt_gr", None)):
            return "alt"
        if key == keyboard.Key.space:
            return "space"
        if getattr(key, "vk", None) == 43 or getattr(key, "char", None) in (",", "≤", "<"):
            return "comma"
        return None

    def press(self, key):
        k = self._k(key)
        if not k:
            return
        self.down.add(k)
        if k == "comma" and self.down >= {"ctrl", "alt", "comma"} and self.on_settings:
            self.on_settings()
            return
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
        icon = make_menubar_icon()
        super().__init__("Jarvis", title=None if icon else "◎", icon=icon or None, template=True if icon else None, quit_button=None)
        self.has_icon = bool(icon)
        self.engine = Engine()
        self.server = Server(self.engine)
        self.engine.overlay_url = self.server.page("overlay.html")
        self.engine.open_settings = self.open_settings_threadsafe
        self.status = rumps.MenuItem("Ready")
        self.talk = rumps.MenuItem("Talk (hold ⌃⌥Space)", callback=lambda _: self.engine.toggle())
        self.live = rumps.MenuItem("Live conversation", callback=self.toggle_live)
        self.wake_item = rumps.MenuItem("Hey Jarvis: off")
        self.menu = [self.status, None, self.talk, self.live, self.wake_item,
                     rumps.MenuItem("Stop everything", callback=lambda _: self.engine.stop()), None,
                     rumps.MenuItem("Settings…  (⌃⌥,)", callback=lambda _: self.open_settings()),
                     rumps.MenuItem("Action log", callback=lambda _: os.system(f'open -R "{settings.ACTION_LOG}" 2>/dev/null || open "{settings.DIR}"')),
                     None, rumps.MenuItem("Quit Jarvis", callback=self.quit)]
        self.timer = rumps.Timer(self.tick, 0.4)
        self.timer.start()
        state.update(needs_setup=not (settings.get_key("gemini") and settings.get_key("deepseek")))
        self.combo = Combo(self.hotkey_down, self.hotkey_up, self.open_settings)
        self.listener = keyboard.Listener(on_press=self.combo.press, on_release=self.combo.release)
        self.listener.daemon = True
        self.listener.start()
        if state.get()["needs_setup"]:
            threading.Timer(1.0, self.open_settings).start()
        self.wake = None
        self.ticks = 0
        threading.Thread(target=self.watch_signal, daemon=True).start()
        self.install_reopen()

    def open_settings_threadsafe(self):
        self.open_settings()

    def watch_signal(self):
        """A second launch (Terminal, or the app opened again) drops a file; open Settings when it appears."""
        import time
        while True:
            time.sleep(0.5)
            if os.path.exists(SIGNAL):
                try:
                    os.remove(SIGNAL)
                except OSError:
                    pass
                self.open_settings()

    def install_reopen(self):
        """Opening Jarvis.app again (Finder, Spotlight, Dock) opens Settings."""
        try:
            import objc
            from rumps import rumps as _r
            app = self

            def reopen(this, sender, has_windows):
                app.open_settings()
                return True
            sel = objc.selector(reopen, selector=b"applicationShouldHandleReopen:hasVisibleWindows:", signature=b"c@:@c")
            objc.classAddMethods(_r.NSApp, [sel])
        except Exception as e:
            print("reopen hook not installed:", e)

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

    def sync_hotword(self):
        want = bool(settings.load().get("hotword"))
        if want and state.get()["needs_setup"]:
            state.update(wake="waiting: add your API keys in Settings first")
            return
        if want:
            if self.wake is None:
                from . import wake
                self.wake = wake.Watcher(self.engine)
            self.wake.start()
        elif self.wake is not None:
            self.wake.stop()
            self.wake.failed = False
            state.update(wake="")

    def tick(self, _):
        self.ticks += 1
        if self.ticks % 6 == 1:
            try:
                self.sync_hotword()
            except Exception as e:
                state.update(error="Hey Jarvis: " + str(e)[:100])
        s = state.get()
        glyph = ICON.get(s["phase"], "")
        self.title = glyph if self.has_icon else ("◎" + glyph)
        self.status.title = ("Setup needed: open Settings" if s["needs_setup"] else
                             s["error"][:60] if s["error"] else
                             {"idle": "Ready", "listening": "Listening…", "thinking": "Thinking…", "working": "Working…",
                              "speaking": "Speaking…"}[s["phase"]])
        self.live.state = bool(s["live"])
        self.wake_item.title = "Hey Jarvis: " + (s.get("wake") or ("starting…" if settings.load().get("hotword") else "off (Settings > General)"))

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
        open(SIGNAL, "w").close()   # the running Jarvis opens Settings
        print("Jarvis is already running. Opening its Settings. Look for the ◎ icon in the menu bar, or press Ctrl+Option+comma.")
        sys.exit(0)
    JarvisApp().run()
