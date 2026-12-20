"""Faithful spoken speed and model names retain exact target and ambiguity checks."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, run
from test_session_startups import roster

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.fast_controls import local_control
from pytrain_mcp.identity import resolve_identity
from pytrain_mcp.model_names import canonical_model_names
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController, roster_search_request, selection_request


@pytest.mark.parametrize(
    "phrase",
    [
        "Set engine eighty-eight to speed ten",
        "set engine eight eight to speed ten steps",
        "set engine 88 to speed 10",
    ],
)
def test_spoken_speed_steps_resolve_explicit_engine_instead_of_selected_engine(phrase):
    backend = roster()
    provider = ScriptedProvider()
    approve = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            demo=backend,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 737),
            approve=approve,
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    writes = [event for event in result.executions if not event.invocation.read_only]
    assert len(writes) == 1
    assert writes[0].invocation.name == "set_engine_speed"
    assert writes[0].invocation.arguments["tmcc_id"] == 88
    assert writes[0].invocation.arguments["speed"] == 10
    assert writes[0].invocation.arguments["scope"] == "engine"
    assert all(event["tmcc_id"] == 88 for event in backend.events)
    assert not provider.requests
    approve.assert_awaited_once()


@pytest.mark.parametrize("decline", [False, True])
def test_spoken_speed_preserves_missing_state_and_approval_boundaries(decline):
    backend = roster()
    if not decline:
        backend._rows["engine"] = [row for row in backend._rows["engine"] if row["tmcc_id"] != 88]
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "Set engine eighty-eight to speed ten",
            demo=backend,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 737),
            approve=AsyncMock(return_value=not decline),
        )
    )
    assert result.status == "blocked" and not backend.events


@pytest.mark.parametrize(
    "phrase",
    [
        "do not set engine eighty-eight to speed ten",
        "how do I set engine eighty-eight to speed ten",
        "set engine eighty-eight to speed one zero",
        "set engine eighty-eight to speed ten if it is stopped",
    ],
)
def test_spoken_speed_does_not_guess_or_execute_partial_requests(phrase):
    assert local_control(phrase, CommandContext("engine", 737)) is None


@pytest.mark.parametrize("spelling", ["GP35", "GP 35", "GP thirty-five", "GP thirty five"])
def test_gp_model_name_forms_match_symmetrically_without_merging_engines(spelling):
    rows = [
        {
            "scope": "engine",
            "tmcc_id": 53,
            "road_name": "Union Pacific GP35",
            "road_number": "0753",
        },
        {
            "scope": "engine",
            "tmcc_id": 72,
            "road_name": "Union Pacific GP thirty-five",
            "road_number": "0742",
        },
    ]
    result = resolve_identity(rows, query="Union Pacific " + spelling)
    assert result["status"] == "ambiguous"
    assert result["selected"] is None
    assert {row["tmcc_id"] for row in result["candidates"]} == {53, 72}
    assert rows[0]["road_name"] == "Union Pacific GP35"
    assert rows[1]["road_number"] == "0742"


@pytest.mark.parametrize(
    "text", ["E8", "engine eight", "GP E", "GP three five", "GP thirty five hundred"]
)
def test_model_name_normalization_never_repairs_uncertain_or_unrelated_words(text):
    assert canonical_model_names(text) == text


def test_spoken_gp_selection_opens_ambiguous_roster_without_choosing_a_target():
    async def exercise():
        backend = roster()
        backend._rows["engine"].extend(
            {
                "scope": "engine",
                "tmcc_id": address,
                "road_name": "Union Pacific GP35",
                "road_number": number,
            }
            for address, number in [(53, "0753"), (72, "0742")]
        )
        browse = AsyncMock()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client, ScriptedProvider(), write=True, fast_controls=True
            )
            session = SessionController(
                interpreter, selection=CommandContext("engine", 737), request_roster_search=browse
            )
            response = await session.submit("Select my Union Pacific GP thirty-five")
            assert response.error and "53" in response.text and "72" in response.text
            assert session.state.selection is None
            browse.assert_awaited_once_with("engine", "Union Pacific GP35")
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase", ["set train one to speed ten", "set engine eighty-eight to speed zero"]
)
def test_spoken_speed_retains_explicit_scope_and_zero(phrase):
    context = CommandContext("engine", 737)
    plan = local_control(phrase, context)
    assert plan.tool == "set_engine_speed"
    if "train" in phrase:
        assert plan.resolution == {"tmcc_id": 1, "query": None, "scope": "train"}
        assert plan.args["speed"] == 10
    else:
        assert plan.resolution == {"tmcc_id": 88, "query": None, "scope": "engine"}
        assert plan.args["speed"] == 0


def test_model_numbers_remain_roster_name_evidence_not_tmcc_addresses():
    rows = [
        {"scope": "engine", "tmcc_id": 53, "road_name": "Union Pacific GP35", "road_number": "0753"}
    ]
    result = resolve_identity(rows, query="Union Pacific GP thirty-five")
    assert result["selected"]["tmcc_id"] == 53
    assert result["selected"]["road_number"] == "0753"


@pytest.mark.parametrize("spelling", ["GP35", "GP 35", "GP thirty-five"])
def test_gp_normalization_does_not_expand_to_a_different_model_number(spelling):
    rows = [{"scope": "engine", "tmcc_id": 80, "road_name": "Union Pacific GP350"}]
    assert resolve_identity(rows, query="Union Pacific " + spelling)["status"] == "missing"


@pytest.mark.parametrize("spelling", ["GP thirty-five", "GP thirty five", "GP 35"])
def test_spoken_model_filter_reaches_host_roster_as_canonical_model(spelling):
    phrase = "Union Pacific " + spelling
    assert selection_request("Select my " + phrase) == {
        "query": "Union Pacific GP35",
        "scope": "engine",
    }
    assert roster_search_request("Show my " + phrase + " engines") == {
        "query": "Union Pacific GP35",
        "scope": "engine",
    }
