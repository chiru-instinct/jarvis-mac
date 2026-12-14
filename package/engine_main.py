"""Entry point for the packaged Jarvis engine (PyInstaller).

One binary serves two jobs, because a packaged app has no python on the machine to start a second one:

  JarvisEngine                     -> the engine: menu bar, Gemini Live, the DeepSeek loop, tools
  JarvisEngine --window overlay URL -> one pywebview window (the card or Settings), as a child process

Run from a checkout this file is not used: `python -m jarvis_mac` and `python -m jarvis_mac.window` do the
same two things.
"""
import sys


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--window":
        kind = sys.argv[2] if len(sys.argv) > 2 else "overlay"
        url = sys.argv[3] if len(sys.argv) > 3 else ""
        sys.argv = [sys.argv[0], kind, url]
        from jarvis_mac import window
        window.main()
        return
    from jarvis_mac.app import main as app_main
    app_main()


if __name__ == "__main__":
    main()
