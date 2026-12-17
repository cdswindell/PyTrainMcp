"""Deck voice opt-in requires a key in its explicit .env, without global mutation."""

import os

import pytest

from pytrain_mcp.feature_config import read_voice_feature_config


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "OTHER_KEY=ignored\n",
        "OPENAI_API_KEY=\n",
        'OPENAI_API_KEY="  "\n',
        "OPENAI_API_KEY=${INHERITED_KEY}\n",
    ],
)
def test_absent_or_empty_file_key_does_not_enable_feature_even_with_environment_key(
    monkeypatch, tmp_path, content
):
    monkeypatch.setenv("OPENAI_API_KEY", "fake-inherited-key")
    monkeypatch.setenv("INHERITED_KEY", "fake-other-key")
    path = tmp_path / ".env"
    if content is not None:
        path.write_text(content)
    settings = read_voice_feature_config(path)
    assert not settings.configured and settings.api_key is None
    assert os.environ["OPENAI_API_KEY"] == "fake-inherited-key"
    assert "fake-inherited-key" not in repr(settings)


def test_file_key_is_private_and_does_not_override_host_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "fake-host-key")
    path = tmp_path / ".env"
    path.write_text('export OPENAI_API_KEY="fake-file-key"\n')
    settings = read_voice_feature_config(path)
    assert settings.configured and settings.api_key == "fake-file-key"
    assert "fake-file-key" not in repr(settings) and "fake-file-key" not in settings.reason
    assert os.environ["OPENAI_API_KEY"] == "fake-host-key"


def test_invalid_encoding_disables_only_optional_feature(tmp_path):
    path = tmp_path / ".env"
    path.write_bytes(b"OPENAI_API_KEY=\xff")
    assert not read_voice_feature_config(path).configured
