"""Equipment categories browse live type metadata without selecting control targets."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider
from test_session_startups import roster

from pytrain_mcp.ai import AIError, CommandContext, CommandInterpreter
from pytrain_mcp.roster_browsing import roster_type_query
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController


@pytest.mark.parametrize(
    "phrase,label,query",
    [
        ("Show my diesels", "Diesel", "diesel"),
        ("Show my diesel switchers", "Diesel Switcher", "diesel switcher"),
        ("Show my steam engines", "Steam", "steam"),
        ("Show my steam locomotives", "Steam Switcher", "steam"),
        ("Show my electric engines", "Electric", "electric"),
        ("Show my electric locomotives", "Acela", "electric"),
        ("Show my passenger cars", "Passenger", "passenger"),
        ("Show my passenger car", "PASSENGER_CAR", "passenger"),
        ("Show my freight cars", "Freight", "freight"),
        ("Show my freight car", "FREIGHT_SOUNDS", "freight"),
        ("Show my crane cars", "Track Crane", "crane"),
        ("Show my crane car", "Crane", "crane"),
        ("Show my rotary snow plows", "Rotary Snow Plow", "rotary snow plow"),
        ("List my diesel trains", "Diesel", "diesel"),
    ],
)
@pytest.mark.parametrize("count", [1, 2])
def test_type_requests_open_the_roster_even_for_one_match(phrase, label, query, count):
    async def exercise():
        backend = roster()
        scope = "train" if phrase.endswith("trains") else "engine"
        backend._rows[scope] = [
            {
                "scope": scope,
                "tmcc_id": 200 + i,
                "road_name": f"Roster entry {i}",
                "engine_type": label,
            }
            for i in range(count)
        ]
        provider = ScriptedProvider()
        search, selection = AsyncMock(), AsyncMock()
        async with Client(create_server(backend, demo=True)) as client:
            interpreter = CommandInterpreter(client, provider, fast_controls=True)
            controller = SessionController(
                interpreter,
                selection=CommandContext("engine", 737),
                request_roster_search=search,
                request_selection=selection,
            )
            response = await controller.submit(phrase)
            assert response.kind == "roster" and not response.error
            search.assert_awaited_once_with(scope, query)
            selection.assert_not_called()
            assert controller.state.selection == CommandContext("engine", 737)
            assert interpreter.last_control_target is None
            assert not provider.requests and not backend.events
            await controller.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "query", ["Diesel Fuel", "diesel 88", "steam locomotive photos", "crain", "diesel if stopped"]
)
def test_type_filter_requires_exact_metadata_words(query):
    rows = [{"engine_type": "Diesel"}, {"engine_type": "Steam"}, {"engine_type": "Crane"}]
    assert roster_type_query(query, rows) is None


def test_type_filter_does_not_infer_equipment_from_road_names_or_unknown_metadata():
    rows = [{"road_name": "Steam Railroad Passenger Car", "engine_type": None}, {"engine_type": 1}]
    assert roster_type_query("steam", rows) is None
    assert roster_type_query("passenger cars", rows) is None


def test_type_browsing_does_not_change_the_physical_control_resolver():
    async def exercise():
        backend = roster()
        backend._rows["engine"] = [
            {"scope": "engine", "tmcc_id": 88, "road_name": "Special unit", "engine_type": "Diesel"}
        ]
        async with Client(create_server(backend, demo=True)) as client:
            interpreter = CommandInterpreter(client, ScriptedProvider(), fast_controls=True)
            match = await interpreter.resolve_roster_match(query="diesels", scope="engine")
            assert match.query == "diesel" and match.selection is None
            with pytest.raises(AIError, match="No unique"):
                await interpreter.resolve_selection(query="diesels")
            assert not backend.events

    asyncio.run(exercise())
