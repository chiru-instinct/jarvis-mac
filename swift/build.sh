#!/bin/bash
# Builds JarvisShell.app: the native menu-bar shell for Jarvis. One Swift file, no Xcode project,
# no dependencies. Run it from anywhere:  bash swift/build.sh
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
command -v swiftc >/dev/null 2>&1 || { echo "Needs the Xcode Command Line Tools: xcode-select --install"; exit 1; }

APP="$HOME/Applications/JarvisShell.app"
VER=$(cat "$ROOT/VERSION" 2>/dev/null || echo "0.0.0")
echo "Compiling JarvisShell ($VER)…"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc -O "$HERE/JarvisShell.swift" -o "$APP/Contents/MacOS/JarvisShell"

cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.jarvis.shell</string>
<key>CFBundleName</key><string>Jarvis Shell</string>
<key>CFBundleExecutable</key><string>JarvisShell</string>
<key>CFBundleVersion</key><string>$VER</string>
<key>CFBundleShortVersionString</key><string>$VER</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSUIElement</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
P

codesign --force -s - "$APP" 2>/dev/null || true
echo "Built $APP"
open "$APP"
