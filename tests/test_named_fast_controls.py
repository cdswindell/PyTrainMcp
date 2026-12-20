"""Named local plans reuse fresh MCP resolution, identity checks and approval."""

import asyncio
from functools import partial
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, run
from test_session_startups import roster

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.fast_controls import local_control
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize(
    "phrase,address,action",
    [
        ("Fire up Biden", 88, "startup_delayed"),
        ("start my Amtrak switcher", 737, "startup_delayed"),
        ("Start up my Amtrak switcher silently", 737, "startup_immediate"),
        ("shut my Amtrak switcher down without dialog", 737, "shutdown_immediate"),
        ("shutdown Biden immediately", 88, "shutdown_immediate"),
        ("Reset Biden", 88, "reset"),
        ("Stop Biden", 88, "stop"),
        ("set Biden to slow speed", 88, "railroad_slow"),
        ("ring Biden's bell once", 88, "bell_ding"),
        ("turn my Amtrak switcher's bell off", 737, "bell_off"),
        ("start engine 88", 88, "startup_delayed"),
        ("start locomotive TMCC ID 737", 737, "startup_delayed"),
        ("start 2021", 88, "startup_delayed"),
    ],
)
def test_named_fast_controls_resolve_before_single_submission(phrase, address, action):
    provider = ScriptedProvider()
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(provider, phrase, demo=roster(), write=True, fast_controls=True, approve=approval)
    )
    assert result.status == "completed" and result.local_control and result.model_requests == 0
    assert not provider.requests
    assert [e.invocation.name for e in result.executions][0] == "resolve_engine"
    assert result.executions[0].output["selected"]["tmcc_id"] == address
    controls = [e for e in result.executions if not e.invocation.read_only]
    assert len(controls) == 1
    assert controls[0].output["action"] == action
    assert controls[0].invocation.arguments["tmcc_id"] == address
    assert len([e for e in result.executions if e.invocation.name == "get_component_state"]) == 2
    approval.assert_awaited_once()
    if phrase == "start 2021":
        assert result.executions[0].invocation.arguments["tmcc_id"] is None
        assert result.executions[0].invocation.arguments["query"] == "2021"


@pytest.mark.parametrize("phrase", ["start Amtrak", "Fire up nonexistent locomotive"])
def test_missing_or_ambiguous_name_does_not_fall_back_or_write(phrase):
    approval = AsyncMock(return_value=True)
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            demo=roster(),
            write=True,
            fast_controls=True,
            approve=approval,
            context=CommandContext("engine", 88),
        )
    )
    assert result.status == "blocked"
    assert result.local_control and result.model_requests == 0 and not provider.requests
    assert not backend.events
    approval.assert_not_called()
    assert "clarify" in result.text.lower()


@pytest.mark.parametrize("change", ["conflict", "unknown"])
def test_conflicting_name_is_refused_but_unknown_state_flag_does_not_hide_identity(change):
    backend = roster()
    if change == "conflict":
        backend._rows["engine"][1]["road_number"] = "9999"
    else:
        backend._rows["engine"][-1]["is_known"] = False
    approval = AsyncMock(return_value=True)
    phrase = "start Amtrak switcher" if change == "conflict" else "start Biden"
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            demo=backend,
            write=True,
            fast_controls=True,
            approve=approval,
        )
    )
    if change == "conflict":
        assert result.status == "blocked" and not backend.events
        approval.assert_not_called()
    else:
        assert result.status == "completed" and backend.events[-1]["tmcc_id"] == 88
        approval.assert_awaited_once()


def test_named_local_target_supersedes_old_selection_and_pronouns_follow_it():
    async def exercise():
        backend = roster()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                ScriptedProvider(),
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            selected = CommandContext("engine", 737)
            first = await interpreter.execute("Fire up Biden", context=selected)
            second = await interpreter.execute("shut her down silently", context=selected)
            assert first.status == second.status == "completed"
            assert first.model_requests == second.model_requests == 0
            assert interpreter.last_control_target == CommandContext("engine", 88)
        assert [(e["tmcc_id"], e["action"]) for e in backend.events] == [
            (88, "startup_delayed"),
            (88, "shutdown_immediate"),
        ]

    asyncio.run(exercise())


def test_named_local_target_uses_session_startup_narrowing():
    async def exercise():
        backend = roster()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                ScriptedProvider(),
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            assert (await interpreter.execute("start Amtrak switcher")).status == "completed"
            assert (await interpreter.execute("fire up Biden")).status == "completed"
            result = await interpreter.execute("shutdown Amtrak silently")
        assert result.status == "completed" and result.model_requests == 0
        resolution = next(
            e.output for e in result.executions if e.invocation.name == "resolve_engine"
        )
        assert resolution["resolution_source"] == "session_startup_submission"
        assert backend.events[-1]["tmcc_id"] == 737

    asyncio.run(exercise())


def test_name_metadata_edit_after_resolution_keeps_the_resolved_address():
    backend = roster()
    actual_get = backend.get_component

    async def changed(scope, address):
        backend._rows["engine"][-1]["road_name"] = "Replacement locomotive"
        return await actual_get(scope, address)

    backend.get_component = changed
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "Fire up Biden",
            demo=backend,
            write=True,
            fast_controls=True,
            approve=approval,
        )
    )
    assert result.status == "completed" and backend.events[-1]["tmcc_id"] == 88
    approval.assert_awaited_once()


def test_named_speed_increase_checks_resolved_engine_not_previous_selection(monkeypatch):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(return_value="no")
    preview = AsyncMock(
        return_value={
            "scope": "engine",
            "tmcc_id": 88,
            "requested_speed": 20,
            "current_speed": 0,
            "target_speed": 0,
        }
    )
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "set Biden to 20 steps",
            demo=roster(),
            context=CommandContext("engine", 737),
            write=True,
            fast_controls=True,
            approve=partial(chat._approve_live, read_line=reader, preview_speed=preview),
        )
    )
    assert result.status == "blocked" and not backend.events
    assert preview.call_args.args[0].arguments["tmcc_id"] == 88
    reader.assert_awaited_once()


@pytest.mark.parametrize("phrase", ["start train Passenger", "start train 1"])
def test_named_or_explicit_train_remains_in_train_scope(phrase):
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            demo=DemoBackend(),
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert backend.events[-1]["scope"] == "train" and backend.events[-1]["tmcc_id"] == 1


@pytest.mark.parametrize(
    "phrase",
    [
        "start Biden in 10 seconds",
        "do not start Biden",
        "start all Amtrak engines",
        "start Biden if stopped",
        "shutdown Amtrak except the switcher",
        "start engine 88 and 737",
        "start this train",
        "start her",
        "set Biden to 20 mph",
    ],
)
def test_named_parser_does_not_execute_compound_or_conditional_prefixes(phrase):
    assert local_control(phrase, None) is None
