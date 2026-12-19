"""Shared command services preserve safety independently of a GUI or transport SDK."""

import asyncio
import subprocess
import sys
from unittest.mock import AsyncMock, Mock

import pytest
from mcp import Client

from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.api import (
    CommandContext,
    CommandResult,
    ToolDefinition,
    ToolPage,
    Transcriber,
    VoiceWorker,
    create_command_session,
)
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.pycab_voice import LocalVoiceWorker
from pytrain_mcp.server import create_server
from pytrain_mcp.services import MCPServices
from pytrain_mcp.voice import Transcriber as LegacyTranscriber
from tests.test_interpreter import ScriptedProvider, call


class QueryServices:
    """An SDK-free port exposing only one safe query."""

    async def list_tools(self, cursor=None):
        assert cursor is None
        return ToolPage((ToolDefinition("list_engines", "Roster", {"type": "object"}, True),))

    async def call_tool(self, name, arguments):
        assert name == "list_engines" and arguments == {}
        return CommandResult({"count": 0, "components": []})

    async def preview_speed(self, _invocation):
        raise AssertionError("A query must not preview speed")

    async def set_echo(self, enabled):
        return enabled


def test_sdk_free_services_and_legacy_imports_share_one_session_contract():
    async def exercise():
        provider = ScriptedProvider(ModelTurn(calls=(call("list_engines"),)), ModelTurn("Empty."))
        session = create_command_session(QueryServices(), provider)
        assert (await session.submit("Which engines do I own?")).result.text == "Empty."
        assert (await session.submit("enable echo")).kind == "echo"
        await session.close()

    asyncio.run(exercise())
    assert LegacyTranscriber is Transcriber
    assert VoiceWorker is LocalVoiceWorker


@pytest.mark.parametrize(
    ("command", "approve", "current", "expected"),
    [
        ("set speed to 10", False, 0, False),
        ("set speed to 10", True, 0, True),
        ("set speed to 10", False, 25, True),
        ("reset", False, 0, True),
        ("set speed to 0", False, 0, True),
    ],
)
def test_shared_factory_preserves_live_speed_approval(command, approve, current, expected):
    async def exercise():
        backend = DemoBackend()
        approval = AsyncMock(return_value=approve)
        backend.execute = AsyncMock(wraps=backend.execute)

        async def preview(scope, address, speed):
            return dict(
                scope=scope,
                tmcc_id=address,
                current_speed=current,
                target_speed=current,
                requested_speed=speed,
            )

        async with Client(
            create_server(backend, write=True, demo=True, speed_preview=preview)
        ) as client:
            services = MCPServices(client)
            session = create_command_session(
                services, ScriptedProvider(), write=True, request_approval=approval
            )
            await session.select(CommandContext("engine", 737))
            result = (await session.submit(command)).result
            assert (result.status == "completed") is expected
            assert backend.execute.await_count == int(expected)
            if expected:
                assert backend.execute.call_args.args[:2] == ("engine", 737)
            assert approval.await_count == (
                1 if command == "set speed to 10" and current == 0 else 0
            )
            await session.close()
            # Closing a session must leave its borrowed connection usable.
            assert not (await services.call_tool("list_engines", {})).is_error

    asyncio.run(exercise())


def test_host_change_during_speed_preview_blocks_submission():
    async def exercise():
        backend = DemoBackend()
        current = [True]
        async with Client(create_server(backend, write=True, demo=True)) as client:
            services = MCPServices(client)
            preview = services.preview_speed

            async def changed(invocation):
                result = await preview(invocation)
                current[0] = False
                return result

            services.preview_speed = changed
            session = create_command_session(
                services,
                ScriptedProvider(),
                write=True,
                request_approval=AsyncMock(return_value=True),
                is_current=lambda: current[0],
            )
            await session.select(CommandContext("engine", 737))
            assert (await session.submit("set speed to 10")).result.status == "blocked"
            assert backend.events == []
            await session.close()

    asyncio.run(exercise())


def test_default_read_only_factory_does_not_submit_controls():
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = create_command_session(
                MCPServices(client),
                ScriptedProvider(
                    ModelTurn(calls=(call("reset_engine", {"scope": "engine", "tmcc_id": 737}),))
                ),
            )
            await session.select(CommandContext("engine", 737))
            assert (await session.submit("reset")).result.status == "blocked"
            assert backend.events == []
            await session.close()

    asyncio.run(exercise())


def test_contract_import_does_not_load_gui_or_transport_sdks():
    code = (
        "import sys; import pytrain_mcp.interfaces; "
        "assert not any(n == 'mcp' or n.startswith(('mcp.', 'PySide6', 'openai')) "
        "for n in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


@pytest.mark.parametrize(
    "write,current,expected", [(True, True, True), (False, True, False), (True, False, False)]
)
def test_voice_speed_policy_preserves_write_and_host_validity_gates(write, current, expected):
    async def exercise():
        backend = DemoBackend()
        backend.execute = AsyncMock(wraps=backend.execute)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            services = MCPServices(client)
            services.preview_speed = AsyncMock(side_effect=AssertionError("No approval preview"))
            approval = AsyncMock(side_effect=AssertionError("Voice must not ask"))
            session = create_command_session(
                services,
                ScriptedProvider(),
                write=write,
                is_current=lambda: current,
                request_approval=approval,
                confirm_speed_increases=False,
            )
            await session.select(CommandContext("engine", 737))
            result = (await session.submit("set speed to 10")).result
            assert (result.status == "completed") is expected
            assert backend.execute.await_count == int(expected)
            approval.assert_not_called()
            services.preview_speed.assert_not_called()
            await session.close()

    asyncio.run(exercise())


def test_no_prompt_voice_speed_still_enforces_native_configured_limit(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.protocol.command_req import CommandReq
    from test_native import Runtime, State, make_backend

    send = Mock(side_effect=AssertionError("Over-limit speed must never be sent"))
    monkeypatch.setattr(CommandReq, "send", send)

    async def exercise():
        state = State("ENGINE", 737, raw={"control": "legacy", "speed": 0, "speed_limit": 10})
        backend = make_backend(Runtime(states=[state]), discover=True, write=True)
        await backend.start()
        try:
            async with Client(create_server(backend, write=True)) as client:
                session = create_command_session(
                    MCPServices(client),
                    ScriptedProvider(),
                    write=True,
                    confirm_speed_increases=False,
                    request_approval=AsyncMock(side_effect=AssertionError("No voice prompt")),
                )
                await session.select(CommandContext("engine", 737))
                result = (await session.submit("set speed to 50")).result
                assert result.status == "error"
                send.assert_not_called()
                await session.close()
        finally:
            await backend.aclose()

    asyncio.run(exercise())
