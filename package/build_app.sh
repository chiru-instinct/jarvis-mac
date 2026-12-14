#!/bin/bash
# Builds Jarvis.app: the Swift shell as the app's own executable, with the whole Python engine inside
# it. Nothing else needs to be installed on the Mac that runs it.
#
#   bash package/build_app.sh          -> builds build/Jarvis.app
#
# Runs on macOS only, and needs: the Xcode Command Line Tools, and python3 (3.10+) on the build Mac.
# The Python that goes inside the app is whatever python3 PyInstaller is built from; for a build that
# runs on Apple Silicon use an arm64 or universal2 python3 (the python.org universal2 installer works).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
OUT="$ROOT/build"
APP="$OUT/Jarvis.app"
VER=$(cat "$ROOT/VERSION" 2>/dev/null || echo "0.0.0")

[ "$(uname)" = "Darwin" ] || { echo "This packages a Mac app, so it has to run on a Mac."; exit 1; }
command -v swiftc >/dev/null 2>&1 || { echo "Needs the Xcode Command Line Tools: xcode-select --install"; exit 1; }
PY=$(command -v python3) || { echo "Needs python3 on this Mac."; exit 1; }
echo "Using $($PY --version) at $PY"
echo "Architecture of this build: $(uname -m)"

rm -rf "$OUT"
mkdir -p "$OUT/engine" "$APP/Contents/MacOS" "$APP/Contents/Resources"

# ---- 1. the Python engine, frozen with its interpreter and every dependency ----
echo "== installing the engine's dependencies into a build venv"
$PY -m venv "$OUT/venv"
"$OUT/venv/bin/pip" install -q --upgrade pip
"$OUT/venv/bin/pip" install -q -r "$ROOT/requirements.txt" pyinstaller

echo "== freezing the engine (this takes a few minutes)"
cd "$ROOT"
"$OUT/venv/bin/pyinstaller" \
  --noconfirm --clean --onedir --name JarvisEngine \
  --distpath "$OUT/engine" --workpath "$OUT/pyi-build" --specpath "$OUT/pyi-build" \
  --paths "$ROOT" \
  --collect-all webview \
  --collect-all keyring \
  --collect-all rumps \
  --collect-all pynput \
  --hidden-import jarvis_mac.window \
  --hidden-import jarvis_mac.app \
  --osx-bundle-identifier com.jarvis.engine \
  "$HERE/engine_main.py"

# ---- 2. the Swift shell: the app's own executable ----
echo "== compiling the shell"
swiftc -O "$ROOT/swift/JarvisShell.swift" -o "$APP/Contents/MacOS/Jarvis"

# ---- 3. put the engine inside the app ----
cp -R "$OUT/engine/JarvisEngine" "$APP/Contents/Resources/engine"
chmod +x "$APP/Contents/Resources/engine/JarvisEngine"

# ---- 4. icon ----
if [ ! -f "$ROOT/docs/icon.png" ] && [ -f "$ROOT/make_icon.py" ]; then
  "$OUT/venv/bin/python" "$ROOT/make_icon.py" "$ROOT/docs/icon.png" >/dev/null 2>&1 || true
fi
if [ -f "$ROOT/docs/icon.png" ]; then
  ICONSET="$OUT/AppIcon.iconset"
  mkdir -p "$ICONSET"
  for s in 16 32 64 128 256 512; do
    sips -z $s $s "$ROOT/docs/icon.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null 2>&1 || true
    sips -z $((s*2)) $((s*2)) "$ROOT/docs/icon.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null 2>&1 || true
  done
  iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns" 2>/dev/null || true
fi

# ---- 5. Info.plist ----
cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.jarvis.mac</string>
<key>CFBundleName</key><string>Jarvis</string>
<key>CFBundleDisplayName</key><string>Jarvis</string>
<key>CFBundleExecutable</key><string>Jarvis</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>CFBundleVersion</key><string>$VER</string>
<key>CFBundleShortVersionString</key><string>$VER</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>LSUIElement</key><true/>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
<key>NSMicrophoneUsageDescription</key><string>Jarvis listens when you hold its shortcut or turn on Live conversation.</string>
<key>NSSpeechRecognitionUsageDescription</key><string>Jarvis turns your voice into text when you talk to it.</string>
<key>NSAppleEventsUsageDescription</key><string>Jarvis controls apps like Finder, Calendar and your browser when you ask it to.</string>
<key>NSCalendarsFullAccessUsageDescription</key><string>Jarvis reads and adds calendar events you ask for, and asks before changing or deleting any.</string>
<key>NSRemindersFullAccessUsageDescription</key><string>Jarvis adds reminders you ask for.</string>
</dict></plist>
P

# ---- 6. sign it (ad-hoc: no Developer ID here) ----
echo "== signing (ad-hoc)"
# inner binaries first, then the app, so the bundle seal covers what is inside it
find "$APP/Contents/Resources/engine" -type f \( -perm -111 -o -name "*.so" -o -name "*.dylib" \) -print0 2>/dev/null \
  | xargs -0 -I{} codesign --force -s - {} 2>/dev/null || true
codesign --force -s - "$APP/Contents/MacOS/Jarvis" 2>/dev/null || true
codesign --force -s - "$APP" 2>/dev/null || true
codesign --verify --deep --strict "$APP" 2>/dev/null && echo "signature verifies" || echo "signature did NOT verify (the app may still run locally)"

echo ""
echo "Built $APP  (version $VER, $(du -sh "$APP" | cut -f1))"
echo "Next: bash package/make_dmg.sh"
