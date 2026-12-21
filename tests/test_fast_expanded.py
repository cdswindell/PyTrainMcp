"""Preflight, native semantics and fail-closed compound control coverage."""

import asyncio
from functools import partial
from unittest.mock import AsyncMock, Mock, patch

import pytest
from test_interpreter import ScriptedProvider, run
from test_session_startups import roster

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext
from pytrain_mcp.ai.fast_controls import local_control


def layout():
    backend = roster()
    for row in backend._rows["engine"]:
        row["labor"] = 12
    return backend


@pytest.mark.parametrize(
    "phrase,command",
    [
        ("open the front coupler", "coupler_front_coupler"),
        ("fire Biden's rear coupler", "coupler_rear_coupler"),
        ("release my Amtrak switcher's front coupler", "coupler_front_coupler"),
        ("set smoke to high", "smoke_smoke_high"),
        ("turn Biden's smoke off", "smoke_smoke_off"),
        ("set smoke on Biden to medium", "smoke_smoke_medium"),
        ("rpm up", "engine_sound_rpm_up"),
        ("rpm down", "engine_sound_rpm_down"),
        ("increase Biden's rpm", "engine_sound_rpm_up"),
        ("labor up", "engine_sound_labor_up"),
        ("effects up", "engine_sound_labor_up"),
        ("turn her effects down", "engine_sound_labor_down"),
        ("lower Biden's labor", "engine_sound_labor_down"),
        ("volume up", "engine_sound_volume_up"),
        ("volume down", "engine_sound_volume_down"),
        ("turn up the overall volume", "engine_sound_volume_up"),
        ("turn down master volume on Biden", "engine_sound_volume_down"),
        ("louder", "engine_sound_volume_up"),
        ("quieter", "engine_sound_volume_down"),
        ("make Biden louder", "engine_sound_volume_up"),
        ("make my Amtrak switcher quieter", "engine_sound_volume_down"),
    ],
)
def test_single_auxiliary_commands_use_native_catalog_and_no_throttle(phrase, command):
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            demo=layout(),
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 88),
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and result.model_requests == 0 and not provider.requests
    writes = [e for e in result.executions if not e.invocation.read_only]
    assert len(writes) == 1 and writes[0].invocation.arguments["command"] == command
    assert not any(e.invocation.name in ("set_engine_speed", "set_railroad_speed") for e in writes)
    assert backend.events[-1]["action"] == command


@pytest.mark.parametrize(
    "phrase,tool,scope,address,action",
    [
        ("throw switch 1 out", "set_switch", "switch", 1, "out"),
        ("set turnout 1 to straight", "set_switch", "switch", 1, "thru"),
        ("switch 1 through", "set_switch", "switch", 1, "thru"),
        ("activate route 2", "fire_route", "route", 2, "fire"),
        ("fire route 2", "fire_route", "route", 2, "fire"),
    ],
)
def test_explicit_switch_and_route_ids_have_preflight_and_fresh_identity(
    phrase, tool, scope, address, action
):
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            demo=layout(),
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert len([e for e in result.executions if e.invocation.name == "get_component_state"]) == 3
    write = result.executions[-1]
    assert write.invocation.name == tool and write.output["scope"] == scope
    assert write.output["tmcc_id"] == address and write.output["action"] == action


@pytest.mark.parametrize(
    "text,tools,addresses",
    [
        ("start Biden then ring the bell once", ["start_engine", "set_engine_bell"], [88, 88]),
        ("start Biden, then ring the bell once", ["start_engine", "set_engine_bell"], [88, 88]),
        ("start Biden and set smoke to low", ["start_engine", "control_engine_effect"], [88, 88]),
        (
            "open Biden's front coupler then make him quieter",
            ["control_engine_function", "control_engine_sound"],
            [88, 88],
        ),
        ("set switch 1 out then activate route 2", ["set_switch", "fire_route"], [1, 2]),
        ("set switch 1 out then start Biden", ["set_switch", "start_engine"], [1, 88]),
        (
            "start Biden then ring the bell once and set smoke to high",
            ["start_engine", "set_engine_bell", "control_engine_effect"],
            [88, 88, 88],
        ),
        ("start Biden and start my Amtrak switcher", ["start_engine", "start_engine"], [88, 737]),
    ],
)
def test_compound_preflights_all_targets_then_submits_in_order(text, tools, addresses):
    provider = ScriptedProvider()
    result, _ = asyncio.run(
        run(
            provider,
            text,
            demo=layout(),
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 16),
            approve=AsyncMock(return_value=True),
            max_tool_calls=16,
        )
    )
    assert result.status == "completed" and result.model_requests == 0 and not provider.requests
    writes = [e for e in result.executions if not e.invocation.read_only]
    assert [e.invocation.name for e in writes] == tools
    assert [e.invocation.arguments["tmcc_id"] for e in writes] == addresses
    first_write = next(i for i, e in enumerate(result.executions) if not e.invocation.read_only)
    preflights = [
        e
        for e in result.executions[:first_write]
        if e.invocation.name == "resolve_engine"
        or e.invocation.call_id.startswith("local-preflight-")
    ]
    assert len(preflights) == len(tools)


@pytest.mark.parametrize(
    "text",
    [
        "start Biden then start Amtrak",
        "start Biden then activate route 99",
        "start Biden then switch 0 out",
    ],
)
def test_bad_later_target_or_schema_prevents_all_writes(text):
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            text,
            demo=layout(),
            write=True,
            fast_controls=True,
            approve=approval,
            max_tool_calls=16,
        )
    )
    assert result.status != "completed" and not backend.events
    approval.assert_not_called()


@pytest.mark.parametrize(
    "text",
    [
        "start Biden then tell me a joke",
        "start Biden if stopped then ring the bell once",
        "start Biden then ring the bell once after startup completes",
        "set switch 1 out then reverse it",
        "set yard lead straight",
        "throw switch 1",
        "activate route westbound if the engine is stopped",
        "open all couplers",
        "turn smoke high and low",
        "start Biden and ring the bell once and stop and reset",
    ],
)
def test_unrecognized_or_ambiguous_compound_never_runs_a_prefix(text):
    assert local_control(text, CommandContext("engine", 88)) is None


def test_duplicate_compound_write_still_blocks_entire_batch():
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "ring the bell once and ring the bell once",
            demo=layout(),
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 88),
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "blocked" and not backend.events


def test_declined_later_speed_increase_leaves_earlier_submission_but_stops_next(monkeypatch):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    backend = layout()
    actual = backend.execute

    async def submitted(*args, **kwargs):
        data = await actual(*args, **kwargs)
        return {**data, "status": "submitted"}

    backend.execute = submitted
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
            "start Biden then set her to 20 steps and ring the bell once",
            demo=backend,
            write=True,
            fast_controls=True,
            max_tool_calls=16,
            approve=partial(chat._approve_live, read_line=reader, preview_speed=preview),
        )
    )
    assert result.status == "blocked" and len(backend.events) == 1
    assert backend.events[0]["action"].startswith("startup_")
    assert "Earlier submitted commands may still execute" in result.text
    reader.assert_awaited_once()


def test_compound_budget_is_checked_before_first_write():
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "start Biden then ring the bell once",
            demo=layout(),
            write=True,
            fast_controls=True,
            max_tool_calls=6,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "limit" and not backend.events


def test_switch_metadata_change_during_approval_preserves_the_explicit_address():
    backend = layout()

    async def approve(_):
        backend._rows["switch"][0]["road_name"] = "Replacement turnout"
        return True

    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "switch 1 out",
            demo=backend,
            write=True,
            fast_controls=True,
            approve=approve,
        )
    )
    assert result.status == "completed"
    assert result.executions[-1].invocation.arguments == {"tmcc_id": 1, "position": "out"}


def test_engine_metadata_change_between_compound_preflights_preserves_target_ids():
    backend = layout()
    original = backend.list_components
    calls = 0

    async def changing(scope):
        nonlocal calls
        if scope == "engine":
            calls += 1
            if calls == 2:
                backend._rows["engine"][-1]["road_name"] = "Replacement engine"
        return await original(scope)

    backend.list_components = changing
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "start Biden then ring the bell once",
            demo=backend,
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed"
    assert [e["tmcc_id"] for e in backend.events] == [88, 88]


@pytest.mark.parametrize(
    "state,protocol,expected",
    [
        ("on", "tmcc", "smoke_engine_smoke_on"),
        ("off", "tmcc", "smoke_engine_smoke_off"),
        ("off", "legacy", "smoke_smoke_off"),
        ("high", "legacy", "smoke_smoke_high"),
        ("hi", "legacy", "smoke_smoke_high"),
        ("on", "legacy", "smoke_smoke_medium"),
        ("low", "legacy", "smoke_smoke_low"),
        ("medium", "legacy", "smoke_smoke_medium"),
        ("low", "tmcc", "smoke_engine_smoke_on"),
        ("medium", "tmcc", "smoke_engine_smoke_on"),
        ("high", "tmcc", "smoke_engine_smoke_on"),
        ("hi", "tmcc", "smoke_engine_smoke_on"),
        ("on", "cab-1", "smoke_engine_smoke_on"),
        ("off", "cab-1", "smoke_engine_smoke_off"),
        ("low", "cab-1", "smoke_engine_smoke_on"),
        ("medium", "cab-1", "smoke_engine_smoke_on"),
        ("high", "cab-1", "smoke_engine_smoke_on"),
    ],
)
def test_smoke_selection_maps_requested_levels_using_reported_protocol(state, protocol, expected):
    backend = layout()
    backend._rows["engine"][-1]["control"] = protocol
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            f"turn smoke {state}",
            demo=backend,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 88),
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and backend.events[-1]["action"] == expected


@pytest.mark.parametrize("labor,protocol", [(None, "legacy"), (32, "legacy"), (12, "tmcc")])
def test_labor_adjustment_rejects_unknown_levels_and_unsupported_protocol(labor, protocol):
    backend = layout()
    backend._rows["engine"][-1].update(labor=labor, control=protocol)
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "effects up",
            demo=backend,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 88),
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status != "completed" and not backend.events


def test_broadcast_shutdown_is_local_without_roster_queries():
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "shutdown all engines",
            demo=layout(),
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert [event.invocation.name for event in result.executions] == ["shutdown_all_engines"]
    assert backend.events[0]["operation"] == "shutdown"


def test_initialization_errors_identify_stage_without_exception_payload():
    class Broken(ScriptedProvider):
        def session(self, *args):
            raise RuntimeError("private secret payload")

    result, _ = asyncio.run(run(Broken(), "what engines are present?"))
    assert result.status == "error" and "initialize the AI session (RuntimeError)" in result.text
    assert "private" not in result.text and "secret" not in result.text


def test_native_rpm_volume_aliases_and_labor_sequences_use_correct_commands():
    pytest.importorskip("pytrain")
    from pytrain.db.component_state_store import ComponentStateStore
    from pytrain.db.engine_state import EngineState
    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.constants import CommandScope
    from pytrain.protocol.sequence.sequence_constants import SequenceCommandEnum
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

    from pytrain_mcp.controls import build_request

    for protocol, enum in (("legacy", TMCC2EngineCommandEnum), ("tmcc", TMCC1EngineCommandEnum)):
        for family in ("rpm", "volume"):
            for direction in ("up", "down"):
                req = build_request(
                    "engine", 4, f"engine_sound_{family}_{direction}", 0, {"control": protocol}
                )
                expected = CommandReq.build(enum[f"{family}_{direction}".upper()], 4)
                assert req.as_bytes == expected.as_bytes
    for value, direction, expected in [
        (31, "up", 31),
        (0, "down", 0),
        (12, "up", 13),
        (12, "down", 11),
    ]:
        state = Mock(spec=EngineState, labor=value)
        with patch.object(ComponentStateStore, "get_state", return_value=state):
            req = build_request(
                "train",
                4,
                "engine_sound_labor_" + direction,
                0,
                {"control": "legacy", "labor": value},
            )
            assert req.command == SequenceCommandEnum["LABOR_EFFECT_" + direction.upper()]
            assert req.scope == CommandScope.TRAIN
            req._on_before_send()
            assert req.requests[0].request.data == expected


@pytest.mark.parametrize(
    "scope,phrase", [("switch", "switch 1 out"), ("route", "activate route 2")]
)
def test_layout_identity_reads_keep_response_size_limit(scope, phrase):
    from types import SimpleNamespace

    async def exercise():
        backend = layout()
        calls = 0
        async with chat.Client(chat.create_server(backend, write=True, demo=True)) as actual:

            async def dispatch(name, args):
                nonlocal calls
                result = await actual.call_tool(name, args)
                if name == "get_component_state" and args.get("scope") == scope:
                    calls += 1
                    if calls == 2:
                        result.structured_content["component"]["road_name"] = "x" * 750001
                return result

            client = SimpleNamespace(list_tools=actual.list_tools, call_tool=dispatch)
            result = await chat.CommandInterpreter(
                client,
                ScriptedProvider(),
                write=True,
                fast_controls=True,
                approve=AsyncMock(return_value=True),
            ).execute(phrase)
        assert result.status == "blocked" and not backend.events
        assert "response limit" in result.text

    asyncio.run(exercise())


def test_unknown_smoke_protocol_blocks_an_entire_compound_before_approval():
    backend = layout()
    backend._rows["engine"][-1]["control"] = None
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "Start Biden then set smoke on",
            demo=backend,
            write=True,
            fast_controls=True,
            approve=approval,
            max_tool_calls=16,
        )
    )
    assert result.status != "completed" and not backend.events
    approval.assert_not_called()
