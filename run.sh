#!/usr/bin/env bash
# Run llmproxy locally. The proxy itself is implemented in Task #0003+;
# until then this runs the version entry point (python -m llmproxy).
# Cross-platform: macOS, Linux, Windows WSL (MAInu Hard Rule #11).
set -euo pipefail

cd "$(dirname "$0")"

VENV_PY=""
if [ -x ".venv/bin/python" ]; then
  VENV_PY=".venv/bin/python"
elif [ -x ".venv/Scripts/python.exe" ]; then
  VENV_PY=".venv/Scripts/python.exe"
fi
if [ -z "$VENV_PY" ]; then
  echo "ERROR: virtual environment missing. Run: bash install.sh" >&2
  exit 1
fi

PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}" "$VENV_PY" -m llmproxy "$@"