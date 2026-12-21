"""Route alignment resolves live names and commits GUI selection without inference."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController


def route_roster():
    backend = DemoBackend()
    backend._rows["route"] = [
        {"scope": "route", "tmcc_id": address, "road_name": name, "is_known": False}
        for address, name in ((10, "Upper Loop"), (11, "Lower Yard"), (12, "West Main"))
    ]
    return backend


@pytest.mark.parametrize(
    "phrase",
    [
        "Align route 10",
        "Align route ten",
        "Align the upper loop route",
        "Align route upper loop",
        "Fire the upper loop route",
        "Activate upper loop route",
        "Run the lower yard route",
        "Set the west main route",
        "Align upper loop route then align lower yard route then align west main route",
    ],
)
def test_route_actions_resolve_names_and_leave_each_operated_route_displayed(phrase):
    async def exercise():
        backend = route_roster()
        provider = ScriptedProvider()
        selected = []

        async def display(scope, address):
            assert scope == "route"
            selected.append(address)

        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(
                    client,
                    provider,
                    write=True,
                    fast_controls=True,
                    remember_control_target=True,
                    approve=AsyncMock(return_value=True),
                ),
                selection=CommandContext("engine", 60),
                request_selection=AsyncMock(side_effect=lambda target: target),
                request_layout_selection=display,
                follow_control_target=True,
            )
            response = await session.submit(phrase)
            assert not response.error, response.result.text
            writes = [
                event for event in response.result.executions if not event.invocation.read_only
            ]
            expected = (
                [10, 11, 12]
                if phrase.count("then") == 2
                else (
                    [10, 10]
                    if "again" in phrase
                    else [11]
                    if "lower" in phrase
                    else [12]
                    if "west" in phrase
                    else [10]
                )
            )
            assert [event.invocation.arguments["tmcc_id"] for event in writes] == expected
            assert all(
                event.invocation.name == "fire_route" and event.status == "simulated"
                for event in writes
            )
            assert selected == expected and session.state.selection is None
            assert session.interpreter.layout_references["route"]["tmcc_id"] == expected[-1]
            assert not provider.requests and response.result.model_requests == 0
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("change", ["missing", "ambiguous", "removed", "renamed"])
def test_named_route_requires_a_unique_live_unchanged_target(change):
    async def exercise():
        backend = route_roster()
        if change == "missing":
            backend._rows["route"] = []
        elif change == "ambiguous":
            backend._rows["route"][1]["road_name"] = "Upper Loop"

        async def approve(_invocation):
            if change == "removed":
                backend._rows["route"] = []
            elif change == "renamed":
                backend._rows["route"][0]["road_name"] = "Replacement Route"
            return True

        provider = ScriptedProvider()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client, provider, write=True, fast_controls=True, approve=approve
            )
            result = await interpreter.execute("Align the upper loop route")
            assert result.status != "completed"
            assert not any(
                event.status in ("submitted", "simulated")
                for event in result.executions
                if not event.invocation.read_only
            )
            assert not provider.requests

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase",
    [
        "Do not align the upper loop route",
        "Align the upper loop route if the engine is stopped",
        "Align the upper loop route then do something unknown",
    ],
)
def test_route_alignment_never_executes_a_negated_or_incomplete_prefix(phrase):
    async def exercise():
        provider = ScriptedProvider(ModelTurn("Please clarify the complete request."))
        async with Client(create_server(route_roster(), demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                fast_controls=True,
                approve=AsyncMock(return_value=True),
            )
            result = await interpreter.execute(phrase)
            assert not any(
                event.status in ("submitted", "simulated")
                for event in result.executions
                if not event.invocation.read_only
            )

    asyncio.run(exercise())
