"""Whole-word name spacing is normalized without guessing spellings or numbers."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.identity import resolve_identity
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController


def row(address=43, name="Rio Grande Snow Plow", scope="engine"):
    return {
        "scope": scope,
        "tmcc_id": address,
        "road_name": name,
        "road_number": "0443",
        "control": "tmcc",
        "speed": 0,
    }


@pytest.mark.parametrize(
    "query,name,matched",
    [
        ("snowplow", "Rio Grande Snow Plow", "Snow Plow"),
        ("snow plow", "Rio Grande Snowplow", "Snowplow"),
        ("snow-plow", "Rio Grande Snowplow", "Snowplow"),
        ("snowplow", "Rio Grande Snow-Plow", "Snow-Plow"),
        ("bluebird", "Custom Blue Bird", "Blue Bird"),
        ("riograndesnowplow", "Rio Grande Snow Plow", "Rio Grande Snow Plow"),
    ],
)
def test_name_compounds_resolve_from_whole_roster_words(query, name, matched):
    result = resolve_identity([row(name=name)], query=query)
    assert result["status"] == "unique"
    assert result["selected"]["tmcc_id"] == 43
    assert result["matched_query"] == matched
    assert result["match_mode"] == "compound_spacing"


def test_literal_roster_spelling_has_priority_over_compound_fallback():
    rows = [row(43, "Snowplow"), row(44, "Snow Plow")]
    assert resolve_identity(rows, query="snowplow")["selected"]["tmcc_id"] == 43
    assert resolve_identity(rows, query="snow plow")["selected"]["tmcc_id"] == 44


def test_compound_matches_keep_distinct_identities_ambiguous():
    result = resolve_identity([row(), row(44, "Other Snow Plow")], query="snowplow")
    assert result["status"] == "ambiguous" and result["selected"] is None
    assert {candidate["tmcc_id"] for candidate in result["candidates"]} == {43, 44}


@pytest.mark.parametrize(
    "query,name",
    [
        ("snowplow", "Snow Plowman"),
        ("snowblower", "Snow Plow"),
        ("snow/plow", "Snow Plow"),
        ("do not snowplow", "Snow Plow"),
        ("snow and plow", "Snow Plow"),
        ("AB1 2", "AB12"),
        ("12 34", "1234"),
    ],
)
def test_compound_fallback_preserves_boundaries_spelling_and_numbers(query, name):
    result = resolve_identity([row(name=name)], query=query)
    assert result["status"] == "missing" and not result["candidates"]


def test_plural_compound_only_offers_roster_choices():
    result = resolve_identity([row()], query="snowplows")
    assert result["status"] == "missing" and result["selected"] is None
    assert result["matched_query"] == "Snow Plow"
    assert result["match_mode"] == "plural_roster_search"
    assert result["candidates"][0]["tmcc_id"] == 43


def test_compound_fallback_keeps_scope_and_explicit_id_rules():
    rows = [row(scope="train"), row(99, "Other engine")]
    assert resolve_identity(rows, query="snowplow")["status"] == "missing"
    assert resolve_identity(rows, query="snowplow", scope="train")["selected"]["tmcc_id"] == 43
    assert resolve_identity(rows, query="snowplow", tmcc_id=99)["selected"]["tmcc_id"] == 99


@pytest.mark.parametrize("ambiguous", [False, True])
def test_fast_startup_resolves_compound_name_without_bypassing_ambiguity(ambiguous):
    async def exercise():
        backend = DemoBackend()
        backend._rows["engine"].append(row())
        if ambiguous:
            backend._rows["engine"].append(row(44, "Other Snow Plow"))
        provider = ScriptedProvider()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                fast_controls=True,
                approve=AsyncMock(return_value=True),
            )
            result = await interpreter.execute("start up my snowplow")
            assert result.status == ("blocked" if ambiguous else "completed")
            assert not provider.requests
            if ambiguous:
                assert not backend.events
            else:
                assert len(backend.events) == 1 and backend.events[0]["tmcc_id"] == 43

    asyncio.run(exercise())


def test_compound_browse_seeds_the_actual_roster_spelling_without_selecting():
    async def exercise():
        backend = DemoBackend()
        backend._rows["engine"].append(row())
        search = AsyncMock()
        async with Client(create_server(backend, demo=True)) as client:
            provider = ScriptedProvider()
            controller = SessionController(
                CommandInterpreter(client, provider, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=search,
            )
            response = await controller.submit("show my snowplow")
            assert response.kind == "roster"
            search.assert_awaited_once_with("engine", "Snow Plow")
            assert controller.state.selection == CommandContext("engine", 737)
            assert not provider.requests and not backend.events
            await controller.close()

    asyncio.run(exercise())
