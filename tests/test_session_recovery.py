"""Explicit fresh targets recover selection failure only after host confirmation."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call
from test_session_startups import roster

from pytrain_mcp.ai import AIError, CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController


@pytest.mark.parametrize("command", ["Shut down my Amtrak switcher", "shutdown engine 737"])
def test_explicit_target_recovers_failed_selection_and_commits_host_before_control(command):
    async def exercise():
        backend = roster()
        events = []

        async def select(context):
            events.append(("selection", context))
            assert not backend.events
            return context

        async def approve(_):
            assert events == [("selection", CommandContext("engine", 737))]
            return True

        provider = ScriptedProvider()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(
                    client, provider, write=True, fast_controls=True, approve=approve
                ),
                selection=CommandContext("engine", 88),
                request_selection=select,
                request_roster_search=AsyncMock(),
                follow_control_target=True,
            )
            assert (await session.submit("Select my missing engine")).error
            response = await session.submit(command)
            assert not response.error and response.result.status == "completed"
            assert session.state.selection == CommandContext("engine", 737)
            assert backend.events[-1]["tmcc_id"] == 737
            assert backend.events[-1]["action"].startswith("shutdown_")
            assert not provider.requests
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("command", ["start up", "shut her down", "ring the bell once"])
def test_bare_and_pronoun_controls_do_not_recover_failed_selection(command):
    async def exercise():
        backend = roster()
        host = AsyncMock(side_effect=lambda context: context)
        approve = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(
                    client, ScriptedProvider(), write=True, fast_controls=True, approve=approve
                ),
                selection=CommandContext("engine", 88),
                request_selection=host,
                request_roster_search=AsyncMock(),
                follow_control_target=True,
            )
            assert (await session.submit("Select my missing engine")).error
            response = await session.submit(command)
            assert response.error and not backend.events
            host.assert_not_called()
            approve.assert_not_called()
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("failure", ["missing", "ambiguous", "host_rejected"])
def test_failed_explicit_recovery_never_clears_guard_or_controls_previous_target(failure):
    async def exercise():
        backend = roster()
        host = AsyncMock(side_effect=lambda _: CommandContext("engine", 88))
        command = {
            "missing": "shutdown Imaginary",
            "ambiguous": "shutdown Amtrak",
            "host_rejected": "shutdown engine 737",
        }[failure]
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(
                    client,
                    ScriptedProvider(),
                    write=True,
                    fast_controls=True,
                    approve=AsyncMock(return_value=True),
                ),
                selection=CommandContext("engine", 88),
                request_selection=host,
                request_roster_search=AsyncMock(),
                follow_control_target=True,
            )
            assert (await session.submit("Select my missing engine")).error
            response = await session.submit(command)
            assert response.error
            assert (await session.submit("start up")).error
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


def test_model_guessed_control_cannot_recover_selection_failure():
    async def exercise():
        backend = roster()
        host = AsyncMock(side_effect=lambda context: context)
        provider = ScriptedProvider(
            ModelTurn(calls=(call("start_engine", {"scope": "engine", "tmcc_id": 88}),)),
            ModelTurn("Startup queued."),
        )
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(
                    client,
                    provider,
                    write=True,
                    fast_controls=False,
                    approve=AsyncMock(return_value=True),
                ),
                selection=CommandContext("engine", 88),
                request_selection=host,
                follow_control_target=True,
            )
            assert (await session.submit("Select my missing engine")).error
            response = await session.submit("I want something to start")
            assert response.error and response.result.status == "blocked"
            host.assert_not_called()
            assert not backend.events
            await session.close()

    asyncio.run(exercise())


def test_rejected_explicit_compound_selection_cannot_execute_a_prefix():
    async def exercise():
        backend = roster()
        host = AsyncMock(side_effect=AIError("Display refused target"))
        async with Client(create_server(backend, demo=True, write=True)) as client:
            session = SessionController(
                CommandInterpreter(
                    client,
                    ScriptedProvider(),
                    write=True,
                    fast_controls=True,
                    approve=AsyncMock(return_value=True),
                ),
                selection=CommandContext("engine", 88),
                request_selection=host,
                follow_control_target=True,
            )
            assert (await session.submit("Select my missing engine")).error
            response = await session.submit("Start my Amtrak switcher and ring its bell once")
            assert response.error and not backend.events
            host.assert_awaited_once_with(CommandContext("engine", 737))
            assert (await session.submit("start up")).error
            assert not backend.events
            await session.close()

    asyncio.run(exercise())
