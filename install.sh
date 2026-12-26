#!/usr/bin/env bash
# Install RoxyLLM dependencies.
#
# MAInu Hard Rule #5: all installations happen via this script - never via
# ad-hoc package manager commands. Cross-platform: macOS, Linux, Windows WSL
# (Hard Rule #11). Idempotent: safe to run repeatedly.
set -euo pipefail

cd "$(dirname "$0")"

# --- 1. Check python3 (project requires >= 3.11, see pyproject.toml) ---------
if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 not found. Install Python 3.11 or newer first." >&2
  exit 1
fi

# --- 2. Virtual environment (BeST python.md: never install globally) ---------
VENV_PY=""
if [ -x ".venv/bin/python" ]; then
  VENV_PY=".venv/bin/python"
elif [ -x ".venv/Scripts/python.exe" ]; then
  VENV_PY=".venv/Scripts/python.exe"
else
  python3 -m venv .venv
  if [ -x ".venv/bin/python" ]; then
    VENV_PY=".venv/bin/python"
  elif [ -x ".venv/Scripts/python.exe" ]; then
    VENV_PY=".venv/Scripts/python.exe"
  else
    echo "ERROR: virtual environment creation failed." >&2
    exit 1
  fi
fi

# --- 3. Dependencies (pinned in requirements*.txt) + editable package --------
"$VENV_PY" -m pip install --disable-pip-version-check -r requirements.txt -r requirements-dev.txt
"$VENV_PY" -m pip install --disable-pip-version-check -e .

# --- 3b. Optional OpenCode skill and plugin integration (Tasks #0072/#0073) ---
# OpenCode discovers skills and immediate plugin package directories below its
# global configuration directory. Do not edit opencode.json or require OpenCode
# for the core RoxyLLM installation.
if command -v opencode >/dev/null 2>&1; then
  "$VENV_PY" -m roxyllm.opencode_skill install-skills \
    || echo "WARN: OpenCode skill installation failed - core installation continues." >&2
  "$VENV_PY" -m roxyllm.cli opencode install-plugin \
    || echo "WARN: OpenCode plugin installation failed - core installation continues." >&2
else
  echo "OpenCode not found - skipping OpenCode skill and plugin installation."
fi

# --- 4. Security pre-push hook (governance STD-006) ---------------------------
# Runs the CI security scanners (project/scripts/security-check-local.py)
# before every push. Activated via git core.hooksPath.
if command -v git >/dev/null 2>&1 && git rev-parse --git-dir >/dev/null 2>&1; then
  HOOKS_DIR=""
  if [ -f "../MAInu/scripts/git-hooks/pre-push" ]; then
    HOOKS_DIR="$(cd ../MAInu/scripts/git-hooks && pwd)"
  elif [ -f "../../MAInu/scripts/git-hooks/pre-push" ]; then
    HOOKS_DIR="$(cd ../../MAInu/scripts/git-hooks && pwd)"
  fi
  if [ -n "$HOOKS_DIR" ]; then
    git config core.hooksPath "$HOOKS_DIR"
    echo "Installed git pre-push hook: $HOOKS_DIR (governance STD-006)"
  else
    echo "WARN: MAInu/scripts/git-hooks/pre-push not found - pre-push hook NOT installed." >&2
  fi
fi

# --- 5. Optional pipeline validation tools (BeST ci-cd.md Section 14) --------
# Pinned versions, official sources. Failures here are warnings only - they
# never break the core installation.
ACTIONLINT_VERSION="1.7.12"
GITLAB_CI_LOCAL_VERSION="4.76.1"

# 5a. actionlint: GitHub Actions semantic check (official release binary).
if ! command -v actionlint >/dev/null 2>&1 && [ ! -x ".tools/actionlint" ]; then
  if command -v curl >/dev/null 2>&1; then
    case "$(uname -s)/$(uname -m)" in
      Linux/x86_64)            AL_ARCH="linux_amd64" ;;
      Linux/aarch64|Linux/arm64) AL_ARCH="linux_arm64" ;;
      Darwin/arm64)            AL_ARCH="darwin_arm64" ;;
      Darwin/x86_64)           AL_ARCH="darwin_amd64" ;;
      *)                       AL_ARCH="" ;;
    esac
    if [ -n "$AL_ARCH" ]; then
      mkdir -p .tools
      AL_BASE="https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION}"
      AL_TARBALL="actionlint_${ACTIONLINT_VERSION}_${AL_ARCH}.tar.gz"
      if curl -sSfL "$AL_BASE/$AL_TARBALL" -o ".tools/$AL_TARBALL" &&
         curl -sSfL "$AL_BASE/actionlint_${ACTIONLINT_VERSION}_checksums.txt" -o ".tools/checksums.txt" &&
         "$VENV_PY" - ".tools/$AL_TARBALL" ".tools/checksums.txt" "$AL_TARBALL" <<'PYEOF'
import hashlib, sys
from pathlib import Path
tarball, checksums, name = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
wanted = [line.split()[0] for line in checksums.read_text().splitlines()
          if line.split() and line.split()[-1] == name]
got = hashlib.sha256(tarball.read_bytes()).hexdigest()
sys.exit(0 if wanted and wanted[0] == got else 1)
PYEOF
      then
        tar xzf ".tools/$AL_TARBALL" -C .tools actionlint
        chmod +x .tools/actionlint
        echo "Installed actionlint $ACTIONLINT_VERSION (.tools/actionlint)"
      else
        echo "WARN: actionlint download/verification failed - skipped." >&2
      fi
      rm -f ".tools/$AL_TARBALL" ".tools/checksums.txt"
    fi
  fi
fi

# 5b. gitlab-ci-local: GitLab CI semantic validation (npm, pinned).
if command -v npm >/dev/null 2>&1 && ! command -v gitlab-ci-local >/dev/null 2>&1; then
  npm install -g "gitlab-ci-local@${GITLAB_CI_LOCAL_VERSION}" >/dev/null 2>&1 \
    || echo "WARN: gitlab-ci-local not installed - skipped." >&2
fi

echo "RoxyLLM installed. Activate the environment with:"
echo "  source .venv/bin/activate        # macOS / Linux / WSL"
echo "  .venv\\Scripts\\activate          # native Windows (use WSL instead)"