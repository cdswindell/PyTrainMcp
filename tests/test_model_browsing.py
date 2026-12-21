"""Model-only roster browsing preserves selection and ambiguous engine choices."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.model_names import canonical_model_names, canonical_model_query
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController, roster_search_request, selection_request


@pytest.mark.parametrize(
    "phrase,query",
    [
        ("show my GP35s", "GP35"),
        ("Show my GP35s.", "GP35"),
        ("list all GP35s", "GP35"),
        ("find my Union Pacific GP35s", "Union Pacific GP35"),
        ("please show my GP 35s", "GP35"),
        ("show my GP thirty-five", "GP35"),
        ("show my GP35s engines", "GP35"),
        ("show my GP350s", "GP350"),
    ],
)
def test_model_browse_short_forms_have_literal_canonical_queries(phrase, query):
    assert roster_search_request(phrase, allow_shorthand=True) == {
        "scope": "engine",
        "query": query,
    }


@pytest.mark.parametrize(
    "phrase",
    [
        "show my photos",
        "show my GP35s photos",
        "show my train",
        "show my GP35s and start engine 88",
        "show my GP35s or GP38s",
        "show my GP35s but not GP38s",
        "show my GP35s if it is stopped",
        "show my GP35s; reset",
        "do not show my GP35s",
        "show my GP EEs",
    ],
)
def test_model_shorthand_does_not_consume_unrelated_or_compound_requests(phrase):
    assert roster_search_request(phrase) is None


def test_model_plural_singularization_applies_to_queries_only():
    assert canonical_model_names("GP35s") == "GP35s"
    assert canonical_model_query("GP35s") == "GP35"
    assert canonical_model_query("GP350s") == "GP350"
    assert selection_request("select my GP35s") == {"scope": "engine", "query": "GP35"}


def fixture():
    backend = DemoBackend()
    backend._rows["engine"].extend(
        {"scope": "engine", "tmcc_id": address, "road_name": name, "road_number": number}
        for address, name, number in [
            (53, "Union Pacific GP35", "0753"),
            (72, "Union Pacific GP35", "0742"),
            (80, "Different GP350", "0800"),
        ]
    )
    return backend


def test_model_browse_calls_host_roster_without_selection_provider_or_controls():
    async def exercise():
        backend = fixture()
        provider = ScriptedProvider()
        browse = AsyncMock()
        async with Client(create_server(backend, demo=True, write=True)) as actual:
            dispatch = AsyncMock(side_effect=actual.call_tool)
            client = SimpleNamespace(call_tool=dispatch, list_tools=actual.list_tools)
            session = SessionController(
                CommandInterpreter(client, provider, write=True, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=browse,
            )
            response = await session.submit("show my GP35s")
            assert response.kind == "roster" and not response.error
            assert session.state.selection == CommandContext("engine", 737)
            browse.assert_awaited_once_with("engine", "GP35")
            dispatch.assert_awaited_once_with(
                "resolve_engine", {"query": "GP35", "tmcc_id": None, "scope": "engine"}
            )
            assert not provider.requests and not backend.events
            await session.close()

    asyncio.run(exercise())


def test_plural_model_selection_opens_canonical_ambiguous_roster_without_picking_engine():
    async def exercise():
        backend = fixture()
        browse = AsyncMock()
        provider = ScriptedProvider()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(client, provider, write=True, fast_controls=True),
                selection=CommandContext("engine", 737),
                request_roster_search=browse,
            )
            response = await session.submit("select my GP35s")
            assert response.error and "53" in response.text and "72" in response.text
            assert "80:" not in response.text
            assert session.state.selection is None
            browse.assert_awaited_once_with("engine", "GP35")
            assert not provider.requests and not backend.events
            await session.close()

    asyncio.run(exercise())


def test_without_host_roster_callback_terminal_query_still_reaches_provider():
    async def exercise():
        provider = ScriptedProvider(ModelTurn("There are two GP35 engines."))
        async with Client(create_server(fixture(), demo=True)) as client:
            session = SessionController(CommandInterpreter(client, provider))
            response = await session.submit("show my GP35s")
            assert response.result.text == "There are two GP35 engines."
            assert len(provider.requests) == 1
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("count", [1, 2])
def test_roster_plural_fallback_seeds_singular_search_without_choosing_engine(count):
    async def exercise():
        backend = DemoBackend()
        backend._rows["engine"] = [
            {
                "scope": "engine",
                "tmcc_id": address,
                "road_name": "Union Pacific GP35",
                "road_number": str(address),
            }
            for address in (53, 72)[:count]
        ]
        provider = ScriptedProvider()
        browse = AsyncMock()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(client, provider, write=True, fast_controls=True)
            session = SessionController(interpreter, request_roster_search=browse)
            response = await session.submit("Select my Pacifics")
            assert response.error
            assert session.state.selection is None
            browse.assert_awaited_once_with("engine", "Pacific")
            assert not provider.requests and not backend.events
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("name", ["US Marines", "Texas", "Reading"])
def test_literal_road_name_wins_before_plural_search_fallback(name):
    from pytrain_mcp.identity import resolve_identity

    rows = [{"scope": "engine", "tmcc_id": 45, "road_name": name}]
    result = resolve_identity(rows, query=name)
    assert result["selected"]["tmcc_id"] == 45
    assert "matched_query" not in result


def test_plural_with_no_singular_roster_match_keeps_original_filter():
    from pytrain_mcp.identity import resolve_identity

    rows = [{"scope": "engine", "tmcc_id": 53, "road_name": "Union Pacific GP35"}]
    result = resolve_identity(rows, query="Imaginarys")
    assert result["status"] == "missing" and result["selected"] is None
    assert "matched_query" not in result


def test_remembered_startup_cannot_select_a_singular_plural_search_suggestion():
    async def exercise():
        backend = fixture()
        for row in backend._rows["engine"]:
            row.update(control="legacy", speed=0)
        browse = AsyncMock()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                ScriptedProvider(),
                demo=True,
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            result = await interpreter.execute("start engine 53")
            assert result.status == "completed"
            session = SessionController(interpreter, request_roster_search=browse)
            response = await session.submit("Select my Pacifics")
            assert response.error and session.state.selection is None
            browse.assert_awaited_once_with("engine", "Pacific")
            assert len(backend.events) == 1
            await session.close()

    asyncio.run(exercise())
