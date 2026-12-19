"""Console policy is local, narrow, and subordinate to validated write permission."""

import asyncio
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.approval import requires_confirmation
from pytrain_mcp.ai.models import ModelTurn, ToolInvocation
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


def invocation(name, **args):
    return ToolInvocation(name, {"scope": "engine", "tmcc_id": 60, **args}, False, "call")


AUTOMATIC = [
    invocation("set_engine_bell", state="ding"),
    invocation("blow_engine_horn", variant="grade_crossing"),
    invocation("reset_engine"),
    invocation("start_engine"),
    invocation("shutdown_engine"),
    invocation("stop_engine"),
    invocation("set_engine_direction", direction="reverse"),
    invocation("set_engine_momentum", level="high"),
    invocation("set_train_brake", level=3),
    invocation("fire_route", scope="route", tmcc_id=2),
    invocation("set_engine_speed", speed=0),
    invocation("set_railroad_speed", speed="stop_hold"),
]


@pytest.mark.parametrize("proposed", AUTOMATIC)
def test_authorized_commands_skip_input_but_need_interactive_session(monkeypatch, proposed):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    read = AsyncMock(side_effect=AssertionError("Must not ask for confirmation"))
    assert not requires_confirmation(proposed)
    assert asyncio.run(chat._approve_live(proposed, read_line=read)) is True
    read.assert_not_called()
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: False)
    assert asyncio.run(chat._approve_live(proposed, read_line=read)) is False
    read.assert_not_called()


@pytest.mark.parametrize(
    "speed,current,pending,expected",
    [
        (20, 10, None, True),
        (10, 20, None, False),
        (20, 20, None, False),
        (20, 40, 10, True),
        (10, 40, 10, False),
        (20, 10, 40, True),
        (10, None, None, True),
        (10, True, None, True),
    ],
)
def test_speed_comparison_uses_current_and_pending_steps(speed, current, pending, expected):
    proposed = invocation("set_engine_speed", speed=speed)
    preview = {
        "scope": "engine",
        "tmcc_id": 60,
        "requested_speed": speed,
        "current_speed": current,
        "target_speed": pending,
    }
    assert requires_confirmation(proposed, preview) is expected


@pytest.mark.parametrize(
    "changes",
    [
        {"scope": "train"},
        {"tmcc_id": 88},
        {"requested_speed": 21},
        {"current_speed": -1},
        {"requested_speed": True},
    ],
)
def test_invalid_or_mismatched_preview_requires_confirmation(changes):
    preview = {"scope": "engine", "tmcc_id": 60, "requested_speed": 10, "current_speed": 40}
    preview.update(changes)
    assert requires_confirmation(invocation("set_engine_speed", speed=10), preview)


@pytest.mark.parametrize("name,speed", [("set_engine_speed", 20), ("set_railroad_speed", "slow")])
def test_speed_preview_controls_console_prompt(monkeypatch, name, speed):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    proposed = invocation(name, speed=speed)
    preview = AsyncMock(
        return_value={
            "scope": "engine",
            "tmcc_id": 60,
            "requested_speed": 20,
            "current_speed": 30,
            "target_speed": 30,
        }
    )
    reader = AsyncMock(return_value="no")
    assert asyncio.run(chat._approve_live(proposed, read_line=reader, preview_speed=preview))
    reader.assert_not_called()
    preview.return_value["current_speed"] = 10
    assert not asyncio.run(chat._approve_live(proposed, read_line=reader, preview_speed=preview))
    reader.assert_awaited_once()
    preview.side_effect = RuntimeError("unavailable")
    assert not asyncio.run(chat._approve_live(proposed, read_line=reader, preview_speed=preview))
    assert reader.await_count == 2


@pytest.mark.parametrize("proposed", [AUTOMATIC[0], AUTOMATIC[-2]])
def test_confirm_all_restores_prompt_for_bell_and_reset(monkeypatch, proposed):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(return_value="")
    assert asyncio.run(chat._approve_live(proposed, read_line=reader, confirm_all=True)) is False
    reader.assert_awaited_once()


@pytest.mark.parametrize(
    "name,args",
    [("set_engine_bell", {"state": "ding", "value": None, "timing": None}), ("reset_engine", {})],
)
def test_live_policy_submits_without_prompt_after_identity_checks(monkeypatch, name, args):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(side_effect=AssertionError("Unexpected confirmation"))

    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            ModelTurn(calls=(call(name, {"tmcc_id": 60, **args}),)), ModelTurn("Command queued.")
        )
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                remember_control_target=True,
                approve=partial(chat._approve_live, read_line=reader),
            )
            result = await interpreter.execute(
                "Ring the bell once" if name == "set_engine_bell" else "Reset",
                context=CommandContext("engine", 60),
            )
        assert result.status == "completed"
        assert result.executions[-1].invocation.name == name
        assert result.executions[-1].status == "simulated"
        assert (
            len(
                [
                    event
                    for event in result.executions
                    if event.invocation.name == "get_component_state"
                ]
            )
            == 2
        )
        assert backend.events
        reader.assert_not_called()

    asyncio.run(exercise())


def test_motion_stays_blocked_when_operator_declines(monkeypatch):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(return_value="no")

    async def exercise():
        provider = ScriptedProvider(
            ModelTurn(calls=(call("set_railroad_speed", {"tmcc_id": 60, "speed": "slow"}),))
        )
        async with Client(create_server(DemoBackend(), write=True, demo=True)) as actual:
            dispatch = AsyncMock(side_effect=actual.call_tool)
            client = SimpleNamespace(list_tools=actual.list_tools, call_tool=dispatch)
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                remember_control_target=True,
                approve=partial(chat._approve_live, read_line=reader),
            )
            result = await interpreter.execute("Set engine 60 to slow")
        assert result.status == "blocked"
        assert not any(item.args[0] == "set_railroad_speed" for item in dispatch.call_args_list)
        reader.assert_awaited_once()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "name,args", [("set_engine_bell", {"state": "ding"}), ("reset_engine", {})]
)
def test_read_only_cannot_use_automatic_policy(monkeypatch, name, args):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    approval = AsyncMock(side_effect=AssertionError("Read-only proposed must not reach approval"))

    async def exercise():
        provider = ScriptedProvider(ModelTurn(calls=(call(name, {"tmcc_id": 60, **args}),)))
        async with Client(create_server(DemoBackend(), write=True, demo=True)) as client:
            result = await CommandInterpreter(client, provider, approve=approval).execute("Command")
        assert result.status == "blocked"
        approval.assert_not_called()

    asyncio.run(exercise())


def test_automatic_sound_cannot_bypass_pronoun_target_binding(monkeypatch):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    approval = AsyncMock(side_effect=AssertionError("Wrong target must not reach policy"))

    async def exercise():
        provider = ScriptedProvider(
            ModelTurn(calls=(call("set_engine_bell", {"tmcc_id": 737, "state": "ding"}),))
        )
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await CommandInterpreter(
                client, provider, write=True, remember_control_target=True, approve=approval
            ).execute("Ring her bell", context=CommandContext("engine", 88))
        assert result.status == "blocked"
        assert not backend.events
        approval.assert_not_called()

    asyncio.run(exercise())


def test_ambiguous_reset_target_never_reaches_policy():
    async def exercise():
        backend = DemoBackend()
        backend._rows["engine"][1]["road_name"] = "Santa Fe"
        provider = ScriptedProvider(
            ModelTurn(
                calls=(
                    call("resolve_engine", {"query": "Santa Fe"}),
                    call("reset_engine", {"tmcc_id": 60}, "reset"),
                )
            )
        )
        approval = AsyncMock(side_effect=AssertionError("Ambiguous target must not reach policy"))
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await CommandInterpreter(
                client, provider, write=True, approve=approval
            ).execute("Reset Santa Fe")
        assert result.status == "blocked"
        approval.assert_not_called()
        assert not backend.events

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "name,args", [("set_engine_bell", {"state": "ding"}), ("reset_engine", {})]
)
@pytest.mark.parametrize("confirm_all", [False, True])
def test_console_wires_default_and_confirm_all_policy(monkeypatch, name, args, confirm_all):
    class Provider(ScriptedProvider):
        async def check_model(self):
            pass

        async def aclose(self):
            pass

    backend = DemoBackend()
    provider = Provider(
        ModelTurn(calls=(call(name, {"tmcc_id": 60, **args}),)), ModelTurn("Queued.")
    )
    monkeypatch.setattr(chat, "OpenAIProvider", lambda **kwargs: provider)
    monkeypatch.setattr(
        chat, "_target", lambda *args, **kwargs: create_server(backend, write=True, demo=True)
    )
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    parsed = chat._parse_args(
        [
            "-write",
            "-engine",
            "60",
            "-command",
            "Ring bell once" if name == "set_engine_bell" else "Reset",
        ]
        + (["-confirm-all"] if confirm_all else [])
    )
    parsed.model = "test-model"
    reader = AsyncMock(return_value="no")
    assert asyncio.run(chat._run(parsed, approval_reader=reader)) == (1 if confirm_all else 0)
    assert bool(backend.events) is not confirm_all
    if confirm_all:
        reader.assert_awaited_once()
    else:
        reader.assert_not_called()


@pytest.mark.parametrize("confirm_all", [False, True])
def test_voice_speed_policy_keeps_strict_override(confirm_all):
    from pytrain_mcp.ai.approval import ControlApprovalPolicy

    preview, approval = AsyncMock(), AsyncMock(return_value=False)
    policy = ControlApprovalPolicy(
        confirm_speed_increases=False,
        confirm_all=confirm_all,
        preview_speed=preview,
        request_approval=approval,
    )
    assert asyncio.run(policy(invocation("set_engine_speed", speed=50))) is (not confirm_all)
    preview.assert_not_called()
    assert approval.await_count == int(confirm_all)
