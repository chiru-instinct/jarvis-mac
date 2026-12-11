"""Jarvis menu-bar app: menu, global shortcut (hold Ctrl+Option+Space), engine, local UI server."""
import fcntl
import os
import re
import subprocess
import sys
import threading
import time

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
        from .remote import Remote
        self.remote = Remote(self.engine)
        self.engine.remote = self.remote
        self.engine.open_settings = self.open_settings_threadsafe
        self.status = rumps.MenuItem("Ready")
        self.talk = rumps.MenuItem("Talk (hold ⌃⌥Space)", callback=lambda _: self.engine.toggle())
        self.live = rumps.MenuItem("Live conversation", callback=self.toggle_live)
        self.menu = [self.status, None, self.talk, self.live,
                     rumps.MenuItem("Stop everything", callback=lambda _: self.engine.stop()), None,
                     rumps.MenuItem("Settings…  (⌃⌥,)", callback=lambda _: self.open_settings()),
                     rumps.MenuItem("Tasks and memory…", callback=lambda _: self.open_settings("#tasks")),
                     rumps.MenuItem("Show the card", callback=lambda _: self.engine.show_card()),
                     rumps.MenuItem("Hide the card", callback=lambda _: self.engine.hide_card()),
                     rumps.MenuItem("Action log", callback=lambda _: os.system(f'open -R "{settings.ACTION_LOG}" 2>/dev/null || open "{settings.DIR}"')),
                     None, rumps.MenuItem("Quit Jarvis", callback=self.quit)]
        self.ticks = 0
        self.hud_at = 0.0
        self.timer = rumps.Timer(self.tick, 0.4)
        self.timer.start()
        state.update(needs_setup=not (settings.get_key("gemini") and settings.get_key("deepseek")))
        self.combo = Combo(self.hotkey_down, self.hotkey_up, self.open_settings)
        self.listener = keyboard.Listener(on_press=self.combo.press, on_release=self.combo.release)
        self.listener.daemon = True
        self.listener.start()
        if state.get()["needs_setup"]:
            threading.Timer(1.0, self.open_settings).start()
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

    def open_settings(self, page: str = ""):
        windows.open_settings(self.server.page("settings.html") + (page or ""))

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
        self.ticks += 1
        self.hud_tick()
        if self.ticks % 10 == 1:
            try:
                self.remote.sync()
            except Exception as e:
                state.update(error="Phone link: " + str(e)[:100])
        s = state.get()
        glyph = ICON.get(s["phase"], "")
        self.title = glyph if self.has_icon else ("◎" + glyph)
        self.status.title = ("Setup needed: open Settings" if s["needs_setup"] else
                             s["error"][:60] if s["error"] else
                             {"idle": "Ready", "listening": "Listening…", "thinking": "Thinking…", "working": "Working…",
                              "speaking": "Speaking…"}[s["phase"]])
        self.live.state = bool(s["live"])
        running = int(s.get("jobs") or 0)
        if running:
            self.status.title += f" · {running} task{'s' if running != 1 else ''}"

    # ----- HUD (arc-reactor card): CPU and battery, only while something is happening -----
    def hud_tick(self):
        if not settings.load().get("hud", True):
            return
        s = state.get()
        busy = s["phase"] != "idle" or int(s.get("jobs") or 0) > 0
        now = time.time()
        if not busy or now - self.hud_at < 2.0:
            return
        self.hud_at = now
        state.update(cpu=self.cpu(), battery=self.battery())

    @staticmethod
    def cpu() -> int:
        """Percent busy across all cores, from ps. Cheap enough every couple of seconds."""
        try:
            out = subprocess.run(["/bin/ps", "-A", "-o", "%cpu="], capture_output=True, text=True, timeout=4).stdout
            total = sum(float(x) for x in out.split() if x)
            cores = os.cpu_count() or 1
            return max(0, min(100, int(round(total / cores))))
        except Exception:
            return 0

    @staticmethod
    def battery() -> dict:
        try:
            out = subprocess.run(["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, timeout=4).stdout
            pct = re.search(r"(\d{1,3})%", out)
            return {"pct": int(pct.group(1)) if pct else -1,
                    "charging": ("charging" in out.lower()) or ("AC Power" in out)}
        except Exception:
            return {"pct": -1, "charging": False}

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
