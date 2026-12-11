"""Child process: shows one pywebview window. Usage: python -m jarvis_mac.window overlay|settings URL [app-to-give-back]"""
import atexit
import os
import subprocess
import sys
import threading
import time

import webview


def _card_log(msg: str):
    """One line per card event in ~/.jarvis-mac/card.log, so a card that vanishes can say why."""
    try:
        d = os.path.join(os.path.expanduser("~"), ".jarvis-mac")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "card.log"), "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


class Api:
    """Small bridge the page uses for the things a web page cannot do: take the keyboard, move the window."""

    def __init__(self):
        self.w = None
        self.touched = False  # the user clicked or typed in the card

    # ----- keyboard -----
    def grab(self):
        """Let the card take the keyboard (pywebview only allows a key window when focus is true)."""
        self.touched = True
        try:
            native = self.w.native
            native.focus = True  # pywebview cocoa: canBecomeKeyWindow returns self.focus
            from AppKit import NSApplication
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            native.makeKeyAndOrderFront_(None)
        except Exception as e:
            _card_log("grab failed: " + str(e)[:140])
        return True

    # ----- moving the card -----
    def drag_start(self):
        try:
            return [int(self.w.x), int(self.w.y)]
        except Exception:
            return [0, 0]

    def drag_to(self, x, y):
        try:
            self.w.move(int(x), int(y))
        except Exception:
            pass
        return True

    # ----- layout -----
    def resize(self, h):
        try:
            self.w.resize(430, int(max(90, min(h, 700))))
        except Exception:
            pass

    def close(self):
        try:
            self.w.destroy()
        except Exception:
            pass


def main():
    kind, url = sys.argv[1], sys.argv[2]
    give_back = sys.argv[3] if len(sys.argv) > 3 else ""
    api = Api()
    if kind == "overlay":
        w = webview.create_window("Jarvis", url, width=430, height=160, x=18, y=44, frameless=True, on_top=True,
                                  transparent=True, easy_drag=False, focus=False, js_api=api, background_color="#000000")
    else:
        w = webview.create_window("Jarvis Settings", url, width=820, height=640, min_size=(640, 480), js_api=api)
    api.w = w

    def setup():
        try:
            from AppKit import NSApplication
            from PyObjCTools import AppHelper
            AppHelper.callAfter(lambda: NSApplication.sharedApplication().setActivationPolicy_(1 if kind == "overlay" else 0))
        except Exception:
            pass

    if give_back:
        def back():
            time.sleep(1.3)
            if api.touched:  # he is using the card: leave the keyboard with him
                return
            try:
                if w.native and w.native.isKeyWindow():
                    return
            except Exception:
                pass
            subprocess.run(["osascript", "-e", f'tell application "{give_back}" to activate'], capture_output=True)
        threading.Thread(target=back, daemon=True).start()

    _card_log("card start kind=%s" % kind)
    atexit.register(lambda: _card_log("card exit kind=%s" % kind))
    webview.start(setup)


main()
