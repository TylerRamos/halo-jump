#!/bin/bash
# Starts everything: sets up on the first run, builds the app when its code changed, opens it, and runs the engine here.
# Keep this window open; Ctrl+C stops the engine. Clicks and keystrokes use this terminal's Accessibility permission.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -x .venv/bin/halojump ]; then
  echo "First run: setting up…"
  bash scripts/setup_mac.sh
fi
APP="app/build/Halo Jump.app"
if [ ! -x "$APP/Contents/MacOS/HaloJump" ] || [ -n "$(find app/Sources app/Info.plist app/icon.icns -newer "$APP/Contents/MacOS/HaloJump")" ]; then
  echo "Building the app (about 30 seconds)…"
  bash scripts/build_app.sh
fi
pkill -x HaloJump 2>/dev/null || true  # restart the app so a fresh build is used
sleep 0.3
open "$APP"
echo "Halo Jump is open. Click the mic and talk, hold ⌃⌥Space from anywhere, or press ⌃⌥K to type."
exec .venv/bin/python -m halojump serve
