"""Native stdio logging uses PyTrain's handlers without creating a runtime."""

import asyncio
import importlib.util
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from pytrain_mcp import __main__ as cli
from pytrain_mcp.backend import BackendError


def test_logging_failure_stops_before_server_or_runtime(monkeypatch):
    initialize = Mock(return_value=False)
    monkeypatch.setitem(
        sys.modules,
        "pytrain.utils.logging_manager",
        SimpleNamespace(LoggingManager=SimpleNamespace(initialize=initialize)),
    )
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "0")
    server = Mock(side_effect=AssertionError("Must not create server"))
    monkeypatch.setattr(cli, "create_server", server)
    with pytest.raises(BackendError, match="initialize PyTrain logging"):
        asyncio.run(cli._serve(cli._parse_args(["-client"])))
    initialize.assert_called_once_with(console_log_output="stderr")
    assert os.environ["PYTRAIN_DISABLE_SELF_UPDATE"] == "1"
    server.assert_not_called()


def test_demo_does_not_initialize_pytrain_logging(monkeypatch):
    configure = Mock(side_effect=AssertionError("Demo must not import PyTrain"))
    monkeypatch.setattr(cli, "_configure_native_logging", configure)
    run = AsyncMock()
    monkeypatch.setattr(
        cli, "create_server", lambda *args, **kwargs: SimpleNamespace(run_stdio_async=run)
    )
    asyncio.run(cli._serve(cli._parse_args(["--demo"])))
    configure.assert_not_called()
    run.assert_awaited_once()


def test_real_pytrain_logging_shared_with_mcp_on_stderr(tmp_path):
    if importlib.util.find_spec("pytrain") is None:
        if os.environ.get("PYTRAIN_MCP_REQUIRE_NATIVE_TESTS") == "1":
            pytest.fail("Native logging contract requires PyTrain")
        pytest.skip("Optional PyTrain dependency is not installed")
    code = r"""
import logging
import os
import sys
from pytrain_mcp import __main__ as cli
from pytrain_mcp import native
from pytrain_mcp.demo import DemoBackend

os.chdir(sys.argv[1])

class FakeBackend(DemoBackend):
    def __init__(self, **kwargs):
        super().__init__()
    async def set_command_echo(self, enabled):
        return enabled
    async def preview_engine_speed(self, scope, tmcc_id, speed):
        return {
            "scope": scope, "tmcc_id": tmcc_id,
            "current_speed": 0, "target_speed": 0, "requested_speed": speed,
        }
    async def start(self):
        from pytrain.utils.logging_manager import LoggingManager
        root = logging.getLogger()
        before = tuple(root.handlers)
        # The real PyTrain constructor makes this same idempotent call.
        assert LoggingManager.initialize()
        assert tuple(root.handlers) == before
        consoles = [
            h for h in root.handlers
            if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
        ]
        assert len(consoles) == 1
        assert consoles[0].stream is sys.stderr
        assert any(isinstance(h, logging.FileHandler) for h in root.handlers)
        logging.getLogger("pytrain.cli.pytrain").info("one-native-start")
        logging.getLogger("mcp.server").warning("one-mcp-warning")
    async def aclose(self):
        logging.getLogger("pytrain.cli.pytrain").info("one-native-stop")

native.NativeBackend = FakeBackend
raise SystemExit(cli.main(["-client"]))
"""

    async def exercise():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-c", code, str(tmp_path)],
            env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        )
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errlog:
            async with Client(
                stdio_client(params, errlog=errlog), read_timeout_seconds=10
            ) as client:
                result = await client.call_tool("list_engines", {})
                assert not result.is_error
                assert result.structured_content["count"] == 3
                echo = await client.call_tool("set_command_echo", {"enabled": True})
                assert not echo.is_error
                assert echo.structured_content["enabled"] is True
            errlog.seek(0)
            logs = errlog.read()
        for marker in ("one-native-start", "one-mcp-warning", "one-native-stop"):
            assert logs.count(marker) == 1, logs
            assert (tmp_path / "pytrain.log").read_text().count(marker) == 1

    asyncio.run(exercise())
