# Roadmap

## Round 1 (this release, 0.1.0)
Menu-bar app, hold-to-talk or toggle shortcut, Gemini Live voice with barge-in, DeepSeek brain with 28 Mac tools, overlay card with live steps, Settings window (keys in Keychain, permissions, voice, safety, routines, action log), window arrangement across displays, Spotlight file search, Calendar / Reminders / Notes, UI reading and clicking through Accessibility, screen look and screen watch (Gemini), instant no-AI commands, learned shortcuts, routines, ask-before-destructive with voice and click answers, hard safety blocks, background tasks, action log.

## 0.6.7
- /api/status now returns the live steps (last 12), the step counter line and the last answer, so a native card can follow a task instead of guessing. Nothing else on the endpoint changed.
- Swift shell piece 2: the card shows the phase in its title, the step list and counter as the engine works, an amber Yes/No row when a delete-style action needs your OK, the final answer even when the request outlasts one request cycle, and reads the port from ~/.jarvis-mac/settings.json.
- Still text only: the settings gear, the Talk/Live/Stop items and the arc reactor are the next pieces.

## 0.6.7
- Session context: every command now runs with the last few commands of this session and what each one acted on (app, page, video, folder). "It", "that", "the same one", "make it full screen" resolve to the newest target instead of whatever window is in front. Kept in memory, capped at 14 commands, never written to disk.
- New tool browser_video: info, play, pause, fullscreen, exit_fullscreen. It full-screens the video element (falling back to the page's own fullscreen button), so a video fills the screen instead of the browser window. The prompt says to use it for video wording and never to send a window full-screen key.
- /api/status returns the live steps (last 12), the step counter line and the last answer, so a native card can follow a task.
- Swift shell piece 2: the card shows the phase in its title, the step list and counter as the engine works, an amber Yes/No row when a delete-style action needs your OK, the final answer even when the request outlasts one request cycle, and reads the port from ~/.jarvis-mac/settings.json.
- Still text only in the shell: the settings gear, the Talk/Live/Stop items and the arc reactor are next.

## 0.6.6
- Browser control uses your own browser profile instead of the separate Jarvis profile. Settings > Browser lists the profiles each installed browser reports in its Local State (display name, folder, account, last used) and drives the one you pick; Chiranjeevi is the default name it looks for.
- Two ways to use a real profile: **copy** (default) copies the profile's cookies, saved passwords and site data into `~/.jarvis-mac/browser-profile/copy-<browser>-<profile>`, which the debug port is allowed to drive; **direct** attaches to the real data folder with `--profile-directory=<yours>`.
- Direct mode is expected to fail: Chrome 136+ and the Brave builds on it ignore `--remote-debugging-port` when the data folder is the everyday one (developer.chrome.com/blog/remote-debugging-port). Jarvis captures the browser's stderr, says exactly that on the card and in the action log, shows the one-line command to run by hand, and does not switch to another profile or report success it did not get.
- The debug port is only reported as connected when the process holding it is the profile Jarvis was told to use; a port held by anything else is refused out loud.
- Jarvis asks before quitting the browser (direct attach and the copy both need it closed) and never force-quits.
- A copy taken before 0.6.6 is unaffected: the Jarvis profile stays as the fallback option.

## 0.6.5
- The engine always listens on 127.0.0.1:8765 for a native shell on this Mac, separately from the phone server, which still follows Settings > Phone. The token is required on every call, as before, and the wrong-token lockout applies to the loopback listener too.
- The token is also written to `~/.jarvis-mac/token` with 0600 permissions, because the Swift shell cannot read the Keychain without asking for a password. The Keychain stays the long-term store.
- `swift/` starts: a native Swift menu-bar shell, built with `bash swift/build.sh` into `~/Applications/JarvisShell.app`. Piece 1 is a menu-bar item, the card, a text box, Enter sends to /api/command, reply shown. Later pieces: live steps, HUD, Talk/Live/Stop, settings gear.
- Nothing in the Python app's behaviour changed otherwise.

## 0.6.4
- The DeepSeek tool loop runs until the request is done. The old fixed budget of 14 model turns, which ended with "I took too many steps and stopped. Tell me if you want me to continue", is gone. A long task is no longer a reason to stop.
- It may only stop before the end for one of four reasons, and it says which out loud: a tool was blocked for safety, you said no to a confirmation, the same action failed twice with the same error, or it needs a fact only you have.
- Long stretches are continued instead of ended: every 40 turns it is told to keep going with the work so far, up to 240 turns and 15 minutes for one request.
- If it ends by asking whether to continue, it is told to carry on and keeps working (up to three times).
- Runaway guard: the same action returning the same result three times in a row stops it with a plain report, as do the 240-turn and 15-minute ceilings. Nothing in the safety rules changed.
- The card shows a live "Step N - M actions" line, so a long task looks alive instead of frozen.
- Card window code is untouched: no drag, no typing.

## Reverted
- 0.6.1 and 0.6.2 tried to make the card draggable (a grip that moved the window) and typeable (making the frameless window able to become key). Neither worked on the real Mac: typing never landed, and then clicking the card made it disappear. Both are reverted. 0.6.3 is the 0.6.0 code with the version number moved, so memory, background tasks and the Iron Man look are exactly as they were in 0.6.0.
- What a next attempt needs: test the window behaviour on the Mac itself before pushing, one change at a time, starting with a plain movable window and the text box, and nothing that can hide the card.

## Round 2
- Circle or point at your screen while holding the shortcut ("what is this?").
- Draw on screen: arrows and labels that point at where to click ("where do I turn on Night Shift?").
- Dictation anywhere: hold fn, speak, text lands in the focused field.
- Hotword "Jarvis" (on-device wake word).

## Done outside the rounds
- 0.4.0: Phone: iPhone chat page, live screen view, voice Shortcut recipe, Tailscale (see docs/PHONE.md).
- 0.6.0: Memory (local, searchable, editable, capped), background tasks (jobs panel, spoken results), Iron Man look (arc-reactor orb, HUD with CPU, battery and running tasks).
- 0.5.0: Browser: tabs, read, click, fill, wait through the Chrome DevTools protocol (Brave, Chrome, Edge), Settings > Browser with a one-tap launcher, AppleScript kept as the fallback.

## Round 3
- Background agents panel with several jobs and live mini previews.
- Watch and schedule: "tell me when the build is done", "every weekday at 8 summarize my calendar".
- Meeting Copilot: notes and answers during calls, saved locally.
- Spotify play-by-name through the Spotify API, "teach me" step-by-step mode, Whisper option.
