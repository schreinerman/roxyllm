#!/usr/bin/env bash
# Deploy RoxyLLM locally (Task #0043):
#   1. Make sure the virtual environment exists (install.sh if not).
#   2. Build the pure-Python wheel via build.sh (dist/roxyllm-<version>-py3-none-any.whl).
#   3. Install that wheel into the project venv (the deployment artefact).
#   4. Smoke-check the deployed CLI (roxyllm proxy --version).
# Cross-platform: macOS, Linux, Windows WSL (MAInu Hard Rule #11).
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 not found." >&2
  exit 1
fi

VENV_PY=""
if [ -x ".venv/bin/python" ]; then
  VENV_PY=".venv/bin/python"
elif [ -x ".venv/Scripts/python.exe" ]; then
  VENV_PY=".venv/Scripts/python.exe"
fi
if [ -z "$VENV_PY" ]; then
  echo "No virtual environment found - running install.sh first."
  bash install.sh
  if [ -x ".venv/bin/python" ]; then
    VENV_PY=".venv/bin/python"
  elif [ -x ".venv/Scripts/python.exe" ]; then
    VENV_PY=".venv/Scripts/python.exe"
  else
    echo "ERROR: virtual environment creation failed." >&2
    exit 1
  fi
fi

# --- 1. Build the wheel (build.sh: compileall + pip wheel) --------------------
bash build.sh

# --- 2. Deploy: install the built wheel into the venv --------------------------
WHEEL="$(ls -1 dist/roxyllm-*-py3-none-any.whl | head -n 1)"
echo "Deploying $WHEEL into the project venv ..."
"$VENV_PY" -m pip install --disable-pip-version-check --force-reinstall --no-deps "$WHEEL"

# --- 3. Smoke check -------------------------------------------------------------
if [ -x ".venv/bin/roxyllm" ]; then
  ROXYLLM=".venv/bin/roxyllm"
elif [ -x ".venv/Scripts/roxyllm.exe" ]; then
  ROXYLLM=".venv/Scripts/roxyllm.exe"
else
  ROXYLLM="$VENV_PY -m roxyllm"
fi
$ROXYLLM proxy --version

echo "Deploy OK. Artefact: $WHEEL"