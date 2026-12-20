"""The Mac pilot resolves published MCP and never refreshes an old bundled copy."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def pilot(tmp_path):
    root = tmp_path / "Mac pilot"
    for directory in (root / "wheels", root / ".venv/bin", root / "fake-bin"):
        directory.mkdir(parents=True)
    source = Path(__file__).parents[1] / "cli/mac-voice/run-pycab-voice-pilot.sh"
    (root / source.name).write_bytes(source.read_bytes())
    (root / "pilot-constraints.txt").write_text("pytrain-mcp==0.9.3\n")
    files = {}
    for name in (
        "pycab_qt_nogpio-test.whl",
        "pytrain_ogr_nogpio-2.20.1-py3-none-any.whl",
        "pytrain_mcp-0.1.0-py3-none-any.whl",
    ):
        path = root / "wheels" / name
        path.write_bytes(b"fixture")
        files[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    (root / "pilot-build.json").write_text(
        json.dumps(dict(files=files, pycab_wheel="wheels/pycab_qt_nogpio-test.whl"))
    )
    log = root / "calls.jsonl"
    stub = f"""#!{sys.executable}
import json
import os
import sys
from types import ModuleType
from unittest.mock import patch

source = sys.stdin.read() if sys.argv[1:] in ([], ["-"]) else ""
with open({str(log)!r}, "a") as stream:
    stream.write(json.dumps(dict(argv=sys.argv[1:], source=source)) + "\\n")
if source:
    release = os.environ.get("PILOT_TEST_VERSION", "0.9.3")
    package = ModuleType("pytrain_mcp")
    module = ModuleType("pytrain_mcp.version")
    module.get_version = lambda: release
    sys.modules["pytrain_mcp"] = package
    sys.modules["pytrain_mcp.version"] = module
    with patch("importlib.metadata.version", lambda _: release):
        exec(source, {{"__name__": "__main__"}})
elif "-c" in sys.argv:
    if "pilot-build.json" in sys.argv[-1]:
        print(json.load(open("pilot-build.json"))["pycab_wheel"])
    elif "python_library" in sys.argv[-1]:
        print("/fixture/Python")
"""
    for relative in (".venv/bin/python", "PyCabVoice.app/Contents/MacOS/PyCabVoice"):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(stub)
        target.chmod(0o700)
    uname = root / "fake-bin/uname"
    uname.write_text("#!/bin/sh\necho Darwin\n")
    uname.chmod(0o700)
    return root


def launch(pilot, *arguments, version="0.9.3", prepare_only=False):
    return subprocess.run(
        ["bash", str(pilot / "run-pycab-voice-pilot.sh"), *map(str, arguments)],
        env=dict(
            os.environ,
            PATH=str(pilot / "fake-bin") + os.pathsep + os.environ["PATH"],
            PYCAB_PYTHON=sys.executable,
            PILOT_TEST_VERSION=version,
            PYCAB_VOICE_PREPARE_ONLY="1" if prepare_only else "0",
        ),
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )


def calls(pilot):
    return [json.loads(line) for line in (pilot / "calls.jsonl").read_text().splitlines()]


@pytest.mark.parametrize("cloud", [False, True])
def test_mac_pilot_installs_published_mcp_and_keeps_gpu_configuration(pilot, tmp_path, cloud):
    env_file = tmp_path / "existing.env"
    env_file.write_text("OPENAI_API_KEY=not-a-real-key\n")
    result = launch(pilot, *([env_file] if cloud else []))
    assert result.returncode == 0, result.stdout + result.stderr
    recorded = calls(pilot)
    installs = [item["argv"] for item in recorded if item["argv"][:3] == ["-m", "pip", "install"]]
    assert len(installs) == 2
    assert "pytrain-mcp[openai,local-voice]==0.9.3" in installs[0]
    assert "https://pypi.org/simple" in installs[0]
    assert "wheels/pycab_qt_nogpio-test.whl[voice]" in installs[0]
    assert installs[1][-1] == "wheels/pycab_qt_nogpio-test.whl"
    assert "--force-reinstall" in installs[1] and "--no-deps" in installs[1]
    assert not any("wheels/pytrain_mcp" in argument for args in installs for argument in args)
    prepare = next(item["argv"] for item in recorded if "pytrain_mcp.mac_voice" in item["argv"])
    assert prepare[:4] == ["-m", "pytrain_mcp.mac_voice", "--root", str(pilot)]
    assert ("--env-file" in prepare) is cloud
    if cloud:
        assert prepare[-1] == str(env_file)
    assert recorded[-1]["argv"] == [
        "/fixture/Python",
        str(pilot / ".venv/bin/python"),
        str(pilot / ".venv/bin/pycab-qt"),
        "-windowed",
        "-client",
        "-voice-config",
        str(pilot / "voice.json"),
    ]
    assert "Using published pytrain-mcp 0.9.3" in result.stdout
    assert "not-a-real-key" not in result.stdout + result.stderr


def test_mac_pilot_blocks_wrong_installed_version_before_preparation(pilot):
    result = launch(pilot, version="0.1.0")
    assert result.returncode != 0
    assert "Expected installed pytrain-mcp 0.9.3" in result.stderr
    assert not any("pytrain_mcp.mac_voice" in item["argv"] for item in calls(pilot))


def test_mac_pilot_rejects_changed_assets_before_pip_runs(pilot):
    (pilot / "wheels/pycab_qt_nogpio-test.whl").write_bytes(b"changed")
    result = launch(pilot)
    assert result.returncode != 0 and "verification failed" in result.stderr
    assert not (pilot / "calls.jsonl").exists()


def test_mac_pilot_can_prepare_without_starting_a_layout_client(pilot):
    result = launch(pilot, prepare_only=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Mac voice pilot prepared; GUI not started." in result.stdout
    assert calls(pilot)[-1]["argv"][1] == "pytrain_mcp.mac_voice"
