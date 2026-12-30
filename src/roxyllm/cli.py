"""roxyllm - the single RoxyLLM command-line tool (Task #0026).

RoxyLLM is the reverse proxy LLM management for your LLM providers. The
package installs ONE console script, ``roxyllm``, with subcommands:

    roxyllm proxy  ...   proxy / management CLI (formerly ``llm-proxy``):
                         serve, provider, model, account, key, bridge tokens
    roxyllm bridge ...   bridge CLI for local LLM providers (formerly
                         ``llm-proxy-bridge``, Task #0015)
    roxyllm download ... download client configurations (Task #0070)
    roxyllm apikey ... rotate or invalidate the current client key (Task #0071)
    roxyllm opencode ... install OpenCode integration skills and plugin (Tasks #0072/#0073)

The module entry points ``python -m roxyllm`` (proxy / management) and
``python -m roxyllm.bridge`` (bridge) keep working unchanged - the
Dockerfile CMD, run.sh, the web preview and the CI pipelines use them.
"""

from __future__ import annotations

import sys

#: The subcommands of the single roxyllm CLI (Task #0026, Task #0070, Task #0072).
COMMANDS = ("proxy", "bridge", "download", "apikey", "opencode")

USAGE = """\
roxyllm - RoxyLLM: reverse proxy LLM management for your LLM providers.

usage: roxyllm <command> [options]

commands:
  proxy   proxy / management CLI: serve, provider add/list/remove,
          model scan/params, account add/list/select/remove,
          key add/list/revoke (add supports --master, Task #0099),
          bridge add/list/revoke (Task #0015)
  bridge  bridge CLI: connect a local LLM provider to the proxy over an
          outbound WebSocket (Task #0015, ADR-0003)
  download download client configurations (Task #0070)
  apikey  rotate or invalidate the current client API key (Task #0071)
  opencode install RoxyLLM OpenCode integration skills and plugin (Tasks #0072/#0073)

examples:
  roxyllm proxy serve --port 8000
  roxyllm bridge -u https://proxy.example.com --token-env BRIDGE_TOKEN -p http://127.0.0.1:8000/
  roxyllm download opencode-config --key-env ROXYLLM_PROXY_KEY
  roxyllm apikey rotate --key-env ROXYLLM_PROXY_KEY --update-opencode
  roxyllm opencode install-skills
  roxyllm opencode install-plugin

Run 'roxyllm <command> --help' for the options of a subcommand.
"""


def main(argv: list[str] | None = None) -> int:
    """Run the roxyllm CLI. Returns the process exit code."""
    first_use = argv is None
    args = list(sys.argv[1:] if first_use else argv)
    if not args or args[0] in ("-h", "--help"):
        print(USAGE, end="")
        return 0
    command, rest = args[0], args[1:]
    # pip/pipx have no supported post-install hook. The approved first-use
    # fallback installs the packaged plugin once when it is absent, without
    # making OpenCode a requirement for the core CLI.
    if first_use and not (command == "opencode" and rest and rest[0] == "install-plugin"):
        from roxyllm import opencode_plugin

        try:
            opencode_plugin.ensure_opencode_plugin()
        except (opencode_plugin.OpenCodePluginError, OSError) as exc:
            print(f"WARN: OpenCode plugin first-use installation failed: {exc}", file=sys.stderr)
    if command == "proxy":
        # Lazy import: keeps the bridge dependencies out of `roxyllm --help`.
        from roxyllm.__main__ import main as proxy_main

        return proxy_main(rest)
    if command == "bridge":
        from roxyllm.bridge.cli import main as bridge_main

        return bridge_main(rest)
    if command == "download":
        from roxyllm.download_cli import main as download_main

        return download_main(rest)
    if command == "apikey":
        from roxyllm.apikey_cli import main as apikey_main

        return apikey_main(rest)
    if command == "opencode":
        from roxyllm.opencode_skill import main as opencode_main

        return opencode_main(rest)
    print(
        f"roxyllm: error: unknown command '{command}' (expected: {', '.join(COMMANDS)})",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
