"""Child process: shows one pywebview window. Usage: python -m jarvis_mac.window overlay|settings URL"""
import sys

import webview


class Api:
    def __init__(self):
        self.w = None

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
    api = Api()
    if kind == "draw":
        try:
            sc = webview.screens[0]
            sw, sh = int(sc.width), int(sc.height)
        except Exception:
            sw, sh = 1440, 900
        w = webview.create_window("Jarvis drawing", url, x=0, y=0, width=sw, height=sh, frameless=True, on_top=True,
                                  transparent=True, easy_drag=False, focus=False, background_color="#000000")
        api.w = w

        def make_clickthrough():
            try:
                from AppKit import NSApp, NSScreen
                from PyObjCTools import AppHelper

                def fix():
                    for win in NSApp.windows():
                        win.setFrame_display_(NSScreen.mainScreen().frame(), True)
                        win.setIgnoresMouseEvents_(True)
                        win.setLevel_(1000)
                        win.setOpaque_(False)
                        win.setHasShadow_(False)
                        win.setCollectionBehavior_(1 | 16 | 256)
                AppHelper.callAfter(fix)
            except Exception:
                pass
        w.events.shown += make_clickthrough
        w.events.loaded += make_clickthrough
    elif kind == "overlay":
        w = webview.create_window("Jarvis", url, width=430, height=160, x=18, y=44, frameless=True, on_top=True,
                                  transparent=True, easy_drag=False, focus=False, js_api=api, background_color="#000000")
    else:
        w = webview.create_window("Jarvis Settings", url, width=820, height=640, min_size=(640, 480), js_api=api)
    api.w = w

    def setup():
        try:
            from AppKit import NSApplication
            from PyObjCTools import AppHelper
            AppHelper.callAfter(lambda: NSApplication.sharedApplication().setActivationPolicy_(0 if kind == "settings" else 1))
        except Exception:
            pass

    webview.start(setup)


main()
