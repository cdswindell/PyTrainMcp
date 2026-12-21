"""Conservative recovery of speech errors in engine/train display requests."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider
from test_session_startups import roster

from pytrain_mcp.ai import AIError, CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn, UnresolvedSelection
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController


@pytest.mark.parametrize(
    "noun,scope",
    [("engine", "engine"), ("engines", "engine"), ("locomotives", "engine"), ("trains", "train")],
)
@pytest.mark.parametrize("count", [1, 2])
def test_voice_show_homophone_recovers_named_roster_requests(noun, scope, count):
    async def exercise():
        backend = roster()
        backend._rows[scope] = [
            {"scope": scope, "tmcc_id": 200 + i, "road_name": "Coastal Railway ZX9000"}
            for i in range(count)
        ]
        provider = ScriptedProvider()
        select, search = AsyncMock(side_effect=lambda target: target), AsyncMock()
        async with Client(create_server(backend, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, fast_controls=True),
                request_selection=select,
                request_roster_search=search,
            )
            response = await session.submit("Joe my Coastal Railway " + noun, navigation=False)
            assert not response.error
            if count == 1:
                assert response.kind == "selection"
                select.assert_awaited_once_with(CommandContext(scope, 200))
                search.assert_not_called()
            else:
                assert response.kind == "roster"
                search.assert_awaited_once_with(scope, "Coastal Railway")
                select.assert_not_called()
            assert not provider.requests and not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase",
    [
        "Do not Joe my Biden engines",
        "Joe my Biden engines then start up",
        "Joe my Biden engines and stop",
        "Joe my Biden engines except the switcher",
        "Joe my Biden engines\nstart up",
        "Joe my Biden",
        "Joe my horn",
        "Joe switch 12 out",
    ],
)
def test_voice_show_recovery_preserves_non_display_or_qualified_input(phrase):
    async def exercise():
        backend = roster()
        provider = ScriptedProvider(ModelTurn("Please clarify the request."))
        select, search = AsyncMock(), AsyncMock()
        async with Client(create_server(backend, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, fast_controls=True),
                request_selection=select,
                request_roster_search=search,
            )
            response = await session.submit(phrase, navigation=False)
            assert response.kind == "result"
            assert provider.requests[0][1] == phrase
            select.assert_not_called()
            search.assert_not_called()
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


def test_typed_joe_is_not_rewritten_as_a_voice_command():
    async def exercise():
        provider = ScriptedProvider(ModelTurn("Please clarify."))
        async with Client(create_server(roster(), demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, fast_controls=True),
                request_selection=AsyncMock(),
                request_roster_search=AsyncMock(),
            )
            assert (await session.submit("Joe my Biden engines")).kind == "result"
            assert provider.requests[0][1] == "Joe my Biden engines"
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("railroad", ["Coastal", "Amtrak"])
@pytest.mark.parametrize("count", [1, 2])
def test_shortened_switcher_class_recovers_display_from_live_metadata(railroad, count):
    async def exercise():
        backend = roster()
        backend._rows["engine"] = [
            {
                "scope": "engine",
                "tmcc_id": 200 + i,
                "road_name": railroad + " SW1",
                "engine_type": "diesel switcher",
            }
            for i in range(count)
        ]
        provider = ScriptedProvider()
        select, search = AsyncMock(side_effect=lambda target: target), AsyncMock()
        async with Client(create_server(backend, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, fast_controls=True),
                request_selection=select,
                request_roster_search=search,
            )
            response = await session.submit("Show my " + railroad + " switch", navigation=False)
            assert not response.error
            if count == 1:
                assert response.kind == "selection"
                select.assert_awaited_once_with(CommandContext("engine", 200))
                search.assert_not_called()
            else:
                assert response.kind == "roster"
                search.assert_awaited_once_with("engine", railroad + " switcher")
                select.assert_not_called()
            assert not provider.requests and not backend.events
            await session.close()

    asyncio.run(exercise())


def test_literal_switch_name_takes_precedence_over_switcher_recovery():
    async def exercise():
        backend = roster()
        backend._rows["engine"] = [
            {
                "scope": "engine",
                "tmcc_id": 60,
                "road_name": "Coastal switch",
                "engine_type": "electric",
            },
            {
                "scope": "engine",
                "tmcc_id": 737,
                "road_name": "Coastal SW1",
                "engine_type": "diesel switcher",
            },
        ]
        select = AsyncMock(side_effect=lambda target: target)
        async with Client(create_server(backend, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, ScriptedProvider(), fast_controls=True),
                request_selection=select,
                request_roster_search=AsyncMock(),
            )
            assert (
                await session.submit("Show my Coastal switch", navigation=False)
            ).kind == "selection"
            select.assert_awaited_once_with(CommandContext("engine", 60))
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


def test_switcher_recovery_requires_reported_name_or_class_evidence():
    async def exercise():
        backend = roster()
        backend._rows["engine"] = [{"scope": "engine", "tmcc_id": 200, "road_name": "Coastal SW1"}]
        select, search = AsyncMock(), AsyncMock()
        async with Client(create_server(backend, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, ScriptedProvider(), fast_controls=True),
                request_selection=select,
                request_roster_search=search,
            )
            response = await session.submit("Show my Coastal switch engine", navigation=False)
            assert response.kind == "roster"
            search.assert_awaited_once_with("engine", "Coastal switch")
            select.assert_not_called()
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


def test_switcher_display_recovery_does_not_rewrite_control_resolution():
    async def exercise():
        backend = roster()
        backend._rows["engine"] = [
            {
                "scope": "engine",
                "tmcc_id": 200,
                "road_name": "Coastal SW1",
                "engine_type": "diesel switcher",
            }
        ]
        async with Client(create_server(backend, demo=True)) as client:
            interpreter = CommandInterpreter(client, ScriptedProvider(), fast_controls=True)
            with pytest.raises(UnresolvedSelection):
                await interpreter.resolve_selection(query="Coastal switch")
            assert not backend.events

    asyncio.run(exercise())


def test_roster_transport_error_does_not_trigger_shortened_class_recovery():
    async def exercise():
        async with Client(create_server(roster(), demo=True)) as client:
            interpreter = CommandInterpreter(client, ScriptedProvider(), fast_controls=True)
            interpreter.services.call_tool = AsyncMock(side_effect=RuntimeError("Disconnected"))
            with pytest.raises(AIError, match="Could not look up"):
                await interpreter.resolve_roster_match(query="Coastal switch", scope="engine")
            assert interpreter.services.call_tool.await_count == 1

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase,address",
    [
        ("Joe my Biden engines", 88),
        ("Show my Amtrak switch", 737),
    ],
)
def test_reported_display_errors_adopt_the_correct_target_for_a_followup(phrase, address):
    async def exercise():
        backend = roster()
        provider = ScriptedProvider()
        select = AsyncMock(side_effect=lambda target: target)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(
                    client,
                    provider,
                    write=True,
                    fast_controls=True,
                    approve=AsyncMock(return_value=True),
                ),
                selection=CommandContext("engine", 41),
                request_selection=select,
                request_roster_search=AsyncMock(),
            )
            response = await session.submit(phrase, navigation=False)
            assert response.kind == "selection" and not response.error
            select.assert_awaited_once_with(CommandContext("engine", address))
            assert session.state.selection == CommandContext("engine", address)
            assert not backend.events
            followup = await session.submit("Ring the bell once", navigation=False)
            assert not followup.error
            assert len(backend.events) == 1 and backend.events[0]["tmcc_id"] == address
            assert not provider.requests
            await session.close()

    asyncio.run(exercise())
