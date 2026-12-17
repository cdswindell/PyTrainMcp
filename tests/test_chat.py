"""Console options and demo integration using a scripted AI provider."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from test_interpreter import ScriptedProvider, call

from pytrain_mcp import chat
from pytrain_mcp.__main__ import _parse_args as parse_mcp_args
from pytrain_mcp.ai.models import AIError, ModelTurn, ToolInvocation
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
    assert asyncio.run(chat._approve_live(invocation, confirm_all=True)) is expected
    assert "blow_engine_horn" in capsys.readouterr().err


@pytest.mark.parametrize("disable_context", [False, True])
def test_demo_console_one_shot_with_trace(monkeypatch, capsys, tmp_path, disable_context):
    monkeypatch.chdir(tmp_path)

    class Provider(ScriptedProvider):
        async def check_model(self):
            self.checked = True

        async def aclose(self):
            self.closed = True

    provider = Provider(
        ModelTurn(calls=(call("set_engine_momentum", {"tmcc_id": 60, "level": 5}),)),
        ModelTurn("Simulated momentum setting."),
    )
    monkeypatch.setattr(chat, "OpenAIProvider", lambda **kwargs: provider)
    target = chat._target

    def checked_target(*args, **kwargs):
        assert provider.checked
        return target(*args, **kwargs)

    monkeypatch.setattr(chat, "_target", checked_target)
    assert (
        chat.main(
            [
                "--demo",
                "--write",
                "--trace",
                "-no-fast-controls",
                "--engine",
                "60",
                "--command",
                "Set momentum to five.",
            ]
            + (["-no-control-context"] if disable_context else [])
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "SIMULATED DEMO" in captured.err
    assert "set_engine_momentum" in captured.err
    assert ("MCP get_component_state" in captured.err) is not disable_context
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


@pytest.mark.parametrize("options", [["--demo"], ["-client"]])
def test_failed_model_check_never_opens_mcp_or_layout(monkeypatch, capsys, tmp_path, options):
    monkeypatch.chdir(tmp_path)
    provider = Mock()
    provider.check_model = AsyncMock(side_effect=AIError("Model availability check failed"))
    provider.aclose = AsyncMock()
    monkeypatch.setattr(chat, "OpenAIProvider", lambda **kwargs: provider)
    target = Mock(side_effect=AssertionError("Must not construct backend/transport"))
    client = Mock(side_effect=AssertionError("Must not connect MCP"))
    monkeypatch.setattr(chat, "_target", target)
    monkeypatch.setattr(chat, "Client", client)
    assert chat.main(options) == 1
    target.assert_not_called()
    client.assert_not_called()
    provider.check_model.assert_awaited_once()
    provider.aclose.assert_awaited_once()
    assert "availability check failed" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["/quit", "quit", "q", "Q", "  quit  "])
def test_quit_aliases_exit_without_ai_calls(monkeypatch, command):
    args = chat._parse_args(["--demo"])
    interpreter = Mock()
    interpreter.execute = AsyncMock(side_effect=AssertionError("Quit must stay local"))
    monkeypatch.setattr("builtins.input", lambda _: command)
    assert asyncio.run(chat._console(args, interpreter)) == 0
    interpreter.execute.assert_not_called()


@pytest.mark.parametrize("value", ["-1", "21", "abc"])
def test_invalid_history_options(value):
    with pytest.raises(SystemExit) as exc:
        chat._parse_args(["--history-turns", value])
    assert exc.value.code == 2


def test_console_followups_and_clear_are_wired_to_interpreter(monkeypatch):
    inputs = iter(
        [
            "What diesels?",
            "Exclude switchers",
            "/clear",
            "new topic",
            "/engine 60",
            "selected?",
            "q",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))

    async def exercise():
        provider = ScriptedProvider(
            ModelTurn("Road diesel and switcher"),
            ModelTurn("Road diesel"),
            ModelTurn("New answer"),
            ModelTurn("Selected engine"),
        )
        async with chat.Client(chat.create_server(chat.DemoBackend(), demo=True)) as client:
            args = chat._parse_args(["--demo"])
            assert args.history_turns == 6
            interpreter = chat.CommandInterpreter(
                client, provider, history_turns=args.history_turns
            )
            assert await chat._console(args, interpreter) == 0
        assert '"current_request": "Exclude switchers"' in provider.requests[1][1]
        assert "Road diesel and switcher" in provider.requests[1][1]
        assert provider.requests[2][1] == "new topic"
        assert provider.requests[3][1] == "selected?"
        assert '"tmcc_id": 60' in provider.requests[3][0]

    asyncio.run(exercise())


def test_console_shut_her_down_uses_last_target_and_shows_it(monkeypatch):
    inputs = iter(["Start engine 60", "Shut her down", "q"])
    prompts = []

    def read(prompt):
        prompts.append(prompt)
        return next(inputs)

    monkeypatch.setattr("builtins.input", read)

    async def exercise():
        provider = ScriptedProvider(
            ModelTurn(calls=(call("start_engine", {"tmcc_id": 60}),)),
            ModelTurn("Startup queued"),
            ModelTurn(calls=(call("shutdown_engine", {"tmcc_id": 60}),)),
            ModelTurn("Shutdown queued"),
        )
        approval = AsyncMock(return_value=True)
        async with chat.Client(
            chat.create_server(chat.DemoBackend(), demo=True, write=True)
        ) as client:
            interpreter = chat.CommandInterpreter(
                client, provider, write=True, approve=approval, remember_control_target=True
            )
            assert await chat._console(chat._parse_args(["-demo"]), interpreter) == 0
        assert approval.await_count == 2
        assert "[no selection]" in prompts[0]
        assert "[last engine 60]" in prompts[1]
        assert '"tmcc_id": 60' in provider.requests[1][0]

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Select the Amtrak switcher.", {"query": "Amtrak switcher", "scope": "engine"}),
        ("please choose engine 737", {"tmcc_id": 737, "scope": "engine"}),
        ("Focus on train TMCC ID 1!", {"tmcc_id": 1, "scope": "train"}),
        ("select train freight", {"query": "freight", "scope": "train"}),
        ("Reset", None),
    ],
)
def test_natural_selection_syntax(text, expected):
    assert chat._selection_request(text) == expected


@pytest.mark.parametrize("write", [True, False])
def test_select_amtrak_then_reset_uses_resolved_focus(monkeypatch, write):
    async def exercise():
        backend = chat.DemoBackend()
        row = dict(
            backend._rows["engine"][0],
            tmcc_id=737,
            road_name="Amtrak SW1",
            road_number="0737",
            engine_type="diesel switcher",
            engine_class="switcher",
        )
        backend._rows["engine"].append(row)
        provider = ScriptedProvider(
            ModelTurn(calls=(call("reset_engine", {"tmcc_id": 737}),)), ModelTurn("Reset queued.")
        )
        reader = AsyncMock(side_effect=AssertionError("Reset must not prompt"))
        monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
        prompts = []
        commands = iter(["Select the Amtrak switcher.", "Reset", "q"])

        async def read(prompt):
            prompts.append(prompt)
            return next(commands)

        async with chat.Client(chat.create_server(backend, demo=True, write=True)) as client:

            async def approve(invocation):
                return await chat._approve_live(invocation, read_line=reader)

            interpreter = chat.CommandInterpreter(
                client, provider, write=write, remember_control_target=True, approve=approve
            )
            assert (
                await chat._console(chat._parse_args(["-demo"]), interpreter, read_command=read)
                == 0
            )
        assert "[engine 737]" in prompts[1]
        assert len(provider.requests) == 1
        assert '"tmcc_id": 737' in provider.requests[0][0]
        assert bool(backend.events) is write
        reader.assert_not_called()

    asyncio.run(exercise())


def test_failed_natural_selection_clears_previous_focus(monkeypatch):
    async def exercise():
        provider = ScriptedProvider(ModelTurn("Which engine?"))
        prompts = []
        commands = iter(["select engine 60", "select nonexistent engine", "Reset", "q"])

        async def read(prompt):
            prompts.append(prompt)
            return next(commands)

        async with chat.Client(chat.create_server(chat.DemoBackend(), demo=True)) as client:
            interpreter = chat.CommandInterpreter(client, provider)
            await chat._console(chat._parse_args(["-demo"]), interpreter, read_command=read)
        assert "[engine 60]" in prompts[1]
        assert "[no selection]" in prompts[2]
        assert len(provider.requests) == 1

    asyncio.run(exercise())
