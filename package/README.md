# Packaging Jarvis as one app and a DMG

Two scripts, both run on a Mac:

```sh
bash package/build_app.sh     # -> build/Jarvis.app   (shell + the whole Python engine inside)
bash package/make_dmg.sh      # -> build/Jarvis-<version>.dmg
```

`make_dmg.sh` calls `build_app.sh` if the app is not built yet, so in practice you run one command:

```sh
bash package/make_dmg.sh
```

It prints the DMG path, its size and its SHA-256 at the end.

## What is inside Jarvis.app

```
Jarvis.app/Contents/MacOS/Jarvis              the Swift shell: menu bar item and the card
Jarvis.app/Contents/Resources/engine/         the Python engine, frozen by PyInstaller with its
                                              interpreter and every dependency (Gemini Live, the
                                              DeepSeek loop, all the Mac tools, memory, tasks)
Jarvis.app/Contents/Resources/AppIcon.icns
Jarvis.app/Contents/Info.plist                LSUIElement, usage strings, localhost allowed
```

The shell starts the engine itself on launch (only if nothing is already answering on 127.0.0.1) and stops it on quit. Nothing needs to be installed on the Mac that runs it: no Python, no Homebrew, no terminal.

## The honest part: it is unsigned

There is no Apple Developer ID here, so the app cannot be notarized. What that means:

- It **is** ad-hoc signed (`codesign -s -`), which Apple Silicon requires for any binary to run at all.
- Ad-hoc signing does **not** satisfy Gatekeeper for a downloaded app. macOS will say *"Apple could not verify Jarvis is free of malware"* the first time, because the download carries a quarantine flag and there is no certificate behind it.
- The way through, with no terminal: right-click Jarvis in Applications, choose **Open**, then **Open** again. Once. After that it double-clicks like any app.
- If macOS does not offer Open, the fallback is one line in Terminal:
  `xattr -dr com.apple.quarantine /Applications/Jarvis.app`
- The DMG carries `Read me first.txt` saying exactly this, so the person receiving it is not guessing.

To remove the warning properly you need a paid Apple Developer Program membership (99 USD/year): sign with a Developer ID Application certificate, then `xcrun notarytool submit` and `xcrun stapler staple`. The scripts here would only need their signing step replaced.

## Apple Silicon, or universal

By default this builds for the architecture of the build Mac: on an M-series Mac, Apple Silicon (arm64), macOS 13 or later. That is what the DMG says.

A universal build needs two things, both on the build Mac:

1. a universal2 `python3` (the python.org universal2 installer), so the frozen engine contains both slices;
2. the shell compiled twice and joined:
   `swiftc -target arm64-apple-macos13 ... -o Jarvis-arm64` and `swiftc -target x86_64-apple-macos13 ... -o Jarvis-x86`, then `lipo -create -output Jarvis Jarvis-arm64 Jarvis-x86`.

The PyInstaller output also has to be universal (`--target-arch universal2` with a universal2 Python). It is doable but it is a second build to test; until then the DMG is Apple Silicon only and says so.

## First run, from a stranger's side

1. Download the DMG, open it, drag **Jarvis** to Applications.
2. Right-click **Jarvis** in Applications, choose **Open**, then **Open** again (the unsigned-app step, once).
3. A small icon appears in the menu bar; there is no Dock icon and no window.
4. Settings opens on first run. Paste a Gemini API key and a DeepSeek API key. They go into the macOS Keychain, per user, never into a file.
5. macOS asks for Microphone, Accessibility, Screen Recording and Automation as they are first needed, each with a plain reason in the prompt.
6. Click the menu bar icon, **Open card**, and type or hold Control-Option-Space and talk.

## What each person still has to supply

- Their own Gemini key (aistudio.google.com/apikey) and DeepSeek key (platform.deepseek.com). The app has no key of its own and no account.
- Their own macOS permissions, granted once.

Nothing is uploaded anywhere except to Gemini and DeepSeek when they are used. There is no telemetry, no analytics, no update check.

## Files here

- `build_app.sh` — freezes the engine, compiles the shell, assembles and signs the app.
- `make_dmg.sh` — stages the app with an Applications shortcut and the read-me, then makes the DMG.
- `engine_main.py` — the frozen engine's entry point. It also handles `--window` so a packaged app can still open the card and Settings windows without a `python` on the machine.
- `readme-first.txt` — the text that ships inside the DMG.
