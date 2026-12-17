"""Chat-only dotenv setup uses a predictable file and preserves caller settings."""

import os
from pathlib import Path

import pytest

from pytrain_mcp import chat


@pytest.fixture
def env_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    # Track absent values too, so dotenv additions are undone after each test.
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("PYTRAIN_MCP_MODEL", "")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("PYTRAIN_MCP_MODEL", raising=False)
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    return tmp_path


@pytest.mark.parametrize("source", [False, True])
def test_main_loads_selected_env_before_provider_setup(monkeypatch, env_directory, source):
    directory = env_directory
    launcher = None
    if source:
        directory = env_directory / "checkout"
        (directory / "cli").mkdir(parents=True)
        launcher = directory / "cli/pytrain-mcp.py"
        (env_directory / ".env").write_text("OPENAI_API_KEY=wrong-directory\n")
    (directory / ".env").write_text(
        'OPENAI_API_KEY="fake-file-key"\nPYTRAIN_MCP_MODEL=file-model\n'
    )

    async def run(args, *, source_launcher):
        assert os.environ["OPENAI_API_KEY"] == "fake-file-key"
        assert args.model == "file-model"
        assert source_launcher == launcher
        return 0

    monkeypatch.setattr(chat, "_run", run)
    assert chat.main(["--demo"], source_launcher=launcher) == 0


@pytest.mark.parametrize("cli_model", [None, "cli-model"])
def test_environment_and_cli_take_precedence(monkeypatch, env_directory, cli_model):
    (env_directory / ".env").write_text("OPENAI_API_KEY=file-key\nPYTRAIN_MCP_MODEL=file-model\n")
    monkeypatch.setenv("OPENAI_API_KEY", "environment-key")
    monkeypatch.setenv("PYTRAIN_MCP_MODEL", "environment-model")

    async def run(args, **kwargs):
        assert os.environ["OPENAI_API_KEY"] == "environment-key"
        assert args.model == (cli_model or "environment-model")
        return 0

    monkeypatch.setattr(chat, "_run", run)
    options = ["--demo"] + (["--model", cli_model] if cli_model else [])
    assert chat.main(options) == 0


def test_missing_file_does_not_search_parent_directories(monkeypatch, env_directory):
    (env_directory / ".env").write_text("OPENAI_API_KEY=parent-key\n")
    child = env_directory / "child"
    child.mkdir()
    monkeypatch.chdir(child)
    chat._load_env()
    assert "OPENAI_API_KEY" not in os.environ


def test_env_is_data_and_key_is_not_forwarded(monkeypatch, env_directory):
    marker = env_directory / "must-not-exist"
    literal = "${HOME}$(touch " + str(marker) + ")"
    (env_directory / ".env").write_text("OPENAI_API_KEY='" + literal + "'\n")
    chat._load_env()
    assert os.environ["OPENAI_API_KEY"] == literal
    assert not marker.exists()
    target = chat._target(chat._parse_args(["-client"]), source_launcher=Path("cli/server.py"))
    assert "OPENAI_API_KEY" not in (target.env or {})


def test_help_does_not_load_env(monkeypatch, env_directory):
    monkeypatch.setattr(chat, "_load_env", lambda **kwargs: pytest.fail("Help loaded .env"))
    with pytest.raises(SystemExit) as exc:
        chat.main(["--help"])
    assert exc.value.code == 0


def test_main_uses_current_default_without_env_file(monkeypatch, env_directory):
    async def run(args, **kwargs):
        assert args.model == "gpt-6.1-terra"
        return 0

    monkeypatch.setattr(chat, "_run", run)
    assert chat.main(["--demo"]) == 0
