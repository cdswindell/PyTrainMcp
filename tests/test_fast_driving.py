"""Absolute driving controls retain identity, protocol and approval checks."""

import asyncio
from functools import partial
from unittest.mock import AsyncMock

import pytest
from test_interpreter import ScriptedProvider, run
from test_session_startups import roster

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext
from pytrain_mcp.ai.fast_controls import local_control


@pytest.mark.parametrize(
    "phrase,tool,key,value",
    [
        ("Forward", "set_engine_direction", "direction", "forward"),
        ("set direction to reverse", "set_engine_direction", "direction", "reverse"),
        ("put her in reverse", "set_engine_direction", "direction", "reverse"),
        ("set her to backward", "set_engine_direction", "direction", "reverse"),
        ("set momentum to low", "set_engine_momentum", "level", "low"),
        ("set her momentum to medium", "set_engine_momentum", "level", "medium"),
        ("momentum high", "set_engine_momentum", "level", "high"),
        ("set momentum to off", "set_engine_momentum", "level", "off"),
        ("set momentum to six", "set_engine_momentum", "level", 6),
        ("set momentum to 7", "set_engine_momentum", "level", 7),
        ("set train brake to 3", "set_train_brake", "level", 3),
        ("set her brakes to two", "set_train_brake", "level", 2),
        ("release the brakes", "set_train_brake", "level", 0),
        ("set brake to off", "set_train_brake", "level", 0),
        ("apply full train brake", "set_train_brake", "level", 7),
    ],
)
def test_selected_driving_is_one_validated_control_without_model(phrase, tool, key, value):
    provider = ScriptedProvider()
    result, _ = asyncio.run(
        run(
            provider,
            phrase,
            fast_controls=True,
            write=True,
            context=CommandContext("engine", 60),
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and result.local_control and result.model_requests == 0
    assert not provider.requests
    writes = [e for e in result.executions if not e.invocation.read_only]
    assert len(writes) == 1 and writes[0].invocation.name == tool
    assert writes[0].invocation.arguments[key] == value
    assert writes[0].invocation.arguments["tmcc_id"] == 60
    assert len([e for e in result.executions if e.invocation.name == "get_component_state"]) == 2


@pytest.mark.parametrize(
    "phrase,tool,value",
    [
        ("reverse my Biden engine", "set_engine_direction", "reverse"),
        ("set Biden's direction to forward", "set_engine_direction", "forward"),
        ("set my Amtrak switcher to reverse", "set_engine_direction", "reverse"),
        ("set Biden's momentum to high", "set_engine_momentum", "high"),
        ("set momentum on Biden to four", "set_engine_momentum", 4),
        ("set Biden's train brake to full", "set_train_brake", 7),
        ("release my Amtrak switcher's brakes", "set_train_brake", 0),
    ],
)
def test_named_driving_resolves_fresh_target_and_retains_single_write(phrase, tool, value):
    result, _ = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            fast_controls=True,
            write=True,
            demo=roster(),
            context=CommandContext("engine", 16),
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert result.executions[0].invocation.name == "resolve_engine"
    writes = [e for e in result.executions if not e.invocation.read_only]
    assert len(writes) == 1 and writes[0].invocation.name == tool
    assert writes[0].invocation.arguments["tmcc_id"] == (737 if "amtrak" in phrase.lower() else 88)
    assert (
        writes[0].invocation.arguments["direction" if tool == "set_engine_direction" else "level"]
        == value
    )


@pytest.mark.parametrize("speed", [None, 0, 40])
def test_direction_relies_on_native_stopping_without_extra_stop_or_speed(speed):
    backend = roster()
    backend._rows["engine"][-1]["speed"] = speed
    result, _ = asyncio.run(
        run(
            ScriptedProvider(),
            "reverse Biden",
            fast_controls=True,
            write=True,
            demo=backend,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed"
    assert [e.invocation.name for e in result.executions if not e.invocation.read_only] == [
        "set_engine_direction"
    ]


@pytest.mark.parametrize("protocol", ["legacy", "tmcc", "cab-1"])
@pytest.mark.parametrize("speed", [None, 0, 40])
def test_real_direction_encoding_does_not_require_a_speed_snapshot(protocol, speed):
    pytest.importorskip("pytrain")
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

    from pytrain_mcp.controls import build_request

    enum = TMCC2EngineCommandEnum if protocol == "legacy" else TMCC1EngineCommandEnum
    for scope in ("engine", "train"):
        for action, member in (("forward", "FORWARD_DIRECTION"), ("reverse", "REVERSE_DIRECTION")):
            request = build_request(scope, 4, action, 0, {"control": protocol, "speed": speed})
            assert request.command == enum[member]
            assert request.as_bytes


@pytest.mark.parametrize(
    "phrase",
    [
        "apply brakes",
        "set train brake to 8",
        "set momentum to 8",
        "set brake to -1",
        "increase momentum",
        "reduce braking a little",
        "reverse and start moving",
        "go forward",
        "change direction",
        "reverse Biden if stopped",
        "set momentum to high in 10 seconds",
        "release all brakes",
    ],
)
def test_underspecified_relative_and_compound_driving_defers_whole_request(phrase):
    assert local_control(phrase, CommandContext("engine", 60)) is None


@pytest.mark.parametrize("phrase", ["set momentum to 3", "set train brake to 2"])
def test_legacy_only_levels_are_not_replaced_on_tmcc(phrase):
    backend = roster()
    backend._rows["engine"][-1]["control"] = "tmcc"
    result, _ = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            fast_controls=True,
            write=True,
            demo=backend,
            context=CommandContext("engine", 88),
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "error" and result.model_requests == 0
    assert len([e for e in result.executions if not e.invocation.read_only]) == 1


@pytest.mark.parametrize("phrase", ["reverse", "set momentum to high", "release brakes"])
def test_confirm_all_still_blocks_unapproved_driving(monkeypatch, phrase):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(return_value="no")
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            fast_controls=True,
            write=True,
            context=CommandContext("engine", 60),
            approve=partial(chat._approve_live, read_line=reader, confirm_all=True),
        )
    )
    assert result.status == "blocked" and not backend.events
    reader.assert_awaited_once()


@pytest.mark.parametrize(
    "phrase,address,scope",
    [
        ("Fire up my Biden engine", 88, "engine"),
        ("start my Amtrak switcher locomotive", 737, "engine"),
        ("start the Biden locomotive", 88, "engine"),
    ],
)
def test_generic_trailing_component_labels_are_not_roster_name_tokens(phrase, address, scope):
    result, _ = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            fast_controls=True,
            write=True,
            demo=roster(),
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    resolution = result.executions[0]
    assert resolution.invocation.arguments["scope"] == scope
    assert resolution.output["selected"]["tmcc_id"] == address
    assert not resolution.invocation.arguments["query"].endswith((" engine", " locomotive"))


def test_conflicting_target_scope_labels_are_not_guessed():
    assert local_control("start train Biden engine", None) is None
