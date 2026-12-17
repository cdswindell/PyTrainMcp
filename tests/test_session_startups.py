"""Session startup submissions disambiguate names without guessing physical state."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai import interpreter as interpreter_module
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


def roster():
    backend = DemoBackend()
    backend._rows["engine"] = [
        {
            "scope": "engine",
            "tmcc_id": address,
            "road_name": name,
            "road_number": number,
            "bt_id": bt,
            "control": "legacy",
            "speed": 0,
            "is_known": True,
            "engine_type": kind,
        }
        for address, name, number, bt, kind in [
            (37, "Amtrak SW1", "0737", "573A", "diesel switcher"),
            (737, "Amtrak SW1", "0737", "573A", "diesel switcher"),
            (16, "Amtrak Genesis", "0161", None, "diesel"),
            (41, "Amtrak E8", "0410", "5547", "diesel"),
            (88, "President Joseph R Biden", "2021", None, "diesel"),
        ]
    ]
    return backend


def control(name, address):
    return [ModelTurn(calls=(call(name, {"tmcc_id": address}),)), ModelTurn("Command queued.")]


def named_shutdown(address=737):
    return [
        ModelTurn(calls=(call("resolve_engine", {"query": "Amtrak"}),)),
        ModelTurn(calls=(call("shutdown_engine", {"tmcc_id": address}, "shutdown"),)),
        ModelTurn("Shutdown queued."),
    ]


def make_interpreter(client, provider, approve=None):
    return CommandInterpreter(
        client,
        provider,
        write=True,
        remember_control_target=True,
        approve=approve or AsyncMock(return_value=True),
    )


def test_transcript_sequence_remembers_amtrak_after_biden_shutdown():
    async def exercise():
        backend = roster()
        provider = ScriptedProvider(
            *control("start_engine", 737),
            *control("start_engine", 88),
            ModelTurn(calls=(call("set_railroad_speed", {"tmcc_id": 88, "speed": "slow"}),)),
            ModelTurn("Slow queued."),
            *control("shutdown_engine", 88),
            *named_shutdown(),
        )
        approve = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as actual:
            dispatch = AsyncMock(side_effect=actual.call_tool)
            client = SimpleNamespace(list_tools=actual.list_tools, call_tool=dispatch)
            interpreter = make_interpreter(client, provider, approve)
            await interpreter.execute("Start up my Amtrak switcher")
            await interpreter.execute("Fire up Biden")
            assert set(interpreter.session_started_targets) == {
                CommandContext("engine", 737),
                CommandContext("engine", 88),
            }
            await interpreter.execute("Accelerate to slow speed")
            await interpreter.execute("Shut her down")
            assert interpreter.last_control_target == CommandContext("engine", 88)
            assert interpreter.session_started_targets == (CommandContext("engine", 737),)
            result = await interpreter.execute("Shut down the Amtrak")
            assert interpreter.session_started_targets == ()
        assert result.status == "completed"
        resolution = next(
            event.output for event in result.executions if event.invocation.name == "resolve_engine"
        )
        assert resolution["roster_status"] == "ambiguous"
        assert resolution["selected"]["tmcc_id"] == 737
        assert resolution["resolution_source"] == "session_startup_submission"
        assert {row["tmcc_id"] for row in resolution["candidates"]} == {16, 37, 41, 737}
        shutdowns = [
            item.args[1]["tmcc_id"]
            for item in dispatch.call_args_list
            if item.args[0] == "shutdown_engine"
        ]
        assert shutdowns == [88, 737]
        assert approve.await_count == 5
        assert "Session startup submissions" in provider.requests[-1][0]
        assert "not live state or authorization" in provider.requests[-1][0]

    asyncio.run(exercise())


@pytest.mark.parametrize("started", [[], [737, 16]])
def test_zero_or_multiple_started_amtraks_stay_ambiguous(started):
    async def exercise():
        backend = roster()
        turns = [turn for address in started for turn in control("start_engine", address)]
        provider = ScriptedProvider(
            *turns, ModelTurn(calls=(call("resolve_engine", {"query": "Amtrak"}),))
        )
        approval = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = make_interpreter(client, provider, approval)
            for address in started:
                await interpreter.execute(f"Start engine {address}")
            result = await interpreter.execute("Shut down the Amtrak")
        assert result.status == "blocked"
        assert approval.await_count == len(started)
        assert all(event["action"].startswith("startup") for event in backend.events)

    asyncio.run(exercise())


@pytest.mark.parametrize("change", ["identity", "bluetooth_conflict", "second_d4"])
def test_session_context_cannot_override_changed_or_conflicting_identity(change):
    async def exercise():
        backend = roster()
        provider = ScriptedProvider(
            *control("start_engine", 737),
            *control("start_engine", 88),
            ModelTurn(calls=(call("resolve_engine", {"query": "Amtrak"}),)),
        )
        approval = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = make_interpreter(client, provider, approval)
            await interpreter.execute("Start Amtrak switcher")
            await interpreter.execute("Start Biden")
            if change == "identity":
                backend._rows["engine"][1]["record_no"] = 9
            elif change == "bluetooth_conflict":
                backend._rows["engine"][0]["road_number"] = "9999"
            else:
                backend._rows["engine"].append(dict(backend._rows["engine"][1], tmcc_id=1737))
            result = await interpreter.execute("Shut down the Amtrak")
        assert result.status == "blocked"
        assert approval.await_count == 2

    asyncio.run(exercise())


def test_wrong_current_target_cannot_replace_named_session_match():
    async def exercise():
        provider = ScriptedProvider(
            *control("start_engine", 737), *control("start_engine", 88), *named_shutdown(address=88)
        )
        approval = AsyncMock(return_value=True)
        async with Client(create_server(roster(), demo=True, write=True)) as client:
            interpreter = make_interpreter(client, provider, approval)
            await interpreter.execute("Start Amtrak switcher")
            await interpreter.execute("Start Biden")
            result = await interpreter.execute("Shut down the Amtrak")
        assert result.status == "blocked"
        assert "freshly resolved named target" in result.text
        assert approval.await_count == 2

    asyncio.run(exercise())


def test_clear_and_selection_have_distinct_session_semantics():
    async def exercise():
        provider = ScriptedProvider(*control("start_engine", 737), ModelTurn("Explicit selection."))
        async with Client(create_server(roster(), demo=True, write=True)) as client:
            interpreter = make_interpreter(client, provider)
            await interpreter.execute("Start Amtrak switcher")
            await interpreter.execute("Which engine?", context=CommandContext("engine", 88))
            assert interpreter.last_control_target is None
            assert interpreter.session_started_targets == (CommandContext("engine", 737),)
            interpreter.clear_context()
            assert interpreter.session_started_targets == ()

    asyncio.run(exercise())


def test_correlated_startup_aliases_share_one_session_identity():
    async def exercise():
        provider = ScriptedProvider(
            *control("start_engine", 37),
            *control("start_engine", 737),
            *control("shutdown_engine", 37),
        )
        async with Client(create_server(roster(), demo=True, write=True)) as client:
            interpreter = make_interpreter(client, provider)
            await interpreter.execute("Start engine 37")
            await interpreter.execute("Start engine 737")
            assert interpreter.session_started_targets == (CommandContext("engine", 737),)
            await interpreter.execute("Shut down engine 37")
            assert interpreter.session_started_targets == ()

    asyncio.run(exercise())


def test_session_receipt_limit_evicts_oldest_whole_identity(monkeypatch):
    monkeypatch.setattr(interpreter_module, "_MAX_SESSION_STARTUPS", 2)

    async def exercise():
        provider = ScriptedProvider(
            *(turn for address in (16, 41, 88) for turn in control("start_engine", address))
        )
        async with Client(create_server(roster(), demo=True, write=True)) as client:
            interpreter = make_interpreter(client, provider)
            for address in (16, 41, 88):
                await interpreter.execute(f"Start engine {address}")
            assert interpreter.session_started_targets == (
                CommandContext("engine", 41),
                CommandContext("engine", 88),
            )

    asyncio.run(exercise())


def test_denied_startup_never_enters_session_inventory():
    async def exercise():
        provider = ScriptedProvider(ModelTurn(calls=(call("start_engine", {"tmcc_id": 737}),)))
        async with Client(create_server(roster(), demo=True, write=True)) as client:
            interpreter = make_interpreter(client, provider, AsyncMock(return_value=False))
            result = await interpreter.execute("Start engine 737")
            assert result.status == "blocked"
            assert interpreter.session_started_targets == ()

    asyncio.run(exercise())
