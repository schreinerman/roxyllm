"""Command-line entry point of the RoxyLLM proxy / management CLI.

Invoked as ``roxyllm proxy ...`` (Task #0026) or via the module entry
``python -m roxyllm``. The management surface is API/CLI/Web-UI based
(REQ-006). This CLI exposes the provider registry (Task #0003), model
discovery (Task #0003), account/proxy key management, bridge tokens
(Task #0015) and the servers themselves: ``serve`` runs the PROXY,
WEB INTERFACE and BRIDGE surfaces (Task #0079). Each surface has an
independent bind host and port; equal host/port pairs share one listener
and app. The bridge CLI (``roxyllm bridge``, Task #0015) is the other
subcommand of the single ``roxyllm`` tool (Task #0026) - it runs NEXT TO
the local LLM provider, not on the proxy.

``serve`` reads its bind ports from the environment (Task #0035 and
Task #0079): ``LLMPROXY_PORT`` (proxy surface, default 8000),
``LLMPROXY_WEB_PORT`` (web interface, default 80), and
``LLMPROXY_BRIDGE_PORT`` (bridge surface, default: proxy port) - CLI
flags override. Optional exact hostname and client-IP allowlists are
available through ``LLMPROXY_ALLOWED_HOSTNAMES`` and
``LLMPROXY_ALLOWED_IPS``. Empty allowlists permit all hosts and clients.

Credentials are never taken from the command line (process listings and
shell history would leak them - HARD-003): use ``--credential-stdin`` or
``--credential-env VAR`` instead. Generated proxy keys and bridge tokens
are printed exactly once at creation (key delivery; only the hash is
stored) - they are never logged, stored, or listed again.
"""

from __future__ import annotations

import argparse
import os
import sys

from roxyllm import __version__
from roxyllm.accounts import KEEP_DEFAULT_MODEL, AccountError, AccountService
from roxyllm.bridge import BridgeError, BridgeService
from roxyllm.discovery import ModelDiscovery
from roxyllm.providers import ProviderError, ProviderRegistry
from roxyllm.storage.store import ConfigStore, SecretsStore, StorageError

DEFAULT_BIND_HOST = "0.0.0.0"


class _ExplicitValueAction(argparse.Action):
    """Remember that an option was supplied instead of left at its default."""

    def __call__(self, parser, namespace, values, option_string=None) -> None:
        setattr(namespace, self.dest, values)
        setattr(namespace, f"{self.dest}_explicit", True)


def _stores() -> tuple[ConfigStore, SecretsStore]:
    """Config and secrets stores over the default data directory."""
    return ConfigStore(), SecretsStore()


def _read_credential(args: argparse.Namespace) -> str | None:
    """Read a provider credential from stdin or an environment variable."""
    if args.credential_stdin:
        line = sys.stdin.readline()
        return line.strip() or None
    if args.credential_env:
        value = os.environ.get(args.credential_env)
        if value is None:
            raise ProviderError(f"environment variable '{args.credential_env}' is not set")
        return value.strip() or None
    return None


def _cmd_provider_add(args: argparse.Namespace) -> int:
    config, secrets = _stores()
    registry = ProviderRegistry(config, secrets)
    provider = registry.register(
        type=args.type,
        name=args.name,
        base_url=args.base_url,
        credential=_read_credential(args),
    )
    print(f"registered provider {provider.id} (type={provider.type}, url={provider.base_url})")
    return 0


def _cmd_provider_list(args: argparse.Namespace) -> int:
    _ = args
    config, secrets = _stores()
    registry = ProviderRegistry(config, secrets)
    providers = registry.list()
    if not providers:
        print("no providers registered")
        return 0
    for provider in providers:
        print(f"{provider.id}  {provider.type}  {provider.name}  {provider.base_url}")
    return 0


def _cmd_provider_remove(args: argparse.Namespace) -> int:
    config, secrets = _stores()
    registry = ProviderRegistry(config, secrets)
    if registry.unregister(args.provider_id):
        print(f"removed provider {args.provider_id}")
        return 0
    print(f"provider {args.provider_id} not found", file=sys.stderr)
    return 1


def _cmd_model_scan(args: argparse.Namespace) -> int:
    config, secrets = _stores()
    provider = config.get_provider(args.provider_id)
    if provider is None:
        raise ProviderError(f"provider '{args.provider_id}' is not registered")
    discovery = ModelDiscovery(config, secrets)
    results = discovery.persist_scan(provider)
    if not results:
        print("provider offers no models")
        return 0
    for result in results:
        if result.auto_detected:
            detail = f"auto-detected: {', '.join(result.detected_fields)}"
        else:
            detail = "manual: no parameters exposed by provider"
        print(f"{result.model.model_id}  {detail}")
        if result.missing_fields:
            print(f"  select manually: {', '.join(result.missing_fields)}")
    return 0


def _cmd_model_params(args: argparse.Namespace) -> int:
    config, secrets = _stores()
    discovery = ModelDiscovery(config, secrets)
    model = discovery.set_model_parameters(
        args.provider_id,
        args.model_id,
        input_modalities=args.input,
        output_modalities=args.output,
        attachment=args.attachment,
        context_limit=args.context_limit,
        output_limit=args.output_limit,
        aliases=args.alias or None,
    )
    inputs = ",".join(modality.value for modality in model.input_modalities)
    outputs = ",".join(modality.value for modality in model.output_modalities)
    print(
        f"model {model.ref} updated: input=[{inputs}] output=[{outputs}] "
        f"attachment={model.attachment} context_limit={model.context_limit} "
        f"output_limit={model.output_limit}"
    )
    # Aliases (Task #0032): bare request names that resolve to this model.
    print(f"aliases=[{','.join(model.aliases)}]" if model.aliases else "aliases=[]")
    return 0


# --- Accounts and proxy keys (Task #0004, REQ-003/REQ-004) --------------------


def _cmd_account_add(args: argparse.Namespace) -> int:
    service = AccountService(ConfigStore())
    account = service.create_account(
        args.name, provider_ids=args.provider_id, model_refs=args.model_ref
    )
    print(f"created account {account.id} (name={account.name})")
    return 0


def _cmd_account_list(args: argparse.Namespace) -> int:
    _ = args
    service = AccountService(ConfigStore())
    accounts = service.list_accounts()
    if not accounts:
        print("no accounts")
        return 0
    for account in accounts:
        print(
            f"{account.id}  {account.name}  providers={len(account.provider_ids)}  "
            f"models={len(account.model_refs)}"
        )
        for provider_id in account.provider_ids:
            print(f"  provider: {provider_id}")
        for model_ref in account.model_refs:
            print(f"  model:    {model_ref}")
        if account.default_model:
            print(f"  default:  {account.default_model}")
    return 0


def _cmd_account_select(args: argparse.Namespace) -> int:
    service = AccountService(ConfigStore())
    # Task #0051: --default-model sets the default (must be reachable),
    # --clear-default-model clears it, neither keeps the current one.
    if args.clear_default_model:
        default_model: object = None
    elif args.default_model:
        default_model = args.default_model
    else:
        default_model = KEEP_DEFAULT_MODEL
    account = service.set_selection(
        args.account_id,
        provider_ids=args.provider_id,
        model_refs=args.model_ref,
        default_model=default_model,
    )
    default_text = account.default_model or "(auto: first reachable model)"
    print(
        f"account {account.id} selection updated: "
        f"providers={len(account.provider_ids)} models={len(account.model_refs)} "
        f"default_model={default_text}"
    )
    return 0


def _cmd_account_remove(args: argparse.Namespace) -> int:
    service = AccountService(ConfigStore())
    if service.remove_account(args.account_id):
        print(f"removed account {args.account_id} (its proxy keys were revoked)")
        return 0
    print(f"account {args.account_id} not found", file=sys.stderr)
    return 1


def _cmd_key_add(args: argparse.Namespace) -> int:
    service = AccountService(ConfigStore())
    account = service.get_account(args.account_id)
    if account is None:
        raise AccountError(f"account '{args.account_id}' does not exist")
    plaintext: str | None = None
    if args.key_stdin:
        line = sys.stdin.readline()
        plaintext = line.strip() or None
    elif args.key_env:
        value = os.environ.get(args.key_env)
        if value is None:
            raise AccountError(f"environment variable '{args.key_env}' is not set")
        plaintext = value.strip() or None
    key = service.create_proxy_key(
        args.account_id, label=args.label, plaintext=plaintext, is_master=args.master
    )
    # One-time key delivery at creation: only the SHA-256 hash is stored,
    # the plaintext is never persisted, logged, or listed again (REQ-100).
    print(f"proxy key for account {account.name} ({account.id}):")
    print(key)
    print("shown once - only the hash is stored; keep it secret", file=sys.stderr)
    return 0


def _cmd_key_list(args: argparse.Namespace) -> int:
    service = AccountService(ConfigStore())
    records = service.list_keys(args.account)
    if not records:
        print("no proxy keys")
        return 0
    for record in records:
        master = str(record.is_master).lower()
        print(
            f"{record.key_id}  account={record.account_id}  "
            f"label={record.label or '-'}  master={master}"
        )
    return 0


def _cmd_key_revoke(args: argparse.Namespace) -> int:
    service = AccountService(ConfigStore())
    if service.revoke_key(args.key_id):
        print(f"revoked proxy key {args.key_id}")
        return 0
    print(f"proxy key {args.key_id} not found", file=sys.stderr)
    return 1


# --- Bridge tokens (Task #0015) --------------------------------------------------


def _cmd_bridge_add(args: argparse.Namespace) -> int:
    service = BridgeService(ConfigStore())
    plaintext: str | None = None
    if args.token_stdin:
        line = sys.stdin.readline()
        plaintext = line.strip() or None
    elif args.token_env:
        value = os.environ.get(args.token_env)
        if value is None:
            raise BridgeError(f"environment variable '{args.token_env}' is not set")
        plaintext = value.strip() or None
    record, plaintext = service.create_token(label=args.label, plaintext=plaintext)
    # One-time token delivery at creation: only the SHA-256 hash is stored,
    # the plaintext is never persisted, logged, or listed again (REQ-100).
    # The token authorises the roxyllm bridge CLI (Task #0015).
    print(f"bridge token '{record.label or '-'}' ({record.token_id}):")
    print(plaintext)
    print(
        "shown once - only the hash is stored; keep it secret. "
        "Use it as: roxyllm bridge -u <proxy-url> -t <token> -p <local-provider-url>",
        file=sys.stderr,
    )
    return 0


def _cmd_bridge_list(args: argparse.Namespace) -> int:
    _ = args
    service = BridgeService(ConfigStore())
    records = service.list_tokens()
    if not records:
        print("no bridge tokens")
        return 0
    for record in records:
        print(
            f"{record.token_id}  label={record.label or '-'}  "
            f"created={record.created_at:%Y-%m-%d %H:%M}"
        )
    return 0


def _cmd_bridge_revoke(args: argparse.Namespace) -> int:
    service = BridgeService(ConfigStore())
    if service.revoke_token(args.token_id):
        print(f"revoked bridge token {args.token_id}")
        return 0
    print(f"bridge token {args.token_id} not found", file=sys.stderr)
    return 1


def _listen_socket(host: str, port: int):
    """Bind and listen on host:port BEFORE the servers start (Task #0016).

    Every unique listener must be free up front: if one host/port pair is
    taken or needs privileges the command must fail cleanly instead of
    running a partial service (no silent half-start, STD-001). The bound
    sockets are handed to uvicorn afterwards.
    """
    import socket

    last_error: OSError | None = None
    for family, socktype, proto, _canonname, addr in socket.getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    ):
        sock = socket.socket(family, socktype, proto)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(addr)
            sock.listen(2048)
            return sock
        except OSError as exc:
            last_error = exc
            sock.close()
    raise OSError(f"cannot bind {host}:{port}: {last_error}")


def _env_port(name: str) -> int | None:
    """Read a bind port from the environment (Task #0035).

    Empty or unset -> None (the caller falls back to its default). An
    invalid value is a hard error naming the variable - the raw value is
    echoed (a port number is not secret material, HARD-003).
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be a port number, got '{raw}'") from None
    if not 0 < value < 65536:
        raise ValueError(f"{name} must be between 1 and 65535, got {value}")
    return value


def _resolve_serve_ports(
    args: argparse.Namespace,
) -> tuple[str, int, str, int]:
    """Resolve the serve bind addresses (Task #0035).

    Precedence: CLI flag > environment variable > built-in default.
    The ports can therefore be assigned in an environment file
    (``LLMPROXY_PORT`` / ``LLMPROXY_WEB_PORT`` - docker ``--env-file``,
    compose ``environment:`` or a shell export) so webui and proxy run
    on different ports without touching the command line:

    - ``LLMPROXY_PORT``      proxy surface port      (default 8000)
    - ``LLMPROXY_WEB_PORT``  web interface port      (default 80)
    - ``LLMPROXY_BRIDGE_PORT`` bridge surface port   (default: proxy port)

    Equal host/port pairs share one listener and app; distinct pairs get
    independent listeners in the same process. The bridge port is resolved
    separately by ``_resolve_bridge_port``.
    """
    port = args.port if args.port is not None else (_env_port("LLMPROXY_PORT") or 8000)
    web_port = (
        args.web_port
        if args.web_port is not None
        else (_env_port("LLMPROXY_WEB_PORT") or 80)
    )
    web_host = args.web_host
    if web_port == port and not getattr(args, "web_host_explicit", False):
        # An omitted WebUI host follows the proxy host in shared-port mode.
        # This keeps the historical one-listener default without changing
        # an explicitly requested, independent bind address.
        web_host = args.host
    return args.host, int(port), web_host, int(web_port)


def _resolve_bridge_port(args: argparse.Namespace, proxy_port: int) -> int:
    """Resolve the bridge port, defaulting to the proxy port for compatibility."""
    bridge_port = getattr(args, "bridge_port", None)
    if bridge_port is not None:
        return int(bridge_port)
    return _env_port("LLMPROXY_BRIDGE_PORT") or proxy_port


def _resolve_network_allowlists(
    args: argparse.Namespace,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Resolve exact hostname and client-IP allowlists (CLI > environment)."""
    from roxyllm.proxy.network import parse_allowed_hostnames, parse_allowed_ips

    hostnames = getattr(args, "allowed_hostnames", None)
    hostnames_from_env = hostnames is None
    if hostnames_from_env:
        hostnames = os.environ.get("LLMPROXY_ALLOWED_HOSTNAMES")
    ips = getattr(args, "allowed_ips", None)
    ips_from_env = ips is None
    if ips_from_env:
        ips = os.environ.get("LLMPROXY_ALLOWED_IPS")
    try:
        parsed_hostnames = parse_allowed_hostnames(hostnames)
    except ValueError as exc:
        if hostnames_from_env:
            raise ValueError(f"LLMPROXY_ALLOWED_HOSTNAMES: {exc}") from None
        raise
    try:
        parsed_ips = parse_allowed_ips(ips)
    except ValueError as exc:
        if ips_from_env:
            raise ValueError(f"LLMPROXY_ALLOWED_IPS: {exc}") from None
        raise
    return parsed_hostnames, parsed_ips


def _group_listeners(
    surfaces: tuple[tuple[str, str, int], ...],
) -> list[tuple[str, int, dict[str, bool]]]:
    """Group surfaces only when both bind host and port are equal."""
    groups: dict[tuple[str, int], dict[str, bool]] = {}
    for name, surface_host, surface_port in surfaces:
        flags = groups.setdefault(
            (surface_host, surface_port),
            {"proxy": False, "web": False, "bridge": False},
        )
        flags[name] = True
    return [
        (surface_host, surface_port, flags)
        for (surface_host, surface_port), flags in groups.items()
    ]


def _cmd_serve(args: argparse.Namespace) -> int:
    """Run proxy, web interface, and bridge listeners in one process.

    Equal bind hosts and ports share one listener and one app. All other
    host/port pairs get their own app, while stores, the bridge registry,
    and activity tracking remain shared. Every unique socket is bound
    before any server starts, so a busy address cannot leave a
    half-running service.
    """
    import threading

    import uvicorn

    from roxyllm.bridge.registry import BridgeRegistry
    from roxyllm.proxy.activity import ClientActivityTracker
    from roxyllm.proxy.bridge_server import create_bridge_app
    from roxyllm.proxy.server import create_app
    from roxyllm.proxy.webserver import create_web_app
    from roxyllm.storage.store import ConfigStore, SecretsStore
    from roxyllm.storage.usage import TokenUsageStore

    host, port, web_host, web_port = _resolve_serve_ports(args)
    bridge_host = getattr(args, "bridge_host", DEFAULT_BIND_HOST)
    bridge_port = _resolve_bridge_port(args, port)
    if not getattr(args, "bridge_host_explicit", False):
        # Preserve the convenient shared-port default: when the bridge
        # shares a surface port and no host was explicitly requested, use
        # that surface's host. A distinct bridge port still defaults to
        # 0.0.0.0. Explicit hosts always win and are never silently changed.
        if bridge_port == port:
            bridge_host = host
        elif bridge_port == web_port:
            bridge_host = web_host
    allowed_hostnames, allowed_ips = _resolve_network_allowlists(args)

    # A listener is shared only by the exact host/port pair. Equal ports
    # on different hosts remain independent listeners.
    surfaces = (
        ("proxy", host, port),
        ("web", web_host, web_port),
        ("bridge", bridge_host, bridge_port),
    )
    groups = _group_listeners(surfaces)

    config = ConfigStore()
    secrets = SecretsStore()
    bridge_registry = BridgeRegistry()
    activity = ClientActivityTracker()
    usage = TokenUsageStore(directory=config.directory)
    bound = []
    try:
        try:
            for listen_host, listen_port, group in groups:
                bound.append(
                    (
                        listen_host,
                        listen_port,
                        group,
                        _listen_socket(listen_host, listen_port),
                    )
                )
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        listeners = []
        for listen_host, listen_port, group, sock in bound:
            include_proxy = group["proxy"]
            include_web = group["web"]
            include_bridge = group["bridge"]
            common = {
                "config": config,
                "secrets": secrets,
                "bridge_registry": bridge_registry,
                "activity": activity,
                "usage": usage,
                "allowed_hostnames": allowed_hostnames,
                "allowed_ips": allowed_ips,
            }
            if include_proxy and include_web:
                app = create_app(
                    **common,
                    management=True,
                    webui=True,
                    bridge=include_bridge,
                    bridge_port=bridge_port,
                    bridge_host=bridge_host,
                    bridge_shared=include_bridge,
                )
                label = "proxy + web interface"
            elif include_proxy:
                app = create_app(
                    **common,
                    management=False,
                    webui=False,
                    bridge=include_bridge,
                    bridge_port=bridge_port,
                    bridge_host=bridge_host,
                    bridge_shared=include_bridge,
                )
                label = "proxy" + (" + bridge" if include_bridge else "")
            elif include_web:
                app = create_web_app(
                    **common,
                    proxy_port=port,
                    bridge=include_bridge,
                    bridge_port=bridge_port,
                    bridge_host=bridge_host,
                    bridge_shared=include_bridge,
                )
                label = "web interface" + (" + bridge" if include_bridge else "")
            else:
                app = create_bridge_app(**common)
                label = "bridge"
            listeners.append((app, sock, listen_host, listen_port, label))

        print(
            "roxyllm: "
            + "; ".join(
                f"{label} on http://{listen_host}:{listen_port}"
                for _app, _sock, listen_host, listen_port, label in listeners
            ),
            file=sys.stderr,
        )
        servers = [
            (uvicorn.Server(uvicorn.Config(app, log_level="info")), sock, label)
            for app, sock, _listen_host, _listen_port, label in listeners
        ]
        threads = []
        for server, sock, label in servers[1:]:
            thread = threading.Thread(
                target=server.run,
                args=([sock],),
                name=f"roxyllm-{label}",
                daemon=True,
            )
            thread.start()
            threads.append(thread)
        try:
            # Uvicorn installs signal handlers in the main thread. Other
            # listeners follow the main server's shutdown.
            servers[0][0].run([servers[0][1]])
        finally:
            for server, _sock, _label in servers[1:]:
                server.should_exit = True
            for thread in threads:
                thread.join(timeout=15)
    finally:
        for _listen_host, _listen_port, _group, sock in bound:
            sock.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the roxyllm proxy CLI parser (management surface, REQ-001/REQ-002)."""
    parser = argparse.ArgumentParser(
        prog="roxyllm proxy",
        description=(
            "RoxyLLM - reverse proxy LLM management for your LLM providers "
            "(proxy / management CLI)."
        ),
    )
    parser.add_argument("--version", "-V", action="version", version=f"roxyllm {__version__}")
    subcommands = parser.add_subparsers(dest="command", required=True)

    provider = subcommands.add_parser("provider", help="register and list LLM providers")
    provider_actions = provider.add_subparsers(dest="action", required=True)

    provider_add = provider_actions.add_parser("add", help="register a provider")
    provider_add.add_argument("--type", required=True, help="provider type (e.g. ollama, vllm)")
    provider_add.add_argument("--name", required=True, help="display name")
    provider_add.add_argument("--base-url", required=True, help="provider base URL (http/https)")
    credential = provider_add.add_mutually_exclusive_group()
    credential.add_argument(
        "--credential-stdin",
        action="store_true",
        help="read the provider credential from stdin (one line)",
    )
    credential.add_argument(
        "--credential-env",
        metavar="VAR",
        help="read the provider credential from environment variable VAR",
    )
    provider_add.set_defaults(func=_cmd_provider_add)

    provider_list = provider_actions.add_parser("list", help="list registered providers")
    provider_list.set_defaults(func=_cmd_provider_list)

    provider_remove = provider_actions.add_parser("remove", help="remove a provider")
    provider_remove.add_argument("provider_id", help="provider id")
    provider_remove.set_defaults(func=_cmd_provider_remove)

    model = subcommands.add_parser("model", help="scan models and set model parameters")
    model_actions = model.add_subparsers(dest="action", required=True)

    model_scan = model_actions.add_parser("scan", help="scan and store a provider's models")
    model_scan.add_argument("provider_id", help="provider id")
    model_scan.set_defaults(func=_cmd_model_scan)

    model_params = model_actions.add_parser("params", help="set model parameters manually")
    model_params.add_argument("provider_id", help="provider id")
    model_params.add_argument("model_id", help="model id")
    model_params.add_argument(
        "--input", help="comma-separated input modalities (text,image,audio,video)"
    )
    model_params.add_argument("--output", help="comma-separated output modalities")
    model_params.add_argument(
        "--attachment",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="whether the model accepts attachments",
    )
    model_params.add_argument("--context-limit", type=int, default=None, help="max context tokens")
    model_params.add_argument("--output-limit", type=int, default=None, help="max output tokens")
    model_params.add_argument(
        "--alias",
        action="append",
        default=[],
        help=(
            "operator-defined alias name (repeatable; replaces the alias "
            "list; a bare request model name may resolve to an alias)"
        ),
    )
    model_params.set_defaults(func=_cmd_model_params)

    account = subcommands.add_parser("account", help="manage accounts and their selections")
    account_actions = account.add_subparsers(dest="action", required=True)

    account_add = account_actions.add_parser("add", help="create an account")
    account_add.add_argument("--name", required=True, help="account name")
    account_add.add_argument(
        "--provider-id",
        action="append",
        default=[],
        help="registered provider the account may use (repeatable)",
    )
    account_add.add_argument(
        "--model-ref",
        action="append",
        default=[],
        help=(
            "explicit <provider_id>/<model_id> selection (repeatable; "
            "empty = all models of the selected providers)"
        ),
    )
    account_add.set_defaults(func=_cmd_account_add)

    account_list = account_actions.add_parser("list", help="list accounts and selections")
    account_list.set_defaults(func=_cmd_account_list)

    account_select = account_actions.add_parser(
        "select", help="replace an account's provider/model selection"
    )
    account_select.add_argument("account_id", help="account id")
    account_select.add_argument(
        "--provider-id", action="append", default=None, help="selected provider (repeatable)"
    )
    account_select.add_argument(
        "--model-ref", action="append", default=None, help="selected model reference (repeatable)"
    )
    account_select.add_argument(
        "--default-model",
        default=None,
        help=(
            "default model reference <provider_id>/<model_id> (Task #0051; "
            "the ``model`` entry of the account's openconfig.json export; "
            "must be reachable under the new selection)"
        ),
    )
    account_select.add_argument(
        "--clear-default-model",
        action="store_true",
        help=(
            "clear the default model (Task #0051; the export falls back to "
            "the first reachable model)"
        ),
    )
    account_select.set_defaults(func=_cmd_account_select)

    account_remove = account_actions.add_parser(
        "remove", help="remove an account (revokes its keys)"
    )
    account_remove.add_argument("account_id", help="account id")
    account_remove.set_defaults(func=_cmd_account_remove)

    key = subcommands.add_parser("key", help="manage proxy authentication keys")
    key_actions = key.add_subparsers(dest="action", required=True)

    key_add = key_actions.add_parser("add", help="create a proxy key for an account")
    key_add.add_argument("account_id", help="account id")
    key_add.add_argument("--label", default="", help="human-readable label")
    key_add.add_argument(
        "--master",
        action="store_true",
        help="provision the account master key (one per account; Task #0099)",
    )
    key_source = key_add.add_mutually_exclusive_group()
    key_source.add_argument(
        "--key-stdin",
        action="store_true",
        help="use a key read from stdin instead of generating one",
    )
    key_source.add_argument(
        "--key-env",
        metavar="VAR",
        help="use the key from environment variable VAR instead of generating one",
    )
    key_add.set_defaults(func=_cmd_key_add)

    key_list = key_actions.add_parser("list", help="list proxy key records (no key material)")
    key_list.add_argument("--account", default=None, help="only keys of this account")
    key_list.set_defaults(func=_cmd_key_list)

    key_revoke = key_actions.add_parser("revoke", help="revoke a proxy key")
    key_revoke.add_argument("key_id", help="proxy key record id")
    key_revoke.set_defaults(func=_cmd_key_revoke)

    bridge = subcommands.add_parser(
        "bridge", help="manage bridge tokens for local LLM providers (Task #0015)"
    )
    bridge_actions = bridge.add_subparsers(dest="action", required=True)

    bridge_add = bridge_actions.add_parser(
        "add", help="create a bridge token (shown exactly once)"
    )
    bridge_add.add_argument("--label", default="", help="human-readable label")
    bridge_source = bridge_add.add_mutually_exclusive_group()
    bridge_source.add_argument(
        "--token-stdin",
        action="store_true",
        help="use a token read from stdin instead of generating one",
    )
    bridge_source.add_argument(
        "--token-env",
        metavar="VAR",
        help="use the token from environment variable VAR instead of generating one",
    )
    bridge_add.set_defaults(func=_cmd_bridge_add)

    bridge_list = bridge_actions.add_parser(
        "list", help="list bridge token records (no token material)"
    )
    bridge_list.set_defaults(func=_cmd_bridge_list)

    bridge_revoke = bridge_actions.add_parser("revoke", help="revoke a bridge token")
    bridge_revoke.add_argument("token_id", help="bridge token record id")
    bridge_revoke.set_defaults(func=_cmd_bridge_revoke)

    serve = subcommands.add_parser(
        "serve", help="run the proxy, web interface, and bridge servers (Task #0079)"
    )
    serve.add_argument(
        "--host",
        default=DEFAULT_BIND_HOST,
        help="proxy bind address (default: 0.0.0.0)",
    )
    serve.add_argument(
        "--port",
        type=int,
        default=None,
        help=(
            "proxy bind port (default: 8000, environment: LLMPROXY_PORT; "
            "the flag overrides the environment); equal host/port pairs "
            "share a listener"
        ),
    )
    serve.add_argument(
        "--web-host",
        default=DEFAULT_BIND_HOST,
        action=_ExplicitValueAction,
        help=(
            "web interface bind address (default: 0.0.0.0; when sharing "
            "the proxy host/port pair, an omitted host inherits the proxy host)"
        ),
    )
    serve.add_argument(
        "--web-port",
        type=int,
        default=None,
        help=(
            "web interface bind port (default: 80, environment: "
            "LLMPROXY_WEB_PORT; the flag overrides the environment); equal "
            "to --port on the same bind host runs ONE server with the Web UI "
            "at /webui (shared-port mode - / and /ui forward to /webui)"
        ),
    )
    serve.add_argument(
        "--bridge-host",
        default=DEFAULT_BIND_HOST,
        action=_ExplicitValueAction,
        help=(
            "bridge WebSocket bind address (default: 0.0.0.0; when sharing "
            "a proxy or WebUI host/port pair, an omitted host inherits that surface's host)"
        ),
    )
    serve.add_argument(
        "--bridge-port",
        type=int,
        default=None,
        help=(
            "bridge WebSocket bind port (default: the proxy port, environment: "
            "LLMPROXY_BRIDGE_PORT; the flag overrides the environment); when "
            "the bind host and port match another surface, shares that listener"
        ),
    )
    serve.add_argument(
        "--allowed-hostname",
        "--allowed-hostnames",
        dest="allowed_hostnames",
        action="append",
        default=None,
        metavar="HOSTNAME",
        help=(
            "accept only this exact Host header hostname (repeatable or "
            "comma-separated in LLMPROXY_ALLOWED_HOSTNAMES); empty = allow all"
        ),
    )
    serve.add_argument(
        "--allowed-ip",
        "--allowed-ips",
        dest="allowed_ips",
        action="append",
        default=None,
        metavar="IP",
        help=(
            "accept only this exact client IP address (repeatable or "
            "comma-separated in LLMPROXY_ALLOWED_IPS); empty = allow all"
        ),
    )
    serve.set_defaults(func=_cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI. Returns the process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        build_parser().print_help()
        return 0
    parser = build_parser()
    namespace = parser.parse_args(args)
    # argparse splits modalities as comma strings; the service validates them.
    for option in ("input", "output"):
        value = getattr(namespace, option, None)
        if isinstance(value, str):
            setattr(namespace, option, [part.strip() for part in value.split(",") if part.strip()])
    try:
        return int(namespace.func(namespace))
    except (ProviderError, StorageError, AccountError, BridgeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
