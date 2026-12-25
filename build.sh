#!/usr/bin/env bash
# Build RoxyLLM distribution archives:
#   1. Byte-compile all sources (syntax / import-structure check).
#   2. Build a source distribution and a pure-Python wheel in dist/ (Task #0056).
# The wheel is pure Python (tag py3-none-any): ONE file installs on every
# architecture and OS (Linux, macOS, Windows) with Python >= 3.11.
# Cross-platform: macOS, Linux, Windows WSL (MAInu Hard Rule #11).
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 not found." >&2
  exit 1
fi

VENV_PY="python3"
if [ -x ".venv/bin/python" ]; then
  VENV_PY=".venv/bin/python"
elif [ -x ".venv/Scripts/python.exe" ]; then
  VENV_PY=".venv/Scripts/python.exe"
fi

if ! "$VENV_PY" -c 'import build' >/dev/null 2>&1; then
  echo "ERROR: the build module is missing. Run: bash install.sh" >&2
  exit 1
fi

# --- 1. Syntax / structure check --------------------------------------------
"$VENV_PY" -m compileall -q src

# --- 2. Source distribution + wheel (PyPI-ready, Task #0056) ----------------
rm -rf dist build
"$VENV_PY" -m build --outdir dist

echo "Build OK. Artefacts:"
ls -1 dist
