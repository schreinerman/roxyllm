"""End-to-end tests with a local stub provider server (REQ-001, REQ-002).

A real HTTP server on 127.0.0.1 (random free port) plays two providers:

- an ollama-style stub that exposes model metadata (``/api/tags`` +
  ``/api/show`` with a context length), and
- an OpenAI-compatible stub that exposes model ids only (``/v1/models``).

This proves the full flow register -> discover -> store -> manual
parameters over real HTTP, including the management CLI, without any
external network access.
"""

from __future__ import annotations

import json
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator

import pytest

from llmproxy import __main__ as cli
from llmproxy.discovery import ModelDiscovery
from llmproxy.providers import ProviderRegistry
from llmproxy.storage.store import ConfigStore, SecretsStore

# A route maps (method, path) to a callable that receives the request body
# and returns (status, payload).


class StubHandler(BaseHTTPRequestHandler):
    server_version = "llmproxy-stub/1.0"

    def do_GET(self) -> None:
        self._dispatch("GET", b"")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        self._dispatch("POST", self.rfile.read(length))

    def _dispatch(self, method: str, body: bytes) -> None:
        server: StubServer = self.server
        response = server.route(method, self.path, body)
        if response is None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        status, payload = response
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt: str, *fmt_args: object) -> None:
        # Keep pytest output clean.
        pass


class StubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), StubHandler)  # type: ignore[arg-type]
        self.routes: dict[tuple[str, str], object] = {}

    def add_route(self, method: str, path: str, status: int, payload: object) -> None:
        self.routes[(method, path)] = lambda body, _s=status, _p=payload: (_s, _p)

    def add_dynamic_route(self, method: str, path: str, handler: object) -> None:
        self.routes[(method, path)] = handler

    def route(self, method: str, path: str, body: bytes) -> tuple[int, object] | None:
        handler = self.routes.get((method, path.split("?")[0]))
        if handler is None:
            return None
        return handler(body)  # type: ignore[operator]

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


@contextmanager
def running_server() -> Iterator[StubServer]:
    server = StubServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def ollama_stub_routes(server: StubServer) -> None:
    server.add_route(
        "GET", "/api/tags", 200, {"models": [{"name": "meta-model"}, {"name": "plain-model"}]}
    )

    def show(body: bytes) -> tuple[int, object]:
        request = json.loads(body or b"{}")
        if request.get("name") == "meta-model":
            return 200, {"model_info": {"llama.context_length": 4096}}
        return 200, {"model_info": {}}

    server.add_dynamic_route("POST", "/api/show", show)


def test_full_flow_ollama_with_metadata_over_real_http(tmp_path: Path) -> None:
    with running_server() as server:
        ollama_stub_routes(server)
        config = ConfigStore(directory=tmp_path)
        secrets = SecretsStore(directory=tmp_path)
        registry = ProviderRegistry(config, secrets)
        provider = registry.register(
            type="ollama",
            name="Stub Ollama",
            base_url=server.base_url,
            credential="stub-credential",
        )
        discovery = ModelDiscovery(config, secrets)
        results = discovery.persist_scan(provider)
        by_id = {result.model.model_id: result for result in results}
        assert by_id["meta-model"].auto_detected is True
        assert by_id["meta-model"].model.context_limit == 4096
        assert by_id["plain-model"].auto_detected is False

        reloaded = ConfigStore(directory=tmp_path).list_models(provider.id)
        assert len(reloaded) == 2


def test_full_flow_openai_stub_without_metadata(tmp_path: Path) -> None:
    with running_server() as server:
        server.add_route("GET", "/v1/models", 200, {"data": [{"id": "local-model"}]})
        config = ConfigStore(directory=tmp_path)
        secrets = SecretsStore(directory=tmp_path)
        registry = ProviderRegistry(config, secrets)
        provider = registry.register(
            type="vllm", name="Stub vLLM", base_url=server.base_url
        )
        discovery = ModelDiscovery(config, secrets)
        results = discovery.persist_scan(provider)
        assert len(results) == 1
        assert results[0].auto_detected is False
        assert results[0].missing_fields  # everything is manual
        assert config.list_models(provider.id)[0].model_id == "local-model"


def test_cli_provider_and_model_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LLMPROXY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("STUB_PROVIDER_CREDENTIAL", "cli-credential")
    with running_server() as server:
        server.add_route("GET", "/v1/models", 200, {"data": [{"id": "cli-model"}]})

        # provider add with credential from an environment variable
        assert (
            cli.main(
                [
                    "provider", "add",
                    "--type", "vllm",
                    "--name", "CLI vLLM",
                    "--base-url", server.base_url,
                    "--credential-env", "STUB_PROVIDER_CREDENTIAL",
                ]
            )
            == 0
        )
        out = capsys.readouterr().out
        provider_id = out.split()[2]
        assert SecretsStore(directory=tmp_path).get_credential(provider_id) == "cli-credential"

        # provider list shows the registration (never the credential)
        assert cli.main(["provider", "list"]) == 0
        listing = capsys.readouterr().out
        assert "CLI vLLM" in listing and provider_id in listing
        assert "cli-credential" not in listing

        # model scan over real HTTP against the stub
        assert cli.main(["model", "scan", provider_id]) == 0
        scan_out = capsys.readouterr().out
        assert "cli-model" in scan_out
        assert "manual" in scan_out

        # manual parameter selection
        assert (
            cli.main(
                [
                    "model", "params", provider_id, "cli-model",
                    "--input", "text,image",
                    "--output", "text",
                    "--attachment",
                    "--context-limit", "2048",
                ]
            )
            == 0
        )
        params_out = capsys.readouterr().out
        assert "input=[text,image]" in params_out
        assert "context_limit=2048" in params_out

        models = ConfigStore(directory=tmp_path).list_models(provider_id)
        assert len(models) == 1
        assert models[0].attachment is True
        assert models[0].context_limit == 2048

        # unknown provider type is rejected with exit code 1
        assert (
            cli.main(
                ["provider", "add", "--type", "nope", "--name", "X", "--base-url", "http://x.example"]
            )
            == 1
        )
        capsys.readouterr()

        # provider remove
        assert cli.main(["provider", "remove", provider_id]) == 0
        capsys.readouterr()
        assert ConfigStore(directory=tmp_path).list_providers() == []
        assert SecretsStore(directory=tmp_path).get_credential(provider_id) is None


def test_cli_credential_from_stdin_and_missing_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LLMPROXY_DATA_DIR", str(tmp_path))

    class FakeStdin:
        def readline(self) -> str:
            return "stdin-credential\n"

    monkeypatch.setattr(sys, "stdin", FakeStdin())
    assert (
        cli.main(
            [
                "provider", "add",
                "--type", "omlx",
                "--name", "CLI oMLX",
                "--base-url", "http://127.0.0.1:8000",
                "--credential-stdin",
            ]
        )
        == 0
    )
    capsys.readouterr()
    providers = ConfigStore(directory=tmp_path).list_providers()
    assert SecretsStore(directory=tmp_path).get_credential(providers[0].id) == "stdin-credential"

    # missing environment variable -> clean error, exit code 1
    assert (
        cli.main(
            [
                "provider", "add",
                "--type", "omlx",
                "--name", "CLI oMLX 2",
                "--base-url", "http://127.0.0.1:8000",
                "--credential-env", "DEFINITELY_NOT_SET_VAR",
            ]
        )
        == 1
    )
    err = capsys.readouterr().err
    assert "DEFINITELY_NOT_SET_VAR" in err
