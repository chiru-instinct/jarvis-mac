# Jarvis Shell (native, in pieces)

The native Swift menu-bar shell for Jarvis. It replaces only the UI: the Python app keeps the tools, Gemini Live, the DeepSeek loop, memory, background tasks, safety rules and the phone page, and this shell talks to it on `127.0.0.1:8765`.

**Piece 1:** menu-bar item, the card, a text box, Enter sends a request, the reply shows in the card.

**Piece 2, this one:** the card follows the engine while it works (the phase in the title, the live step list and the step counter), shows a Yes/No row when a delete-style action needs your OK, shows the final answer even when the request runs longer than one request cycle, and reads the port from `~/.jarvis-mac/settings.json` instead of assuming 8765.

## What it needs

- The Xcode Command Line Tools (`xcode-select --install`), which give you `swiftc`.
- The Python Jarvis app built and started once, because the shell reads its token from `~/.jarvis-mac/token` (written by Jarvis, owner-only) and sends requests to the engine that Jarvis runs.

## Build and run

```sh
cd jarvis-mac
git pull
bash build.sh          # the Python app, once, so ~/.jarvis-mac/token exists and the engine is running
bash swift/build.sh    # the shell
```

`swift/build.sh` compiles `swift/JarvisShell.swift` into `~/Applications/JarvisShell.app` and opens it.

## What you should see

- A `◎` in the menu bar. Click it for **Open card** and **Quit Jarvis Shell**.
- The card: a dark panel under the menu bar. Click the text box and type; Enter sends.
- While it works the card says `Working…`, the title shows the phase (`Jarvis · working`), and the step list under it grows as the engine runs tools.
- If an action needs your OK (trash, delete, overwrite), an amber line appears with **Yes, do it** and **No**. Answer there or on the Jarvis card of the Python app; either one releases the engine.
- Drag the dark area to move the card. `✕` or Esc hides it. The menu bar item brings it back.
- If the engine is not running, the card says it is not answering on `127.0.0.1:8765`.

## Limits of piece 1

- No settings gear, no Talk/Live/Stop menu items yet, no arc reactor yet: those are the next pieces.
- The card does not resize itself as the step list grows; it has room for four steps and the counter.
- Voice still runs through the Python app; the shell is text only for now.
