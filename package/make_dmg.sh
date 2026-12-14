#!/bin/bash
# Puts the built app in a DMG that anyone can download: Jarvis.app, an Applications shortcut, and a
# short "read me first" that explains the first-launch warning.
#
#   bash package/make_dmg.sh           -> build/Jarvis-<version>.dmg
#
# Builds the app first if it is not there yet.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
OUT="$ROOT/build"
APP="$OUT/Jarvis.app"
VER=$(cat "$ROOT/VERSION" 2>/dev/null || echo "0.0.0")
DMG="$OUT/Jarvis-$VER.dmg"

[ "$(uname)" = "Darwin" ] || { echo "A DMG is made with hdiutil, so this has to run on a Mac."; exit 1; }
[ -d "$APP" ] || bash "$HERE/build_app.sh"

STAGE="$OUT/dmg"
rm -rf "$STAGE" "$DMG"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/Jarvis.app"
ln -s /Applications "$STAGE/Applications"
cp "$HERE/readme-first.txt" "$STAGE/Read me first.txt"

# A DMG name people can read, and no .DS_Store noise in it.
echo "== making the DMG"
hdiutil create -volname "Jarvis" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null
hdiutil verify "$DMG" >/dev/null 2>&1 || true

echo ""
echo "Made $DMG  ($(du -sh "$DMG" | cut -f1))"
echo "SHA-256: $(shasum -a 256 "$DMG" | cut -d' ' -f1)"
echo ""
echo "Anyone with that file: open it, drag Jarvis to Applications, then right-click Jarvis > Open once."
