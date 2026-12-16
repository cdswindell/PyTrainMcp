"""Console options and demo integration using a scripted AI provider."""

import asyncio
from unittest.mock import Mock

import pytest
from test_interpreter import ScriptedProvider, call

from pytrain_mcp import chat
from pytrain_mcp.__main__ import _parse_args as parse_mcp_args
from pytrain_mcp.ai.models import ModelTurn, ToolInvocation
from pytrain_mcp.native import NativeBackend


@pytest.mark.parametrize(
    "args",
    [
        ["--demo", "--server", "localhost"],
        ["-client", "-server", "localhost"],
        ["-base", "-client"],
        ["-server"],
        ["-ser2"],
        ["-client", "-ser2"],
        ["-server", "localhost", "-ser2"],
        ["--demo", "-ser2"],
        ["--demo", "-echo"],
        ["--demo", "-debug"],
        ["--demo", "--engine", "0"],
        ["--demo", "--engine", "60", "--train", "1"],
        ["--demo", "--ai-timeout", "nan"],
    ],
)
def test_chat_rejects_conflicting_connections_and_invalid_options(args):
    with pytest.raises(SystemExit) as exc:
        chat._parse_args(args)
    assert exc.value.code == 2


def test_native_console_uses_existing_stdio_launcher():
    args = chat._parse_args(["--server", "localhost:1234", "--write", "--startup-timeout", "60"])
    target = chat._target(args)
    assert target.args == [
        "-m",
        "pytrain_mcp",
        "--startup-timeout",
        "60.0",
        "--server",
        "localhost:1234",
        "--write",
    ]


@pytest.mark.parametrize(
    ("options", "native_suffix"),
    [
        ([], ["-client"]),
        (["-client"], ["-client"]),
        (["--client"], ["-client"]),
        (["--discover"], ["-client"]),
        (["-server", "192.168.1.100"], ["-server", "192.168.1.100"]),
        (["--server", "localhost:1234"], ["-server", "localhost", "-server_port", "1234"]),
        (["-base"], ["-base"]),
        (["--base"], ["-base"]),
        (["-base", "192.168.1.101"], ["-base", "192.168.1.101"]),
        (["--base", "192.168.1.101:5000"], ["-base", "192.168.1.101:5000"]),
        (["-base", "-ser2"], ["-base", "-ser2"]),
        (["-base", "192.168.1.101", "-ser2"], ["-base", "192.168.1.101", "-ser2"]),
        (["-echo"], ["-client", "-echo"]),
        (["-client", "-debug", "-echo"], ["-client", "-echo", "-debug"]),
        (["-server", "localhost", "-echo", "-debug"], ["-server", "localhost", "-echo", "-debug"]),
        (["-base", "-ser2", "-echo", "-debug"], ["-base", "-ser2", "-echo", "-debug"]),
        (["--base", "--ser2", "--echo", "--debug"], ["-base", "-ser2", "-echo", "-debug"]),
    ],
)
def test_chat_startup_options_reach_native_pytrain(options, native_suffix):
    # Verify the full mapping: console parser -> stdio subprocess argv ->
    # MCP parser -> NativeBackend constructor -> actual PyTrain startup argv.
    # Never construct the PyTrain singleton or open a network/serial device.
    args = chat._parse_args([*options, "--write", "--trace", "--command", "Which engines?"])
    assert args.command == "Which engines?" and args.trace
    target = chat._target(args)
    mcp_args = parse_mcp_args(target.args[2:])
    assert mcp_args.write is True
    backend = NativeBackend(
        server=mcp_args.server,
        discover=mcp_args.discover,
        base=mcp_args.base,
        ser2=mcp_args.ser2,
        echo=mcp_args.echo,
        debug=mcp_args.debug,
    )
    assert backend._args == ["-api", "-headless", "-no_wait", "-no_cache_sync", *native_suffix]


def test_live_approval_rejects_piped_input(monkeypatch):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: False)
    input_mock = Mock(side_effect=AssertionError("Must not read input from pipe"))
    monkeypatch.setattr("builtins.input", input_mock)
    invocation = ToolInvocation("blow_engine_horn", {"tmcc_id": 60}, False, "call-1")
    assert asyncio.run(chat._approve_live(invocation)) is False
    input_mock.assert_not_called()


@pytest.mark.parametrize("answer,expected", [("yes", True), ("no", False), ("", False)])
def test_confirm_live_exact_command(monkeypatch, answer, expected, capsys):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: answer)
    invocation = ToolInvocation("blow_engine_horn", {"tmcc_id": 60}, False, "call-1")
    assert asyncio.run(chat._approve_live(invocation)) is expected
    assert "blow_engine_horn" in capsys.readouterr().err


def test_demo_console_one_shot_with_trace(monkeypatch, capsys):
    class Provider(ScriptedProvider):
        async def aclose(self):
            self.closed = True

    provider = Provider(
        ModelTurn(calls=(call("set_engine_momentum", {"tmcc_id": 60, "level": 5}),)),
        ModelTurn("Simulated momentum setting."),
    )
    monkeypatch.setattr(chat, "OpenAIProvider", lambda **kwargs: provider)
    assert (
        chat.main(
            ["--demo", "--write", "--trace", "--engine", "60", "--command", "Set momentum to five."]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "SIMULATED DEMO" in captured.err
    assert "set_engine_momentum" in captured.err
    assert "simulated" in captured.err
    assert "Simulated momentum setting." in captured.out
    assert provider.closed
    assert '"tmcc_id": 60' in provider.requests[0][0]


def test_console_selection_commands():
    assert chat._selection("/engine 737").tmcc_id == 737
    assert chat._selection("/train 1").scope == "train"
    assert chat._selection("/clear") is None
    with pytest.raises(ValueError):
        chat._selection("/train 99999")
