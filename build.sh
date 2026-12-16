#!/usr/bin/env bash
# Build RoxyLLM:
#   1. Byte-compile all sources (syntax / import-structure check).
#   2. Build the Python wheel (and keep it in dist/) - Task #0027.
# The wheel is pure Python (tag py3-none-any): ONE file installs on every
# architecture and OS (Linux, macOS, Windows) with Python >= 3.11.
# Cross-platform: macOS, Linux, Windows WSL (MAInu Hard Rule #11).
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 not found." >&2
  exit 1
fi

# --- 1. Syntax / structure check --------------------------------------------
python3 -m compileall -q src

# --- 2. Wheel build (dist/roxyllm-<version>-py3-none-any.whl) ---------------
rm -rf dist
python3 -m pip wheel --no-deps --disable-pip-version-check -w dist .

echo "Build OK. Artefacts:"
ls -1 dist
