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
Make the Shortcut:
1. Shortcuts app > **+** (new shortcut). Name it **Jarvis**.
2. Add **Record Audio**. Set Start Recording: **Immediately**. Finish Recording: **On Tap** (or After Pause if your iOS offers it). Quality: Normal.
3. Add **Get Contents of URL**. URL: `http://100.x.x.x:8765/api/voice?format=text` (the address from Settings > Phone > Shortcut address, with `/api/voice?format=text` on the end). Tap Show More:
   - Method: **POST**
   - Headers: add one. Key `X-Token`, Value: your token (paste it from Settings > Phone > Copy token).
   - Request Body: **File**, and choose the **Recorded Audio** variable.
4. Add **Speak Text** and give it **Contents of URL**. (Or **Show Result**.)
5. The first run asks to allow the Shortcut to reach that address. Tap **Always Allow**.
6. Test it: run the Shortcut, say "what time is it", tap to finish. Your phone should speak the answer.

Make "Jarvis" start it (Vocal Shortcut):
1. iPhone **Settings > Accessibility > Vocal Shortcuts** (in the Speech section). Tap **Set Up Vocal Shortcuts** (or **Add Action**), Continue.
2. Choose **Shortcuts**, pick **Jarvis**.
3. Phrase: type **Jarvis** and say it three times when asked.
4. Say "Jarvis" to the phone, then give your command and tap the screen if the recording is set to On Tap. Vocal Shortcuts may need the phone awake or unlocked. If "Jarvis" misfires, use a two-word phrase like "Hey Jarvis". Other triggers: Action button, Back Tap, or the Home Screen icon.

Answers longer than about 25 seconds: the Shortcut speaks "Still working on it" and the full result shows in the phone page Chat tab. Deleting things always asks first. From the Shortcut, the question appears on the phone page and on the Mac card.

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
- Voice recordings are converted on the Mac, sent to Gemini only to turn them into text, and deleted right away. Nothing is stored. The words then go to DeepSeek like any other command.
- A command from the phone works with whatever Finder window is in front on the Mac.
