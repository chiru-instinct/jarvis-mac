# Roadmap

## Round 1 (this release, 0.1.0)
Menu-bar app, hold-to-talk or toggle shortcut, Gemini Live voice with barge-in, DeepSeek brain with 28 Mac tools, overlay card with live steps, Settings window (keys in Keychain, permissions, voice, safety, routines, action log), window arrangement across displays, Spotlight file search, Calendar / Reminders / Notes, UI reading and clicking through Accessibility, screen look and screen watch (Gemini), instant no-AI commands, learned shortcuts, routines, ask-before-destructive with voice and click answers, hard safety blocks, background tasks, action log.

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
