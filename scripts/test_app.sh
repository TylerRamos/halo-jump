#!/bin/bash
# Tests the parts of the app that need no window, microphone or permissions.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
swiftc -O app/Sources/MicKeeper.swift app/Sources/Sentence.swift tests/app/main.swift -o "$OUT/tests"
"$OUT/tests"
