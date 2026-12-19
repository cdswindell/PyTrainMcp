"""Borrowed PyTrain runtime lifecycle and embedded MCP tests (no hardware)."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from mcp import Client
from test_native import SCOPES, Runtime, State

from pytrain_mcp import controls, native
from pytrain_mcp.backend import BackendError
from pytrain_mcp.native import NativeBackend
from pytrain_mcp.server import create_attached_server


@pytest.fixture
def host(monkeypatch):
    runtime = Runtime(states=[State("ENGINE", 60, raw={"speed": 12, "control": "legacy"})])
    runtime._shutdown_started = False
    runtime.tmcc_buffer = object()
    factory = Mock(side_effect=AssertionError("Attachment must never construct PyTrain"))
    factory.current.return_value = runtime
    buffer = Mock()
    buffer.get.return_value = runtime.tmcc_buffer
    monkeypatch.setattr(native, "_native_dependencies", lambda: (factory, SCOPES, buffer))
    yield SimpleNamespace(runtime=runtime, factory=factory, buffer=buffer)
    factory.assert_not_called()
    assert runtime.shutdown_calls == 0


@pytest.mark.parametrize("is_client", [True, False])
def test_attaches_to_existing_client_or_server(host, monkeypatch, is_client):
    monkeypatch.delenv("PYTRAIN_DISABLE_SELF_UPDATE", raising=False)
    runtime = host.runtime
    runtime.is_client = is_client

    async def check():
        backend = NativeBackend.attach(runtime)
        with pytest.raises(BackendError):
            await backend.get_component("engine", 60)
        async with backend:
            assert (await backend.get_component("engine", 60))["speed"] == 12
            runtime.store.states[("ENGINE", 60)].raw["speed"] = 24
            assert (await backend.list_components("engine"))[0]["speed"] == 24
            assert not runtime._shutdown_started
        await backend.aclose()
        with pytest.raises(BackendError):
            await backend.list_components("engine")
        with pytest.raises(BackendError, match="cannot be restarted"):
            await backend.start()
        # A new attachment can be created without restarting the host.
        async with NativeBackend.attach(runtime) as another:
            assert (await another.get_component("engine", 60))["speed"] == 24

    asyncio.run(check())
    assert "PYTRAIN_DISABLE_SELF_UPDATE" not in os.environ


def test_attachment_requires_explicit_runtime_and_exclusive_mode(host):
    with pytest.raises(ValueError, match="existing"):
        NativeBackend.attach(None)
    for mode in ({"server": "localhost"}, {"base": "127.0.0.1"}, {"discover": True}):
        with pytest.raises(ValueError, match="exactly one"):
            NativeBackend(runtime=host.runtime, **mode)
    with pytest.raises(ValueError, match="factory"):
        NativeBackend(runtime=host.runtime, runtime_factory=lambda: None, scope_map=SCOPES)


@pytest.mark.parametrize("reason", ["stale", "closing", "admin", "buffer", "store"])
def test_rejects_inactive_runtime(host, reason):
    if reason == "stale":
        host.factory.current.return_value = object()
    elif reason == "closing":
        host.runtime._shutdown_started = True
    elif reason == "admin":
        host.runtime.admin_exit_requested = True
    elif reason == "buffer":
        host.buffer.get.side_effect = AttributeError("buffer not initialized")
    else:
        host.runtime.store = None

    async def check():
        backend = NativeBackend.attach(host.runtime)
        with pytest.raises(BackendError, match="unavailable"):
            await backend.start()
        await backend.aclose()

    asyncio.run(check())


def test_waits_for_sync_and_rejects_resync(host):
    runtime = host.runtime
    runtime.synced = False

    async def check():
        backend = NativeBackend.attach(runtime, startup_timeout=1)
        task = asyncio.create_task(backend.start())
        await asyncio.sleep(0.01)
        assert not task.done()
        runtime.synced = True
        await task
        try:
            runtime.synced = False
            with pytest.raises(BackendError, match="not synchronized"):
                await backend.list_components("engine")
            runtime.synced = True
            assert len(await backend.list_components("engine")) == 1
        finally:
            await backend.aclose()

    asyncio.run(check())


@pytest.mark.parametrize("cancel", [False, True])
def test_failed_or_cancelled_attachment_does_not_stop_host(host, cancel):
    host.runtime.synced = False

    async def check():
        backend = NativeBackend.attach(host.runtime, startup_timeout=0.05)
        if cancel:
            task = asyncio.create_task(backend.start())
            await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(BackendError, match="Timed out"):
                await backend.start()
        with pytest.raises(BackendError):
            await backend.list_components("engine")
        await backend.aclose()
        host.runtime.synced = True
        async with NativeBackend.attach(host.runtime) as new:
            assert len(await new.list_components("engine")) == 1

    asyncio.run(check())


def test_read_timeout_never_shuts_down_borrowed_runtime(host):
    engine = host.runtime.store.states[("ENGINE", 60)]

    async def check():
        async with NativeBackend.attach(host.runtime, read_timeout=0.05) as backend:
            with engine.synchronizer:
                with pytest.raises(BackendError, match="timed out"):
                    await backend.get_component("engine", 60)
            with pytest.raises(BackendError, match="not synchronized"):
                await backend.get_component("engine", 60)

    asyncio.run(check())


def test_write_opt_in_and_shutdown_guard(host, monkeypatch):
    request = Mock(spec=["data", "send"], data=0)
    build = Mock(return_value=request)
    monkeypatch.setattr(controls, "build_request", build)

    async def check():
        async with NativeBackend.attach(host.runtime) as read_only:
            with pytest.raises(BackendError, match="disabled"):
                await read_only.execute("engine", 60, "horn")
        build.assert_not_called()
        async with NativeBackend.attach(host.runtime, write=True) as writable:
            result = await writable.execute("engine", 60, "horn")
            assert result["status"] == "submitted"
            request.send.assert_called_once()
            host.runtime._shutdown_started = True
            with pytest.raises(BackendError, match="shutting down"):
                await writable.execute("engine", 60, "horn")
            request.send.assert_called_once()

    asyncio.run(check())


@pytest.mark.parametrize("write", [False, True])
def test_in_memory_mcp_uses_same_runtime(host, monkeypatch, write):
    request = Mock(spec=["data", "send"], data=0)
    monkeypatch.setattr(controls, "build_request", Mock(return_value=request))

    async def check():
        server = create_attached_server(host.runtime, write=write)
        async with Client(server) as client:
            tools = {tool.name for tool in (await client.list_tools()).tools}
            assert len(tools) == (41 if write else 16)
            assert ("emergency_stop_engine" in tools) == write
            assert ("stop_all_engines" in tools) == write
            state = await client.call_tool("get_engine_state", {"tmcc_id": 60})
            assert not state.is_error
            assert state.structured_content["component"]["speed"] == 12
            host.runtime.store.states[("ENGINE", 60)].raw["speed"] = 17
            state = await client.call_tool("get_engine_state", {"tmcc_id": 60})
            assert state.structured_content["component"]["speed"] == 17
            if write:
                result = await client.call_tool("blow_engine_horn", {"tmcc_id": 60})
                assert not result.is_error
                request.send.assert_called_once()
            else:
                assert "blow_engine_horn" not in tools
                request.send.assert_not_called()
        assert host.runtime.is_synchronized()

    asyncio.run(check())


@pytest.mark.parametrize("action", ["horn", "reset", "native_stop"])
def test_detaching_during_request_construction_prevents_late_send(host, monkeypatch, action):
    import threading

    from pytrain_mcp import safety_commands

    entered = threading.Event()
    release = threading.Event()
    request = Mock(spec=["data", "send"], data=0)

    def build(*args, **kwargs):
        entered.set()
        assert release.wait(2)
        return request

    monkeypatch.setattr(controls, "build_request", build)
    monkeypatch.setattr(safety_commands, "build_reset", build)
    monkeypatch.setattr(safety_commands, "build_native_stop", build)
    state = host.runtime.store.states[("ENGINE", 60)]
    state.cancel_ramps = Mock()

    async def check():
        backend = NativeBackend.attach(host.runtime, write=True)
        await backend.start()
        task = asyncio.create_task(backend.execute("engine", 60, action))
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            await backend.aclose()
        finally:
            release.set()
        with pytest.raises(BackendError):
            await task
        request.send.assert_not_called()
        state.cancel_ramps.assert_not_called()

    asyncio.run(check())


def test_replaced_native_buffer_invalidates_attachment_operations(host, monkeypatch):
    build = Mock()
    monkeypatch.setattr(controls, "build_request", build)

    async def check():
        async with NativeBackend.attach(host.runtime, write=True) as backend:
            host.buffer.get.return_value = object()
            with pytest.raises(BackendError, match="unavailable"):
                await backend.execute("engine", 60, "horn")
            build.assert_not_called()

    asyncio.run(check())


def test_attached_runtime_diagnostic_echo_stays_owned_by_host(host):
    async def check():
        async with NativeBackend.attach(host.runtime) as backend:
            with pytest.raises(BackendError, match="host application"):
                await backend.set_command_echo(True)

    asyncio.run(check())


def test_attached_controller_shares_speed_policy_without_a_second_runtime(host, monkeypatch):
    from unittest.mock import AsyncMock

    from test_interpreter import ScriptedProvider

    from pytrain_mcp.ai import CommandContext, CommandInterpreter
    from pytrain_mcp.ai.approval import ControlApprovalPolicy
    from pytrain_mcp.services import MCPServices
    from pytrain_mcp.session import SessionController

    request = Mock(spec=["data", "send"], data=6)
    monkeypatch.setattr(controls, "build_request", Mock(return_value=request))

    async def exercise():
        async with Client(create_attached_server(host.runtime, write=True)) as client:
            services = MCPServices(client)
            reader = AsyncMock(return_value=False)
            policy = ControlApprovalPolicy(
                preview_speed=services.preview_speed, request_approval=reader
            )
            interpreter = CommandInterpreter(
                client,
                ScriptedProvider(),
                write=True,
                fast_controls=True,
                approve=policy,
                remember_control_target=True,
            )
            session = SessionController(interpreter, selection=CommandContext("engine", 60))
            assert (await session.submit("set speed to 6")).result.status == "completed"
            reader.assert_not_called()
            assert (await session.submit("set speed to 14")).result.status == "blocked"
            reader.assert_awaited_once()
            request.send.assert_called_once()
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert "preview_engine_speed" in names and "set_command_echo" not in names
            await session.close()
            assert not (await client.call_tool("list_engines", {})).is_error

    asyncio.run(exercise())
