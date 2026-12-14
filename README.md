# Jarvis for Mac

Your whole Mac, one sentence away. A menu-bar voice assistant: hold **⌃ ⌥ Space**, say what you need, let go.

- **Voice:** Gemini Live, realtime, interruptible.
- **Brain and hands:** DeepSeek plans and runs the actions (apps, windows, files, calendar, music, browser, typing, clicking).
- **Interface:** a small dark card under the menu bar with a live orb, your words, the steps, and answers. Same idea as [atticus-mac](https://github.com/SaarthurR/atticus-mac).

Inspired by **atticus-mac** by SaarthurR (MIT). This is a from-scratch Python app. No code is copied; the product ideas (menu-bar app, hold-to-talk shortcut, window arrangement, learned shortcuts, routines, ask-before-destructive, hard safety blocks) are credited to it.

> Status: version 0.6.8. It was written without a Mac to test on, so expect small bugs on first run. See [docs/ROADMAP.md](docs/ROADMAP.md) for what is done and what comes next.
>
> 0.6.4: the task loop no longer stops because a task took many steps. It keeps working until the request is done, and only stops early for a real reason (a safety block, you saying no, the same action failing twice, or a fact only you have). The card shows a running step count while it works.
>
> 0.6.6: browser control now drives your own profile (Chiranjeevi) instead of the separate Jarvis profile: a one-tap copy of it, since Chrome and Brave 136+ refuse the debug port on the everyday folder. When it cannot attach, it says exactly why instead of pretending or switching profiles.
>
> 0.6.8: one downloadable app. `bash package/make_dmg.sh` builds Jarvis.app with the Python engine frozen inside it (no Python needed on the other Mac) and wraps it in a DMG with an Applications shortcut and a first-launch note. Unsigned, so the first launch is right-click > Open once; Apple Silicon, macOS 13+.
>
> 0.6.7: Jarvis now remembers the session. It keeps the last commands and what each one acted on (app, page, video), so "make it full screen" after opening a video means the video, not the browser window. A new `browser_video` tool full-screens, pauses or plays the video itself. The status endpoint also carries what the native card draws (phase, live steps, step counter, the last answer), and the Swift shell in `swift/` gets piece 2: live steps, a Yes/No row for a delete, and the port read from settings.
>
> 0.6.5: the engine now always listens on 127.0.0.1:8765 as well as the Tailscale address (token still required), and writes its token to `~/.jarvis-mac/token` with owner-only permissions, so a native Swift shell can talk to it. `swift/` holds that shell, in pieces; piece 1 is a menu-bar item and the card with a text box. The Python app is unchanged otherwise.
>
> 0.6.1 and 0.6.2 tried to make the card draggable and its text box typeable. Neither worked on the real Mac, so those are reverted: the card is the 0.6.0 card, unchanged. It still cannot be dragged and the text box still does not take the keyboard.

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
| "Remember I prefer Brave." / "What do you remember about my printer?" | Saves it to local memory, or searches it. Settings > Memory shows and clears everything. |
| "Research standing desks and tell me when you are done." | Runs it in the background and speaks the result when it finishes. Settings > Tasks shows the jobs. |
| "Open Hacker News and click the top story." | Reads the page, then clicks it in your browser (Settings > Browser). |

Menu bar: Talk, Live conversation (hands-free, mic stays open), Stop everything, Settings, Action log.

## Memory
Jarvis keeps a small memory on your Mac, so you stop repeating yourself: preferences and facts you told it ("remember I prefer Brave"), plus a one-line record of what you asked and what happened. Ask "what do you remember about my printer" and it searches that.

It is one file, `~/.jarvis-mac/memory.json`, capped at 400 entries (old task records are dropped first), never sent anywhere except in the prompt for the task at hand. Settings > Memory lists everything, with Delete on each row, a box to add a fact by hand, and Clear memory. Turn off **Remember finished requests** if you only want the things you explicitly tell it.

## Background tasks
Say "research standing desks and tell me when you are done" and it keeps going while you work: the card shows how many tasks are running, Jarvis speaks the result when it finishes, and Settings > Tasks lists running and finished jobs with what they found. Ask "what did the desk research find" and it reads it back.

## The look
The card is an arc reactor: rings that turn while it thinks, a core that brightens with your voice, and a HUD strip with CPU, battery and running tasks while Jarvis works. Settings > General > Iron Man HUD turns the strip off.

## Voice and what it hears
Hold-to-talk is the default: the microphone opens while you hold **⌃ ⌥ Space** and closes when you let go, so nothing is streamed the rest of the time. Live conversation is the mode that listens continuously, and it stays off until you turn it on.

Jarvis should not hear your Mac:
- **Echo cancellation.** It uses macOS voice processing, so sound coming out of your speakers is removed from the microphone signal. If that does not start, it falls back to the plain microphone within a few seconds and notes it in the action log.
- **Voice gate.** Anything quieter than your sensitivity level is sent as silence, so music, videos and room noise are not heard as speech. Settings > Voice > Sensitivity: lower it if Jarvis still reacts to background sound, raise it if it misses quiet speech.
- **Live conversation** stops sending mic frames while Jarvis is speaking, so it cannot answer itself.
- **Headphones are still the cleanest fix**, especially with music playing. Settings > Voice > Headphones is on Detect; set it to Headphones when you are wearing them, and the mic keeps listening while Jarvis talks so you can interrupt.

## Phone (iPhone control and screen view)
Off by default. In Settings > Phone you can let your iPhone talk to Jarvis over your own Tailscale network: a chat page you add to your Home Screen, a live view of the Mac screen, and an iOS Shortcut (Dictate Text, then the text goes to the Mac) so you can say "Jarvis" and give a voice command. Full step-by-step setup: [docs/PHONE.md](docs/PHONE.md). Needs a secret token (shown only in the Mac Settings), listens on your Tailscale address only, and applies the same safety blocks and delete confirmations. No cloud relay.

## Browser (Brave, Chrome, Edge)
Off by default. In Settings > Browser, turn on **Let Jarvis control the browser** and tap **Open browser for Jarvis**. Jarvis then works the browser over the Chrome DevTools protocol, the same protocol the MCP browser servers use, built into the app so there is no Node or npx to install. Tools: `browser_tabs`, `browser_open`, `browser_switch`, `browser_close_tab`, `browser_nav` (back, forward, reload), `browser_read` (page text plus a numbered list of links, buttons and fields), `browser_click`, `browser_fill`, `browser_wait`, `browser_eval`.

**It uses your own profile, so it works where you are already signed in.** Settings > Browser lists the profiles each installed browser knows about (read from the browser's own profile list), and Jarvis works on the one you pick, Chiranjeevi by default.

One catch, and it is the browser's, not Jarvis's: **Chrome 136 and later, and the Brave builds based on it, ignore `--remote-debugging-port` when the data folder is your everyday one** (see [the Chrome announcement](https://developer.chrome.com/blog/remote-debugging-port)). That is deliberate, to stop debug sessions from reading your cookies, and no Jarvis setting can change it. So there are two ways to point Jarvis at your profile:

- **Drive a copy of it (recommended).** One tap copies your profile (cookies, saved passwords, site sessions; not extensions or history) into a folder Jarvis owns, and the debug port is allowed there. Tap **Copy my profile** with the browser quit, then **Open browser for Jarvis**. Make the copy again whenever you sign in to something new. Delete it any time; your real profile is never written to.
- **Attach to the real profile.** Jarvis quits the browser (after asking) and reopens it with the debug port on your real data folder. Expect the browser to refuse, and Jarvis to say so plainly on the card and in the action log, with the exact command to run by hand. It never silently falls back to a different profile.

The separate **Jarvis profile** is still there if you want a clean profile with its own logins.

The debug port listens on 127.0.0.1 only. While it is on, any program on this Mac that can read the port can drive that browser profile, so turn it off when you are not using it. That is why the separate profile is the default: it holds only the logins you choose to give it. If the browser is not connected, reading a page falls back to AppleScript (`browser_js`, `page_text`), which needs View > Developer > Allow JavaScript from Apple Events in Brave or Chrome.

## Safety

- **Always blocked, cannot be turned off:** sudo, disk erase, shutdown or reboot, deleting your home folder, Documents, Desktop, Downloads, Library or any system folder, curl-into-a-shell, keychain dumps. This is checked on shell commands and inside AppleScript `do shell script`.
- **Asks first, only for deletes:** removing files (rm, Trash), deleting a calendar event, emptying the Trash, throwing away git changes, uninstalling, and overwriting an existing file. Everything else (AppleScript, moving, calendar edits, typing, clicking) just runs. A card appears, Jarvis asks out loud, and you say yes or no, or click.
- **Action log:** every command is written to `~/.jarvis-mac/actions.log`, blocked ones marked.
- **Screen privacy:** the screen is never captured in the background. One frame (a downscaled JPEG, longest side 1600 pixels) is sent to Gemini only when you ask something about your screen. Continuous watching (1 frame per second, 1280 pixels) is off by default and needs the **Allow continuous screen watching** switch in Settings > Safety. While anything is captured, the Jarvis card shows a 👁 line. Stop everything, the ✕ button and ending the session turn watching off. Screenshots are deleted from disk right after use.
- **No telemetry.** Voice goes to Gemini only while you hold the shortcut or Live conversation is on. Task text and tool results go to DeepSeek. Nothing else leaves your Mac, unless you turn on Phone, which only serves your own phone over Tailscale.
- Screen reading goes through Gemini, because DeepSeek cannot see images.

## How it works

```
mic -> Gemini Live (voice) -> do_task("arrange windows...") -> DeepSeek tool loop -> macos.py tools -> safety.py -> your Mac
```

- `jarvis_mac/live.py` Gemini Live session, audio, hold-to-talk.
- `jarvis_mac/brain.py` DeepSeek tool loop, instant commands, learned shortcuts, routines.
- `jarvis_mac/macos.py` the Mac tools (windows, files, calendar, UI clicking, ...).
- `jarvis_mac/browser.py` browser tools over the Chrome DevTools protocol (tabs, read, click, fill, wait).
- `jarvis_mac/safety.py` hard blocks and ask-first rules (unit tested in `tests/`).
- `jarvis_mac/ui/` the overlay and settings pages. `jarvis_mac/app.py` the menu-bar app.

License: MIT. Credit to [atticus-mac](https://github.com/SaarthurR/atticus-mac) (MIT) for the product design.
