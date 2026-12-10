# Jarvis for Mac

Your whole Mac, one sentence away. A menu-bar voice assistant: hold **⌃ ⌥ Space**, say what you need, let go.

- **Voice:** Gemini Live, realtime, interruptible.
- **Brain and hands:** DeepSeek plans and runs the actions (apps, windows, files, calendar, music, browser, typing, clicking).
- **Interface:** a small dark card under the menu bar with a live orb, your words, the steps, and answers. Same idea as [atticus-mac](https://github.com/SaarthurR/atticus-mac).

Inspired by **atticus-mac** by SaarthurR (MIT). This is a from-scratch Python app. No code is copied; the product ideas (menu-bar app, hold-to-talk shortcut, window arrangement, learned shortcuts, routines, ask-before-destructive, hard safety blocks) are credited to it.

> Status: version 0.1.0, first working core. It was written without a Mac to test on, so expect small bugs on first run. See [docs/ROADMAP.md](docs/ROADMAP.md) for what is done and what comes next.

## Install (macOS 13 or later, including macOS 27)

Atticus needs macOS 26. Jarvis does not. Your macOS 27 is fine.

```
git clone https://github.com/chiru-instinct/jarvis-mac
cd jarvis-mac
bash build.sh
```

`build.sh` makes a private Python environment, installs the packages, runs the safety tests and builds `~/Applications/Jarvis.app`, then opens it. Run it again after every `git pull`. Add `--login` to start Jarvis at login.

You need Python 3.10 or newer (`brew install python` if the script asks).

## First run

1. A Settings window opens. Paste your **Gemini key** (free, aistudio.google.com/apikey) and your **DeepSeek key** (platform.deepseek.com). They are saved in the Mac Keychain, never in a file.
2. Click through the permissions on the same page and switch Jarvis on in each: Microphone, Accessibility, Input Monitoring, Screen Recording, and Automation (macOS asks the first time an app is controlled).
   If permissions do not stick, also add the Python inside `jarvis-mac/.venv/bin/` to Accessibility and Input Monitoring, or run `bash run.sh` from Terminal and allow Terminal instead.
3. Look for the **◎** icon in the menu bar. If you cannot see it (a crowded menu bar or the notch can hide it), open Settings any time with **⌃ ⌥ ,** (Ctrl+Option+comma), the ⚙ button on the Jarvis card, or by opening Jarvis.app again. Hold **⌃ ⌥ Space**, talk, let go.

## Just ask

| You say | Jarvis |
|---|---|
| "Spotify on the left, Chrome on the right." | Moves and sizes the windows. Learns it so next time it runs with no AI. |
| "Open Notes." "Quit Slack." "What's 16 times 5?" | Instant, no AI. |
| "Find my notes about the Tokyo trip." | Searches your files with Spotlight. |
| "What's wrong with this code?" | Looks at your screen and answers. |
| "Add dentist tomorrow at 4." | Adds it to Calendar. Moving or deleting asks first. |
| "Click the Send button." | Reads the app's UI and clicks it. |
| "When I say focus mode, close Slack and open my to-do list." | Saves a routine. Say "focus mode" later. |
| "Watch my screen." | Streams the screen to Gemini until you say stop. |

Menu bar: Talk, Live conversation (hands-free, mic stays open), Stop everything, Settings, Action log.

## Hands-free
Turn on **Hands-free "Hey Jarvis"** in Settings > General, allow the microphone, wait a few seconds (first time it downloads a small model), then say "Hey Jarvis, what's on my calendar?" Details and privacy are in Safety below.

## Safety

- **Always blocked, cannot be turned off:** sudo, disk erase, shutdown or reboot, deleting your home folder, Documents, Desktop, Downloads, Library or any system folder, curl-into-a-shell, keychain dumps. This is checked on shell commands and inside AppleScript `do shell script`.
- **Asks first, only for deletes:** removing files (rm, Trash), deleting a calendar event, emptying the Trash, throwing away git changes, uninstalling, and overwriting an existing file. Everything else (AppleScript, moving, calendar edits, typing, clicking) just runs. A card appears, Jarvis asks out loud, and you say yes or no, or click.
- **Action log:** every command is written to `~/.jarvis-mac/actions.log`, blocked ones marked.
- **Screen privacy:** the screen is never captured in the background. One frame (a downscaled JPEG, longest side 1600 pixels) is sent to Gemini only when you ask something about your screen. Continuous watching (1 frame per second, 1280 pixels) is off by default and needs the **Allow continuous screen watching** switch in Settings > Safety. While anything is captured, the Jarvis card shows a 👁 line. Stop everything, the ✕ button and ending the session turn watching off. Screenshots are deleted from disk right after use.
- **Hands-free "Hey Jarvis" (off by default).** Turn it on in Settings > General. When on, Jarvis keeps the microphone open and a small on-device model (openWakeWord, running locally with ONNX) listens for the phrase. Nothing is recorded, saved or sent anywhere until it hears "Hey Jarvis". After that the normal turn starts, mic audio goes to Gemini like with the shortcut, and the turn ends when you stop talking. Costs: a little CPU all the time (a few percent of one core on Apple silicon) and the orange microphone dot stays on in the menu bar while it listens. Mic is released while Jarvis is working or talking. The only network use is a one-time download of the model files from the openWakeWord GitHub releases the first time you turn it on. If it does not hear you, raise **Hey Jarvis sensitivity** in Settings > General (default 0.70). Settings > Action log shows live scores under "hotword", and the menu bar shows its status line. The phrase is "Hey Jarvis" (the pretrained model), not just "Jarvis". The pretrained model files are licensed CC BY-NC-SA 4.0: fine for personal use.
- **No telemetry.** Voice goes to Gemini only while you hold the shortcut or Live conversation is on. Task text and tool results go to DeepSeek. Nothing else leaves your Mac (the wake word above runs fully on the Mac).
- Screen reading goes through Gemini, because DeepSeek cannot see images.

## How it works

```
mic -> Gemini Live (voice) -> do_task("arrange windows...") -> DeepSeek tool loop -> macos.py tools -> safety.py -> your Mac
```

- `jarvis_mac/live.py` Gemini Live session, audio, hold-to-talk.
- `jarvis_mac/brain.py` DeepSeek tool loop, instant commands, learned shortcuts, routines.
- `jarvis_mac/macos.py` the Mac tools (windows, files, calendar, UI clicking, ...).
- `jarvis_mac/safety.py` hard blocks and ask-first rules (unit tested in `tests/`).
- `jarvis_mac/ui/` the overlay and settings pages. `jarvis_mac/app.py` the menu-bar app.

License: MIT. Credit to [atticus-mac](https://github.com/SaarthurR/atticus-mac) (MIT) for the product design.
