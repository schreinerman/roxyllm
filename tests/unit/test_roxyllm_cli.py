"""roxyllm single-CLI dispatch tests (Task #0026).

The package installs ONE console script, ``roxyllm`` (roxyllm.cli:main),
with the subcommands ``proxy`` (the former ``llm-proxy`` management CLI)
and ``bridge`` (the former ``llm-proxy-bridge`` CLI).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from roxyllm import cli as roxyllm_cli


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the CLI at an isolated data directory."""
    path = tmp_path / "data"
    monkeypatch.setenv("LLMPROXY_DATA_DIR", str(path))
    return path


def test_no_args_prints_usage_with_both_subcommands(capsys: pytest.CaptureFixture) -> None:
    assert roxyllm_cli.main([]) == 0
    out = capsys.readouterr().out
    assert "roxyllm" in out
    assert "proxy" in out
    assert "bridge" in out


def test_proxy_subcommand_runs_the_management_cli(
    data_dir: Path, capsys: pytest.CaptureFixture
) -> None:
    assert roxyllm_cli.main(["proxy", "provider", "list"]) == 0
    assert "no providers registered" in capsys.readouterr().out


def test_proxy_version_reports_roxyllm(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as excinfo:
        roxyllm_cli.main(["proxy", "--version"])
    assert excinfo.value.code == 0
    assert "roxyllm" in capsys.readouterr().out


def test_bridge_subcommand_help_runs(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as excinfo:
        roxyllm_cli.main(["bridge", "--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "roxyllm bridge" in out
    assert "Bridge a local LLM provider" in out


def test_unknown_command_fails(data_dir: Path, capsys: pytest.CaptureFixture) -> None:
    assert roxyllm_cli.main(["nope"]) == 2
    assert "unknown command 'nope'" in capsys.readouterr().err


def test_model_params_alias_option_round_trip(
    data_dir: Path, capsys: pytest.CaptureFixture
) -> None:
    # Task #0032: the CLI --alias option stores operator-defined aliases.
    from roxyllm.providers import ProviderRegistry
    from roxyllm.storage.models import ModelInfo
    from roxyllm.storage.store import ConfigStore, SecretsStore

    config = ConfigStore(directory=data_dir)
    secrets = SecretsStore(directory=data_dir)
    provider = ProviderRegistry(config, secrets).register(
        type="vllm", name="Stub", base_url="http://stub.example"
    )
    config.upsert_model(ModelInfo(provider_id=provider.id, model_id="m1"))

    assert (
        roxyllm_cli.main(
            ["proxy", "model", "params", provider.id, "m1", "--alias", "coder", "--alias", "fast"]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "aliases=[coder,fast]" in out

    reloaded = ConfigStore(directory=data_dir).list_models(provider.id)
    assert reloaded[0].aliases == ["coder", "fast"]
