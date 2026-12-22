"""Live roster activity is read-only navigation, not a control or target change."""

import asyncio
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider
from test_pycab_selection_bridge import Monitor

from pytrain_mcp.ai import AIError, CommandContext, CommandInterpreter
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.pycab_selection import PyCabSelectionBridge
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController, roster_activity_request


@pytest.mark.parametrize(
    "noun,scope", [("engines", "engine"), ("locomotives", "engine"), ("trains", "train")]
)
@pytest.mark.parametrize("prefix", ["Show ", "Show my ", "List all my ", "Please find "])
@pytest.mark.parametrize(
    "term,activity", [("active", "active"), ("moving", "moving"), ("at speed", "moving")]
)
def test_whole_activity_phrases_have_explicit_scope_and_filter(noun, scope, prefix, term, activity):
    assert roster_activity_request(prefix + term + " " + noun + ".") == {
        "scope": scope,
        "activity": activity,
    }
    assert roster_activity_request(prefix + noun + " " + term) == {
        "scope": scope,
        "activity": activity,
    }


@pytest.mark.parametrize(
    "phrase",
    [
        "Do not show active engines",
        "Show moving engines then stop them",
        "Show active engines; halt",
        "Show active engines\nreset",
        "Show active engines except Biden",
        "Show active engines and start them",
        "Show active switch 12",
    ],
)
def test_activity_navigation_never_consumes_an_unsafe_or_partial_request(phrase):
    assert roster_activity_request(phrase) is None


@pytest.mark.parametrize(
    "phrase,scope,activity",
    [
        ("Show active engines", "engine", "active"),
        ("Show moving engines", "engine", "moving"),
        ("Show at speed engines", "engine", "moving"),
        ("Show trains at speed", "train", "moving"),
    ],
)
@pytest.mark.parametrize("refused", [False, True])
def test_activity_uses_only_the_host_filter_and_preserves_target_and_control_reference(
    phrase, scope, activity, refused
):
    async def exercise():
        provider = ScriptedProvider()
        backend = DemoBackend()
        host = AsyncMock(side_effect=RuntimeError("editor busy") if refused else None)
        search, selection = AsyncMock(), AsyncMock()
        async with Client(create_server(backend, demo=True)) as client:
            interpreter = CommandInterpreter(client, provider, fast_controls=True)
            controller = SessionController(
                interpreter,
                selection=CommandContext("engine", 737),
                request_roster_activity=host,
                request_roster_search=search,
                request_selection=selection,
            )
            response = await controller.submit(phrase)
            assert response.kind == ("error" if refused else "roster")
            assert response.error is refused
            host.assert_awaited_once_with(scope, activity)
            search.assert_not_called()
            selection.assert_not_called()
            assert controller.state.selection == CommandContext("engine", 737)
            assert interpreter.last_control_target is None
            assert not provider.requests and not backend.events
            await controller.close()

    asyncio.run(exercise())


def test_older_roster_host_is_not_given_a_literal_active_name_search():
    async def exercise():
        provider, search = ScriptedProvider(), AsyncMock()
        async with Client(create_server(DemoBackend(), demo=True)) as client:
            controller = SessionController(
                CommandInterpreter(client, provider), request_roster_search=search
            )
            response = await controller.submit("Show active engines")
            assert response.error and "does not support" in response.text
            search.assert_not_called()
            assert not provider.requests
            await controller.close()

    asyncio.run(exercise())


def test_activity_bridge_waits_for_host_completion_and_reports_unsupported_hosts():
    async def exercise():
        monitor = Monitor()
        bridge = PyCabSelectionBridge(monitor)
        await bridge.attach(SimpleNamespace(select=AsyncMock()))
        with pytest.raises(AIError, match="does not support"):
            await bridge.request_roster_activity("engine", "active")
        future = Future()
        monitor.request_roster_activity = Mock(return_value=future)
        request = asyncio.create_task(bridge.request_roster_activity("train", "moving"))
        await asyncio.sleep(0)
        assert not request.done()
        monitor.request_roster_activity.assert_called_once_with("TRAIN", "moving")
        future.set_result(None)
        await request
        assert monitor.current.tmcc_id == 60
        await bridge.close()

    asyncio.run(exercise())


def test_public_session_factory_forwards_the_optional_activity_port():
    from pytrain_mcp.api import create_command_session
    from pytrain_mcp.services import MCPServices

    async def exercise():
        host = AsyncMock()
        provider = ScriptedProvider()
        async with Client(create_server(DemoBackend(), demo=True)) as client:
            session = create_command_session(
                MCPServices(client), provider, request_roster_activity=host
            )
            response = await session.submit("Show engines at speed")
            assert response.kind == "roster" and not response.error
            host.assert_awaited_once_with("engine", "moving")
            assert not provider.requests
            await session.close()

    asyncio.run(exercise())
