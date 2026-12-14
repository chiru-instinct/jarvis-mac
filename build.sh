#!/bin/bash
# One command: bash build.sh   Makes a virtual environment, installs the dependencies and builds ~/Applications/Jarvis.app.
# Run it again after every `git pull`. Add --login to start Jarvis when you log in.
set -e; cd "$(dirname "$0")"; REPO="$(pwd)"
[ "$(uname)" = "Darwin" ] || { echo "Jarvis is a Mac app."; exit 1; }
MAJOR=$(sw_vers -productVersion | cut -d. -f1)
[ "$MAJOR" -ge 13 ] || { echo "Jarvis needs macOS 13 or later (you have $(sw_vers -productVersion))."; exit 1; }
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v $c >/dev/null 2>&1 && $c -c 'import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)' 2>/dev/null; then PY=$c; break; fi
done
if [ -z "$PY" ]; then
  echo "Needs Python 3.10 or newer. Install it with:  brew install python   (or from python.org) then run bash build.sh again."; exit 1
fi
echo "Using $($PY --version)"
[ -d .venv ] || $PY -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python -m unittest tests.test_safety tests.test_browser tests.test_audio tests.test_memory tests.test_jobs tests.test_dispatch tests.test_loop tests.test_session tests.test_package >/dev/null 2>&1 && echo "Safety tests pass." || { echo "Safety tests failed, stopping."; exit 1; }

APP="$HOME/Applications/Jarvis.app"
mkdir -p "$HOME/Applications"; pkill -f "jarvis_mac" 2>/dev/null || true
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/MacOS/Jarvis" <<S
#!/bin/bash
cd "$REPO"
exec "$REPO/.venv/bin/python" -m jarvis_mac
S
chmod +x "$APP/Contents/MacOS/Jarvis"
cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.jarvis.mac</string>
<key>CFBundleName</key><string>Jarvis</string>
<key>CFBundleExecutable</key><string>Jarvis</string>
<key>CFBundleVersion</key><string>$(cat VERSION)</string>
<key>CFBundleShortVersionString</key><string>$(cat VERSION)</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>LSUIElement</key><true/>
<key>NSMicrophoneUsageDescription</key><string>Jarvis listens when you hold its shortcut or turn on Live conversation.</string>
<key>NSAppleEventsUsageDescription</key><string>Jarvis controls apps like Finder, Calendar and Chrome when you ask it to.</string>
<key>NSCalendarsFullAccessUsageDescription</key><string>Jarvis reads and adds calendar events you ask for, and asks before changing or deleting any.</string>
<key>NSRemindersFullAccessUsageDescription</key><string>Jarvis adds reminders you ask for.</string>
</dict></plist>
P
# icon
[ -f docs/icon.png ] || .venv/bin/python make_icon.py docs/icon.png 2>/dev/null || true
if [ -f docs/icon.png ]; then
  I=$(mktemp -d)/AppIcon.iconset; mkdir -p "$I"
  for s in 16 32 64 128 256 512; do
    sips -z $s $s docs/icon.png --out "$I/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) docs/icon.png --out "$I/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$I" -o "$APP/Contents/Resources/AppIcon.icns" 2>/dev/null || true
fi
codesign --force --deep -s - "$APP" 2>/dev/null || true

if [ "$1" = "--login" ]; then
  PL="$HOME/Library/LaunchAgents/com.jarvis.mac.plist"
  cat > "$PL" <<L
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Label</key><string>com.jarvis.mac</string>
<key>ProgramArguments</key><array><string>/usr/bin/open</string><string>$APP</string></array>
<key>RunAtLoad</key><true/></dict></plist>
L
  echo "Jarvis will start at login."
fi
echo "Built $APP"
open "$APP"
echo "Look for ◎ in the menu bar. Settings opens on first run: paste your Gemini and DeepSeek keys there."
