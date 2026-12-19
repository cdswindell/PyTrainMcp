"""Exercise the installed CLI with a real MCP stdio subprocess and no hardware."""

import asyncio
import os
import subprocess
import sys
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from pytrain_mcp.__main__ import _parse_args
from pytrain_mcp.backend import BackendError
from pytrain_mcp.demo import DemoBackend


@pytest.mark.parametrize(
    "args",
    [
        ["--server", "localhost", "--demo"],
        ["--base", "127.0.0.1", "--discover"],
        ["--base", "-client"],
        ["-client", "-ser2"],
        ["-server", "localhost", "-ser2"],
        ["--demo", "-debug"],
        ["--demo", "-echo"],
        ["--demo", "--startup-timeout", "nan"],
        ["--demo", "--startup-timeout", "0"],
    ],
)
def test_rejects_conflicting_modes_and_invalid_timeout(args):
    with pytest.raises(SystemExit) as exc:
        _parse_args(args)
    assert exc.value.code == 2


def test_demo_is_offline_and_returns_independent_copies():
    async def run():
        backend = DemoBackend()
        rows = await backend.list_components("engine")
        assert all(row["simulated"] is True for row in rows)
        rows[0]["speed"] = 999
        row = await backend.get_component("engine", 60)
        assert row["speed"] == 0
        with pytest.raises(BackendError):
            await backend.get_component("engine", 9999)

    asyncio.run(run())


def test_stdio_demo():
    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "pytrain_mcp", "--demo"],
            env={"PYTHONPATH": os.environ.get("PYTHONPATH", "")},
        )
        async with Client(params, read_timeout_seconds=5) as client:
            tools = await client.list_tools()
            assert "get_layout_status" in {tool.name for tool in tools.tools}
            result = await client.call_tool("list_engines", {})
            assert not result.is_error
            assert result.structured_content["count"] == 3
            assert result.structured_content["components"][0]["simulated"] is True
            result = await client.call_tool("get_layout_status", {})
            assert not result.is_error
            assert "simulat" in result.structured_content["state_note"].lower()

    asyncio.run(run())


@pytest.mark.parametrize("options", [[], ["-write"], ["-echo"]])
def test_default_client_discovery_reaches_startup_without_starting_a_base(monkeypatch, options):
    from pytrain_mcp import __main__ as module
    from pytrain_mcp import environment

    serve = AsyncMock()
    monkeypatch.setattr(module, "_serve", serve)
    monkeypatch.setattr(environment, "load_environment", lambda *_args: None)
    assert module.main(options) == 0
    serve.assert_awaited_once()
    args = serve.call_args.args[0]
    assert args.discover is True
    assert args.base is None and args.server is None and args.demo is False
    assert args.write is ("-write" in options)


def test_invalid_live_endpoint_is_rejected_before_native_startup():
    result = subprocess.run(
        [sys.executable, "-m", "pytrain_mcp", "--base", "invalid-hostname"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 1
    assert not result.stdout
    assert "IPv4" in result.stderr
