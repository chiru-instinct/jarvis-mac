# Jarvis on your iPhone

Control Jarvis from your iPhone and look at your Mac's screen from anywhere. It is **off by default**, runs over your own private [Tailscale](https://tailscale.com) network, and has no cloud relay or account of ours. Your phone talks straight to your Mac.

**Not tested on a real Mac and iPhone yet.** The server, auth, voice and screen endpoints and the phone page are unit tested with fakes only. iOS menu names may differ a little on your version.

## 1. Tailscale (one time, 5 minutes)
1. Install **Tailscale** on the Mac (tailscale.com/download or the Mac App Store) and on the iPhone (App Store). Sign in to the **same account** on both. Keep it connected.
2. On the Mac, open Jarvis > Settings > **Phone**. Turn on **Allow my iPhone to connect**. The status should say "On. Listening on 100.x.x.x:8765 (Tailscale)". If it says Tailscale is not running, open Tailscale on the Mac and sign in.
3. Keep the Mac awake and logged in when you want to reach it. (System Settings > Battery or Energy: prevent sleep when the display is off, or use a charger and "Wake for network access".)

## 2. The phone page (chat plus live screen)
1. On the Mac, in Settings > Phone, tap **Copy address**. Send it to your iPhone yourself (AirDrop, or Notes sync). It contains your secret token, so do not post it in chat or email.
2. Open it in Safari on the iPhone. The page saves the token on the phone and removes it from the address bar. If it asks for a token instead, tap **Copy token** on the Mac and paste it into the page.
3. Share button > **Add to Home Screen**. Now Jarvis is an app icon.
4. Chat tab: type a command (tap the keyboard mic to dictate). Jarvis runs it on the Mac and replies. If it needs your OK for a delete, a Yes/No box appears here (or on the Mac card).
5. Screen tab: your Mac screen refreshes about every 1.5 seconds. Zoom, Pause, and Stop Jarvis are below it. View only. The Jarvis card on the Mac shows 👁 while the phone is looking. You can turn screen view off in Settings > Phone.

## 3. "Jarvis" by voice (iOS Shortcut plus Vocal Shortcut, iOS 18 or later)
**Recommended: the iPhone turns your speech into text, and only the text goes to the Mac.** No audio is sent, and Gemini is not used for transcription, so there is no transcription quota to hit.

Make the Shortcut:
1. Shortcuts app > **+** (new shortcut). Name it **Jarvis**.
2. Add **Dictate Text**. Tap Show More: Language = yours, **Stop Listening: After Pause** (or On Tap).
3. Add **Get Contents of URL**.
   - URL: `http://100.x.x.x:8765/api/command?format=text` (use the "Shortcut address" from Settings > Phone, then add `/api/command?format=text`).
   - Tap **Show More**. Method: **POST**.
   - Headers: **Add new header**. Key `X-Token`, Text = your token (Settings > Phone > **Copy token** on the Mac, paste it here).
   - Request Body: **JSON**. **Add new field**, type **Text**, Key `text`, Value: tap the value box and pick the **Dictated Text** variable.
4. Add **Speak Text** and give it **Contents of URL**. (Or **Show Result**, or both.)
5. The first run asks to allow the Shortcut to reach that address. Tap **Always Allow**.
6. Test: run the Shortcut, say "make a new folder called Test", pause. The phone speaks the answer, and the Mac does it.

What the server accepts at `/api/command` (all need the `X-Token` header): a JSON body `{"text": "open Notes"}`, or a plain-text body, or `text=...` form data, or `?text=...` in the address. Add `?format=text` to get the answer back as plain text for Speak Text. Without it you get JSON: `{"status": "done", "said": "...", "id": "..."}`; status is `done`, `error`, `working` (still running, see the Chat tab) or `needs_ok` (waiting for your Yes on the phone page or the Mac).

Make "Jarvis" start it (Vocal Shortcut):
1. iPhone **Settings > Accessibility > Vocal Shortcuts** (in the Speech section). Tap **Set Up Vocal Shortcuts** (or **Add Action**), Continue.
2. Choose **Shortcuts**, pick **Jarvis**.
3. Phrase: type **Jarvis** and say it three times when asked.
4. Say "Jarvis", then say your command and pause. Vocal Shortcuts may need the phone awake or unlocked. If "Jarvis" misfires, use a two-word phrase like "Hey Jarvis". Other triggers: Action button, Back Tap, or the Home Screen icon.

Answers longer than about 25 seconds: the Shortcut speaks "Still working on it" and the full result shows in the phone page Chat tab. Deleting things always asks first. From the Shortcut, the question appears on the phone page and on the Mac card.

### Optional: send the recording instead (`/api/voice`)
If you prefer to send audio and let the Mac transcribe it with Gemini: replace Dictate Text with **Record Audio** (Start Recording: Immediately, Finish: On Tap), and in Get Contents of URL use `http://100.x.x.x:8765/api/voice?format=text`, Request Body **File** = **Recorded Audio**. This uses Gemini's speech-to-text, which has its own quota. The model is set in Settings > Phone > **Voice transcription model** (default gemini-3.5-flash-lite). On a 429 quota error Jarvis waits, retries once, then falls back to gemini-2.5-flash-lite and gemini-2.5-flash, and the error names the model. If you still see quota errors, check your key in Google AI Studio (usage, and whether the project is on the free tier or has billing), or use Dictate Text above.

## 4. Optional: full remote control with Screen Sharing (VNC)
The Jarvis screen view is view-only. To actually click and type on the Mac from the iPhone:
1. Mac: System Settings > General > Sharing > turn on **Screen Sharing**. Allow only your user.
2. iPhone: install a VNC app (for example **Screens** or **RealVNC Viewer** from the App Store).
3. Connect to `vnc://100.x.x.x` (your Mac's Tailscale address) and log in with your Mac username and password. This works only over Tailscale. Do not expose port 5900 to the internet.

## Safety notes
- The token is a long random secret in your Mac Keychain. Anyone who has it can give Jarvis commands, so treat it like a password. Settings > Phone > **Make a new token** replaces it.
- The server listens only on your Tailscale address (or 127.0.0.1 if Tailscale is off). "Tailscale and same Wi-Fi" also opens it on your home network, without encryption on that network. Leave it on "Tailscale only".
- Eight wrong tokens from one address lock that address out for 2 minutes. Every phone command is written to the Action log.
- Hard blocks (sudo, disk erase, shutdown, deleting home or system folders, curl into shell) and delete confirmations apply to phone commands exactly as on the Mac.
- With Dictate Text (recommended) only the words leave your phone, and they go to your Mac. If you use the optional recording route, the recording is converted on the Mac, sent to Gemini only to turn it into text, and deleted right away. The words then go to DeepSeek like any other command.
- A command from the phone works with whatever Finder window is in front on the Mac.
