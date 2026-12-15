#!/usr/bin/env bash
# =============================================================================
# dockerize.sh
# -----------------------------------------------------------------------------
# Generic multi-architecture container image build & publish script.
#
# Supports any Docker-compatible container engine:
#   - docker (with buildx)
#   - podman (native multi-arch via --platform, or buildah)
#   - buildah (used automatically when available and podman is the engine)
#   - nerdctl (containerd)
#
# The active engine is auto-detected at runtime. Override via CONTAINER_ENGINE.
#
# USAGE
#   dockerize.sh [--help|-h]
#   dockerize.sh [--gen-env-file [FILE]]
#   dockerize.sh [--env FILE]
#   dockerize.sh [--create-local-registry]
#   dockerize.sh [-C|--chdir DIR] [-f|--file DOCKERFILE] [-e|--engine NAME] [REGISTRY_PATH] [TAG]
#
# POSITIONAL ARGUMENTS
#   REGISTRY_PATH  Registry path / image repository (e.g. my.registry/app).
#                  Falls back to REG_PATH env var, else the current directory name.
#   TAG            Image tag (e.g. "latest"). Falls back to REG_TAG, else "latest".
#
# COMMANDS
#   --gen-env-file [FILE]    Write effective environment to FILE (default .default.env).
#   --env FILE               Source FILE (must end in .env) and continue with normal run.
#   --create-local-registry  Start a local "registry:2" container on port 5000.
#   -C, --chdir DIR          Use DIR as the build context / working directory.
#                            All relative paths (./Dockerfile, ./arch/, ...) are
#                            resolved against DIR. Equivalent env: DOCKERIZE_WORKDIR.
#   -f, --file DOCKERFILE    Build this specific Dockerfile for every requested
#                            platform. Skips per-arch auto-discovery. DOCKERFILE
#                            may be absolute or relative to the working directory.
#                            Equivalent env: DOCKERIZE_DOCKERFILE.
#   -e, --engine NAME        Force container engine: docker | podman | nerdctl |
#                            container. Skips engine auto-detection. Equivalent
#                            env: CONTAINER_ENGINE. Combine with
#                            DOCKERIZE_AUTO_INSTALL=1 to install the chosen
#                            engine when it is not on PATH.
#   --help | -h              Show this help text.
#
# ENVIRONMENT VARIABLES
#   CONTAINER_ENGINE     Force engine: docker | podman | nerdctl | container
#                        (default: auto-detected). Equivalent CLI option:
#                        -e, --engine NAME.
#   PLATFORMS            Comma-separated list of target platforms
#                        (default: linux/386,linux/amd64,linux/arm,linux/arm64,
#                                  linux/riscv64).
#                        Coverage of the default list:
#                          - linux/386     Intel/AMD 32-bit (x86)
#                          - linux/amd64   Intel/AMD 64-bit (x86_64)
#                          - linux/arm     ARM 32-bit (v6/v7 variants via
#                                          linux/arm/v6 and linux/arm/v7)
#                          - linux/arm64   ARM 64-bit (aarch64) — also the
#                                          platform used by macOS Apple
#                                          Silicon (M1/M2/M3/M4) when running
#                                          Linux container images.
#                          - linux/riscv64 RISC-V 64-bit (OCI canonical name
#                                          is lower-case "riscv64").
#                        When SET explicitly: strict mode — any per-platform
#                        build failure aborts the whole run.
#                        When UNSET (default arch list is used): lenient mode —
#                        individual platform failures are logged and skipped;
#                        the run still exits 0 as long as at least one
#                        platform built successfully.
#   REG_PATH             Default registry path if $1 is empty.
#   REG_TAG              Default tag if $2 is empty.
#   CI_REGISTRY          Registry host (default: localhost:5000 if unset).
#   CI_REGISTRY_USER     Username for registry login.
#   CI_REGISTRY_PASSWORD Password for registry login (passed via stdin).
#   CI_PROJECT_PATH      GitLab project path (used as fallback for REG_PATH).
#   CI_SERVER_HOST       Used for Dockerfile token substitution.
#   CI_PROJECT_NAMESPACE Used for Dockerfile token substitution.
#   NO_PUSH              If set to "1", skip push operations (local build only).
#   NO_CACHE             If set to "0", allow build cache (default: no cache).
#   DOCKERIZE_WORKDIR    Default value for --chdir (build context directory).
#   DOCKERIZE_DOCKERFILE Default value for --file (specific Dockerfile to build).
#   NO_LATEST_ON_RELEASE If set to "1", suppress the automatic extra
#                        ":latest" tag + manifest push that the script
#                        performs when building from a release-style
#                        branch (main, master, release, release/*,
#                        releases/*, release-*). Default: enabled (the
#                        script does add the latest tag automatically).
#                        See section "AUTOMATIC :latest TAG" below.
#   NO_TAG_ON_COMMIT_TAG If set to "1", suppress the automatic extra
#                        "<git-tag>" tag + manifest push that the script
#                        performs when the current commit equals one or
#                        more git tags. Default: enabled.
#                        See section "AUTOMATIC GIT-TAG TAGS" below.
#   DOCKERIZE_AUTO_INSTALL
#                        Opt-in: if set to "1" and no container engine is
#                        found, the script attempts to install one before
#                        aborting. Default: 0 (no auto-install).
#                        See section "AUTOMATIC ENGINE INSTALL" below.
#   DOCKERIZE_PREFERRED_ENGINE
#                        Preferred engine to install when auto-install is
#                        active: podman | nerdctl | container | docker.
#                        Default: container (Apple; skipped when not on
#                        macOS Apple Silicon), then podman.
#
# AUTOMATIC ENGINE INSTALL (opt-in)
#   When DOCKERIZE_AUTO_INSTALL=1 and detect_engine finds nothing on PATH,
#   the script tries — in this preference order, OSS/free first —
#   to install one engine matching the host:
#     1. container   (Apple container CLI; macOS Apple Silicon only via
#                     brew + docker-for-apple-container shim, fallback
#                     signed .pkg from github.com/apple/container releases)
#     2. podman      (Linux apt/dnf/apk/zypper, macOS brew, Windows winget)
#     3. nerdctl     (Linux tarball release; macOS brew; Windows skipped)
#     4. docker      (Linux only via official package; Docker Desktop is
#                     NOT auto-installed — EULA + GUI)
#   Override the order with DOCKERIZE_PREFERRED_ENGINE.
#   Rancher Desktop is NEVER auto-installed (GUI, EULA, requires reboot).
#
#   FULL COMPATIBILITY MATRIX
#   -------------------------
#   Legend:  Y = supported / auto-install works
#            N = NOT auto-installed by this script (manual install required)
#            -  = not applicable (engine does not exist on that platform)
#
#   | Platform                          | podman | nerdctl | container | docker | Notes                                    |
#   |-----------------------------------|--------|---------|-----------|--------|------------------------------------------|
#   | macOS Apple Silicon (M1/M2/M3/M4) |  Y     |  Y      |  Y        |  N     | brew for podman/nerdctl; .pkg for Apple  |
#   |                                   |        |         |           |        | container. Docker Desktop manual.        |
#   | macOS Intel                       |  Y     |  Y      |  -        |  N     | Apple 'container' is ARM64 only.         |
#   | Linux Debian/Ubuntu (glibc)       |  Y     |  N      |  -        |  Y     | apt-get install -y podman / docker.io.   |
#   |                                   |        |         |           |        | nerdctl needs manual tarball.            |
#   | Linux RHEL/Fedora/CentOS Stream   |  Y     |  N      |  -        |  Y     | dnf install -y podman / docker-ce repo.  |
#   | Linux openSUSE / SLES             |  Y     |  N      |  -        |  Y     | zypper install -y podman.                |
#   | Linux Alpine (musl)               |  Y     |  N      |  -        |  Y     | apk add --no-cache podman / docker.      |
#   | WSL2 (any distro)                 |  Y     |  N      |  -        |  Y     | Same as the underlying Linux distro.     |
#   | Windows native (Git Bash / MSYS2) |  Y     |  N      |  -        |  N     | winget install RedHat.Podman (admin).    |
#   |                                   |        |         |           |        | Docker Desktop / Rancher Desktop manual. |
#   | GitHub Actions hosted runners     |  -     |  -      |  -        |  Y     | docker pre-installed; auto-install rare. |
#   | GitLab.com SaaS runners           |  -     |  -      |  -        |  Y     | docker-in-docker pre-configured.         |
#   | Azure DevOps Microsoft-hosted     |  -     |  -      |  -        |  Y     | docker pre-installed.                    |
#   | Self-hosted CI runners            |  Y     |  N      |  -        |  Y     | Treat as the underlying Linux distro.    |
#   | LXC containers (rootless)         |  Y     |  N      |  -        |  N(*)  | (*) docker-in-LXC needs host-side        |
#   |                                   |        |         |           |        | security.nesting=true + AppArmor tweaks. |
#   |                                   |        |         |           |        | OUT OF SCOPE for this script.            |
#   | Docker Desktop / Rancher Desktop  |  -     |  -      |  -        |  N     | NEVER auto-installed (EULA, GUI, reboot).|
#
#   Auto-install requires that the package manager (brew, apt-get, dnf,
#   yum, zypper, apk, winget) is on PATH. The script does NOT escalate
#   privileges silently: sudo is invoked only if it is already on PATH
#   and the script is not running as root.
#
# AUTOMATIC :latest TAG (release branches)
#   When the build runs on a release-style branch and REG_TAG is not
#   already "latest", the script performs an additional push pass after
#   the main build:
#     1. Re-tag every successfully built per-arch image as
#          <reg_path>:<arch>_latest
#        and push it.
#     2. Create and push a second multi-arch manifest at
#          <reg_path>:latest
#        pointing at those per-arch "_latest" refs.
#   Release-branch detection (in this priority order):
#     1. GitLab CI       -> $CI_COMMIT_REF_NAME
#     2. GitHub Actions  -> $GITHUB_REF_NAME
#                           (only when $GITHUB_REF starts with refs/heads/;
#                            tag refs are skipped)
#     3. Azure DevOps    -> $BUILD_SOURCEBRANCHNAME
#                           (only when $BUILD_SOURCEBRANCH starts with
#                            refs/heads/; tag builds are skipped)
#     4. Jenkins         -> $GIT_BRANCH (basename, origin/ prefix stripped)
#                           (skipped when $GIT_TAG_NAME is set)
#     5. Local run       -> `git rev-parse --abbrev-ref HEAD`
#                           (skipped when HEAD is detached, i.e. "HEAD")
#   A branch is treated as a release branch when its name matches any of:
#     main | master | release | release/* | releases/* | release-*
#   The extra pass is also skipped when:
#     - REG_TAG is already "latest" (no work to do).
#     - NO_LATEST_ON_RELEASE=1 (explicit opt-out).
#     - NO_PUSH=1 (no pushes happen at all; honoured by engine_push and
#       manifest_push internally).
#
# AUTOMATIC GIT-TAG TAGS (commit points at tag)
#   When the current commit equals one or more git tags, the script adds
#   each of those tags as an additional registry tag after the main build.
#   For every detected git-tag <T> the script:
#     1. Re-tags every successfully built per-arch image as
#          <reg_path>:<arch>_<T>
#        and pushes it.
#     2. Creates and pushes a multi-arch manifest at
#          <reg_path>:<T>
#        pointing at those per-arch "_<T>" refs.
#   Tag detection (in this priority order; the first non-empty source wins):
#     1. GitLab CI       -> $CI_COMMIT_TAG
#     2. GitHub Actions  -> $GITHUB_REF_NAME
#                           (only when $GITHUB_REF starts with refs/tags/)
#     3. Azure DevOps    -> $BUILD_SOURCEBRANCHNAME
#                           (only when $BUILD_SOURCEBRANCH starts with
#                            refs/tags/)
#     4. Jenkins         -> $GIT_TAG_NAME
#     5. Local run       -> `git tag --points-at HEAD`
#                           (zero, one or many tags; each gets a pass)
#   Per-tag push is skipped when:
#     - The detected tag equals the current REG_TAG (no work to do).
#     - NO_TAG_ON_COMMIT_TAG=1 (explicit opt-out).
#     - NO_PUSH=1 (no pushes happen at all; honoured by engine_push and
#       manifest_push internally).
#
# CI PLATFORM AUTO-DETECTION
#   The script identifies the active CI platform at runtime via its marker
#   variable and maps native env vars onto the internal ones. User-provided
#   values (CLI args, explicit env, --env file) always win — auto-detection
#   never overwrites a variable that is already set.
#
#   | Platform        | Marker         | Mappings (native -> internal)            |
#   |-----------------|----------------|------------------------------------------|
#   | GitLab CI       | GITLAB_CI      | CI_REGISTRY, CI_REGISTRY_USER,           |
#   |                 |                | CI_REGISTRY_PASSWORD, CI_PROJECT_PATH,   |
#   |                 |                | CI_SERVER_HOST, CI_PROJECT_NAMESPACE     |
#   |                 |                | REG_PATH = $CI_REGISTRY/$CI_PROJECT_PATH |
#   |                 |                | REG_TAG  = $CI_COMMIT_TAG or             |
#   |                 |                |            $CI_COMMIT_REF_SLUG           |
#   | GitHub Actions  | GITHUB_ACTIONS | GITHUB_ACTOR      -> CI_REGISTRY_USER    |
#   |                 |                | GITHUB_TOKEN      -> CI_REGISTRY_PASSWORD|
#   |                 |                | ghcr.io           -> CI_REGISTRY         |
#   |                 |                | GITHUB_REPOSITORY -> CI_PROJECT_PATH     |
#   |                 |                | GITHUB_SERVER_URL host -> CI_SERVER_HOST |
#   |                 |                | repo owner        -> CI_PROJECT_NAMESPACE|
#   |                 |                | REG_PATH = ghcr.io/$GITHUB_REPOSITORY    |
#   |                 |                | REG_TAG  = $GITHUB_REF_NAME              |
#   | Azure DevOps    | TF_BUILD       | BUILD_REPOSITORY_NAME -> CI_PROJECT_PATH |
#   |                 |                | SYSTEM_ACCESSTOKEN -> CI_REGISTRY_PASSWORD|
#   |                 |                | BUILD_REQUESTEDFOR* -> CI_REGISTRY_USER  |
#   |                 |                | SYSTEM_COLLECTIONURI host -> CI_SERVER_HOST|
#   |                 |                | SYSTEM_TEAMPROJECT -> CI_PROJECT_NAMESPACE|
#   |                 |                | REG_PATH = $CI_REGISTRY/                 |
#   |                 |                |   $SYSTEM_TEAMPROJECT/                   |
#   |                 |                |   $BUILD_REPOSITORY_NAME                 |
#   |                 |                | REG_TAG  = tag name if BUILD_SOURCEBRANCH|
#   |                 |                |   is refs/tags/*, else                   |
#   |                 |                |   $BUILD_SOURCEBRANCHNAME                |
#   | Jenkins         | JENKINS_URL /  | DOCKER_REGISTRY_CREDS_USR (or            |
#   |                 | JENKINS_HOME   |   DOCKER_USERNAME) -> CI_REGISTRY_USER   |
#   |                 |                | DOCKER_REGISTRY_CREDS_PSW (or            |
#   |                 |                |   DOCKER_PASSWORD) -> CI_REGISTRY_PASSWORD|
#   |                 |                | DOCKER_REGISTRY   -> CI_REGISTRY         |
#   |                 |                | JOB_NAME          -> CI_PROJECT_PATH     |
#   |                 |                | REG_PATH = $DOCKER_REGISTRY/$JOB_NAME    |
#   |                 |                | REG_TAG  = $GIT_TAG_NAME, else           |
#   |                 |                |   basename $GIT_BRANCH                   |
#
#   If no CI is detected and neither CLI args nor REG_PATH/REG_TAG are given,
#   REG_PATH defaults to the working directory basename and REG_TAG to
#   "latest".  CI_REGISTRY, when empty, defaults to "localhost:5000" so
#   local runs still push to the optional local registry:2 container.
#
# DOCKERFILE LOOKUP (per architecture)
#   For each architecture, the script tries in order:
#     1. ./<linux/arch>/Dockerfile                (e.g. ./linux/amd64/Dockerfile)
#     2. ./Dockerfile.<arch>                      (e.g. ./Dockerfile.amd64)
#     3. ./arch/Dockerfile.<arch>                 (e.g. ./arch/Dockerfile.amd64)
#     4. ./arch/<arch>/Dockerfile                 (e.g. ./arch/amd64/Dockerfile)
#     5. ./arch/<linux/arch>/Dockerfile
#   Unhandled architectures fall back to the generic ./Dockerfile if present.
#   If still nothing was built (no --file, no ./Dockerfile), the script
#   recursively searches the working directory for any Dockerfile (names:
#   Dockerfile, Dockerfile.*, *.Dockerfile; case-insensitive; skipping
#   .git, node_modules, tmp, and *.tmp files). The shallowest match wins;
#   all candidates are listed on stderr for transparency.
#
# EXIT CODES
#   0  success
#   1  generic failure (missing args, login failure, build failure, etc.)
#   2  unsupported environment (no container engine available)
#
# HISTORY
#   2022-08-12  V1.0  First version
#   2022-08-15  V1.1  Additional platform argument
#   2022-08-19  V1.2  buildx multi-arch environment
#   2022-09-05  V1.3  Using buildx
#   2022-09-05  V1.4  Using buildx for everything
#   2022-09-06  V1.5  Cleaning up script
#   2022-09-06  V1.6  Environment file support
#   2024-05-22  V2.0  Multiple ARM architectures
#   2024-09-22  V2.1  Error output & architecture fixes
#   2026-04-18  V3.0  Major rewrite consolidating the following work:
#                     * Multi-engine support (docker/podman/buildah/nerdctl)
#                       with auto-detect and CONTAINER_ENGINE override.
#                     * Bug fixes: --env, arch fallback path, ARCHS_PROCESSED
#                       mix, remaining-archs test, BSD/GNU sed, stdin login.
#                     * Strict mode (set -euo pipefail), shellcheck clean,
#                       full in-file documentation served via --help.
#                     * CI platform auto-detection: GitLab CI, GitHub
#                       Actions, Azure DevOps Pipelines, Jenkins. Native
#                       env vars are mapped onto internal CI_* variables;
#                       user-set values are never overridden.
#                     * --chdir/-C and --file/-f CLI options (plus
#                       DOCKERIZE_WORKDIR / DOCKERIZE_DOCKERFILE env vars).
#                     * Auto-derive REG_PATH and REG_TAG from the detected
#                       CI platform when no positional args are given. CLI
#                       args and explicit env vars still win.
#                     * Last-resort recursive Dockerfile auto-discovery
#                       (case-insensitive; .git/node_modules/tmp skipped;
#                       shallowest match wins; all candidates listed on
#                       stderr).
#                     * Cross-platform hardening for Ubuntu, Alpine
#                       (BusyBox), macOS (BSD + bash 3.2) and Windows
#                       (Git Bash / MSYS2 / WSL). sed_inplace uses a
#                       portable temp-file rewrite (no -i SUFFIX issues).
#                       HOST_OS / HOST_USERLAND detected and logged.
#                     * Default-platform skip-on-failure: when PLATFORMS is
#                       not set explicitly, individual platform failures
#                       are logged and skipped; the run still exits 0 as
#                       long as at least one platform built successfully.
#                       When PLATFORMS is set explicitly, strict behaviour
#                       is preserved.
#                     * Default platform list completeness: linux/386,
#                       linux/amd64, linux/arm (with v6/v7), linux/arm64
#                       (also macOS Apple Silicon for Linux images), and
#                       linux/riscv64 — covered by BUILTIN_ARCHS and
#                       fix_arch().
#                     * Automatic ":latest" tag on release branches
#                       (main, master, release, release/*, releases/*,
#                       release-*) when REG_TAG is not already "latest".
#                       Branch detected via CI vars
#                       (CI_COMMIT_REF_NAME / GITHUB_REF_NAME /
#                       BUILD_SOURCEBRANCHNAME / GIT_BRANCH) and locally
#                       via `git rev-parse --abbrev-ref HEAD`. Tag builds
#                       and detached HEAD are skipped. NO_PUSH=1 honoured.
#                       Set NO_LATEST_ON_RELEASE=1 to opt out.
#                     * Automatic git-tag tags: when the current commit
#                       equals one or more git tags, each tag is added as
#                       an additional registry tag (per-arch images +
#                       multi-arch manifest). Tags detected via CI vars
#                       (CI_COMMIT_TAG / GITHUB_REF_NAME with
#                       GITHUB_REF=refs/tags/* / BUILD_SOURCEBRANCHNAME
#                       with BUILD_SOURCEBRANCH=refs/tags/* /
#                       GIT_TAG_NAME) or locally via
#                       `git tag --points-at HEAD`. Tags equal to REG_TAG
#                       are skipped. NO_PUSH=1 honoured. Set
#                       NO_TAG_ON_COMMIT_TAG=1 to opt out.
#                     * Apple 'container' (https://github.com/apple/container)
#                       added to engine detection (macOS Apple Silicon).
#                       Engine probe order is now OSS-first:
#                       podman -> nerdctl -> container -> docker.
#                     * Optional auto-install of a container engine when
#                       none is on PATH. Opt-in via DOCKERIZE_AUTO_INSTALL=1.
#                       OSS / free engines preferred (podman first); Apple
#                       'container' on macOS Apple Silicon; Docker Desktop
#                       and Rancher Desktop are NEVER auto-installed.
#                       Per-platform install paths: brew (macOS), apt-get
#                       / dnf / yum / zypper (Linux GNU & WSL), apk
#                       (Alpine), winget (Windows MSYS/Git Bash). LXC
#                       containers: podman rootless install works; docker-
#                       in-LXC needs host-side security.nesting=true and
#                       is out of scope. CI runners typically already have
#                       docker, so auto-install rarely triggers there.
#                       Override engine choice via
#                       DOCKERIZE_PREFERRED_ENGINE=podman|nerdctl|container|docker.
#
# SUPPORTED HOST PLATFORMS
#   - Linux (Ubuntu, Debian, Fedora, RHEL, ...): GNU userland, bash 4/5.
#   - Alpine Linux: BusyBox userland. Requires `bash` package installed
#     (script uses bash features like arrays and `[[ ]]`).
#     Install prerequisites:  apk add --no-cache bash coreutils findutils sed
#     (coreutils/findutils/sed are optional — BusyBox versions work; installing
#     GNU variants just removes edge cases.)
#   - macOS: BSD userland + bash 3.2 (default). Works as-is; `brew install
#     bash` is recommended but not required.
#   - Windows: run under Git Bash, MSYS2 or WSL (Ubuntu). Native cmd.exe
#     and PowerShell are not supported. Docker Desktop must be running.
# =============================================================================

# Re-exec in bash if started with a different shell (e.g. `sh dockerize.sh`).
if [ -z "${BASH_VERSION:-}" ]; then
  if command -v bash >/dev/null 2>&1; then
    exec bash "$0" "$@"
  fi
  echo "Error: bash is required but was not found. Please install bash (macOS: xcode-select --install or brew install bash, Linux: sudo apt install bash)." >&2
  exit 1
fi

set -euo pipefail

# -----------------------------------------------------------------------------
# Constants
# -----------------------------------------------------------------------------
readonly DOCKERIZE_VERSION="3.0"
readonly DEFAULT_PLATFORMS="linux/386,linux/amd64,linux/arm,linux/arm64,linux/riscv64"
readonly DEFAULT_REGISTRY="localhost:5000"
readonly DEFAULT_TAG="latest"

# Architectures to probe when the caller does not set PLATFORMS explicitly.
# Covers: Intel 32-bit (i386/x86), Intel 64-bit (amd64), ARM 32-bit (arm,
# arm32, armv6, armv7), ARM 64-bit (arm64, armv8 — also macOS Apple Silicon
# for Linux images), and RISC-V 64-bit (riscv64).
readonly BUILTIN_ARCHS="arm arm32 arm64 armv6 armv7 armv8 amd64 i386 x86 riscv64"

# -----------------------------------------------------------------------------
# Colour setup
#   Colours are ON by default (matching V2.x behaviour). They are disabled
#   only when:
#     - NO_COLOR is set to anything non-empty (https://no-color.org), or
#     - TERM is "dumb".
#   Set FORCE_COLOR=1 to force colours on even when NO_COLOR or TERM=dumb
#   would otherwise disable them.
# -----------------------------------------------------------------------------
_colors_enabled() {
    if [[ "${FORCE_COLOR:-0}" == "1" ]]; then
        return 0
    fi
    if [[ -n "${NO_COLOR:-}" ]]; then
        return 1
    fi
    if [[ "${TERM:-}" == "dumb" ]]; then
        return 1
    fi
    return 0
}

if _colors_enabled; then
    readonly C_GREEN='\033[1;32m'
    readonly C_BLUE='\033[1;34m'
    readonly C_RED='\033[1;31m'
    readonly C_RESET='\033[0m'
else
    readonly C_GREEN=''
    readonly C_BLUE=''
    readonly C_RED=''
    readonly C_RESET=''
fi

# -----------------------------------------------------------------------------
# Globals populated at runtime
# -----------------------------------------------------------------------------
WORKING_DIRECTORY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT_PATH="${WORKING_DIRECTORY}/$(basename "${BASH_SOURCE[0]}")"
CONTAINER_ENGINE="${CONTAINER_ENGINE:-}"     # auto-detected if empty
ENGINE_SUPPORTS_BUILDX=0                      # 1 if `<engine> buildx` works
ENGINE_SUPPORTS_MANIFEST=0                    # 1 if `<engine> manifest` works
BUILDAH_AVAILABLE=0                           # 1 if buildah is on PATH
HOST_OS="unknown"                             # linux-gnu | linux-musl | macos | windows | wsl
HOST_USERLAND="unknown"                       # gnu | bsd | busybox | msys

# -----------------------------------------------------------------------------
# detect_host_os
#   Classifies the host OS and userland so later code can log / branch
#   without re-probing. Runs once at startup.
#
#   HOST_OS:
#     linux-gnu    -> glibc-based Linux (Ubuntu, Debian, Fedora, ...)
#     linux-musl   -> musl-based Linux (Alpine)
#     macos        -> Darwin
#     wsl          -> Linux running under Windows Subsystem for Linux
#     windows      -> native Windows with Git Bash / MSYS2 / Cygwin
#     unknown      -> anything else
#
#   HOST_USERLAND:
#     gnu          -> GNU coreutils / findutils / sed
#     bsd          -> BSD userland (macOS default)
#     busybox      -> BusyBox (Alpine default)
#     msys         -> MSYS2 / Git Bash (GNU-like but reports MINGW/MSYS)
# -----------------------------------------------------------------------------
detect_host_os() {
    local uname_s="" uname_r=""
    uname_s="$(uname -s 2>/dev/null || echo unknown)"
    uname_r="$(uname -r 2>/dev/null || echo unknown)"

    case "$uname_s" in
        Linux*)
            if [[ "$uname_r" == *microsoft* || "$uname_r" == *WSL* ]]; then
                HOST_OS="wsl"
            elif [[ -f /etc/alpine-release ]] || (command -v ldd >/dev/null 2>&1 && ldd --version 2>&1 | grep -qi musl); then
                HOST_OS="linux-musl"
            else
                HOST_OS="linux-gnu"
            fi
            ;;
        Darwin*)      HOST_OS="macos" ;;
        MINGW*|MSYS*|CYGWIN*) HOST_OS="windows" ;;
        *)            HOST_OS="unknown" ;;
    esac

    # Userland classification via sed feature probe.
    if sed --version >/dev/null 2>&1; then
        if [[ "$HOST_OS" == "windows" ]]; then
            HOST_USERLAND="msys"
        else
            HOST_USERLAND="gnu"
        fi
    elif [[ -f /etc/alpine-release ]] || (command -v busybox >/dev/null 2>&1 && busybox --list 2>/dev/null | grep -q '^sed$'); then
        HOST_USERLAND="busybox"
    elif [[ "$HOST_OS" == "macos" ]]; then
        HOST_USERLAND="bsd"
    else
        HOST_USERLAND="unknown"
    fi
}

# -----------------------------------------------------------------------------
# Logging helpers
#   print_command    green   — command/action that will be executed
#   print_blue       blue    — section / informational
#   print_error      red     — errors (to stderr)
#   display_section  blue box
#   exit_with_error  red box, exit 1
# -----------------------------------------------------------------------------
print_command() { printf '%b%s%b\n' "$C_GREEN" "$1" "$C_RESET"; }
print_blue()    { printf '%b%s%b\n' "$C_BLUE"  "$1" "$C_RESET"; }
print_error()   { printf '%b%s%b\n' "$C_RED"   "$1" "$C_RESET" >&2; }

display_section() {
    print_blue ""
    print_blue "##########################################"
    print_blue "## $1"
    print_blue "##########################################"
    print_blue ""
}

exit_with_error() {
    print_error ""
    print_error "##########################################"
    print_error "## Error: $1"
    print_error "##########################################"
    print_error ""
    exit 1
}

# -----------------------------------------------------------------------------
# show_help
#   Prints the file header (lines between "dockerize.sh" and the next `set -e`
#   line) as help text — keeps help and documentation in a single place.
# -----------------------------------------------------------------------------
show_help() {
    sed -n '/^# ====/,/^set -euo pipefail/p' "$SCRIPT_PATH" \
        | sed -e 's/^# \{0,1\}//' -e '/^set -euo pipefail/d' -e '/^====/d'
}

# -----------------------------------------------------------------------------
# _set_if_unset <var_name> <value>
#   Sets <var_name> to <value> only when it is currently unset or empty.
#   Guarantees that user-supplied values always take priority over CI
#   auto-detected defaults.
# -----------------------------------------------------------------------------
_set_if_unset() {
    local name="$1" value="$2"
    if [[ -z "${!name:-}" && -n "$value" ]]; then
        export "$name=$value"
    fi
}

# -----------------------------------------------------------------------------
# detect_ci_platform
#   Identifies the active CI platform and maps its native environment
#   variables onto the script's internal CI_* variables. Does nothing when
#   no supported platform is detected.
#
#   Detection priority:
#     1. GitLab CI       (GITLAB_CI=true)
#     2. GitHub Actions  (GITHUB_ACTIONS=true)
#     3. Azure DevOps    (TF_BUILD=True)
#     4. Jenkins         (JENKINS_URL or JENKINS_HOME set)
#
#   Only the first match is applied. User-set values are preserved.
# -----------------------------------------------------------------------------
detect_ci_platform() {
    local platform=""

    # Helper: compose "<registry-host>/<project-path>" when both parts are
    # available; fall back to the project path alone otherwise. The result
    # is what downstream `<engine> push` expects as the image repository.
    _compose_reg_path() {
        local host="$1" path="$2"
        if [[ -n "$host" && -n "$path" ]]; then
            echo "${host}/${path}"
        else
            echo "$path"
        fi
    }

    if [[ "${GITLAB_CI:-}" == "true" ]]; then
        platform="GitLab CI"
        # GitLab exports CI_REGISTRY*, CI_PROJECT_PATH, CI_SERVER_HOST,
        # CI_PROJECT_NAMESPACE natively — nothing to remap. Prefer explicit
        # commit tag, fall back to ref slug.
        _set_if_unset REG_TAG "${CI_COMMIT_TAG:-${CI_COMMIT_REF_SLUG:-}}"
        _set_if_unset REG_PATH "$(_compose_reg_path "${CI_REGISTRY:-}" "${CI_PROJECT_PATH:-}")"

    elif [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
        platform="GitHub Actions"
        _set_if_unset CI_REGISTRY "ghcr.io"
        _set_if_unset CI_REGISTRY_USER "${GITHUB_ACTOR:-}"
        _set_if_unset CI_REGISTRY_PASSWORD "${GITHUB_TOKEN:-}"
        _set_if_unset CI_PROJECT_PATH "${GITHUB_REPOSITORY:-}"
        # GITHUB_REPOSITORY is "owner/repo"; namespace = owner.
        if [[ -n "${GITHUB_REPOSITORY:-}" ]]; then
            _set_if_unset CI_PROJECT_NAMESPACE "${GITHUB_REPOSITORY%%/*}"
        fi
        # GITHUB_SERVER_URL is a full URL (https://github.com); strip scheme.
        if [[ -n "${GITHUB_SERVER_URL:-}" ]]; then
            _set_if_unset CI_SERVER_HOST "${GITHUB_SERVER_URL#*://}"
        fi
        # Prefer tag name when GITHUB_REF is a tag ref.
        _set_if_unset REG_TAG "${GITHUB_REF_NAME:-}"
        _set_if_unset REG_PATH "$(_compose_reg_path "${CI_REGISTRY:-ghcr.io}" "${GITHUB_REPOSITORY:-}")"

    elif [[ "${TF_BUILD:-}" == "True" ]]; then
        platform="Azure DevOps Pipelines"
        _set_if_unset CI_REGISTRY_PASSWORD "${SYSTEM_ACCESSTOKEN:-}"
        _set_if_unset CI_REGISTRY_USER "${BUILD_REQUESTEDFORID:-${BUILD_REQUESTEDFOR:-}}"
        _set_if_unset CI_PROJECT_PATH "${BUILD_REPOSITORY_NAME:-}"
        _set_if_unset CI_PROJECT_NAMESPACE "${SYSTEM_TEAMPROJECT:-}"
        # SYSTEM_COLLECTIONURI is a URL (https://dev.azure.com/org/); strip scheme + trailing slash.
        if [[ -n "${SYSTEM_COLLECTIONURI:-}" ]]; then
            local host="${SYSTEM_COLLECTIONURI#*://}"
            host="${host%%/*}"
            _set_if_unset CI_SERVER_HOST "$host"
        fi
        # Prefer refs/tags/<name> -> <name>; else use short branch name.
        if [[ "${BUILD_SOURCEBRANCH:-}" == refs/tags/* ]]; then
            _set_if_unset REG_TAG "${BUILD_SOURCEBRANCH#refs/tags/}"
        else
            _set_if_unset REG_TAG "${BUILD_SOURCEBRANCHNAME:-}"
        fi
        # Compose "<registry>/<team-project>/<repo>" when CI_REGISTRY given.
        local az_project=""
        if [[ -n "${SYSTEM_TEAMPROJECT:-}" && -n "${BUILD_REPOSITORY_NAME:-}" ]]; then
            az_project="${SYSTEM_TEAMPROJECT}/${BUILD_REPOSITORY_NAME}"
        else
            az_project="${BUILD_REPOSITORY_NAME:-}"
        fi
        _set_if_unset REG_PATH "$(_compose_reg_path "${CI_REGISTRY:-}" "$az_project")"

    elif [[ -n "${JENKINS_URL:-}" || -n "${JENKINS_HOME:-}" ]]; then
        platform="Jenkins"
        # Jenkins credentials plugin exposes <ID>_USR / <ID>_PSW pairs.
        _set_if_unset CI_REGISTRY_USER "${DOCKER_REGISTRY_CREDS_USR:-${DOCKER_USERNAME:-}}"
        _set_if_unset CI_REGISTRY_PASSWORD "${DOCKER_REGISTRY_CREDS_PSW:-${DOCKER_PASSWORD:-}}"
        _set_if_unset CI_REGISTRY "${DOCKER_REGISTRY:-}"
        _set_if_unset CI_PROJECT_PATH "${JOB_NAME:-}"
        # Prefer an explicit git tag, else branch basename.
        if [[ -n "${GIT_TAG_NAME:-}" ]]; then
            _set_if_unset REG_TAG "${GIT_TAG_NAME}"
        elif [[ -n "${GIT_BRANCH:-}" ]]; then
            _set_if_unset REG_TAG "${GIT_BRANCH##*/}"
        fi
        _set_if_unset REG_PATH "$(_compose_reg_path "${CI_REGISTRY:-}" "${JOB_NAME:-}")"
    fi

    if [[ -n "$platform" ]]; then
        print_blue "CI platform detected: $platform"
    else
        print_blue "CI platform:         none (local run)"
    fi
}

# -----------------------------------------------------------------------------
# _have <cmd>     true if <cmd> is on PATH
# _sudo           echoes "sudo" when not root and sudo is available, else empty
# -----------------------------------------------------------------------------
_have() { command -v "$1" >/dev/null 2>&1; }
_sudo() {
    if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
        echo ""
    elif _have sudo; then
        echo "sudo"
    else
        echo ""
    fi
}

# -----------------------------------------------------------------------------
# install_engine
#   Attempts to install a container engine when none was found on PATH.
#   Only runs when DOCKERIZE_AUTO_INSTALL=1. Honours
#   DOCKERIZE_PREFERRED_ENGINE (default: podman). Open-source / free
#   engines are tried first; Docker Desktop and Rancher Desktop are
#   NEVER auto-installed.
#
#   Returns 0 when an engine is on PATH after the attempt, non-zero
#   otherwise. Caller is expected to re-probe via detect_engine after.
#
#   Platform handling:
#     - macos        : brew (cask "container" for Apple, formula "podman"
#                      and "nerdctl"). Skipped if brew is missing.
#     - linux-gnu    : apt-get / dnf / zypper depending on what is on PATH.
#     - linux-musl   : apk add.
#     - wsl          : same as the underlying linux distro.
#     - windows      : winget (RedHat.Podman). Skipped if winget missing.
#     - unknown      : skipped.
# -----------------------------------------------------------------------------
install_engine() {
    if [[ "${DOCKERIZE_AUTO_INSTALL:-0}" != "1" ]]; then
        return 1
    fi

    local preferred="${DOCKERIZE_PREFERRED_ENGINE:-container}"
    # Apple container first (skipped off macOS arm64), then OSS-first;
    # "preferred" floats to the front.
    local -a order=(container podman nerdctl docker)
    local -a final=("$preferred")
    local e
    for e in "${order[@]}"; do
        [[ "$e" == "$preferred" ]] && continue
        final+=("$e")
    done

    print_blue "Auto-install requested (DOCKERIZE_AUTO_INSTALL=1)."
    print_blue "Preference order: ${final[*]}"

    local sudo_cmd
    sudo_cmd="$(_sudo)"

    for e in "${final[@]}"; do
        case "$HOST_OS:$e" in
            macos:container)
                # Apple container CLI plus the docker CLI shim
                # (github.com/appautomaton/docker-for-apple-container).
                # Requires macOS 26+ Apple Silicon; the shim supports
                # Apple container 1.7.1 only. Fallback: signed .pkg.
                if [[ "$(uname -m 2>/dev/null)" != "arm64" ]]; then
                    print_blue "  Apple 'container' requires Apple Silicon -- skipping."
                    continue
                fi
                if _have brew; then
                    print_command "brew install container"
                    brew install container || continue
                    _apple_container_start || continue
                    print_command "brew install appautomaton/tap/docker-for-apple-container"
                    brew install appautomaton/tap/docker-for-apple-container \
                        || print_blue "  docker shim install failed -- continuing with native 'container'."
                    if _have container; then
                        CONTAINER_ENGINE=container
                        print_blue "Installed engine: container"
                        return 0
                    fi
                    continue
                fi
                _have curl || { print_blue "  curl missing -- cannot fetch Apple 'container' .pkg."; continue; }
                local pkg_url pkg_tmp
                pkg_url="$(curl -fsSL https://api.github.com/repos/apple/container/releases/latest 2>/dev/null \
                    | grep -o 'https://[^"]*\.pkg' | head -n1 || true)"
                if [[ -z "$pkg_url" ]]; then
                    print_blue "  Could not resolve latest Apple 'container' .pkg URL -- skipping."
                    continue
                fi
                pkg_tmp="$(mktemp -t container-pkg).pkg"
                print_command "curl -fsSL -o $pkg_tmp $pkg_url"
                curl -fsSL -o "$pkg_tmp" "$pkg_url" || { rm -f "$pkg_tmp"; continue; }
                print_command "$sudo_cmd installer -pkg $pkg_tmp -target /"
                $sudo_cmd installer -pkg "$pkg_tmp" -target / || { rm -f "$pkg_tmp"; continue; }
                rm -f "$pkg_tmp"
                ;;
            macos:podman|macos:nerdctl)
                _have brew || { print_blue "  brew missing -- cannot install $e."; continue; }
                print_command "brew install $e"
                brew install "$e" || continue
                if [[ "$e" == "podman" ]]; then
                    print_blue "  Note: run 'podman machine init && podman machine start' once before first use."
                fi
                ;;
            macos:docker)
                print_blue "  Docker Desktop on macOS is NOT auto-installed (EULA / GUI). Skipping."
                continue
                ;;
            linux-gnu:podman|linux-gnu:docker|wsl:podman|wsl:docker)
                local pkg="$e"
                [[ "$e" == "docker" ]] && pkg="docker.io"
                if _have apt-get; then
                    print_command "$sudo_cmd apt-get update && $sudo_cmd apt-get install -y $pkg"
                    if ! { $sudo_cmd apt-get update && $sudo_cmd apt-get install -y "$pkg"; }; then
                        continue
                    fi
                elif _have dnf; then
                    print_command "$sudo_cmd dnf install -y $e"
                    $sudo_cmd dnf install -y "$e" || continue
                elif _have yum; then
                    print_command "$sudo_cmd yum install -y $e"
                    $sudo_cmd yum install -y "$e" || continue
                elif _have zypper; then
                    print_command "$sudo_cmd zypper install -y $e"
                    $sudo_cmd zypper install -y "$e" || continue
                else
                    print_blue "  No supported package manager for $e on this distro."
                    continue
                fi
                ;;
            linux-musl:podman|linux-musl:docker)
                _have apk || { print_blue "  apk missing on Alpine -- skipping $e."; continue; }
                print_command "$sudo_cmd apk add --no-cache $e"
                $sudo_cmd apk add --no-cache "$e" || continue
                ;;
            linux-gnu:nerdctl|linux-musl:nerdctl|wsl:nerdctl)
                print_blue "  nerdctl auto-install on Linux requires manual tarball -- skipping."
                continue
                ;;
            windows:podman)
                _have winget || { print_blue "  winget missing -- cannot install podman on Windows."; continue; }
                print_command "winget install -e --id RedHat.Podman"
                winget install -e --id RedHat.Podman || continue
                ;;
            windows:*)
                print_blue "  $e on Windows is not auto-installed (requires admin / GUI). Skipping."
                continue
                ;;
            *:container)
                # Apple container only available on macOS Apple Silicon.
                continue
                ;;
            *)
                print_blue "  No auto-install recipe for $e on $HOST_OS."
                continue
                ;;
        esac

        # Probe whether the install actually placed the binary on PATH.
        if _have "$e"; then
            CONTAINER_ENGINE="$e"
            print_blue "Installed engine: $e"
            return 0
        fi
        print_error "Install of $e completed but '$e' is not on PATH."
    done

    return 1
}

# -----------------------------------------------------------------------------
# detect_engine
#   Populates CONTAINER_ENGINE if empty by probing: container (Apple),
#   podman, nerdctl, docker. Apple container is preferred on macOS; its
#   apiserver is started when not running.
#   Sets ENGINE_SUPPORTS_BUILDX and ENGINE_SUPPORTS_MANIFEST accordingly.
#   Sets BUILDAH_AVAILABLE when `buildah` is on PATH.
#   When nothing is found and DOCKERIZE_AUTO_INSTALL=1, calls install_engine
#   and re-probes. Exits with code 2 when still no engine is available.
# -----------------------------------------------------------------------------
_apple_container_start() {
    local ver
    ver="$(container --version 2>/dev/null || true)"
    if [[ "$ver" != *"1.7.1"* ]]; then
        print_blue "  Warning: docker-for-apple-container supports only Apple container 1.7.1 (found: ${ver:-unknown})."
    fi
    if container system status 2>/dev/null | grep -q running; then
        return 0
    fi
    print_command "container system start --enable-kernel-install"
    container system start --enable-kernel-install
}

detect_engine() {
    if [[ -z "$CONTAINER_ENGINE" ]]; then
        for candidate in container podman nerdctl docker; do
            if command -v "$candidate" >/dev/null 2>&1; then
                CONTAINER_ENGINE="$candidate"
                break
            fi
        done
    fi

    if [[ -z "$CONTAINER_ENGINE" ]] || ! command -v "$CONTAINER_ENGINE" >/dev/null 2>&1; then
        if install_engine; then
            : # CONTAINER_ENGINE was set by install_engine
        else
            print_error "No container engine found. Install docker, podman, nerdctl, or Apple 'container'."
            print_error "Tip: re-run with DOCKERIZE_AUTO_INSTALL=1 to attempt automatic installation."
            exit 2
        fi
    fi

    if [[ "$CONTAINER_ENGINE" == "container" ]]; then
        _apple_container_start || exit_with_error "Apple container apiserver could not be started."
    fi

    # Feature probes — all engines silently ignore unknown subcommands with
    # non-zero exit, so this is safe.
    if "$CONTAINER_ENGINE" buildx version >/dev/null 2>&1; then
        ENGINE_SUPPORTS_BUILDX=1
    fi
    if "$CONTAINER_ENGINE" manifest --help >/dev/null 2>&1; then
        ENGINE_SUPPORTS_MANIFEST=1
    fi
    if command -v buildah >/dev/null 2>&1; then
        BUILDAH_AVAILABLE=1
    fi

    print_blue "Container engine:    $CONTAINER_ENGINE"
    print_blue "  buildx supported:  $ENGINE_SUPPORTS_BUILDX"
    print_blue "  manifest supported:$ENGINE_SUPPORTS_MANIFEST"
    print_blue "  buildah available: $BUILDAH_AVAILABLE"
}

# -----------------------------------------------------------------------------
# sed_inplace <expr> <file>
#   Portable in-place sed. Does NOT use -i at all — instead writes to a
#   temporary file and moves it back. This works identically under:
#     - GNU sed     (Linux / Ubuntu / Windows Git Bash / WSL)
#     - BSD sed     (macOS)
#     - BusyBox sed (Alpine Linux, Docker images)
#   Avoids the BSD/GNU -i SUFFIX incompatibility entirely.
# -----------------------------------------------------------------------------
sed_inplace() {
    local expr="$1" file="$2"
    local tmp="${file}.sedtmp.$$"
    if sed "$expr" "$file" > "$tmp"; then
        mv "$tmp" "$file"
    else
        rm -f "$tmp"
        return 1
    fi
}

# -----------------------------------------------------------------------------
# fix_arch <arch>
#   Normalises a user-facing arch alias (e.g. "armv7", "x86") into the
#   canonical OCI platform string (e.g. "linux/arm/v7", "linux/386").
#   Echoes the canonical form.
# -----------------------------------------------------------------------------
fix_arch() {
    case "$1" in
        "x86"|"i386") echo "linux/386" ;;
        "arm32")      echo "linux/arm" ;;
        "armv8")      echo "linux/arm/v8" ;;
        "armv7")      echo "linux/arm/v7" ;;
        "armv6")      echo "linux/arm/v6" ;;
        "arm")        echo "linux/arm" ;;
        "arm64")      echo "linux/arm64" ;;
        "amd64")      echo "linux/amd64" ;;
        "riscv64")    echo "linux/riscv64" ;;
        *)            echo "$1" ;;
    esac
}

# -----------------------------------------------------------------------------
# arch_tag <platform> <base_tag>
#   Derives a platform-specific tag suffix, e.g.
#     arch_tag "linux/arm/v7" "latest" -> "armv7_latest"
# -----------------------------------------------------------------------------
arch_tag() {
    local platform="$1" base_tag="$2"
    local suffix
    suffix="${platform#linux/}"    # drop "linux/" prefix
    suffix="${suffix//\//}"         # collapse remaining slashes
    echo "${suffix}_${base_tag}"
}

# -----------------------------------------------------------------------------
# engine_build <build_file> <platform> <registry_path> <tag_name_arch>
#   Builds an image for one architecture. Selects buildx (docker/nerdctl),
#   native podman build, or buildah — whichever is available.
#   Returns 0 on success, non-zero on failure.
# -----------------------------------------------------------------------------
engine_build() {
    local build_file="$1" platform="$2" registry_path="$3" tag_name_arch="$4"
    local full_tag="${registry_path}:${tag_name_arch}"
    local no_cache_flag="--no-cache"

    if [[ "${NO_CACHE:-1}" == "0" ]]; then
        no_cache_flag=""
    fi

    # BUILD_ARGS="K1=V1 K2=V2": passed as --build-arg (values are not printed).
    local build_args=() kv
    for kv in ${BUILD_ARGS:-}; do
        build_args+=(--build-arg "$kv")
    done
    # BUILD_SECRETS="ID=ENVVAR ...": passed as BuildKit secret from the env var
    # (not stored in the image or its history).
    for kv in ${BUILD_SECRETS:-}; do
        build_args+=(--secret "id=${kv%%=*},env=${kv#*=}")
    done

    case "$CONTAINER_ENGINE" in
        docker|nerdctl|container)
            if [[ "$ENGINE_SUPPORTS_BUILDX" == "1" ]]; then
                print_command "$CONTAINER_ENGINE buildx build $no_cache_flag --load --platform $platform -t $full_tag -f $build_file ."
                DOCKER_CLI_EXPERIMENTAL=enabled \
                    "$CONTAINER_ENGINE" buildx build $no_cache_flag --load ${build_args[@]+"${build_args[@]}"} \
                    --platform "$platform" \
                    --output "type=docker,name=${full_tag}" \
                    -f "$build_file" .
            else
                print_command "$CONTAINER_ENGINE build $no_cache_flag --platform $platform -t $full_tag -f $build_file ."
                "$CONTAINER_ENGINE" build $no_cache_flag ${build_args[@]+"${build_args[@]}"} \
                    --platform "$platform" \
                    -t "$full_tag" \
                    -f "$build_file" .
            fi
            ;;
        podman)
            if [[ "$BUILDAH_AVAILABLE" == "1" ]]; then
                print_command "buildah bud $no_cache_flag --platform $platform -t $full_tag -f $build_file ."
                buildah bud $no_cache_flag ${build_args[@]+"${build_args[@]}"} \
                    --platform "$platform" \
                    -t "$full_tag" \
                    -f "$build_file" .
            else
                print_command "podman build $no_cache_flag --platform $platform -t $full_tag -f $build_file ."
                podman build $no_cache_flag ${build_args[@]+"${build_args[@]}"} \
                    --platform "$platform" \
                    -t "$full_tag" \
                    -f "$build_file" .
            fi
            ;;
        *)
            exit_with_error "Unsupported engine: $CONTAINER_ENGINE"
            ;;
    esac
}

# -----------------------------------------------------------------------------
# engine_push <full_tag>
#   Pushes an image, honouring NO_PUSH=1 for local-only builds.
# -----------------------------------------------------------------------------
engine_push() {
    local full_tag="$1"
    if [[ "${NO_PUSH:-0}" == "1" ]]; then
        print_blue "NO_PUSH=1 — skipping push of $full_tag"
        return 0
    fi
    print_command "$CONTAINER_ENGINE push $full_tag"
    "$CONTAINER_ENGINE" push "$full_tag"
}

# -----------------------------------------------------------------------------
# apply_dependency_proxy <file>
#   If DEPENDENCY_PROXY is set, prefixes Docker Hub base images in <file>
#   (FROM lines and "ARG *_BASE=" / "ARG *_IMAGE=" defaults) with the proxy.
#   Skipped: "scratch", earlier build-stage names, values containing "$", and
#   images that already name a registry (first path part has "." or ":").
#   The build falls back to the unmodified references via strip_dependency_proxy.
# -----------------------------------------------------------------------------
apply_dependency_proxy() {
    local file="$1" proxy="${DEPENDENCY_PROXY:-}"
    [[ -n "$proxy" ]] || return 0
    awk -v proxy="$proxy" '
        function needs_proxy(img,   first) {
            if (img == "" || img == "scratch" || index(img, "$") > 0) return 0
            if (img in stages) return 0
            first = img; sub(/\/.*/, "", first)
            if (index(img, "/") > 0 && (index(first, ".") > 0 || index(first, ":") > 0 || first == "localhost")) return 0
            return 1
        }
        {
            line = $0
            if (match(line, /^[Ff][Rr][Oo][Mm][ \t]+/)) {
                rest = substr(line, RLENGTH + 1)
                head = substr(line, 1, RLENGTH)
                while (substr(rest, 1, 2) == "--") {      # skip flags such as --platform=...
                    n = index(rest, " "); if (n == 0) break
                    head = head substr(rest, 1, n); rest = substr(rest, n + 1)
                }
                split(rest, parts, /[ \t]+/)
                img = parts[1]
                if (needs_proxy(img)) line = head proxy "/" rest
                if (tolower(parts[2]) == "as" && parts[3] != "") stages[parts[3]] = 1
            } else if (match(line, /^[Aa][Rr][Gg][ \t]+[A-Za-z0-9_]*(_BASE|_IMAGE)=/)) {
                head = substr(line, 1, RLENGTH); img = substr(line, RLENGTH + 1)
                if (needs_proxy(img)) line = head proxy "/" img
            }
            print line
        }' "$file" > "${file}.proxy" && mv "${file}.proxy" "$file"
}

# -----------------------------------------------------------------------------
# strip_dependency_proxy <file>
#   Removes a dependency-proxy prefix (<host>/<group>/dependency_proxy/containers/
#   or the value of DEPENDENCY_PROXY) from image references in <file>.
#   Returns 0 if the file changed, 1 if there was nothing to strip.
# -----------------------------------------------------------------------------
strip_dependency_proxy() {
    local file="$1" before after
    before="$(cat "$file")"
    if [[ -n "${DEPENDENCY_PROXY:-}" ]]; then
        sed_inplace "s|${DEPENDENCY_PROXY}/||g" "$file"
    fi
    sed_inplace "s|[A-Za-z0-9.:_-]*/[A-Za-z0-9._/-]*/dependency_proxy/containers/||g" "$file"
    after="$(cat "$file")"
    [[ "$before" != "$after" ]]
}

# -----------------------------------------------------------------------------
# docker_build <build_folder_or_file> <arch> <registry_path> <tag>
#   High-level per-architecture build:
#     1. Resolve Dockerfile path.
#     2. Copy to a .tmp sibling so CI_* token substitution never mutates the
#        original.
#     3. Substitute CI_SERVER_HOST / CI_REGISTRY / CI_PROJECT_NAMESPACE.
#     4. Call engine_build, then engine_push.
#     5. Remove the .tmp copy (trap-safe cleanup).
# -----------------------------------------------------------------------------
docker_build() {
    local build_folder="$1" arch="$2" registry_path="$3" tag_name="${4:-$DEFAULT_TAG}"
    local platform build_file tag_name_arch

    platform="$(fix_arch "$arch")"
    tag_name_arch="$(arch_tag "$platform" "$tag_name")"

    if [[ -f "$build_folder" ]]; then
        build_file="$build_folder"
    else
        build_file="${build_folder}/Dockerfile"
    fi

    if [[ ! -f "$build_file" ]]; then
        return 0  # Nothing to build for this path — quietly skip.
    fi

    display_section "Building for $platform"
    echo "build_file=$build_file"
    echo "platform=$platform"
    echo "registry_path=$registry_path"
    echo "tag_name=$tag_name"
    echo "tag_name_arch=$tag_name_arch"

    local tmp_file="${build_file}.tmp"
    cp "$build_file" "$tmp_file"
    # Ensure the tmp file is removed even on failure.
    trap 'rm -f "'"$tmp_file"'"' RETURN

    # Substitute CI tokens (values default to empty if unset — :- guards -u).
    sed_inplace "s|\$CI_SERVER_HOST|${CI_SERVER_HOST:-}|g"           "$tmp_file"
    sed_inplace "s|\${CI_SERVER_HOST}|${CI_SERVER_HOST:-}|g"         "$tmp_file"
    sed_inplace "s|\$CI_REGISTRY|${CI_REGISTRY:-}|g"                 "$tmp_file"
    sed_inplace "s|\${CI_REGISTRY}|${CI_REGISTRY:-}|g"               "$tmp_file"
    sed_inplace "s|\$CI_PROJECT_NAMESPACE|${CI_PROJECT_NAMESPACE:-}|g"   "$tmp_file"
    sed_inplace "s|\${CI_PROJECT_NAMESPACE}|${CI_PROJECT_NAMESPACE:-}|g" "$tmp_file"

    # Pull Docker Hub base images through the dependency proxy when one is configured
    # (DEPENDENCY_PROXY); a failed build is retried without it (see below).
    apply_dependency_proxy "$tmp_file"

    # Explicit error propagation: when callers wrap docker_build in `if ...;
    # then` to enable per-arch skip-on-failure mode, bash's `set -e` is
    # suppressed inside the conditional and a failure of engine_build would
    # otherwise be silently swallowed. Check explicitly and return non-zero
    # so the caller can decide whether to abort or skip.
    if ! engine_build "$tmp_file" "$platform" "$registry_path" "$tag_name_arch"; then
        # A dependency-proxy base image that cannot be resolved must not fail the build:
        # retry once with the proxy prefix removed (public registry, e.g. Docker Hub).
        if strip_dependency_proxy "$tmp_file"; then
            print_error "Build failed - retrying with dependency proxy prefix removed (public base images)."
            if engine_build "$tmp_file" "$platform" "$registry_path" "$tag_name_arch"; then
                engine_push "${registry_path}:${tag_name_arch}" || { rm -f "$tmp_file"; trap - RETURN; return 1; }
                rm -f "$tmp_file"
                trap - RETURN
                return 0
            fi
        fi
        rm -f "$tmp_file"
        trap - RETURN
        return 1
    fi
    if ! engine_push "${registry_path}:${tag_name_arch}"; then
        rm -f "$tmp_file"
        trap - RETURN
        return 1
    fi

    rm -f "$tmp_file"
    trap - RETURN
}

# -----------------------------------------------------------------------------
# manifest_get_registry_info <arch> <registry_path> <tag>
#   Echoes the full per-arch image reference (e.g. repo:amd64_latest).
# -----------------------------------------------------------------------------
manifest_get_registry_info() {
    local arch="$1" registry_path="$2" tag_name="${3:-$DEFAULT_TAG}"
    local platform tag_name_arch
    platform="$(fix_arch "$arch")"
    tag_name_arch="$(arch_tag "$platform" "$tag_name")"
    echo "${registry_path}:${tag_name_arch}"
}

# -----------------------------------------------------------------------------
# manifest_create <registry_path> <tag> <per-arch refs...>
#   Creates a manifest list. Supports docker/podman/nerdctl `manifest create`.
# -----------------------------------------------------------------------------
manifest_create() {
    local registry_path="$1" tag_name="$2"
    shift 2
    display_section "Creating manifest"
    echo "registry_path=$registry_path"
    echo "tag_name=$tag_name"
    echo "members=$*"

    if [[ "$ENGINE_SUPPORTS_MANIFEST" != "1" ]]; then
        print_error "Engine $CONTAINER_ENGINE does not support 'manifest' — skipping manifest creation."
        return 0
    fi
    print_command "$CONTAINER_ENGINE manifest create ${registry_path}:${tag_name} $*"
    "$CONTAINER_ENGINE" manifest create "${registry_path}:${tag_name}" "$@"
}

# -----------------------------------------------------------------------------
# manifest_annotate <arch> <registry_path> <tag>
#   Annotates the manifest entry with OS/arch/variant.
# -----------------------------------------------------------------------------
manifest_annotate() {
    local arch="$1" registry_path="$2" tag_name="${3:-$DEFAULT_TAG}"
    local platform build_os build_arch build_variant tag_name_arch
    platform="$(fix_arch "$arch")"
    build_os="$(echo "$platform" | awk -F'/' '{print $1}')"
    build_arch="$(echo "$platform" | awk -F'/' '{print $2}')"
    build_variant="$(echo "$platform" | awk -F'/' '{print $3}')"
    tag_name_arch="$(arch_tag "$platform" "$tag_name")"

    if [[ "$ENGINE_SUPPORTS_MANIFEST" != "1" ]]; then
        return 0
    fi

    local -a params=()
    [[ -n "$build_os"      ]] && params+=(--os      "$build_os")
    [[ -n "$build_arch"    ]] && params+=(--arch    "$build_arch")
    [[ -n "$build_variant" ]] && params+=(--variant "$build_variant")

    display_section "Annotate for $platform"
    print_command "$CONTAINER_ENGINE manifest annotate ${registry_path}:${tag_name} ${registry_path}:${tag_name_arch} ${params[*]}"
    "$CONTAINER_ENGINE" manifest annotate \
        "${registry_path}:${tag_name}" \
        "${registry_path}:${tag_name_arch}" \
        "${params[@]}"
}

# -----------------------------------------------------------------------------
# manifest_push <registry_path> <tag>
# -----------------------------------------------------------------------------
manifest_push() {
    local registry_path="$1" tag_name="$2"
    if [[ "${NO_PUSH:-0}" == "1" ]]; then
        print_blue "NO_PUSH=1 — skipping manifest push."
        return 0
    fi
    if [[ "$ENGINE_SUPPORTS_MANIFEST" != "1" ]]; then
        return 0
    fi
    display_section "Pushing manifest"
    print_command "$CONTAINER_ENGINE manifest push --purge ${registry_path}:${tag_name}"
    "$CONTAINER_ENGINE" manifest push --purge "${registry_path}:${tag_name}"
}

# -----------------------------------------------------------------------------
# registry_login
#   Logs into the registry if CI_REGISTRY_USER + CI_REGISTRY_PASSWORD are set.
#   Uses --password-stdin to avoid leaking the password into the process list.
# -----------------------------------------------------------------------------
registry_login() {
    if [[ -n "${CI_REGISTRY_USER:-}" && -n "${CI_REGISTRY_PASSWORD:-}" && -n "${CI_REGISTRY:-}" ]]; then
        print_command "$CONTAINER_ENGINE login -u $CI_REGISTRY_USER --password-stdin $CI_REGISTRY"
        printf '%s' "$CI_REGISTRY_PASSWORD" \
            | "$CONTAINER_ENGINE" login -u "$CI_REGISTRY_USER" --password-stdin "$CI_REGISTRY"
    fi
}

# -----------------------------------------------------------------------------
# init_buildx
#   Initialises the buildx builder + QEMU emulation. Only runs for engines
#   that support buildx and only if multi-arch is actually requested.
# -----------------------------------------------------------------------------
init_buildx() {
    if [[ "$ENGINE_SUPPORTS_BUILDX" != "1" ]]; then
        return 0
    fi
    # tonistiigi/binfmt is the maintained Docker-recommended installer (current qemu, works
    # with Debian trixie arm64 images); multiarch/qemu-user-static is only the fallback.
    print_command "$CONTAINER_ENGINE run --rm --privileged tonistiigi/binfmt --install all"
    "$CONTAINER_ENGINE" run --rm --privileged tonistiigi/binfmt --install all \
        || "$CONTAINER_ENGINE" run --rm --privileged multiarch/qemu-user-static --reset -p yes || true

    # Re-use existing builder if already created.
    if ! "$CONTAINER_ENGINE" buildx inspect multiarch >/dev/null 2>&1; then
        print_command "$CONTAINER_ENGINE buildx create --name multiarch --driver docker-container --use"
        "$CONTAINER_ENGINE" buildx create --name multiarch --driver docker-container --use
    else
        "$CONTAINER_ENGINE" buildx use multiarch
    fi
    "$CONTAINER_ENGINE" buildx inspect --bootstrap
}

# -----------------------------------------------------------------------------
# gen_env_file <file>
#   Writes effective build config to <file> for later `--env <file>` runs.
# -----------------------------------------------------------------------------
gen_env_file() {
    local env_file="${1:-.default.env}"
    local reg_path="${REG_PATH:-${CI_PROJECT_PATH:-$(basename "$WORKING_DIRECTORY")}}"
    local reg_tag="${REG_TAG:-$DEFAULT_TAG}"
    local registry="${CI_REGISTRY:-$DEFAULT_REGISTRY}"
    local platforms="${PLATFORMS:-$DEFAULT_PLATFORMS}"

    {
        echo "CI_REGISTRY_USER=${CI_REGISTRY_USER:-}"
        echo "CI_REGISTRY_PASSWORD=${CI_REGISTRY_PASSWORD:-}"
        echo "CI_REGISTRY=$registry"
        echo "REG_PATH=$reg_path"
        echo "REG_TAG=$reg_tag"
        echo "PLATFORMS=$platforms"
    } > "$env_file"

    print_blue "Wrote $env_file"
}

# -----------------------------------------------------------------------------
# create_local_registry
#   Starts a local insecure registry on :5000 — useful for offline testing.
# -----------------------------------------------------------------------------
create_local_registry() {
    detect_engine
    print_command "$CONTAINER_ENGINE run -d -p 5000:5000 --restart=always --name registry registry:2"
    "$CONTAINER_ENGINE" run -d -p 5000:5000 --restart=always --name registry registry:2
}

# -----------------------------------------------------------------------------
# discover_dockerfile
#   Recursively searches the current working directory for a Dockerfile when
#   neither the per-arch lookup chain nor ./Dockerfile produced a match.
#   Matches (case-insensitive): Dockerfile, Dockerfile.*, *.Dockerfile.
#   Skips: .git, node_modules, tmp, .tmp files, and any .tmp sibling files
#   created by docker_build itself.
#   Ranking: shallower paths win; ties broken alphabetically.
#   Echoes the absolute path of the best candidate on stdout, or nothing
#   when no candidate is found. Lists all candidates on stderr for
#   transparency.
# -----------------------------------------------------------------------------
discover_dockerfile() {
    local root="$PWD"
    local -a matches=()

    if command -v find >/dev/null 2>&1; then
        # Portable find: -iname is supported on both BSD and GNU find.
        # -prune skips noisy directories cleanly before descending into them.
        while IFS= read -r line; do
            matches+=("$line")
        done < <(
            find "$root" \
                \( -type d \( -name .git -o -name node_modules -o -name tmp \) -prune \) \
                -o \
                \( -type f \
                   \( -iname 'Dockerfile' -o -iname 'Dockerfile.*' -o -iname '*.Dockerfile' \) \
                   ! -iname '*.tmp' \
                   -print \) 2>/dev/null
        )
    else
        # Fallback: bash globstar. Slower and less precise but dependency-free.
        # Requires bash 4+. macOS default bash is 3.2 (no globstar) — in that
        # case we give up silently. In practice this branch is almost never
        # reached because `find` is present on every supported platform.
        if ! shopt -s globstar 2>/dev/null; then
            return 0
        fi
        shopt -s nullglob nocaseglob
        local f
        for f in "$root"/**/Dockerfile "$root"/**/Dockerfile.* "$root"/**/*.Dockerfile; do
            [[ -f "$f" ]] || continue
            [[ "$f" == *.tmp ]] && continue
            [[ "$f" == *"/.git/"* ]] && continue
            [[ "$f" == *"/node_modules/"* ]] && continue
            [[ "$f" == *"/tmp/"* ]] && continue
            matches+=("$f")
        done
        shopt -u globstar nocaseglob
    fi

    [[ "${#matches[@]}" -eq 0 ]] && return 0

    # Rank by depth (count "/" in the path relative to $root), then alpha.
    local -a ranked=()
    local m depth rel
    for m in "${matches[@]}"; do
        rel="${m#"$root"/}"
        depth="${rel//[^\/]/}"
        ranked+=("${#depth} $m")
    done

    # Sort: numeric depth ASC, then path ASC.
    local best
    best="$(printf '%s\n' "${ranked[@]}" | LC_ALL=C sort -k1,1n -k2,2 | head -n1 | cut -d' ' -f2-)"

    # Report all candidates to stderr so the user can see alternatives.
    if [[ "${#matches[@]}" -gt 1 ]]; then
        print_blue "Dockerfile auto-discovery found ${#matches[@]} candidates:" >&2
        for m in "${matches[@]}"; do
            print_blue "  - $m" >&2
        done
    fi

    echo "$best"
}

# -----------------------------------------------------------------------------
# try_build_arch <arch> <registry_path> <tag>
#   Attempts every Dockerfile lookup location for <arch>. Returns 0 on success.
#   Echoes the per-arch image ref on stdout when a build succeeded; empty
#   string otherwise.
# -----------------------------------------------------------------------------
try_build_arch() {
    local arch="$1" registry_path="$2" tag="$3"
    local platform build_arch
    platform="$(fix_arch "$arch")"
    build_arch="$(echo "$platform" | awk -F'/' '{print $2}')"

    # Candidate locations for the Dockerfile, in priority order.
    local -a candidates=(
        "./$platform"
        "./Dockerfile.${build_arch}"
        "./arch/Dockerfile.${build_arch}"
        "./arch/${build_arch}"
        "./arch/$platform"
    )

    local candidate
    for candidate in "${candidates[@]}"; do
        if [[ -f "$candidate" || -f "$candidate/Dockerfile" ]]; then
            # Propagate docker_build's exit code so callers in `if` context
            # (skip-on-failure mode) can detect actual build failures rather
            # than just "no Dockerfile found".
            if docker_build "$candidate" "$arch" "$registry_path" "$tag"; then
                return 0
            else
                return 1
            fi
        fi
    done
    return 1
}

# -----------------------------------------------------------------------------
# detect_release_branch
#   Resolves the current git branch name across all supported CI platforms
#   plus local runs, and decides whether it is a "release-style" branch.
#
#   Echoes the branch name on stdout when a release branch is detected;
#   nothing otherwise. Returns 0 always (callers test the captured string).
#
#   Detection order (first non-empty wins):
#     1. GitLab CI       $CI_COMMIT_REF_NAME (skipped if $CI_COMMIT_TAG set,
#                        which means this build is for a git tag, not a branch).
#     2. GitHub Actions  $GITHUB_REF_NAME, only when $GITHUB_REF starts with
#                        refs/heads/ (tag refs are skipped).
#     3. Azure DevOps    $BUILD_SOURCEBRANCHNAME, only when $BUILD_SOURCEBRANCH
#                        starts with refs/heads/ (tag builds are skipped).
#     4. Jenkins         basename of $GIT_BRANCH (origin/ stripped),
#                        skipped when $GIT_TAG_NAME is set.
#     5. Local           `git rev-parse --abbrev-ref HEAD`,
#                        skipped on detached HEAD ("HEAD") or when git is
#                        unavailable / not a git repo.
#
#   Release-branch patterns:
#     main | master | release | release/* | releases/* | release-*
# -----------------------------------------------------------------------------
detect_release_branch() {
    local branch=""

    if [[ -n "${CI_COMMIT_REF_NAME:-}" && -z "${CI_COMMIT_TAG:-}" ]]; then
        branch="$CI_COMMIT_REF_NAME"
    elif [[ -n "${GITHUB_REF_NAME:-}" && "${GITHUB_REF:-}" == refs/heads/* ]]; then
        branch="$GITHUB_REF_NAME"
    elif [[ -n "${BUILD_SOURCEBRANCHNAME:-}" && "${BUILD_SOURCEBRANCH:-}" == refs/heads/* ]]; then
        branch="$BUILD_SOURCEBRANCHNAME"
    elif [[ -n "${GIT_BRANCH:-}" && -z "${GIT_TAG_NAME:-}" ]]; then
        # Jenkins exposes "origin/main" style refs.
        branch="${GIT_BRANCH##*/}"
    elif command -v git >/dev/null 2>&1; then
        local local_branch=""
        local_branch="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
        if [[ -n "$local_branch" && "$local_branch" != "HEAD" ]]; then
            branch="$local_branch"
        fi
    fi

    [[ -z "$branch" ]] && return 0

    case "$branch" in
        main|master|release)            echo "$branch" ;;
        release/*|releases/*|release-*) echo "$branch" ;;
        *)                              : ;;  # not a release branch
    esac
    return 0
}

# -----------------------------------------------------------------------------
# engine_tag <source_ref> <target_ref>
#   Adds a second tag to an existing local image. Works for docker, podman,
#   nerdctl. buildah uses `buildah tag` with the same semantics.
# -----------------------------------------------------------------------------
engine_tag() {
    local source_ref="$1" target_ref="$2"
    case "$CONTAINER_ENGINE" in
        docker|nerdctl|podman|container)
            print_command "$CONTAINER_ENGINE tag $source_ref $target_ref"
            "$CONTAINER_ENGINE" tag "$source_ref" "$target_ref"
            ;;
        *)
            exit_with_error "Unsupported engine for tag: $CONTAINER_ENGINE"
            ;;
    esac
}

# -----------------------------------------------------------------------------
# push_latest_tag <reg_path> <base_tag> <branch> <archs...>
#   Implements the "automatic :latest tag on release branches" feature.
#   For every arch in <archs...>, re-tags the existing built image
#     <reg_path>:<arch_tag(platform, base_tag)>
#   as
#     <reg_path>:<arch_tag(platform, "latest")>
#   pushes it, and finally builds + pushes an additional multi-arch
#   manifest at <reg_path>:latest. Honours NO_PUSH via engine_push /
#   manifest_push.
# -----------------------------------------------------------------------------
push_latest_tag() {
    local reg_path="$1" base_tag="$2" branch="$3"
    shift 3
    local -a archs=("$@")

    display_section "Release branch '$branch' detected -- adding :latest tag"

    local latest_members=""
    local arch platform src_ref dst_ref
    for arch in "${archs[@]}"; do
        [[ -z "$arch" ]] && continue
        platform="$(fix_arch "$arch")"
        src_ref="${reg_path}:$(arch_tag "$platform" "$base_tag")"
        dst_ref="${reg_path}:$(arch_tag "$platform" "latest")"

        if ! engine_tag "$src_ref" "$dst_ref"; then
            print_error "Failed to tag $src_ref as $dst_ref -- skipping latest for $arch."
            continue
        fi
        if ! engine_push "$dst_ref"; then
            print_error "Failed to push $dst_ref -- skipping manifest entry for $arch."
            continue
        fi
        latest_members="$dst_ref $latest_members"
    done

    if [[ -z "${latest_members// }" ]]; then
        print_error "No per-arch :latest images were pushed -- skipping :latest manifest."
        return 0
    fi

    # shellcheck disable=SC2086
    manifest_create "$reg_path" "latest" $latest_members
    for arch in "${archs[@]}"; do
        [[ -z "$arch" ]] && continue
        manifest_annotate "$arch" "$reg_path" "latest"
    done
    manifest_push "$reg_path" "latest"
}

# -----------------------------------------------------------------------------
# detect_commit_tags
#   Echoes the git tags that point at the current commit, one per line.
#   Returns 0 always (callers iterate over the captured output).
#
#   Detection order (first non-empty source wins):
#     1. GitLab CI       $CI_COMMIT_TAG
#     2. GitHub Actions  $GITHUB_REF_NAME, only when $GITHUB_REF starts with
#                        refs/tags/
#     3. Azure DevOps    $BUILD_SOURCEBRANCHNAME, only when
#                        $BUILD_SOURCEBRANCH starts with refs/tags/
#     4. Jenkins         $GIT_TAG_NAME
#     5. Local           `git tag --points-at HEAD` (zero, one, or many)
# -----------------------------------------------------------------------------
detect_commit_tags() {
    if [[ -n "${CI_COMMIT_TAG:-}" ]]; then
        echo "$CI_COMMIT_TAG"
        return 0
    fi
    if [[ -n "${GITHUB_REF_NAME:-}" && "${GITHUB_REF:-}" == refs/tags/* ]]; then
        echo "$GITHUB_REF_NAME"
        return 0
    fi
    if [[ -n "${BUILD_SOURCEBRANCHNAME:-}" && "${BUILD_SOURCEBRANCH:-}" == refs/tags/* ]]; then
        echo "$BUILD_SOURCEBRANCHNAME"
        return 0
    fi
    if [[ -n "${GIT_TAG_NAME:-}" ]]; then
        echo "$GIT_TAG_NAME"
        return 0
    fi
    if command -v git >/dev/null 2>&1; then
        git tag --points-at HEAD 2>/dev/null || true
    fi
    return 0
}

# -----------------------------------------------------------------------------
# push_commit_tag <reg_path> <base_tag> <commit_tag> <archs...>
#   Implements the "automatic git-tag tag" feature for a single git
#   tag. For every arch in <archs...>, re-tags the existing built image
#     <reg_path>:<arch_tag(platform, base_tag)>
#   as
#     <reg_path>:<arch_tag(platform, commit_tag)>
#   pushes it, and finally builds + pushes a multi-arch manifest at
#     <reg_path>:<commit_tag>
#   Honours NO_PUSH via engine_push / manifest_push.
# -----------------------------------------------------------------------------
push_commit_tag() {
    local reg_path="$1" base_tag="$2" commit_tag="$3"
    shift 3
    local -a archs=("$@")

    display_section "Commit equals git tag '$commit_tag' -- adding extra tag"

    local tag_members=""
    local arch platform src_ref dst_ref
    for arch in "${archs[@]}"; do
        [[ -z "$arch" ]] && continue
        platform="$(fix_arch "$arch")"
        src_ref="${reg_path}:$(arch_tag "$platform" "$base_tag")"
        dst_ref="${reg_path}:$(arch_tag "$platform" "$commit_tag")"

        if ! engine_tag "$src_ref" "$dst_ref"; then
            print_error "Failed to tag $src_ref as $dst_ref -- skipping $commit_tag for $arch."
            continue
        fi
        if ! engine_push "$dst_ref"; then
            print_error "Failed to push $dst_ref -- skipping manifest entry for $arch."
            continue
        fi
        tag_members="$dst_ref $tag_members"
    done

    if [[ -z "${tag_members// }" ]]; then
        print_error "No per-arch images for tag '$commit_tag' were pushed -- skipping manifest."
        return 0
    fi

    # shellcheck disable=SC2086
    manifest_create "$reg_path" "$commit_tag" $tag_members
    for arch in "${archs[@]}"; do
        [[ -z "$arch" ]] && continue
        manifest_annotate "$arch" "$reg_path" "$commit_tag"
    done
    manifest_push "$reg_path" "$commit_tag"
}

# =============================================================================
# Main
# =============================================================================
main() {
    # ---- Pre-parse options consumed before the engine/CI detection --------
    # Handle early-exit subcommands and the new --chdir / --file options
    # first so that they can also be combined with --env, etc.
    local chdir="${DOCKERIZE_WORKDIR:-}"
    local dockerfile_override="${DOCKERIZE_DOCKERFILE:-}"
    local -a positional=()

    while [[ $# -gt 0 ]]; do
        case "$1" in
            --help|-h)
                show_help
                exit 0
                ;;
            --gen-env-file)
                gen_env_file "${2:-}"
                exit 0
                ;;
            --env)
                if [[ -z "${2:-}" || "${2##*.}" != "env" ]]; then
                    exit_with_error "--env requires a path to a *.env file."
                fi
                # shellcheck disable=SC1090
                source "$2"
                shift 2
                ;;
            --create-local-registry)
                create_local_registry
                exit 0
                ;;
            -C|--chdir)
                [[ -z "${2:-}" ]] && exit_with_error "$1 requires a directory argument."
                chdir="$2"
                shift 2
                ;;
            --chdir=*)
                chdir="${1#*=}"
                shift
                ;;
            -f|--file)
                [[ -z "${2:-}" ]] && exit_with_error "$1 requires a Dockerfile path."
                dockerfile_override="$2"
                shift 2
                ;;
            --file=*)
                dockerfile_override="${1#*=}"
                shift
                ;;
            -e|--engine)
                [[ -z "${2:-}" ]] && exit_with_error "$1 requires an engine name (docker|podman|nerdctl|container)."
                CONTAINER_ENGINE="$2"
                shift 2
                ;;
            --engine=*)
                CONTAINER_ENGINE="${1#*=}"
                shift
                ;;
            --)
                shift
                while [[ $# -gt 0 ]]; do positional+=("$1"); shift; done
                ;;
            -*)
                exit_with_error "Unknown option: $1 (see --help)"
                ;;
            *)
                positional+=("$1")
                shift
                ;;
        esac
    done

    # ---- Resolve working / context directory ------------------------------
    if [[ -n "$chdir" ]]; then
        [[ -d "$chdir" ]] || exit_with_error "--chdir directory does not exist: $chdir"
        WORKING_DIRECTORY="$(cd "$chdir" && pwd)"
    fi
    cd "$WORKING_DIRECTORY"

    # ---- Validate explicit engine choice (--engine / CONTAINER_ENGINE) ----
    if [[ -n "$CONTAINER_ENGINE" ]]; then
        case "$CONTAINER_ENGINE" in
            docker|podman|nerdctl|container) : ;;
            *) exit_with_error "Unknown engine: $CONTAINER_ENGINE (allowed: docker|podman|nerdctl|container)" ;;
        esac
    fi

    # ---- Resolve explicit Dockerfile override ----------------------------
    if [[ -n "$dockerfile_override" ]]; then
        # Make absolute if relative.
        if [[ "$dockerfile_override" != /* ]]; then
            dockerfile_override="${WORKING_DIRECTORY}/${dockerfile_override}"
        fi
        [[ -f "$dockerfile_override" ]] || exit_with_error "--file not found: $dockerfile_override"
    fi

    # ---- Detect engine & print version ------------------------------------
    display_section "Dockerize Script, Version: $DOCKERIZE_VERSION"
    print_blue "Working directory:   $WORKING_DIRECTORY"
    if [[ -n "$dockerfile_override" ]]; then
        print_blue "Dockerfile override: $dockerfile_override"
    fi
    detect_host_os
    print_blue "Host OS:             $HOST_OS"
    print_blue "Host userland:       $HOST_USERLAND"
    detect_ci_platform
    detect_engine

    # ---- Resolve registry path + tag --------------------------------------
    local reg_path="${positional[0]:-${REG_PATH:-}}"
    local reg_tag="${positional[1]:-${REG_TAG:-}}"

    if [[ -z "$reg_path" ]]; then
        echo "Warning: no REGISTRY_PATH given; no CI platform detected."
        echo "----- falling back to working directory basename -----"
        reg_path="$(basename "$WORKING_DIRECTORY")"
    fi
    if [[ -z "$reg_tag" ]]; then
        echo "Warning: no TAG given; no CI platform detected."
        echo "----- falling back to '$DEFAULT_TAG' -----"
        reg_tag="$DEFAULT_TAG"
    fi

    # ---- Resolve platform list --------------------------------------------
    # platforms_explicit: 1 when the user set PLATFORMS via env (or --env
    # file), 0 when we fall back to the built-in default arch list. In
    # explicit mode any per-platform build failure aborts (strict — user
    # asked for these specific platforms). In default mode failures for
    # individual platforms are downgraded to a warning + skip; the run
    # still succeeds as long as at least one platform built successfully.
    local platforms_csv="${PLATFORMS:-}"
    local platforms_explicit=0
    local -a arch_list=()
    if [[ -n "$platforms_csv" ]]; then
        IFS=',' read -r -a arch_list <<< "$platforms_csv"
        platforms_explicit=1
    else
        # shellcheck disable=SC2206
        arch_list=($BUILTIN_ARCHS)
    fi

    print_blue "Registry-Path: $reg_path"
    print_blue "Tag:           $reg_tag"
    print_blue "Architectures: ${arch_list[*]}"
    if [[ "$platforms_explicit" == "1" ]]; then
        print_blue "Platform mode: explicit (PLATFORMS set — strict, abort on any failure)"
    else
        print_blue "Platform mode: default (skip individual platform failures, succeed if any platform builds)"
    fi

    # ---- Default to local registry if none was configured -----------------
    if [[ -z "${CI_REGISTRY:-}" ]]; then
        reg_path="${DEFAULT_REGISTRY}/${reg_path}"
        export CI_REGISTRY="$DEFAULT_REGISTRY"
        print_blue "Using local registry: $CI_REGISTRY"
        print_blue "Updated Registry-Path: $reg_path"
    fi

    # ---- Login + buildx ---------------------------------------------------
    registry_login
    init_buildx

    # ---- Per-architecture build loop --------------------------------------
    local manifest_members=""
    local -a remaining_archs=()
    local -a processed_archs=()
    local -a skipped_archs=()        # archs skipped due to build failure in default mode

    local arch
    for arch in "${arch_list[@]}"; do
        echo "Processing $(fix_arch "$arch")..."
        if [[ -n "$dockerfile_override" ]]; then
            # --file: build the single Dockerfile for every requested arch.
            # Use `if` to capture failures (set -e is suppressed in conditions)
            # so we can decide between abort vs skip based on platforms_explicit.
            if docker_build "$dockerfile_override" "$arch" "$reg_path" "$reg_tag"; then
                manifest_members="$(manifest_get_registry_info "$arch" "$reg_path" "$reg_tag") $manifest_members"
                processed_archs+=("$arch")
            elif [[ "$platforms_explicit" == "1" ]]; then
                exit_with_error "Build failed for $arch (PLATFORMS explicitly set — aborting)."
            else
                print_error "Skipping $arch — build failed (default platform list, continuing)."
                skipped_archs+=("$arch")
            fi
        elif try_build_arch "$arch" "$reg_path" "$reg_tag"; then
            manifest_members="$(manifest_get_registry_info "$arch" "$reg_path" "$reg_tag") $manifest_members"
            processed_archs+=("$arch")
        else
            remaining_archs+=("$arch")
        fi
    done

    # ---- Fallback: generic ./Dockerfile handles remaining architectures ---
    # Skipped when --file was given (single Dockerfile already built for all).
    if [[ -z "$dockerfile_override" && -f "Dockerfile" ]]; then
        local leftover=()
        local rarch
        for rarch in "${remaining_archs[@]:-}"; do
            [[ -z "$rarch" ]] && continue
            if docker_build "." "$rarch" "$reg_path" "$reg_tag"; then
                manifest_members="$(manifest_get_registry_info "$rarch" "$reg_path" "$reg_tag") $manifest_members"
                processed_archs+=("$rarch")
            else
                leftover+=("$rarch")
            fi
        done
        remaining_archs=("${leftover[@]:-}")
    fi

    # ---- Last-resort fallback: recursively auto-discover a Dockerfile -----
    # Only runs when nothing was built yet, no --file override was given, and
    # no ./Dockerfile exists at the working-directory root. Searches the tree
    # and uses the best candidate (shallowest, then alphabetical).
    if [[ -z "$dockerfile_override" \
          && ! -f "Dockerfile" \
          && -z "${manifest_members// }" ]]; then
        local discovered
        discovered="$(discover_dockerfile)"
        if [[ -n "$discovered" ]]; then
            print_blue "Auto-discovered Dockerfile: $discovered"
            local leftover=()
            local darch
            for darch in "${remaining_archs[@]:-}"; do
                [[ -z "$darch" ]] && continue
                if docker_build "$discovered" "$darch" "$reg_path" "$reg_tag"; then
                    manifest_members="$(manifest_get_registry_info "$darch" "$reg_path" "$reg_tag") $manifest_members"
                    processed_archs+=("$darch")
                else
                    leftover+=("$darch")
                fi
            done
            remaining_archs=("${leftover[@]:-}")
        fi
    fi

    # ---- Build multi-arch manifest ----------------------------------------
    if [[ -n "${manifest_members// }" ]]; then
        # shellcheck disable=SC2086
        manifest_create "$reg_path" "$reg_tag" $manifest_members
        for arch in "${processed_archs[@]}"; do
            manifest_annotate "$arch" "$reg_path" "$reg_tag"
        done
        manifest_push "$reg_path" "$reg_tag"
    fi

    # ---- Automatic :latest tag on release branches -----------------------
    # When the build runs on a release-style branch (main, master, release,
    # release/*, releases/*, release-*) and REG_TAG is not already "latest",
    # additionally tag every successfully built per-arch image as
    # ":<arch>_latest" and create+push an extra ":latest" multi-arch
    # manifest. Skipped when no images were built, when the user opts out
    # via NO_LATEST_ON_RELEASE=1, or when REG_TAG is already "latest".
    if [[ -n "${manifest_members// }" \
          && "$reg_tag" != "latest" \
          && "${NO_LATEST_ON_RELEASE:-0}" != "1" ]]; then
        local release_branch=""
        release_branch="$(detect_release_branch)"
        if [[ -n "$release_branch" ]]; then
            push_latest_tag "$reg_path" "$reg_tag" "$release_branch" "${processed_archs[@]}"
        else
            print_blue "Not on a release branch -- skipping automatic :latest tag."
        fi
    elif [[ "${NO_LATEST_ON_RELEASE:-0}" == "1" ]]; then
        print_blue "NO_LATEST_ON_RELEASE=1 -- skipping automatic :latest tag."
    fi

    # ---- Automatic git-tag tags -------------------------------------------
    # When the current commit equals one or more git tags, additionally
    # tag every successfully built per-arch image as ":<arch>_<gittag>"
    # and create+push an extra ":<gittag>" multi-arch manifest for each
    # detected tag. Skipped when no images were built, when the user
    # opts out via NO_TAG_ON_COMMIT_TAG=1, or when the detected tag is
    # already the current REG_TAG.
    if [[ -n "${manifest_members// }" \
          && "${NO_TAG_ON_COMMIT_TAG:-0}" != "1" ]]; then
        local commit_tags=""
        commit_tags="$(detect_commit_tags)"
        if [[ -n "${commit_tags// }" ]]; then
            local commit_tag
            while IFS= read -r commit_tag; do
                [[ -z "$commit_tag" ]] && continue
                if [[ "$commit_tag" == "$reg_tag" ]]; then
                    print_blue "Git tag '$commit_tag' equals REG_TAG -- skipping duplicate."
                    continue
                fi
                push_commit_tag "$reg_path" "$reg_tag" "$commit_tag" "${processed_archs[@]}"
            done <<< "$commit_tags"
        else
            print_blue "Current commit does not point at any git tag -- skipping git-tag tags."
        fi
    elif [[ "${NO_TAG_ON_COMMIT_TAG:-0}" == "1" ]]; then
        print_blue "NO_TAG_ON_COMMIT_TAG=1 -- skipping automatic git-tag tags."
    fi

    # ---- Report any architectures that were not handled -------------------
    # In strict (explicit PLATFORMS) mode any unhandled platform is a hard
    # failure. In default mode unhandled platforms are downgraded to a
    # warning; the run still succeeds as long as at least one platform was
    # built. Build-failure skips collected in skipped_archs are also merged
    # into the warning list for visibility.
    local unhandled=""
    local uarch
    for uarch in "${remaining_archs[@]:-}"; do
        [[ -z "$uarch" ]] && continue
        unhandled+="$uarch "
    done
    for uarch in "${skipped_archs[@]:-}"; do
        [[ -z "$uarch" ]] && continue
        unhandled+="$uarch "
    done

    if [[ -n "${unhandled// }" ]]; then
        if [[ "$platforms_explicit" == "1" ]]; then
            print_error "Following platforms were not handled: $unhandled"
            exit 1
        fi
        # Default mode: warn but do not fail unless nothing was built.
        print_blue "Note: the following default platforms were skipped (no Dockerfile or build failed): ${unhandled% }"
        if [[ "${#processed_archs[@]}" -eq 0 ]]; then
            print_error "No platforms could be built from the default list. Aborting."
            exit 1
        fi
        print_blue "Built ${#processed_archs[@]} of $((${#processed_archs[@]} + $(echo "$unhandled" | wc -w))) default platforms — continuing as success."
    fi

    display_section "Done"
}

main "$@"
