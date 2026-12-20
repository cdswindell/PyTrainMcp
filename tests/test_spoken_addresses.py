"""Spoken address fidelity through complete parsing and inert command dispatch."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, run
from test_session_startups import roster

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.alexa_grammar import address_value, number_value
from pytrain_mcp.ai.fast_controls import local_control
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController, selection_request

_DIGITS = "zero one two three four five six seven eight nine".split()


def test_every_address_accepts_its_spoken_digits_with_leading_zeros():
    for address in range(1, 10000):
        for spelling in (str(address), f"{address:04}"):
            words = " ".join(_DIGITS[int(digit)] for digit in spelling)
            assert address_value(words) == address, words
    for digit, word in enumerate(_DIGITS):
        assert address_value(word) == digit
    # Duration and speed cardinal parsing retains its original semantics.
    assert number_value("eight eight") is None


@pytest.mark.parametrize(
    "words,address",
    [
        ("one", 1),
        ("eighty-eight", 88),
        ("eight eight", 88),
        ("8-8", 88),
        ("8 8", 88),
        ("eight 8", 88),
        ("8 eight", 88),
        ("6,039", 6039),
        ("9,999", 9999),
        ("zero zero eight eight", 88),
        ("one hundred and five", 105),
        ("nine hundred ninety-nine", 999),
        ("one thousand", 1000),
        ("one thousand and one", 1001),
        ("seven thousand three hundred twenty-one", 7321),
        ("nine thousand nine hundred ninety-nine", 9999),
    ],
)
def test_explicit_engine_and_train_selection_preserves_spoken_addresses(words, address):
    assert address_value(words) == address
    for scope in ("engine", "train"):
        assert selection_request(f"Select my {scope} {words}.") == {
            "scope": scope,
            "tmcc_id": address,
        }


@pytest.mark.parametrize("words", ["E", "ee", "eat", "eight E"])
def test_uncertain_letters_do_not_become_numeric_addresses(words):
    assert address_value(words) is None
    selection = selection_request(f"Select engine {words}")
    assert "tmcc_id" not in selection


@pytest.mark.parametrize(
    "words",
    [
        "twelve twelve",
        "one two hundred",
        "one hundred and",
        "ten thousand",
        "10000",
        "one two three four five",
        "minus one",
        "-1",
        "-eight",
        "-8",
        "88 8",
        "8,8",
        "1,00",
        "10,000",
    ],
)
def test_malformed_numeric_selection_is_rejected_without_a_name_query(words):
    assert address_value(words) is None
    with pytest.raises(ValueError):
        selection_request(f"Select engine {words}")


@pytest.mark.parametrize(
    "phrase,action",
    [
        ("Start up engine eight eight", "startup_delayed"),
        ("Start up engine 8-8", "startup_delayed"),
        ("Start-up engine 8-8", "startup_delayed"),
        ("Shut down engine eighty-eight silently", "shutdown_immediate"),
        ("Shut down engine eight eight silently", "shutdown_immediate"),
        ("Start up engine zero zero eight eight", "startup_delayed"),
    ],
)
def test_spoken_id_overrides_old_selection_only_after_exact_resolution(phrase, action):
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            demo=roster(),
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 737),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert not provider.requests
    assert len(backend.events) == 1
    assert backend.events[0]["scope"] == "engine"
    assert backend.events[0]["tmcc_id"] == 88
    assert backend.events[0]["action"] == action


@pytest.mark.parametrize(
    "phrase",
    [
        "Turn aux one on accessory three",
        "Turn aux 1 on accessory three",
        "Accessory three turn aux one on",
        "Accessory 3 turn aux one on",
    ],
)
def test_spoken_accessory_channel_and_address_dispatch_the_exact_requested_auxiliary(phrase):
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 737),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    writes = [event for event in result.executions if not event.invocation.read_only]
    assert len(writes) == 1
    assert writes[0].invocation.name == "control_accessory"
    assert writes[0].invocation.arguments == {"tmcc_id": 3, "command": "aux1_on"}
    assert writes[0].status == "simulated"


@pytest.mark.parametrize("boundary", ["readonly", "declined", "missing"])
def test_spoken_number_never_bypasses_control_boundaries(boundary):
    backend = roster()
    if boundary == "missing":
        backend._rows["engine"] = [r for r in backend._rows["engine"] if r["tmcc_id"] != 88]
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "Start up engine eight eight",
            demo=backend,
            write=boundary != "readonly",
            fast_controls=True,
            approve=AsyncMock(return_value=boundary != "declined"),
            context=CommandContext("engine", 737),
        )
    )
    assert result.status != "completed"
    assert not backend.events


@pytest.mark.parametrize(
    "phrase",
    [
        "Do not start engine eight eight",
        "Start engine eight eight if it is stopped",
        "Start engine eight eight unless the switch is out",
        "Start engine train eight eight",
    ],
)
def test_number_recognition_does_not_consume_negations_conditions_or_mixed_scopes(phrase):
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            phrase,
            demo=roster(),
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 737),
        )
    )
    assert result.status != "completed"
    assert not backend.events


def test_unscoped_road_number_remains_a_query():
    plan = local_control("Start 2021", None)
    assert plan.resolution == {"query": "2021", "tmcc_id": None, "scope": "engine"}


def _cardinal_spelling(address, use_and):
    """Generate conventional English from numeric groups, independently of parsing."""
    small = (
        _DIGITS
        + "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
    tens = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
    if address < 20:
        return small[address]
    if address < 100:
        whole, remainder = divmod(address, 10)
        return tens[whole] + ("-" + small[remainder] if remainder else "")
    if address < 1000:
        whole, remainder = divmod(address, 100)
        head = small[whole] + " hundred"
    else:
        whole, remainder = divmod(address, 1000)
        head = small[whole] + " thousand"
    if not remainder:
        return head
    joiner = " and " if use_and and remainder < 100 else " "
    return head + joiner + _cardinal_spelling(remainder, use_and)


def test_every_address_accepts_cardinal_english_with_and_without_and():
    for address in range(1, 10000):
        for use_and in (False, True):
            words = _cardinal_spelling(address, use_and)
            assert address_value(words) == address, words


def test_one_thousand_and_one_is_one_address_not_two_compound_clauses():
    backend = roster()
    backend._rows["engine"].append(dict(backend._rows["engine"][-1], tmcc_id=1001))
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "Start engine one thousand and one silently",
            demo=backend,
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 737),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert len(backend.events) == 1
    assert backend.events[0]["tmcc_id"] == 1001
    assert backend.events[0]["action"] == "startup_immediate"


@pytest.mark.parametrize("command", ["Start engine 10000", "Start engine ten thousand"])
def test_out_of_range_scoped_address_never_matches_another_engines_road_number(command):
    backend = roster()
    backend._rows["engine"][-1]["road_number"] = "10000"
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            command,
            demo=backend,
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 737),
        )
    )
    assert result.status != "completed"
    assert not backend.events
    assert not any(event.invocation.name == "resolve_engine" for event in result.executions)


def test_out_of_range_selection_never_resolves_another_engines_road_number():
    async def exercise():
        backend = roster()
        backend._rows["engine"][-1]["road_number"] = "10000"
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client, ScriptedProvider(), write=True, fast_controls=True
            )
            session = SessionController(interpreter, selection=CommandContext("engine", 737))
            response = await session.submit("Select engine 10000")
            assert response.error
            assert session.state.selection is None
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("text", ["8.8", "E.E.", "E8", "eight eighty eight"])
def test_non_digit_labels_decimals_and_mixed_cardinals_are_not_concatenated(text):
    assert address_value(text) is None


def test_grouped_digits_keep_the_exact_address_in_actual_submission():
    backend = roster()
    backend._rows["engine"].append(dict(backend._rows["engine"][-1], tmcc_id=6039))
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "Start engine 6,039",
            demo=backend,
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 737),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert len(backend.events) == 1
    assert backend.events[0]["tmcc_id"] == 6039
