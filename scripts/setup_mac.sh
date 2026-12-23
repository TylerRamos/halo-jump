#!/usr/bin/env bash
# One-time setup on macOS: virtualenv, Halo Jump, and Chromium for browser mode.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3}
"$PY" -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10+ needed"'

[ -d .venv ] || "$PY" -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip >/dev/null
pip install -e ".[dev]"
python -m playwright install chromium

[ -f .env ] || cp .env.example .env

echo "Setup finished. Start it any time with: bash scripts/start.sh"
