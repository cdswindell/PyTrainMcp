"""Mac provisioning preserves configuration and uses the verified model cache."""

import json
from unittest.mock import Mock

import pytest

from pytrain_mcp import mac_voice
from pytrain_mcp.local_voice import WHISPER_REVISION


def test_prepare_reuses_cache_preserves_configuration_and_never_reads_key(monkeypatch, tmp_path):
    monkeypatch.setattr(mac_voice.sys, "platform", "darwin")
    monkeypatch.setattr(mac_voice.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(
        mac_voice,
        "check_binary",
        lambda _: (
            None,
            dict(revision=WHISPER_REVISION, gpu_backend="Metal", architecture="arm64"),
        ),
    )
    monkeypatch.setattr(mac_voice, "read_prompt", lambda _: "Railway.")
    fetch = Mock(return_value=False)
    monkeypatch.setattr(mac_voice, "ensure_model", fetch)
    root, cache = tmp_path / "pilot", tmp_path / "cache"
    root.mkdir()
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_API_KEY=not-a-real-key\n")
    path = mac_voice.prepare(root, cache, env_file)
    data = json.loads(path.read_text())
    assert data["backend"] == "metal"
    assert data["cloud_env_file"] == str(env_file)
    assert "not-a-real-key" not in path.read_text()
    data["roster_vocabulary"] = False
    path.write_text(json.dumps(data))
    mac_voice.prepare(root, cache)
    assert json.loads(path.read_text())["roster_vocabulary"] is False
    assert fetch.call_count == 2
    assert fetch.call_args.args[1] == cache / "ggml-small.en"


def test_prepare_rejects_the_wrong_architecture_before_downloading(monkeypatch, tmp_path):
    monkeypatch.setattr(mac_voice.sys, "platform", "darwin")
    monkeypatch.setattr(mac_voice.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(
        mac_voice,
        "check_binary",
        lambda _: (
            None,
            dict(revision=WHISPER_REVISION, gpu_backend="Metal", architecture="x86_64"),
        ),
    )
    download = Mock()
    monkeypatch.setattr(mac_voice, "ensure_model", download)
    with pytest.raises(ValueError, match="does not match"):
        mac_voice.prepare(tmp_path, tmp_path)
    download.assert_not_called()


@pytest.mark.parametrize("framework", [True, False])
def test_launcher_finds_framework_and_shared_python_libraries(monkeypatch, tmp_path, framework):
    prefix = tmp_path / "Python.framework/Versions/3.13"
    library = prefix / "Python" if framework else tmp_path / "lib/libpython3.13.dylib"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"fixture")
    monkeypatch.setattr(mac_voice.sys, "base_prefix", str(prefix))
    config = dict(LIBDIR=str(tmp_path / "lib"), LDLIBRARY="libpython3.13.dylib")
    monkeypatch.setattr(mac_voice.sysconfig, "get_config_var", config.get)
    assert mac_voice.python_library() == library
