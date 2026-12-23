#!/bin/bash
# Builds app/build/Halo Jump.app. Needs Apple's Command Line Tools: xcode-select --install
set -euo pipefail
cd "$(dirname "$0")/.."
command -v swiftc >/dev/null || { echo "Swift isn't installed. Run: xcode-select --install"; exit 1; }
APP="app/build/Halo Jump.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc -O -wmo -parse-as-library -target "$(uname -m)-apple-macos13.0" app/Sources/*.swift -o "$APP/Contents/MacOS/HaloJump"
cp app/Info.plist "$APP/Contents/Info.plist"
cp app/icon.icns "$APP/Contents/Resources/icon.icns"
codesign --force --sign - "$APP" >/dev/null 2>&1 || true
echo "Built $APP"
