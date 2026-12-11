# Panel probe

Not part of the app. One file that answers the question that made versions 0.6.1 and 0.6.2 fail on a real Mac: can a frameless borderless panel become the key window, take typing, and drag itself?

## Run it

Needs the Xcode Command Line Tools (`xcode-select --install`), which give you `swiftc`.

```sh
cd jarvis-mac
git pull
swiftc -O probe/PanelProbe.swift -o /tmp/panelprobe && /tmp/panelprobe
```

That is the whole build. One file, plain top-level code, so no Xcode project and no `-parse-as-library` flag. If you see `error: 'main' attribute cannot be used in a module that contains top-level code`, your checkout is the first, broken version: `git pull` again.

A small dark panel appears with a text box.

1. Click the box and type a few letters.
2. Drag the dark area around the box to move the panel.
3. Press `Cmd+N` to switch it to a nonactivating panel, then type again.
4. Press `Esc` (or `Ctrl+C` in the Terminal) to finish.

It prints a result block either way, and reports on its own after 3 minutes.

## What to send back

Everything from `=== PROBE RESULT ===` to the `SUMMARY:` line. The lines that decide the next step are:

- `canBecomeKey honoured (panel was key)`
- `text field got a field editor`
- `typing landed in the field`
- `drag moved the panel`
- `nonactivating style`
- the `SUMMARY:` line

Nothing is recorded, nothing is sent anywhere, and the probe touches no Jarvis settings, keys or files.
