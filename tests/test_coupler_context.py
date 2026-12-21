"""One-turn coupler clarification preserves explicit targets without replaying prose."""

import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider
from test_session_startups import roster

from pytrain_mcp import coupler_context
from pytrain_mcp.ai import AIError, CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController


@asynccontextmanager
async def session_fixture(*, provider=None, host=None):
    backend = roster()
    provider = provider or ScriptedProvider()
    host = host or AsyncMock(side_effect=lambda target: target)
    async with Client(create_server(backend, demo=True, write=True)) as client:
        session = SessionController(
            CommandInterpreter(
                client,
                provider,
                demo=True,
                write=True,
                fast_controls=True,
                approve=AsyncMock(return_value=True),
            ),
            selection=CommandContext("engine", 88),
            request_selection=host,
            follow_control_target=True,
        )
        try:
            yield session, backend, provider, host
        finally:
            await session.close()


@pytest.mark.parametrize("owner", ["engine 737", "my Amtrak switcher"])
@pytest.mark.parametrize("reply,side", [("Front", "front"), ("Back", "rear"), ("Rear", "rear")])
def test_coupler_reply_uses_original_explicit_target_instead_of_selected_engine(owner, reply, side):
    async def exercise():
        async with session_fixture() as (session, backend, provider, host):
            response = await session.submit("Open the coupler on " + owner)
            assert response.kind == "help" and "front or rear" in response.text
            assert not backend.events and not provider.requests
            host.assert_not_called()
            response = await session.submit(reply)
            assert not response.error and response.result.status == "completed"
            assert session.state.selection == CommandContext("engine", 737)
            host.assert_awaited_once_with(CommandContext("engine", 737))
            assert len(backend.events) == 1
            assert backend.events[0]["tmcc_id"] == 737
            assert backend.events[0]["action"] == "coupler_" + side + "_coupler"
            assert not provider.requests
            assert (await session.submit(reply)).error
            assert len(backend.events) == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("failure", ["deleted", "ambiguous", "host_rejected"])
def test_coupler_completion_rechecks_target_and_display_approval(failure):
    async def exercise():
        host = (
            AsyncMock(side_effect=AIError("Display rejected target"))
            if failure == "host_rejected"
            else None
        )
        async with session_fixture(host=host) as (session, backend, provider, _):
            owner = "Amtrak" if failure == "ambiguous" else "engine 737"
            assert (await session.submit("Open the coupler on " + owner)).kind == "help"
            if failure == "deleted":
                backend._rows["engine"] = [
                    row for row in backend._rows["engine"] if row["tmcc_id"] != 737
                ]
            response = await session.submit("Front")
            assert response.error and not backend.events and not provider.requests
            assert (await session.submit("Front")).error
            assert not backend.events

    asyncio.run(exercise())


@pytest.mark.parametrize("change", ["cancel", "clear", "select", "unrelated", "expired", "close"])
def test_stale_coupler_reply_never_reaches_model_or_reuses_old_target(change, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(coupler_context, "monotonic", lambda: now[0])

    async def exercise():
        async with session_fixture() as (session, backend, provider, _):
            assert (await session.submit("Open the coupler on engine 737")).kind == "help"
            if change == "select":
                await session.select(CommandContext("engine", 88))
            elif change == "unrelated":
                await session.submit("/help")
            elif change == "expired":
                now[0] = 221.0
            else:
                await getattr(session, change)()
            if change == "close":
                with pytest.raises(RuntimeError, match="closed"):
                    await session.submit("Front")
            else:
                response = await session.submit("Front")
                assert response.error and "full coupler request" in response.text
            assert not provider.requests and not backend.events

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "command",
    ["Do not open the coupler on engine 737", "Open the coupler on engine 737 if it is stopped"],
)
def test_negations_conditions_and_model_prose_do_not_create_pending_coupler(command):
    async def exercise():
        provider = ScriptedProvider(ModelTurn("Which coupler, front or rear?"))
        async with session_fixture(provider=provider) as (session, backend, _, _):
            await session.submit(command)
            requests = len(provider.requests)
            response = await session.submit("Front")
            assert response.error and "full coupler request" in response.text
            assert len(provider.requests) == requests
            assert not backend.events

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "command",
    [
        "Open the coupler on engine 737 and start engine 88",
        "Open the coupler on engine 737 if it is stopped",
        "Open the coupler on engine 737; start engine 88",
        "Open the coupler on engine 737\nstart engine 88",
    ],
)
def test_incomplete_coupler_owner_cannot_store_compound_or_conditioned_actions(command):
    async def exercise():
        async with session_fixture() as (session, backend, provider, host):
            response = await session.submit(command)
            assert response.error
            assert (await session.submit("Front")).error
            assert not backend.events and not provider.requests
            host.assert_not_called()

    asyncio.run(exercise())


def test_coupler_without_owner_captures_selected_engine_for_reply():
    async def exercise():
        async with session_fixture() as (session, backend, provider, _):
            response = await session.submit("Open the coupler")
            assert response.kind == "help" and "engine 88" in response.text
            response = await session.submit("Front")
            assert not response.error
            assert backend.events[-1]["tmcc_id"] == 88
            assert backend.events[-1]["action"] == "coupler_front_coupler"
            assert not provider.requests

    asyncio.run(exercise())
