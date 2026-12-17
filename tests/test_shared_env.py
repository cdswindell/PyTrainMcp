"""Shared cache preparation precedes chat, server, and voice configuration."""

import os

import pytest
from dotenv import dotenv_values

from pytrain_mcp import chat
from pytrain_mcp.environment import load_environment
from pytrain_mcp.feature_config import read_voice_feature_config


@pytest.fixture
def shared_files(monkeypatch, tmp_path):
    pytest.importorskip("pytrain_env")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CONFIG_CACHE_DIR", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("PYTRAIN_MCP_MODEL", raising=False)
    monkeypatch.delenv("LIONEL_API_KEY", raising=False)
    monkeypatch.delenv("PROD_INFO_URL", raising=False)
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    monkeypatch.setenv("PYTRAIN_CACHE_DIR", str(tmp_path / "cache"))
    shared = tmp_path / "cache/config/shared.env"
    shared.parent.mkdir(parents=True)
    shared.write_text("OPENAI_API_KEY=shared-key\nLIONEL_API_KEY=shared-lionel\n")
    return tmp_path / ".env"


@pytest.mark.parametrize("loader", ["chat", "server"])
def test_loaders_merge_before_reading_and_preserve_process_override(
    shared_files, monkeypatch, loader
):
    path = shared_files
    path.write_text("OPENAI_API_KEY=old\nPYTRAIN_MCP_MODEL=app-model\n")
    monkeypatch.setenv("OPENAI_API_KEY", "launch-key")
    if loader == "chat":
        # noinspection PyProtectedMember
        # Exercise the same setup used by the public chat and voice entry points.
        chat._load_env()
    else:
        load_environment(path)
    assert dotenv_values(path)["OPENAI_API_KEY"] == "shared-key"
    assert dotenv_values(path)["PYTRAIN_MCP_MODEL"] == "app-model"
    assert os.environ["OPENAI_API_KEY"] == "launch-key"
    assert os.environ["LIONEL_API_KEY"] == "shared-lionel"


def test_voice_gate_merges_before_checking_without_loading_process(shared_files):
    assert not shared_files.exists()
    config = read_voice_feature_config(shared_files)
    assert config.configured
    assert config.api_key == "shared-key"
    assert "OPENAI_API_KEY" not in os.environ
    assert "shared-key" not in repr(config)
