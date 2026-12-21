"""Local voice configuration and exact no-speech rejection without native devices."""

import asyncio
import json

import pytest

from pytrain_mcp.ai import AIError
from pytrain_mcp.local_voice import (
    LocalVoiceConfig,
    LocalWhisperTranscriber,
    roster_hint,
    speech_text,
)
from pytrain_mcp.pycab_voice import LocalOnlyProvider, configured_provider


@pytest.mark.parametrize(
    "text", ["", "[BLANK_AUDIO]", "(keyboard clicking)", "[blank_audio]\n[BLANK_AUDIO]"]
)
def test_annotations_are_not_commands(text):
    assert speech_text(text) == ""


def test_commands_and_negations_are_not_repaired():
    assert speech_text(" Do not ring the bell. ") == "Do not ring the bell."
    assert speech_text("Load the whistle twice.") == "Load the whistle twice."
    for text in ["[BLANK_AUDIO] Start engine 88", "(loud noise)", "Start (maybe)"]:
        with pytest.raises(AIError):
            speech_text(text)


def test_explicit_config_resolves_paths_and_cloud_opt_in(tmp_path):
    path = tmp_path / "voice.json"
    data = dict(
        enabled=True,
        native_dir="native",
        model_dir="models",
        vocabulary_file="words.txt",
        cloud_env_file=".env",
        cloud_model="my-model",
    )
    path.write_text(json.dumps(data))
    config = LocalVoiceConfig.read(path)
    assert config.native_dir == tmp_path / "native"
    assert config.cloud_env_file == tmp_path / ".env"
    assert config.roster_vocabulary is True
    data["enabled"] = False
    path.write_text(json.dumps(data))
    with pytest.raises(AIError, match="explicitly enabled"):
        LocalVoiceConfig.read(path)


def test_roster_words_are_unique_and_refresh_without_reload(tmp_path):
    words = {"Amtrak", "amtrak", "SW1", "123", "train"}
    transcriber = LocalWhisperTranscriber(
        LocalVoiceConfig(tmp_path, tmp_path, tmp_path), words_provider=lambda: words
    )
    transcriber._base_hint = "Railway vocabulary: train, horn."
    first = transcriber._hint()
    assert first.count("amtrak") == 1 and "sw1" in first and "123" not in first
    words.add("Biden")
    assert "biden" in transcriber._hint()
    assert len(roster_hint("Railway.", {f"locomotive{i}" for i in range(500)}).encode()) <= 2048


def test_no_cloud_configuration_never_constructs_a_provider():
    provider, sdk = asyncio.run(configured_provider(None, lambda *_a, **_k: None))
    assert isinstance(provider, LocalOnlyProvider) and sdk is None
    with pytest.raises(AIError, match="Cloud interpretation is disabled"):
        provider.session()


@pytest.mark.parametrize("available", [True, False])
def test_cloud_is_text_only_preflighted_and_has_no_automatic_retries(
    monkeypatch, tmp_path, available
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    openai = pytest.importorskip("openai")

    from pytrain_mcp import feature_config
    from pytrain_mcp.ai.providers.openai import OpenAIProvider

    path = tmp_path / ".env"
    path.write_text("PYTRAIN_MCP_MODEL=my-project-model\n")
    config = LocalVoiceConfig(tmp_path, tmp_path, tmp_path, cloud_env_file=path)
    monkeypatch.setattr(
        feature_config,
        "read_voice_feature_config",
        lambda _: SimpleNamespace(configured=True, api_key="not-a-real-key"),
    )
    sdk = SimpleNamespace(models=SimpleNamespace(retrieve=AsyncMock()), close=AsyncMock())
    if not available:
        sdk.models.retrieve.side_effect = RuntimeError("unavailable")
    arguments = []

    def client(**kwargs):
        arguments.append(kwargs)
        return sdk

    monkeypatch.setattr(openai, "AsyncOpenAI", client)
    events = []
    provider, owned_sdk = asyncio.run(
        configured_provider(config, lambda *a, **k: events.append((a, k)))
    )
    assert arguments[0]["max_retries"] == 0
    sdk.models.retrieve.assert_awaited_once_with("my-project-model")
    assert isinstance(provider, OpenAIProvider if available else LocalOnlyProvider)
    assert owned_sdk is (sdk if available else None)
    assert sdk.close.await_count == (0 if available else 1)
    assert events


def test_runtime_roster_api_is_called_again_for_each_hint(monkeypatch, tmp_path):
    module = pytest.importorskip("pytrain.db.component_state")
    words = {"amtrak", "sw1"}
    seen = []

    def road_name_words(_cls, scope=None):
        seen.append(scope)
        return set(words)

    monkeypatch.setattr(
        module.ComponentState, "road_name_words", classmethod(road_name_words), raising=False
    )
    transcriber = LocalWhisperTranscriber(LocalVoiceConfig(tmp_path, tmp_path, tmp_path))
    transcriber._base_hint = "Railway: train."
    assert "amtrak" in transcriber._hint()
    words.add("biden")
    assert "biden" in transcriber._hint()
    assert seen == [None, None]


@pytest.mark.parametrize("backend", ["metal", "vulkan"])
def test_backend_selection_is_explicit_and_rejects_unknown_values(tmp_path, backend):
    path = tmp_path / "voice.json"
    data = dict(
        enabled=True,
        native_dir="native",
        model_dir="models",
        vocabulary_file="words.txt",
        backend=backend,
    )
    path.write_text(json.dumps(data))
    assert LocalVoiceConfig.read(path).backend == backend
    data["backend"] = "automatic-cloud"
    path.write_text(json.dumps(data))
    with pytest.raises(AIError, match="vulkan or metal"):
        LocalVoiceConfig.read(path)


def test_metal_requires_mac_without_starting_native_process(monkeypatch, tmp_path):
    from pytrain_mcp import local_voice

    monkeypatch.setattr(local_voice.sys, "platform", "linux")
    transcriber = LocalWhisperTranscriber(
        LocalVoiceConfig(tmp_path, tmp_path, tmp_path, backend="metal")
    )
    with pytest.raises(AIError, match="requires macOS"):
        asyncio.run(transcriber.start())


def test_roster_warning_only_repeats_when_vocabulary_changes(tmp_path, caplog):
    words = {f"engine{i}" for i in range(128)}
    transcriber = LocalWhisperTranscriber(
        LocalVoiceConfig(tmp_path, tmp_path, tmp_path), words_provider=lambda: words
    )
    first = transcriber._hint()
    assert len(caplog.records) == 1
    assert transcriber._hint() == first
    words.add("ENGINE0")
    assert transcriber._hint() == first
    assert len(caplog.records) == 1
    words.add("zznewword")  # A change beyond the included 64 words still matters.
    assert transcriber._hint() == first
    assert len(caplog.records) == 2
    transcriber._hint()
    assert len(caplog.records) == 2
    words.clear()
    transcriber._hint()
    assert len(caplog.records) == 2
    words.update(f"engine{i}" for i in range(128))
    transcriber._hint()
    assert len(caplog.records) == 3


def test_frequency_packing_prioritizes_common_words_and_refreshes_changed_counts(tmp_path):
    counts = {f"word{i}": 1 for i in range(100)}
    counts["strasburg"] = 20
    transcriber = LocalWhisperTranscriber(
        LocalVoiceConfig(tmp_path, tmp_path, tmp_path), words_provider=lambda: counts
    )
    first = transcriber._hint()
    assert first.startswith("\nRoster vocabulary: strasburg")
    counts["pacific"] = 30
    second = transcriber._hint()
    assert second.startswith("\nRoster vocabulary: pacific, strasburg")
    assert second != first
