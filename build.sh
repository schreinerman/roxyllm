#!/usr/bin/env bash
# Build llmproxy. Python project: byte-compile all sources as a syntax and
# import-structure check. No build artefacts yet (no bundling/packaging step).
# Cross-platform: macOS, Linux, Windows WSL (MAInu Hard Rule #11).
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 not found." >&2
  exit 1
fi

python3 -m compileall -q src
echo "Build OK."