"""Named roster browsing uses live identities rather than model-name lists."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider
from test_session_startups import roster

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController, roster_search_request


@pytest.mark.parametrize(
    "name,scope,count",
    [
        ("Amtrak E8", "engine", 1),
        ("Atlantic City RR Camelback", "engine", 1),
        ("Union Pacific SD70ACe", "engine", 2),
        ("Custom Manufacturer ZX9000", "engine", 1),
        ("Evening Express", "train", 1),
    ],
)
def test_show_opens_one_live_match_or_browses_multiple_matches(name, scope, count):
    async def exercise():
        backend = roster()
        backend._rows[scope] = [
            {"scope": scope, "tmcc_id": 200 + i, "road_name": name, "road_number": "1000"}
            for i in range(count)
        ]
        provider = ScriptedProvider()
        search, selection = AsyncMock(), AsyncMock(side_effect=lambda target: target)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(client, provider, write=True, fast_controls=True)
            controller = SessionController(
                interpreter,
                selection=CommandContext("engine", 737),
                request_roster_search=search,
                request_selection=selection,
            )
            response = await controller.submit("show my " + name, navigation=False)
            assert not response.error
            if count == 1:
                assert response.kind == "selection"
                selection.assert_awaited_once_with(CommandContext(scope, 200))
                search.assert_not_called()
                assert controller.state.selection == CommandContext(scope, 200)
            else:
                assert response.kind == "roster"
                search.assert_awaited_once_with(scope, name)
                selection.assert_not_called()
                assert controller.state.selection == CommandContext("engine", 737)
            assert not provider.requests and not backend.events
            await controller.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase",
    [
        "show my fuel level",
        "show my photos",
        "show my missing ZX9000",
        "show my GP35s photos",
        "show my train",
    ],
)
def test_non_roster_questions_retain_the_model_path_and_selection(phrase):
    async def exercise():
        provider = ScriptedProvider(ModelTurn("Read-only answer."))
        search = AsyncMock()
        backend = roster()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, provider, write=True, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=search,
            )
            response = await controller.submit(phrase)
            assert response.kind == "result" and response.result.text == "Read-only answer."
            search.assert_not_called()
            assert len(provider.requests) == 1 and provider.requests[0][1] == phrase
            assert controller.state.selection == CommandContext("engine", 737)
            assert not backend.events
            await controller.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase",
    [
        "do not show my Amtrak E8",
        "show my Amtrak E8 and start it",
        "show my Amtrak E8 then reset",
        "show my Amtrak E8 if it is stopped",
        "show my Amtrak E8; reset",
        "show my Amtrak E8\nreset",
    ],
)
def test_generic_browse_does_not_consume_negated_or_compound_prefixes(phrase):
    assert roster_search_request(phrase, allow_shorthand=True) is None


def test_browsing_preserves_the_last_control_reference():
    async def exercise():
        backend = roster()
        provider = ScriptedProvider()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            controller = SessionController(interpreter, request_roster_search=AsyncMock())
            assert not (await controller.submit("start engine 737")).error
            previous = interpreter.last_control_target
            response = await controller.submit("show my Amtrak E8")
            assert response.kind == "roster"
            assert interpreter.last_control_target == previous == CommandContext("engine", 737)
            assert len(backend.events) == 1
            await controller.close()

    asyncio.run(exercise())


def test_browse_uses_roster_plural_fallback_without_selecting():
    async def exercise():
        backend = roster()
        backend._rows["engine"].append(
            {"scope": "engine", "tmcc_id": 300, "road_name": "Camelback"}
        )
        search = AsyncMock()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, ScriptedProvider(), fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=search,
            )
            response = await controller.submit("show my Camelbacks")
            assert response.kind == "roster"
            search.assert_awaited_once_with("engine", "Camelback")
            assert controller.state.selection == CommandContext("engine", 737)
            assert not backend.events
            await controller.close()

    asyncio.run(exercise())


def test_browsing_does_not_clear_a_failed_selection_guard():
    async def exercise():
        backend = roster()
        search = AsyncMock()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, ScriptedProvider(), write=True, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=search,
            )
            assert (await controller.submit("select my nonexistent engine")).error
            search.reset_mock()
            assert (await controller.submit("show my Amtrak E8")).kind == "roster"
            search.assert_awaited_once_with("engine", "Amtrak E8")
            assert (await controller.submit("reset")).error
            assert not backend.events
            await controller.close()

    asyncio.run(exercise())


def test_failed_roster_lookup_preserves_selection_without_model_or_ui_fallback():
    async def exercise():
        backend = roster()
        provider = ScriptedProvider()
        search = AsyncMock()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(client, provider, write=True, fast_controls=True)
            interpreter.services.call_tool = AsyncMock(side_effect=RuntimeError("Disconnected"))
            controller = SessionController(
                interpreter,
                selection=CommandContext("engine", 737),
                request_roster_search=search,
            )
            response = await controller.submit("show my Amtrak E8")
            assert response.error and "Could not look up the roster" in response.text
            assert controller.state.selection == CommandContext("engine", 737)
            search.assert_not_called()
            assert not provider.requests and not backend.events
            await controller.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("name", ["E8", "F3", "GP35", "ZX9000"])
@pytest.mark.parametrize("suffix", ["s", "'s", "’s"])
@pytest.mark.parametrize("noun", ["", " engines"])
def test_show_me_numeric_model_plurals_opens_matching_roster_rows(name, suffix, noun):
    async def exercise():
        backend = roster()
        backend._rows["engine"] = [
            {"scope": "engine", "tmcc_id": address, "road_name": "Example " + name}
            for address in (200, 201)
        ]
        search = AsyncMock()
        provider = ScriptedProvider()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, provider, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=search,
            )
            response = await controller.submit("Show me my " + name + suffix + noun)
            assert response.kind == "roster" and not response.error
            search.assert_awaited_once_with("engine", name)
            assert controller.state.selection == CommandContext("engine", 737)
            assert not provider.requests and not backend.events
            await controller.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "noun,scope",
    [
        ("engine", "engine"),
        ("engines", "engine"),
        ("locomotive", "engine"),
        ("train", "train"),
        ("trains", "train"),
    ],
)
@pytest.mark.parametrize("count", [0, 1, 2])
def test_show_named_equipment_uses_live_match_count_and_requested_scope(noun, scope, count):
    async def exercise():
        backend = roster()
        backend._rows[scope] = [
            {"scope": scope, "tmcc_id": 200 + i, "road_name": "Custom Railroad ZX9000"}
            for i in range(count)
        ]
        other = "train" if scope == "engine" else "engine"
        backend._rows[other] = [
            {"scope": other, "tmcc_id": 300, "road_name": "Custom Railroad ZX9000"}
        ]
        search = AsyncMock()
        select = AsyncMock(side_effect=lambda target: target)
        provider = ScriptedProvider()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, provider, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=search,
                request_selection=select,
            )
            response = await controller.submit("Show my Custom Railroad " + noun, navigation=False)
            assert not response.error
            if count == 1:
                assert response.kind == "selection"
                select.assert_awaited_once_with(CommandContext(scope, 200))
                search.assert_not_called()
                assert controller.state.selection == CommandContext(scope, 200)
            else:
                assert response.kind == "roster"
                search.assert_awaited_once_with(scope, "Custom Railroad")
                select.assert_not_called()
                assert controller.state.selection == CommandContext("engine", 737)
            assert not provider.requests and not backend.events
            await controller.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("name", ["Camelback", "ZX9000"])
@pytest.mark.parametrize("count", [1, 2])
def test_show_plural_fallback_revalidates_before_selecting_a_unique_match(name, count):
    async def exercise():
        backend = roster()
        backend._rows["engine"] = [
            {"scope": "engine", "tmcc_id": 200 + i, "road_name": "Example " + name}
            for i in range(count)
        ]
        select, search = AsyncMock(side_effect=lambda target: target), AsyncMock()
        async with Client(create_server(backend, demo=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, ScriptedProvider(), fast_controls=True),
                request_selection=select,
                request_roster_search=search,
            )
            response = await controller.submit("Show my " + name + "s")
            if count == 1:
                assert response.kind == "selection"
                select.assert_awaited_once_with(CommandContext("engine", 200))
                search.assert_not_called()
            else:
                assert response.kind == "roster"
                search.assert_awaited_once_with("engine", name)
                select.assert_not_called()
            assert not backend.events
            await controller.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("verb", ["list", "find"])
def test_list_and_find_keep_the_roster_open_even_for_one_match(verb):
    async def exercise():
        search, select = AsyncMock(), AsyncMock()
        async with Client(create_server(roster(), demo=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, ScriptedProvider(), fast_controls=True),
                request_selection=select,
                request_roster_search=search,
            )
            response = await controller.submit(verb + " my Biden engine")
            assert response.kind == "roster"
            search.assert_awaited_once_with("engine", "Biden")
            select.assert_not_called()
            await controller.close()

    asyncio.run(exercise())


def test_unique_show_requires_host_acknowledgment_before_adopting_target():
    async def exercise():
        select, search = AsyncMock(return_value=CommandContext("engine", 41)), AsyncMock()
        backend = roster()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, ScriptedProvider(), write=True, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_selection=select,
                request_roster_search=search,
            )
            response = await controller.submit("Show my Biden engine")
            assert response.error and "did not match" in response.text
            assert controller.state.selection == CommandContext("engine", 737)
            search.assert_not_called()
            assert (await controller.submit("Start up")).error
            assert not backend.events
            await controller.close()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "prefix", ["Show", "Please show", "Could you show", "Would you please show"]
)
def test_unique_show_accepts_polite_prefixes_without_a_model_call(prefix):
    async def exercise():
        select, search = AsyncMock(side_effect=lambda target: target), AsyncMock()
        provider = ScriptedProvider()
        async with Client(create_server(roster(), demo=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, provider, fast_controls=True),
                request_selection=select,
                request_roster_search=search,
            )
            response = await controller.submit(prefix + " my Biden engine", navigation=False)
            assert response.kind == "selection"
            select.assert_awaited_once_with(CommandContext("engine", 88))
            search.assert_not_called()
            assert not provider.requests
            await controller.close()

    asyncio.run(exercise())


def test_multiple_show_matches_are_not_narrowed_by_the_last_started_engine():
    async def exercise():
        backend = roster()
        backend._rows["engine"].append(
            {"scope": "engine", "tmcc_id": 201, "road_name": "Biden Heritage"}
        )
        provider = ScriptedProvider()
        search, select = AsyncMock(), AsyncMock()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            controller = SessionController(
                interpreter,
                selection=CommandContext("engine", 737),
                request_selection=select,
                request_roster_search=search,
            )
            assert not (await controller.submit("Start engine 88")).error
            assert interpreter.last_control_target == CommandContext("engine", 88)
            response = await controller.submit("Show my Biden engines")
            assert response.kind == "roster"
            search.assert_awaited_once_with("engine", "Biden")
            select.assert_not_called()
            assert interpreter.last_control_target == CommandContext("engine", 88)
            assert controller.state.selection == CommandContext("engine", 737)
            assert len(backend.events) == 1 and not provider.requests
            await controller.close()

    asyncio.run(exercise())


def test_unique_show_can_recover_a_failed_selection_and_target_its_followup():
    async def exercise():
        backend = roster()
        search, select = AsyncMock(), AsyncMock(side_effect=lambda target: target)
        provider = ScriptedProvider()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            controller = SessionController(
                CommandInterpreter(
                    client,
                    provider,
                    write=True,
                    fast_controls=True,
                    approve=AsyncMock(return_value=True),
                ),
                selection=CommandContext("engine", 737),
                request_selection=select,
                request_roster_search=search,
            )
            assert (await controller.submit("Select my missing engine")).error
            response = await controller.submit("Show my Biden engine")
            assert response.kind == "selection" and not response.error
            assert controller.state.selection == CommandContext("engine", 88)
            select.assert_awaited_once_with(CommandContext("engine", 88))
            assert not (await controller.submit("Ring the bell once")).error
            assert backend.events[-1]["tmcc_id"] == 88
            assert not provider.requests
            await controller.close()

    asyncio.run(exercise())
