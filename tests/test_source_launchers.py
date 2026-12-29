"""Source launchers use the checkout, not an installed package."""

import asyncio
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import Mock

# Test dependencies are declared in the dev extra and requirements-dev.txt.
# noinspection PyPackageRequirements
import pytest
from mcp import Client

# Requirement parsing is a declared development dependency.
# noinspection PyPackageRequirements
from packaging.requirements import Requirement

from pytrain_mcp import chat

ROOT = Path(__file__).resolve().parents[1]
CHAT = ROOT / "cli" / "pytrain-chat.py"
SERVER = ROOT / "cli" / "pytrain-mcp.py"
VOICE = ROOT / "cli" / "pytrain-voice.py"


# The embedded program and expected path must retain the exact Python import names.
# noinspection SpellCheckingInspection
@pytest.mark.parametrize("launcher", [CHAT, SERVER, VOICE])
def test_source_launcher_uses_checkout_and_forwards_arguments_from_other_directory(
    launcher, tmp_path
):
    # Python's isolated mode ignores PYTHONPATH and the current working directory. The launcher
    # itself must make the source package importable, even if a wheel is installed.
    code = """
import runpy
import sys

launcher = sys.argv[1]
for args, expected in ((["--help"], 0), (["-client", "-base"], 2)):
    sys.argv = [launcher, *args]
    try:
        runpy.run_path(launcher, run_name="__main__")
    except SystemExit as exc:
        assert exc.code == expected, (args, exc.code)
    else:
        raise AssertionError("Launcher must exit for help or conflicting modes")
print(sys.modules["pytrain_mcp"].__file__)
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, str(launcher)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
    assert "not allowed with argument" in result.stderr
    assert Path(result.stdout.splitlines()[-1]).resolve() == (
        ROOT / "src" / "pytrain_mcp" / "__init__.py"
    )


# Keep this public wrapper contract separate from the voice wrapper's contract.
# noinspection DuplicatedCode
def test_source_chat_passes_sibling_server_to_console(monkeypatch):
    # Verify the wrapper calls the shared entry point with its sibling path.
    import runpy

    main = Mock(return_value=0)
    monkeypatch.setattr(chat, "main", main)
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(CHAT), run_name="__main__")
    assert exc.value.code == 0
    main.assert_called_once_with(source_launcher=SERVER)


def test_source_target_preserves_startup_flags_and_only_explicit_path(monkeypatch, tmp_path):
    dependency_path = str(tmp_path / "other" / "src")
    monkeypatch.setenv("PYTHONPATH", dependency_path)
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    args = chat._parse_args(["-base", "-ser2", "-echo", "-debug", "--write"])
    params = chat._target(args, source_launcher=SERVER)
    assert params.command == sys.executable
    assert params.args == [
        str(SERVER),
        "--startup-timeout",
        "30.0",
        "--base",
        "--ser2",
        "--echo",
        "--debug",
        "--write",
    ]
    assert params.env == {"PYTHONPATH": dependency_path}
    assert chat._target(args).env is None


def test_source_chat_mcp_subprocess_works_without_pythonpath(monkeypatch, tmp_path):
    # Exercise the actual native subprocess launch path against the offline
    # demo server instead of initializing a real PyTrain runtime.
    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.chdir(tmp_path)
    params = chat._target(chat._parse_args(["-client"]), source_launcher=SERVER)
    assert params.env is None
    assert params.args[-1] == "--discover"
    params.args[-1] = "--demo"

    async def run():
        async with Client(params, read_timeout_seconds=10) as client:
            result = await client.call_tool("list_engines", {})
            assert not result.is_error
            assert result.structured_content["count"] == 3
            assert result.structured_content["components"][0]["simulated"] is True

    asyncio.run(run())


def test_source_requirements_match_package_dependencies():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]

    def requirements(name):
        return {
            line.strip()
            for line in (ROOT / name).read_text().splitlines()
            if line.strip() and not line.startswith(("#", "-r"))
        }

    assert requirements("requirements.txt") == set(
        project["dependencies"]
        + project["optional-dependencies"]["openai"]
        + project["optional-dependencies"]["native"]
    )
    assert requirements("requirements-dev.txt") == set(project["optional-dependencies"]["dev"])
    assert requirements("requirements-voice.txt") | requirements("requirements.txt") == set(
        project["dependencies"]
        + project["optional-dependencies"]["openai"]
        + project["optional-dependencies"]["native"]
        + project["optional-dependencies"]["voice"]
    )


# Dependency metadata must use the exact registered distribution name.
# noinspection SpellCheckingInspection
@pytest.mark.parametrize(
    ("version", "allowed"),
    [("0.99.0", False), ("1.33.0", True), ("2.8.0", True), ("3.0.0", False)],
)
def test_local_voice_hub_dependency_remains_optional_with_supported_versions(version, allowed):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    local_voice = [Requirement(item) for item in project["optional-dependencies"]["local-voice"]]
    dependency = next(item for item in local_voice if item.name == "huggingface-hub")
    assert dependency.marker is None
    assert not dependency.extras
    assert (version in dependency.specifier) is allowed
    assert all(Requirement(item).name != "huggingface-hub" for item in project["dependencies"])


# Independently verify this public wrapper, even though the chat wrapper uses the same contract.
# noinspection DuplicatedCode
def test_voice_launcher_uses_same_source_mcp_sibling(monkeypatch):
    import runpy

    from pytrain_mcp import voice

    main = Mock(return_value=0)
    monkeypatch.setattr(voice, "main", main)
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(VOICE), run_name="__main__")
    assert exc.value.code == 0
    main.assert_called_once_with(source_launcher=SERVER)
