"""The temporary pilot installs local wheels into its own environment, never the Flatpak."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("version", ["0.1.0", "0.9.0"])
def test_launcher_keeps_install_local_and_passes_explicit_env_file(tmp_path, version):
    pilot = tmp_path / "pilot"
    kit = tmp_path / "kit"
    for folder in [pilot / "wheels", pilot / ".venv/bin", kit / ".venv/bin"]:
        folder.mkdir(parents=True)
    (kit / ".venv/bin/python").symlink_to(sys.executable)
    script = Path(__file__).parents[1] / "cli/deck-speech/run-pycab-voice-pilot.sh"
    launcher = pilot / script.name
    launcher.write_bytes(script.read_bytes())
    (pilot / "pilot-constraints.txt").write_text("# Test constraints\n")
    names = [
        f"pytrain_mcp-{version}-py3-none-any.whl",
        "pycab_qt_nogpio-test.whl",
        "pytrain_ogr_nogpio-2.20.1-py3-none-any.whl",
    ]
    files = {}
    for name in names:
        path = pilot / "wheels" / name
        path.write_bytes(b"fake-wheel")
        files[str(path.relative_to(pilot))] = hashlib.sha256(path.read_bytes()).hexdigest()
    (pilot / "pilot-build.json").write_text(
        json.dumps(dict(files=files, pycab_wheel="wheels/" + names[1]))
    )
    log = pilot / "calls.jsonl"
    stub = f"""#!{sys.executable}
import json
import sys
with open({str(log)!r}, "a") as stream:
    stream.write(json.dumps(sys.argv) + "\\n")
"""
    for name in ["python", "pycab-qt"]:
        path = pilot / ".venv/bin" / name
        path.write_text(stub)
        path.chmod(0o700)
    env_file = tmp_path / "existing.env"
    env_file.write_text("OPENAI_API_KEY=not-a-real-key\n")
    result = subprocess.run(
        ["bash", str(launcher), str(env_file)],
        env=dict(os.environ, PYCAB_SPEECH_KIT=str(kit)),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    config = json.loads((pilot / "voice.json").read_text())
    assert config["cloud_env_file"] == str(env_file)
    assert config["roster_vocabulary"] is True
    assert config["native_dir"] == str(kit / "whisper-vulkan")
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert "pip" in calls[0] and "install" in calls[0]
    assert f"wheels/pytrain_mcp-{version}-py3-none-any.whl[openai]" in calls[0]
    assert "--no-deps" in calls[1] and "--force-reinstall" in calls[1]
    assert calls[-1][1:] == [
        "-deck",
        "-windowed",
        "-client",
        "-voice-config",
        str(pilot / "voice.json"),
    ]
    assert "not-a-real-key" not in result.stdout + result.stderr
