"""roxyllm - the single RoxyLLM command-line tool (Task #0026).

RoxyLLM is the reverse proxy LLM management for your LLM providers. The
package installs ONE console script, ``roxyllm``, with subcommands:

    roxyllm proxy  ...   proxy / management CLI (formerly ``llm-proxy``):
                         serve, provider, model, account, key, bridge tokens
    roxyllm bridge ...   bridge CLI for local LLM providers (formerly
                         ``llm-proxy-bridge``, Task #0015)
    roxyllm download ... download client configurations (Task #0070)
    roxyllm apikey ... rotate or invalidate the current client key (Task #0071)
    roxyllm opencode ... install OpenCode integration skills (Task #0072)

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
          key add/list/revoke, bridge add/list/revoke (Task #0015)
  bridge  bridge CLI: connect a local LLM provider to the proxy over an
          outbound WebSocket (Task #0015, ADR-0003)
  download download client configurations (Task #0070)
  apikey  rotate or invalidate the current client API key (Task #0071)
  opencode install RoxyLLM OpenCode integration skills (Task #0072)

examples:
  roxyllm proxy serve --port 8000
  roxyllm bridge -u https://proxy.example.com --token-env BRIDGE_TOKEN -p http://127.0.0.1:8000/
  roxyllm download opencode-config --key-env ROXYLLM_PROXY_KEY
  roxyllm apikey rotate --key-env ROXYLLM_PROXY_KEY --update-opencode
  roxyllm opencode install-skills

Run 'roxyllm <command> --help' for the options of a subcommand.
"""


def main(argv: list[str] | None = None) -> int:
    """Run the roxyllm CLI. Returns the process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(USAGE, end="")
        return 0
    command, rest = args[0], args[1:]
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
