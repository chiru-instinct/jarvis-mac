Jarvis - read me first
======================

1. Drag Jarvis to the Applications folder.

2. Open Applications, then RIGHT-CLICK Jarvis and choose Open, then Open again.

   Why: Jarvis is not signed with a paid Apple Developer certificate, so macOS
   says "Apple could not verify Jarvis is free of malware". That warning is about
   the missing certificate, not about the app. Right-click > Open tells macOS you
   mean it, and it only has to be done once. Double-clicking will not work the
   first time; after this one time it will.

   If macOS refuses to offer Open, open Terminal and paste this one line, then
   try again:

     xattr -dr com.apple.quarantine /Applications/Jarvis.app

3. Jarvis appears as an icon in the menu bar. There is no Dock icon and no window
   to find: it is a menu bar app.

4. On first run it opens Settings. Paste two keys:
     - a Google Gemini API key (aistudio.google.com/apikey)
     - a DeepSeek API key (platform.deepseek.com)
   Keys are stored in your macOS Keychain, never in a file, and never sent
   anywhere except to Gemini and DeepSeek when Jarvis uses them.

5. macOS will ask for permissions the first time Jarvis needs them, and each one
   has a plain reason:
     - Microphone: to hear you talk.
     - Accessibility: to click and type in other apps when you ask.
     - Screen Recording: only for "what is on my screen" and screen watch, which
       is off unless you turn it on.
     - Automation / Apple Events: to control Finder, Calendar and your browser.
   Nothing is recorded and nothing is uploaded; there is no telemetry.

6. Click the menu bar icon, then "Open card", and type or hold the shortcut to
   talk. The shortcut is Control-Option-Space.

Two icons in the menu bar are normal, and both come from Jarvis.app:

  - the one with a status word next to it (Ready, Working...) is the engine: it
    has Settings, Talk, Live, the action log and Quit.
  - the one reading "J" with a small circle is the card: click it, then Open
    card, to type a request.

Quitting the card quits the whole app.

Requirements: an Apple Silicon Mac on macOS 13 or later. This build is for
Apple Silicon only unless the person who built it says otherwise.
