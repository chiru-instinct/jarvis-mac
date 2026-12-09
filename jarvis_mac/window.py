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

    webview.start(setup)


main()
