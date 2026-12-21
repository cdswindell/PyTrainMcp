"""Sound/light local plans submit exact native commands without API or hardware."""

import asyncio
from functools import partial
from unittest.mock import AsyncMock

import pytest
from test_interpreter import ScriptedProvider, run
from test_session_startups import roster

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext
from pytrain_mcp.ai.fast_controls import local_control
from pytrain_mcp.catalog import list_capabilities


@pytest.mark.parametrize(
    "phrase,action,repeat",
    [
        ("Blow the horn", "horn", 1),
        ("sound her whistle", "horn", 1),
        ("honk the horn once", "horn", 1),
        ("Blow the whistle at once", "horn", 1),
        ("sound the horn at once", "horn", 1),
        ("toot the whistle twice", "horn", 2),
        ("blow the horn 3 times", "horn", 3),
        ("whistle", "horn", 1),
        ("sound the crossing horn", "grade_crossing", 1),
        ("blow the grade crossing whistle", "grade_crossing", 1),
    ],
)
def test_selected_sound_intents_use_single_submission_with_distinct_blast_schedule(
    phrase, action, repeat
):
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            fast_controls=True,
            write=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "completed" and result.model_requests == 0 and result.local_control
    assert not provider.requests
    assert len(backend.events) == repeat
    assert all(event["action"] == action for event in backend.events)
    if repeat > 1:
        assert [event["timing"].get("delay", 0) for event in backend.events] == list(range(repeat))
        assert all(event["timing"]["duration"] == 0.3 for event in backend.events)
    assert len([e for e in result.executions if not e.invocation.read_only]) == 1
    assert len([e for e in result.executions if e.invocation.name == "get_component_state"]) == 2


@pytest.mark.parametrize(
    "phrase,command",
    [
        ("turn the cab lights on", "lighting_cab_on"),
        ("turn off her cab light", "lighting_cab_off"),
        ("set cab lights to automatic", "lighting_cab_auto"),
        ("toggle the cab lights", "lighting_cab_toggle"),
        ("turn the ditch lights off", "lighting_ditch_off"),
        ("turn on the ground lights", "lighting_ground_on"),
        ("set the work light to auto", "lighting_work_auto"),
        ("turn on the locomotive marker lights", "lighting_loco_marker_on"),
        ("turn tender marker lights off", "lighting_tender_marker_off"),
        ("turn the strobe light on", "lighting_strobe_light_on"),
        ("turn the mars light on", "lighting_mars_on"),
        ("set rule 17 lights to automatic", "lighting_rule_17_auto"),
    ],
)
def test_selected_lighting_maps_only_to_exact_catalog_variants(phrase, command):
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            fast_controls=True,
            write=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "completed" and result.model_requests == 0 and not provider.requests
    assert [e["action"] for e in backend.events] == [command]
    assert command in {
        r["command"] for r in list_capabilities()["commands"] if r["family"] == "lighting"
    }


@pytest.mark.parametrize(
    "phrase,address,action",
    [
        ("Blow Biden's horn", 88, "horn"),
        ("sound my Amtrak switcher's whistle twice", 737, "horn"),
        ("sound the horn on Biden", 88, "horn"),
        ("blow the whistle for engine 737", 737, "horn"),
        ("sound the crossing whistle on Biden", 88, "grade_crossing"),
        ("turn Biden's cab lights on", 88, "lighting_cab_on"),
        ("toggle my Amtrak switcher's cab lights", 737, "lighting_cab_toggle"),
        ("turn on the ditch lights on Biden", 88, "lighting_ditch_on"),
        ("set work lights on Biden to automatic", 88, "lighting_work_auto"),
        ("turn on Biden's headlight", 88, "aux_aux2_option_one"),
        ("turn off the headlight on engine 737", 737, "aux_aux2_option_one"),
    ],
)
def test_named_sound_lighting_resolves_and_ignores_previous_selection(phrase, address, action):
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            fast_controls=True,
            write=True,
            demo=roster(),
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 16),
        )
    )
    assert result.status == "completed" and result.model_requests == 0 and not provider.requests
    assert result.executions[0].invocation.name == "resolve_engine"
    count = 2 if phrase.endswith("twice") else 1
    assert [(e["tmcc_id"], e["action"]) for e in backend.events] == [(address, action)] * count


@pytest.mark.parametrize(
    "phrase",
    [
        "do not blow the horn",
        "blow the horn and ring the bell",
        "blow Biden's horn after reset",
        "sound the whistle for 5 seconds",
        "blow the crossing horn twice",
        "blow the horn 21 times",
        "turn all lights on",
        "turn the lights on",
        "turn the marker lights on",
        "set the headlights to auto",
        "toggle ditch lights",
        "set ditch lights to auto",
        "turn cab lights on and move",
        "turn off Biden's lights except the cab",
        "blow the horn on every engine",
        "turn cab lights on if stopped",
    ],
)
def test_unsupported_sound_light_requests_defer_whole_utterance(phrase):
    assert local_control(phrase, CommandContext("engine", 60)) is None


@pytest.mark.parametrize("phrase", ["blow the horn", "turn the cab lights on"])
def test_selected_sound_light_requires_a_target(phrase):
    assert local_control(phrase, None) is None


@pytest.mark.parametrize("phrase", ["blow Amtrak's horn", "turn Amtrak's cab lights on"])
def test_ambiguous_named_sound_light_never_uses_selection_or_model(phrase):
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            fast_controls=True,
            write=True,
            demo=roster(),
            context=CommandContext("engine", 88),
            approve=approval,
        )
    )
    assert result.status == "blocked" and result.model_requests == 0 and not backend.events
    approval.assert_not_called()


@pytest.mark.parametrize("phrase", ["blow the horn", "turn the cab lights on"])
def test_confirm_all_applies_to_fast_sound_and_lighting(monkeypatch, phrase):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(return_value="no")
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            fast_controls=True,
            write=True,
            approve=partial(chat._approve_live, confirm_all=True, read_line=reader),
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "blocked" and not backend.events
    reader.assert_awaited_once()


@pytest.mark.parametrize("phrase", ["sound the crossing horn", "turn the cab lights on"])
def test_unsupported_protocol_does_not_substitute_another_command(phrase):
    backend = roster()
    backend._rows["engine"][-1]["control"] = "tmcc"
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            fast_controls=True,
            write=True,
            demo=backend,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 88),
        )
    )
    assert result.status == "error" and result.model_requests == 0 and not backend.events
    assert len([e for e in result.executions if not e.invocation.read_only]) == 1


@pytest.mark.parametrize(
    "phrase",
    [
        "turn on the headlight",
        "turn off the headlight",
        "turn the headlights on",
        "turn the headlights off",
        "set the headlight to on",
        "set the headlight to off",
        "toggle the headlight",
    ],
)
def test_headlight_on_and_off_send_one_aux2_toggle_without_model(phrase):
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            fast_controls=True,
            write=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert not provider.requests
    assert [(e["tmcc_id"], e["action"]) for e in backend.events] == [(60, "aux_aux2_option_one")]
