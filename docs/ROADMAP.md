# Roadmap

## Round 1 (this release, 0.1.0)
Menu-bar app, hold-to-talk or toggle shortcut, Gemini Live voice with barge-in, DeepSeek brain with 28 Mac tools, overlay card with live steps, Settings window (keys in Keychain, permissions, voice, safety, routines, action log), window arrangement across displays, Spotlight file search, Calendar / Reminders / Notes, UI reading and clicking through Accessibility, screen look and screen watch (Gemini), instant no-AI commands, learned shortcuts, routines, ask-before-destructive with voice and click answers, hard safety blocks, background tasks, action log.

## Round 2
- Circle or point at your screen while holding the shortcut ("what is this?").
- Draw on screen: arrows and labels that point at where to click ("where do I turn on Night Shift?").
- Dictation anywhere: hold fn, speak, text lands in the focused field.
- Hotword "Jarvis" (on-device wake word).

## Done outside the rounds
- 0.4.0: Phone: iPhone chat page, live screen view, voice Shortcut recipe, Tailscale (see docs/PHONE.md).
- 0.6.2: The card cannot disappear under your hands. One rule decides whether it may hide (idle, nothing pending, nobody typing, and no click or keystroke for 25 s), a click cancels any pending hide, losing focus no longer arms a short one, Settings > General has "Keep the card on screen", the menu has Show the card / Hide the card, and card hide/show events are written to ~/.jarvis-mac/card.log.
- 0.6.1: The card moves: drag it by the grip or its title. The text box takes the keyboard (a frameless pywebview window cannot become key unless focus is true, which is why typing did nothing), typed turns no longer hand focus back to your other app, and the card stays up while you type.
- 0.6.0: Memory (local, searchable, editable, capped), background tasks (jobs panel, spoken results), Iron Man look (arc-reactor orb, HUD with CPU, battery and running tasks).
- 0.5.0: Browser: tabs, read, click, fill, wait through the Chrome DevTools protocol (Brave, Chrome, Edge), Settings > Browser with a one-tap launcher, AppleScript kept as the fallback.

## Round 3
- Background agents panel with several jobs and live mini previews.
- Watch and schedule: "tell me when the build is done", "every weekday at 8 summarize my calendar".
- Meeting Copilot: notes and answers during calls, saved locally.
- Spotify play-by-name through the Spotify API, "teach me" step-by-step mode, Whisper option.
