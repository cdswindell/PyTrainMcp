"""Local console diagnostics bypass AI and never transmit layout commands."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from mcp import Client
from test_native import Runtime, make_backend

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.backend import BackendError
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize(
    "command,enabled",
    [
        ("/echo", True),
        ("/echo on", True),
        ("/echo off", False),
        ("/noecho", False),
        ("/echooff", False),
        ("enable echo", True),
        ("enable command echo", True),
        ("enable command echoing", True),
        ("Please enable PyTrain command echo.", True),
        ("turn on echo", True),
        ("turn echo on", True),
        ("turn on command echo", True),
        ("turn command echo on", True),
        ("echo on", True),
        ("command echo on", True),
        ("disable echo", False),
        ("disable command echo", False),
        ("disable command echoing", False),
        ("turn off echo", False),
        ("turn echo off", False),
        ("turn off command echo", False),
        ("turn command echo off", False),
        ("echo off", False),
        ("command echo off", False),
        ("stop echoing", False),
        ("  ENABLE   COMMAND ECHO  ", True),
    ],
)
def test_console_echo_aliases_are_local_and_preserve_selection(
    monkeypatch, capsys, command, enabled
):
    assert chat._echo_request(command) is enabled
    interpreter = Mock(last_control_target=CommandContext("engine", 737))
    interpreter.execute = AsyncMock(side_effect=AssertionError("Echo must not reach AI"))
    set_echo = AsyncMock(return_value=enabled)
    inputs = iter([command, "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    args = chat._parse_args([])  # Read-only native client.
    assert asyncio.run(chat._console(args, interpreter, set_echo=set_echo)) == 0
    set_echo.assert_awaited_once_with(enabled)
    interpreter.execute.assert_not_called()
    interpreter.clear_context.assert_not_called()
    assert args.echo is enabled
    assert f"command echo {'enabled' if enabled else 'disabled'}." in capsys.readouterr().out


@pytest.mark.parametrize(
    "command",
    [
        "/echo maybe",
        "/echo off extra",
        "enable echo and start engine 60",
        "what is command echo",
        "disable bell",
    ],
)
def test_echo_parser_does_not_partially_handle_other_requests(command):
    assert chat._echo_request(command) is None


@pytest.mark.parametrize(
    "options,command,expected",
    [
        (["-demo"], "/echo", "unavailable in demo"),
        ([], "/echo maybe", "Use /echo [on|off]"),
    ],
)
def test_demo_and_invalid_slash_echo_do_not_call_ai_or_runtime(
    monkeypatch, capsys, options, command, expected
):
    interpreter = Mock(last_control_target=None, execute=AsyncMock())
    callback = AsyncMock()
    inputs = iter([command, "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    asyncio.run(chat._console(chat._parse_args(options), interpreter, set_echo=callback))
    callback.assert_not_called()
    interpreter.execute.assert_not_called()
    assert expected in capsys.readouterr().err


def test_echo_failure_is_reported_without_retry_or_ai_fallback(capsys):
    interpreter = Mock(execute=AsyncMock())
    callback = AsyncMock(side_effect=RuntimeError("private upstream details"))
    args = chat._parse_args(["-command", "enable echo"])
    assert asyncio.run(chat._console(args, interpreter, set_echo=callback)) == 1
    callback.assert_awaited_once_with(True)
    interpreter.execute.assert_not_called()
    output = capsys.readouterr()
    assert "Could not change command echo" in output.err
    assert "private" not in output.err
    assert "enabled." not in output.out


def test_native_echo_uses_public_property_without_layout_writes():
    class EchoRuntime(Runtime):
        _echo = False
        assignments = []

        @property
        def echo(self):
            return self._echo

        @echo.setter
        def echo(self, value):
            self.assignments.append(value)
            self._echo = value

    async def exercise():
        runtime = EchoRuntime()
        backend = make_backend(runtime, discover=True)  # Layout writes remain disabled.
        await backend.start()
        try:
            assert await backend.set_command_echo(True) is True
            assert await backend.set_command_echo(False) is False
            assert runtime.assignments == [True, False]
            runtime.synced = False
            with pytest.raises(BackendError):
                await backend.set_command_echo(True)
            assert runtime.assignments == [True, False]
        finally:
            await backend.aclose()
        with pytest.raises(BackendError):
            await backend.set_command_echo(True)

    asyncio.run(exercise())


@pytest.mark.parametrize("write", [False, True])
def test_echo_tool_roundtrip_excluded_from_ai_tools_and_unavailable_by_default(write):
    async def exercise():
        callback = AsyncMock(side_effect=lambda enabled: enabled)
        async with Client(
            create_server(DemoBackend(), write=write, echo_control=callback)
        ) as client:
            interpreter = CommandInterpreter(client, Mock(), write=write)
            assert "set_command_echo" not in await interpreter._discover()
            assert await chat._set_command_echo(client, True) is True
            assert await chat._set_command_echo(client, False) is False
            bad = await client.call_tool("set_command_echo", {"enabled": "false"})
            assert bad.is_error
        assert callback.await_count == 2
        async with Client(create_server(DemoBackend(), write=write)) as client:
            assert "set_command_echo" not in {
                tool.name for tool in (await client.list_tools()).tools
            }

    asyncio.run(exercise())


def test_echo_error_does_not_report_success():
    async def exercise():
        callback = AsyncMock(side_effect=BackendError("cannot change"))
        async with Client(create_server(DemoBackend(), echo_control=callback)) as client:
            with pytest.raises(chat.AIError, match="Could not change"):
                await chat._set_command_echo(client, False)
        callback.assert_awaited_once_with(False)

    asyncio.run(exercise())
