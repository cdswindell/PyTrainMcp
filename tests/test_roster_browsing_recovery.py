"""Live-name display recovery never repairs a physical-control target."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider
from test_session_startups import roster

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.roster_browsing import roster_filter_suggestion
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController


@pytest.mark.parametrize(
    "query,name",
    [
        ("excela", "Amtrak Acela"),
        ("excel", "Amtrak Acela"),
        ("excel app", "Amtrak Acela"),
        ("strasbork", "Strasburg SW8"),
        ("coastel", "Coastal Railway"),
    ],
)
def test_spelling_suggestion_comes_from_actual_name_words(query, name):
    rows = [{"road_name": name}]
    suggestion = roster_filter_suggestion(query, rows)
    assert suggestion is not None and suggestion[1] is True
    assert suggestion[0] in name
    assert roster_filter_suggestion(query, rows, allow_spelling=False) is None


@pytest.mark.parametrize(
    "query,name",
    [
        ("Delaware and Hudson", "Delaware & Hudson FA-2"),
        ("Chesapeake & Ohio", "Chesapeake and Ohio NW2"),
        ("North and South", "North & South Express"),
    ],
)
def test_conjunctions_return_literal_live_roster_search_text(query, name):
    suggested = roster_filter_suggestion(query, [{"road_name": name}])
    assert suggested is not None and suggested[1] is False
    assert suggested[0] in name


@pytest.mark.parametrize(
    "query,name",
    [
        ("GP36", "GP35"),
        ("738", "737"),
        ("88", "89"),
        ("on", "off"),
        ("not Acela", "Acela"),
        ("Acela start", "Acela"),
    ],
)
def test_suggestions_do_not_repair_numbers_or_drop_words(query, name):
    assert roster_filter_suggestion(query, [{"road_name": name}]) is None


def test_tied_spellings_offer_no_arbitrary_filter_and_literal_name_wins():
    rows = [{"road_name": "Coastal"}, {"road_name": "Coastel"}]
    assert roster_filter_suggestion("Coastil", rows) is None
    assert roster_filter_suggestion("Coastal", rows) == ("Coastal", False)
    assert roster_filter_suggestion(
        "excela", [{"road_name": "Acela"}, {"road_name": "Excela"}]
    ) == ("Excela", False)


@pytest.mark.parametrize(
    "name,spoken",
    [
        ("Delaware & Hudson", "Delaware and Hudson"),
        ("Chesapeake and Ohio", "Chesapeake & Ohio"),
        ("North & South", "North and South"),
    ],
)
@pytest.mark.parametrize(
    "noun,scope", [("equipment", "engine"), ("engines", "engine"), ("trains", "train")]
)
@pytest.mark.parametrize("count", [1, 2])
def test_railroad_conjunction_and_equipment_requests_update_the_host(
    name, spoken, noun, scope, count
):
    async def exercise():
        backend = roster()
        backend._rows[scope] = [
            {"scope": scope, "tmcc_id": 200 + i, "road_name": name + " Express"}
            for i in range(count)
        ]
        provider = ScriptedProvider()
        search, select = AsyncMock(), AsyncMock(side_effect=lambda context: context)
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, write=True, fast_controls=True),
                request_roster_search=search,
                request_selection=select,
            )
            result = await session.submit("Show my " + spoken + " " + noun, navigation=False)
            assert not result.error
            if count == 1:
                assert result.kind == "selection"
                select.assert_awaited_once_with(CommandContext(scope, 200))
                search.assert_not_awaited()
            else:
                assert result.kind == "roster"
                search.assert_awaited_once_with(scope, name)
                select.assert_not_awaited()
            assert not backend.events and not provider.requests
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase",
    [
        "Show my excela engine",
        "Select my excela engine",
        "Show my excela",
        "show my excel engine",
        "select my excel app",
    ],
)
def test_misspelled_names_offer_a_roster_and_block_implicit_controls(phrase):
    async def exercise():
        backend = roster()
        backend._rows["engine"].append(
            {"scope": "engine", "tmcc_id": 200, "road_name": "Amtrak Acela"}
        )
        provider = ScriptedProvider()
        search, select = AsyncMock(), AsyncMock(side_effect=lambda context: context)
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, write=True, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=search,
                request_selection=select,
            )
            result = await session.submit(phrase, navigation=False)
            assert result.kind in ("roster", "error")
            search.assert_awaited_once_with("engine", "Acela")
            select.assert_not_awaited()
            assert session.state.selection == CommandContext("engine", 737)
            assert (await session.submit("Start up", navigation=False)).error
            assert not backend.events and not provider.requests
            # A real successful selection restores the ordinary follow-up flow.
            assert not (await session.submit("Select engine 200", navigation=False)).error
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("prefix", ["Joe Mike", "Show Mike", "gomai", "showmy"])
@pytest.mark.parametrize("noun", ["", " engines"])
def test_damaged_display_prefix_requires_live_evidence_and_a_manual_choice(prefix, noun):
    async def exercise():
        provider = ScriptedProvider()
        backend = roster()
        search, select = AsyncMock(), AsyncMock()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, write=True, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=search,
                request_selection=select,
            )
            result = await session.submit(prefix + " Biden" + noun, navigation=False)
            assert result.kind == "roster" and "Possible roster match" in result.text
            search.assert_awaited_once_with("engine", "Biden")
            select.assert_not_awaited()
            assert (await session.submit("Start up", navigation=False)).error
            assert not provider.requests and not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase",
    [
        "Joe Mike unknown engines",
        "Joe Mike Biden engines and start up",
        "Joe Mike Biden engines then stop",
        "Do not Joe Mike Biden engines",
        "Joe Mike Biden engines except the switcher",
        "Joe Mike GP36 engines",
    ],
)
def test_damaged_prefix_never_consumes_compounds_negation_or_unverified_targets(phrase):
    async def exercise():
        backend = roster()
        provider = ScriptedProvider(ModelTurn("Please clarify."))
        search, select = AsyncMock(), AsyncMock()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, write=True, fast_controls=True),
                request_roster_search=search,
                request_selection=select,
            )
            result = await session.submit(phrase, navigation=False)
            assert result.kind == "result" and provider.requests[0][1] == phrase
            search.assert_not_awaited()
            select.assert_not_awaited()
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


def test_control_resolution_does_not_use_display_spelling_recovery():
    async def exercise():
        backend = roster()
        backend._rows["engine"].append(
            {"scope": "engine", "tmcc_id": 200, "road_name": "Amtrak Acela"}
        )
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(client, ScriptedProvider(), write=True, fast_controls=True)
            )
            result = await session.submit("Start my excela engine", navigation=False)
            assert result.error and not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "query,name", [("sound", "South"), ("fuel", "Fueler"), ("power", "Powerful")]
)
def test_spelling_recovery_does_not_reinterpret_state_questions(query, name):
    assert roster_filter_suggestion(query, [{"road_name": name}]) is None


def test_literal_mike_name_wins_over_prefix_recovery():
    async def exercise():
        backend = roster()
        backend._rows["engine"].append(
            {"scope": "engine", "tmcc_id": 200, "road_name": "Mike Biden"}
        )
        search, select = AsyncMock(), AsyncMock(side_effect=lambda context: context)
        async with Client(create_server(backend, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, ScriptedProvider(), fast_controls=True),
                request_roster_search=search,
                request_selection=select,
            )
            result = await session.submit("Show Mike Biden engines", navigation=False)
            assert result.kind == "selection"
            select.assert_awaited_once_with(CommandContext("engine", 200))
            search.assert_not_awaited()
            await session.close()

    asyncio.run(exercise())


def test_typed_damaged_prefix_is_not_repaired():
    async def exercise():
        provider = ScriptedProvider(ModelTurn("Please clarify."))
        search = AsyncMock()
        async with Client(create_server(roster(), demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider), request_roster_search=search
            )
            result = await session.submit("Joe Mike Biden engines")
            assert result.kind == "result" and provider.requests[0][1] == "Joe Mike Biden engines"
            search.assert_not_awaited()
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase,query",
    [
        ("gomai excela", "Acela"),
        ("select my excel app", "Acela"),
        ("show my excel engine", "Acela"),
        ("show my delaware and hudson equipment", "Delaware & Hudson"),
        ("joe my delaware and hudson engines", "Delaware & Hudson"),
    ],
)
def test_fresh_deck_transcripts_offer_the_correct_roster_without_controls(phrase, query):
    async def exercise():
        backend = roster()
        backend._rows["engine"].extend(
            [
                {"scope": "engine", "tmcc_id": 200, "road_name": "Amtrak Acela"},
                {"scope": "engine", "tmcc_id": 201, "road_name": "Delaware & Hudson FA-2 A"},
                {"scope": "engine", "tmcc_id": 202, "road_name": "Delaware & Hudson FA-2 B"},
            ]
        )
        search, select = AsyncMock(), AsyncMock()
        provider = ScriptedProvider()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, fast_controls=True, write=True),
                selection=CommandContext("engine", 737),
                request_roster_search=search,
                request_selection=select,
            )
            result = await session.submit(phrase, navigation=False)
            assert result.kind in ("roster", "error")
            search.assert_awaited_once_with("engine", query)
            select.assert_not_awaited()
            assert not provider.requests and not backend.events
            await session.close()

    asyncio.run(exercise())


def test_fresh_negated_transcript_is_not_repaired_into_an_action():
    async def exercise():
        backend = roster()
        provider = ScriptedProvider(ModelTurn("No command sent."))
        search, select = AsyncMock(), AsyncMock()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, fast_controls=True, write=True),
                request_roster_search=search,
                request_selection=select,
            )
            result = await session.submit("did not start my excella", navigation=False)
            assert result.kind == "result"
            assert provider.requests[0][1] == "did not start my excella"
            search.assert_not_awaited()
            select.assert_not_awaited()
            assert not backend.events
            await session.close()

    asyncio.run(exercise())
