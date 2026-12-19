"""Alexa vocabulary compatibility and actual validated command semantics."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, run
from test_session import make_interpreter

from pytrain_mcp.ai import CommandContext
from pytrain_mcp.ai.alexa_grammar import number_value, recognize_alexa, vocabulary
from pytrain_mcp.ai.fast_alexa import alexa_control, alexa_navigation, alexa_read_session
from pytrain_mcp.ai.fast_controls import local_control
from pytrain_mcp.ai.models import AIError
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController

_DATA = vocabulary()
_TYPES = {kind["name"]: kind["values"] for kind in _DATA["types"]}


def render(intent, sample, overrides=None):
    values = {}
    for key, kind in intent["slots"].items():
        values[key] = (
            "12"
            if kind == "AMAZON.NUMBER"
            else "two seconds"
            if kind == "AMAZON.DURATION"
            else "example.local"
            if kind == "AMAZON.SearchQuery"
            else _TYPES[kind][0]["name"]["value"]
        )
    values.update(overrides or {})
    return sample.format(**values)


_SAMPLES = [(intent, sample) for intent in _DATA["intents"] for sample in intent["samples"]]


@pytest.mark.parametrize("intent,sample", _SAMPLES, ids=[s for _, s in _SAMPLES])
def test_every_original_alexa_sample_is_recognized_and_has_an_explicit_disposition(intent, sample):
    text = render(intent, sample)
    found = recognize_alexa(text)
    assert found is not None
    assert found.name in (intent["name"], "AmbiguousIntent")
    # Recognizing an intent must never silently discard unsupported timing or
    # administrative semantics and execute some other action.
    if alexa_navigation(text) or alexa_read_session(text):
        return
    try:
        plan = alexa_control(text)
    except AIError as exc:
        assert str(exc)
    else:
        assert plan is not None


_ALIAS_CASES = []
for _intent in _DATA["intents"]:
    for _slot, _kind in _intent["slots"].items():
        if _kind not in _TYPES:
            continue
        _sample = next((s for s in _intent["samples"] if "{" + _slot + "}" in s), None)
        if _sample is None:
            continue
        for _value in _TYPES[_kind]:
            for _word in [_value["name"]["value"], *_value["name"].get("synonyms", [])]:
                _ALIAS_CASES.append((_intent, _sample, _slot, _word, _value["id"]))


@pytest.mark.parametrize("intent,sample,slot,word,expected", _ALIAS_CASES)
def test_every_original_slot_synonym_retains_its_intended_value(
    intent, sample, slot, word, expected
):
    found = recognize_alexa(render(intent, sample, {slot: word}))
    assert found is not None
    if found.name != "AmbiguousIntent":
        assert found.name == intent["name"]
        assert found.slots[slot] == expected


@pytest.mark.parametrize(
    "phrase,tool,key,value",
    [
        ("throw switch 1 main line", "set_switch", "position", "thru"),
        ("throw 1 to siding", "set_switch", "position", "out"),
        ("trigger route 2", "fire_route", "tmcc_id", 2),
        (
            "open rear connector on engine 60",
            "control_engine_function",
            "command",
            "coupler_rear_coupler",
        ),
        ("raise volume of engine 60", "control_engine_sound", "command", "engine_sound_volume_up"),
        ("set smoke level engine 60 dense", "control_engine_effect", "command", "smoke_smoke_high"),
        ("set smoke level engine 60 wispy", "control_engine_effect", "command", "smoke_smoke_low"),
        ("change momentum engine 60 to medium high", "set_engine_momentum", "level", 5),
        ("tell engine 60 to go backwards", "set_engine_direction", "direction", "reverse"),
        ("turn off bell engine 60", "set_engine_bell", "state", "off"),
        ("toggle bell engine 60", "set_engine_bell", "state", "toggle"),
        ("ring bell engine 60 for two seconds", "set_engine_bell", "timing", {"duration": 2}),
        (
            "sound steam whistle on engine 60 for two seconds",
            "blow_engine_horn",
            "timing",
            {"duration": 2},
        ),
        ("sound crossing on engine 60", "blow_engine_horn", "variant", "grade_crossing"),
        ("start up engine 60 with no dialog", "start_engine", "sequence", "immediate"),
        ("shutdown engine 60 with dialog", "shutdown_engine", "sequence", "delayed"),
        ("set speed of engine 60 to speed 10 now", "set_engine_speed", "mode", "immediate"),
        ("speed up engine 60 to restricted with dialog", "set_railroad_speed", "dialogue", True),
        ("set speed of engine 60 to stop and hold", "set_railroad_speed", "speed", "stop_hold"),
        ("enable sequence control for engine 60", "set_sound_sequence_control", "enabled", True),
    ],
)
def test_alexa_controls_use_real_mcp_schemas_without_a_model(phrase, tool, key, value):
    provider = ScriptedProvider()
    result, _ = asyncio.run(
        run(
            provider,
            phrase,
            demo=DemoBackend(),
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed", result.text
    assert result.model_requests == 0 and not provider.requests
    writes = [e for e in result.executions if not e.invocation.read_only]
    assert len(writes) == 1 and writes[0].invocation.name == tool
    assert writes[0].invocation.arguments[key] == value


@pytest.mark.parametrize(
    "phrase",
    [
        "Alexa halt",
        "Emergency Halt",
        "Emergency Stop",
        "Emergency",
        "Halt",
        "Stop everything",
        "Stop layout",
        "Stop my layout",
        "Whoa",
    ],
)
def test_all_original_global_halt_phrases_use_only_global_halt(phrase):
    result, _ = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            demo=DemoBackend(),
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed", result.text
    writes = [e for e in result.executions if not e.invocation.read_only]
    assert [e.invocation.name for e in writes] == ["halt_layout"]
    assert result.model_requests == 0


@pytest.mark.parametrize(
    "phrase,tool",
    [
        ("what is the status of engine 60", "get_component_state"),
        ("switch 1 status", "get_component_state"),
        ("report on route 2", "get_component_state"),
        ("find the TMCC ID of engine 60", "resolve_engine"),
    ],
)
def test_alexa_queries_work_locally_in_read_only_mode(phrase, tool):
    result, backend = asyncio.run(
        run(ScriptedProvider(), phrase, demo=DemoBackend(), write=False, fast_controls=True)
    )
    assert result.status == "completed", result.text
    assert result.model_requests == 0 and not backend.events
    assert [e.invocation.name for e in result.executions] == [tool]
    assert "Selected" not in result.text
    assert '{"' not in result.text
    if tool == "resolve_engine":
        assert "Selection unchanged" in result.text
    elif "engine 60" in phrase:
        assert "Santa Fe" in result.text and "speed 0 steps" in result.text


@pytest.mark.parametrize(
    "phrase,reason",
    [
        ("ring bell engine 60 for minus two seconds", "positive whole-number"),
        ("boost engine 60 for two seconds", "held boost"),
        ("brake engine 60", "held brake"),
        ("turn on accessory 3", "ASC2"),
        ("power off track 3", "BPC2"),
        ("refuel engine 60", "held reset/refueling"),
        ("refuel engine 60 for two seconds", "held reset/refueling"),
        ("turn on bell engine 60 for two seconds", "timed variant"),
        ("sound crossing on engine 60 for two seconds", "timed variant"),
        ("toggle engine 60", "Direction toggle"),
        ("off engine 60", "multiple meanings"),
        ("throw switch", "switch ID and position"),
    ],
)
def test_unsupported_or_incomplete_alexa_requests_do_not_call_model_or_send_substitutes(
    phrase, reason
):
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            demo=DemoBackend(),
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "error" and reason in result.text
    assert not provider.requests and not backend.events


@pytest.mark.parametrize(
    "phrase",
    [
        "do not throw switch 12 out",
        "throw switch 12 out unless it is occupied",
        "start engine 60 except when moving",
        "switch 12 out\nshutdown engine 60",
        "shutdown engine 60? no",
        "don't halt",
        "never emergency stop",
        "whoa if the train moves",
    ],
)
def test_extra_conditions_negations_and_multiline_text_never_match_a_prefix(phrase):
    assert recognize_alexa(phrase) is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("twelve", 12),
        ("twenty-one", 21),
        ("one hundred and five", 105),
        ("seven thousand three hundred twenty one", 7321),
        ("twelve twelve", None),
        ("zero hundred", None),
        ("one hundred and", None),
    ],
)
def test_spoken_numbers_are_cardinals_not_concatenated_guesses(text, expected):
    assert number_value(text) == expected


def test_bare_engine_numbers_stay_road_number_queries_and_explicit_scope_is_exact():
    bare = local_control("reset 60", None)
    scoped = local_control("reset engine sixty", None)
    assert bare.resolution == {"query": "60", "tmcc_id": None, "scope": "engine"}
    assert scoped.resolution == {"query": None, "tmcc_id": 60, "scope": "engine"}


@pytest.mark.parametrize(
    "phrase,kind",
    [
        ("guide me", "help"),
        ("never mind", "help"),
        ("good bye", "quit"),
        ("my pytrain server is example.local", "error"),
        ("set protocol to secure", "error"),
        ("reset my api server", "error"),
    ],
)
def test_alexa_navigation_and_configuration_do_not_reach_a_model_or_layout(phrase, kind):
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider()
        async with Client(create_server(backend, write=True)) as client:
            interpreter = make_interpreter(client, approve=AsyncMock(return_value=True))
            interpreter.provider = provider
            session = SessionController(interpreter, selection=CommandContext("engine", 60))
            response = await session.submit(phrase)
            assert response.kind == kind
            if kind == "quit":
                assert (await session.submit(phrase, navigation=False)).kind == "help"
            assert not provider.requests and not backend.events

    asyncio.run(exercise())


def test_alexa_compounds_preflight_and_preserve_read_only_and_approval_checks():
    phrase = "start engine 60 with no dialog and open rear connector on engine 60"
    for write, approval in ((True, True), (True, False), (False, True)):
        result, backend = asyncio.run(
            run(
                ScriptedProvider(),
                phrase,
                demo=DemoBackend(),
                write=write,
                fast_controls=True,
                approve=AsyncMock(return_value=approval),
            )
        )
        if write and approval:
            assert result.status == "completed" and len(backend.events) == 2
            assert result.model_requests == 0
        else:
            assert result.status != "completed" and not backend.events


def test_documented_spoken_number_examples_are_recognized():
    examples = (
        "Throw switch twelve to main line",
        "Throw twelve to siding",
        "Trigger route two",
        "Open rear connector on engine sixty",
        "Set smoke level engine sixty dense",
        "Change momentum engine sixty to medium high",
        "Tell engine sixty to go backwards",
        "Start up engine sixty with no dialog",
        "Sound steam whistle on engine sixty for two seconds",
        "Get the status of switch twelve",
    )
    for example in examples:
        found = recognize_alexa(example)
        assert found is not None and found.name != "AmbiguousIntent", example


@pytest.mark.parametrize(
    "spoken,value",
    [
        ("twelve", 12),
        ("sixty", 60),
        ("one hundred ninety nine", 199),
    ],
)
def test_spoken_numeric_speed_and_dialog_slots_are_separate(spoken, value):
    found = recognize_alexa(f"set speed of engine sixty to {spoken} with no dialog")
    assert found.name == "SpeedIntent"
    assert found.slots == {"engine": "60", "scope": "0", "speed": str(value), "dialog": "0"}


def test_spoken_out_of_range_speed_never_becomes_a_named_speed_enum():
    assert recognize_alexa("set speed of engine sixty to two hundred") is None
