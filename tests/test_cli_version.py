"""Version flags report the imported projects and exit before any session startup."""

import importlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from pytrain_mcp import __main__ as server
from pytrain_mcp import chat, version, voice


@pytest.mark.parametrize("flag", ["-v", "-version", "--version"])
@pytest.mark.parametrize(
    ("entry", "program"),
    [(server.main, "pytrain-mcp"), (chat.main, "pytrain-chat"), (voice.main, "pytrain-voice")],
)
def test_version_exits_before_credentials_audio_or_layout_startup(
    monkeypatch, capsys, flag, entry, program
):
    monkeypatch.setattr(version, "get_display_version", lambda: "0.9.0")
    monkeypatch.setattr(version, "get_pytrain_version", lambda: "v2.20.1")
    startup = AsyncMock(side_effect=AssertionError("Version must not start a session"))
    load_env = Mock(side_effect=AssertionError("Version must not load credentials"))
    monkeypatch.setattr(server, "_serve", startup)
    monkeypatch.setattr(chat, "_run", startup)
    monkeypatch.setattr(voice, "_run", startup)
    monkeypatch.setattr(chat, "_load_env", load_env)
    with pytest.raises(SystemExit) as stopped:
        entry([flag])
    assert stopped.value.code == 0
    captured = capsys.readouterr()
    assert captured.out == f"{program} 0.9.0 (PyTrain v2.20.1)\n"
    assert captured.err == ""
    startup.assert_not_called()
    load_env.assert_not_called()


def test_ordinary_parsing_does_not_resolve_versions_or_import_optional_runtime(monkeypatch):
    lookup = Mock(side_effect=AssertionError("Normal parsing must stay lazy"))
    monkeypatch.setattr(version, "get_display_version", lookup)
    monkeypatch.setattr(version, "get_pytrain_version", lookup)
    assert server._parse_args(["-demo"]).demo
    assert chat._parse_args(["-demo"]).demo
    lookup.assert_not_called()


@pytest.mark.parametrize(
    "module",
    [
        "speech_benchmark",
        "speech_vulkan",
        "speech_speed",
        "speech_hint_validation",
        "speech_final_validation",
        "mac_voice",
    ],
)
def test_speech_utilities_share_version_flags_before_required_arguments(
    monkeypatch, capsys, module
):
    monkeypatch.setattr(version, "get_display_version", lambda: "0.9.0")
    monkeypatch.setattr(version, "get_pytrain_version", lambda: "not installed")
    monkeypatch.setattr(sys, "argv", [module])
    with pytest.raises(SystemExit) as stopped:
        importlib.import_module("pytrain_mcp." + module).main(["-version"])
    assert stopped.value.code == 0
    assert capsys.readouterr().out == f"{module} 0.9.0 (PyTrain not installed)\n"


def test_source_version_prefers_git_over_stale_embedded_metadata(monkeypatch, tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    (root / ".git").touch()  # Git worktrees use a file, rather than a directory.
    (root / "pyproject.toml").touch()
    monkeypatch.setattr(version, "__file__", str(root / "src/pytrain_mcp/version.py"))
    lookup = Mock(return_value="0.9.0+g1234567")
    monkeypatch.setattr("setuptools_scm.get_version", lookup)
    monkeypatch.setitem(sys.modules, "pytrain_mcp._version", SimpleNamespace(version="0.1.0"))
    assert version.get_version() == "0.9.0+g1234567"
    assert version.get_display_version() == "0.9.0+"
    lookup.assert_called_once_with(
        root=str(root), version_scheme="only-version", fallback_version="0.0.0"
    )


def test_installed_version_uses_imported_build_not_another_distribution(monkeypatch, tmp_path):
    monkeypatch.setattr(version, "__file__", str(tmp_path / "pytrain_mcp/version.py"))
    monkeypatch.setitem(sys.modules, "pytrain_mcp._version", SimpleNamespace(version="0.9.0"))
    metadata = Mock(side_effect=AssertionError("Embedded build takes precedence"))
    monkeypatch.setattr(version, "distribution_version", metadata)
    assert version.get_version() == "0.9.0"
    metadata.assert_not_called()


def test_pytrain_version_comes_from_imported_runtime_and_missing_dependency_is_clear(monkeypatch):
    monkeypatch.setattr(
        version, "import_module", lambda _: SimpleNamespace(get_version=lambda: "v2.20.1+")
    )
    assert version.get_pytrain_version() == "v2.20.1+"
    missing = Mock(side_effect=ModuleNotFoundError("Not installed", name="pytrain"))
    monkeypatch.setattr(version, "import_module", missing)
    assert version.get_pytrain_version() == "not installed"


@pytest.mark.parametrize(
    "launcher", ["pytrain-mcp.py", "pytrain-chat.py", "pytrain-voice.py", "benchmark-speech.py"]
)
def test_source_launchers_print_versions_without_credentials_or_connection(tmp_path, launcher):
    root = Path(__file__).resolve().parents[1]
    # Each launcher still runs outside the checkout in a real child process.
    # Parser tests above cover every flag independently; reuse only the child's
    # imports when exercising the aliases through the actual wrapper.
    code = """
import runpy
import sys

launcher = sys.argv[1]
for flag in ("-v", "-version", "--version"):
    sys.argv = [launcher, flag]
    try:
        runpy.run_path(launcher, run_name="__main__")
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("Version must exit")
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(root / "cli" / launcher)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 3 and len(set(lines)) == 1
    assert " (PyTrain " in lines[0]
    assert result.stderr == ""
