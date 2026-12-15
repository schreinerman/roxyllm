#!/usr/bin/env python3
"""Run the CI security scanners locally and apply the same gate as the pipeline.

Mirrors the security jobs in .gitlab-ci.yml (gitleaks, semgrep, npm audit,
dotnet list package --vulnerable, trivy fs) via Docker, writes the JSON
outputs into REPORT_DIR and runs security-report.py on them. Like CI, the
scanners see only the committed tree: HEAD is exported (git archive) into
project/tmp/security-src, so untracked and ignored files are not scanned.
Tracked files that match .gitignore are removed from the export as well.
Commit your changes before running the check. Container image scans
(CI job trivy_images) are opt-in via --only ...,images: the images are built
locally from the export (slow) and scanned with trivy image --ignore-unfixed.

Usage:
  python3 MAInu/templates/scripts/security-check-local.py [--only a,b] [--report-dir DIR]

Scanners: gitleaks, semgrep, npm, dotnet, trivy (default), images (opt-in).
Gate: SECURITY_FAIL_ON (CRITICAL | HIGH | MEDIUM | LOW | NONE, default HIGH).
Exit code 1 when the gate fails or a scanner cannot run.
Requires: Docker. Runs on macOS, Linux, and WSL.
"""

import argparse
import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
FRONTEND = "MAInu/mainu-server/frontend"
BACKEND = "MAInu/mainu-server/backend"


SRC = REPO / "project/tmp/security-src"

# name -> (build context, Dockerfile relative to context); mirrors the CI dockerize_* jobs.
IMAGES = {
    "mcp": (".", "MAInu/mainu-package/Dockerfile"),
    "exec-task": ("project/tmp/exec-task-build", "Dockerfile"),
    "reverse-proxy": ("MAInu/mainu-server", "reverse-proxy/Dockerfile"),
    "backend": ("MAInu/mainu-server/backend", "Dockerfile"),
    "project": ("MAInu/mainu-server/project-image", "Dockerfile"),
}


def stage_exec_task():
    ctx = SRC / IMAGES["exec-task"][0]
    shutil.copytree(SRC / "MAInu/templates/scripts/exec-task", ctx, dirs_exist_ok=True)
    shutil.copy(SRC / ".install/install.sh", ctx / "install.sh")
    shutil.copytree(SRC / "MAInu/dependencies", ctx / "MAInu/dependencies", dirs_exist_ok=True)


def scan_images(rel):
    stage_exec_task()
    rc = 0
    for name, (ctx, dockerfile) in IMAGES.items():
        tag = f"mainu-security-local/{name}:scan"
        print(f"[security] docker build {tag}")
        # Security-reviewed: argv list, no shell; fixed paths from IMAGES.
        if subprocess.run(["docker", "build", "-q", "-t", tag, "-f", dockerfile, "."],  # nosemgrep
                          cwd=SRC / ctx).returncode != 0:
            print(f"[security] Build failed: {name}")
            rc = 1
            continue
        # Security-reviewed: docker.sock is mounted read-only so trivy can read the local image.
        subprocess.run(["docker", "run", "--rm", "-v", "/var/run/docker.sock:/var/run/docker.sock:ro",  # nosemgrep
                        "-v", f"{REPO}:/repo", "aquasec/trivy:latest", "image", "--exit-code", "0",
                        "--cache-dir", "/repo/.trivycache", "--no-progress", "--ignore-unfixed",
                        "--scanners", "vuln,secret,misconfig", "--format", "json",
                        "--output", f"/repo/{rel}/trivy-image-{name}.json", tag])
    return rc


def export_head():
    if SRC.exists():
        shutil.rmtree(SRC)
    SRC.mkdir(parents=True)
    data = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=REPO,
                          capture_output=True, check=True).stdout
    # Security-reviewed: extractall uses filter="data" (blocks traversal); archive is our own git HEAD.
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:  # nosemgrep
        tar.extractall(SRC, filter="data")
    # Also drop tracked files that match .gitignore (never scan ignored content).
    ignored = subprocess.run(["git", "ls-files", "-ci", "--exclude-standard", "-z"], cwd=REPO,
                             capture_output=True, check=True).stdout.decode().split("\0")
    for name in filter(None, ignored):
        (SRC / name).unlink(missing_ok=True)


def docker(image, args, out=None, entrypoint=None, workdir="/src", root=SRC):
    cmd = ["docker", "run", "--rm", "-v", f"{root}:/src", "-v", f"{REPO}:/repo", "-w", workdir]
    if entrypoint is not None:
        cmd += ["--entrypoint", entrypoint]
    cmd += [image] + args
    print(f"[security] {image}: {' '.join(args)}")
    if out is None:
        return subprocess.run(cmd).returncode
    with open(out, "w", encoding="utf-8") as fh:
        return subprocess.run(cmd, stdout=fh).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", default="gitleaks,semgrep,npm,dotnet,trivy")
    parser.add_argument("--report-dir", default="project/tmp/security-report")
    args = parser.parse_args()
    only = {s.strip() for s in args.only.split(",") if s.strip()}

    if not shutil.which("docker"):
        print("[security] Docker not found. Install Docker to run the local security check.")
        return 1

    report = (REPO / args.report_dir).resolve()
    if report.exists():
        shutil.rmtree(report)
    report.mkdir(parents=True)
    rel = report.relative_to(REPO).as_posix()
    export_head()

    if "gitleaks" in only:
        docker("zricethezav/gitleaks:latest",
               ["git", "--redact", "--no-banner", "--exit-code", "0",
                "--report-format", "json", "--report-path", f"/repo/{rel}/gitleaks.json", "/repo"],
               workdir="/repo")
    if "semgrep" in only:
        docker("semgrep/semgrep:latest",
               ["semgrep", "scan", "--config", "p/default", "--config", "p/owasp-top-ten",
                "--config", "p/csharp", "--config", "p/dockerfile", "--metrics", "off",
                "--json", "--output", f"/repo/{rel}/semgrep.json"])
    if "npm" in only and (SRC / FRONTEND / "package-lock.json").exists():
        docker("node:22-alpine", ["npm", "audit", "--json", "--package-lock-only"],
               out=report / "npm-audit-mainu-server-frontend.json", workdir=f"/src/{FRONTEND}")
    if "dotnet" in only and (SRC / BACKEND).exists():
        docker("mcr.microsoft.com/dotnet/sdk:8.0",
               ["-c", "dotnet restore MainuServer.sln >/dev/null && "
                      "dotnet list MainuServer.sln package --vulnerable --include-transitive --format json"],
               out=report / "dotnet-vulnerable-mainu-server.json", entrypoint="sh",
               workdir=f"/src/{BACKEND}")
    if "trivy" in only:
        docker("aquasec/trivy:latest",
               ["fs", "--exit-code", "0", "--cache-dir", "/repo/.trivycache", "--no-progress",
                "--scanners", "vuln,misconfig,secret,license",
                *(["--ignorefile", ".trivyignore.yaml"] if (SRC / ".trivyignore.yaml").exists() else []),
                "--format", "json", "--output", f"/repo/{rel}/trivy-fs.json", "."])
    build_rc = scan_images(rel) if "images" in only else 0

    env = dict(os.environ)
    env.setdefault("SECURITY_FAIL_ON", "HIGH")
    # Security-reviewed: argv list, no shell; runs the sibling report script.
    rc = subprocess.run([sys.executable, str(Path(__file__).with_name("security-report.py")), str(report)],  # nosemgrep
                        env=env).returncode
    print(f"[security] Full report: {rel}/security-report.md")
    return rc or build_rc


if __name__ == "__main__":
    sys.exit(main())
