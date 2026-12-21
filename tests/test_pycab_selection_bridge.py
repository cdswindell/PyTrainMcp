"""PyCab selection futures and callbacks cross the worker boundary without Qt."""

import asyncio
from concurrent.futures import Future
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider

from pytrain_mcp.ai import AIError, CommandContext, CommandInterpreter
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.pycab_selection import PyCabSelectionBridge
from pytrain_mcp.server import create_server
from pytrain_mcp.session import SessionController


@dataclass(frozen=True)
class Snapshot:
    scope: str | None
    tmcc_id: int | None
    revision: int


class Monitor:
    def __init__(self):
        self.current = Snapshot("ENGINE", 60, 0)
        self.callback = None
        self.pending = None
        self.requested = asyncio.Event()
        self.unsubscribed = 0

    def subscribe(self, callback):
        self.callback = callback

        def stop():
            self.unsubscribed += 1
            self.callback = None

        return stop

    def request_selection(self, scope, address):
        future = Future()
        self.pending = (future, scope, address)
        self.requested.set()
        return future

    def publish(self, scope, address):
        self.current = Snapshot(scope, address, self.current.revision + 1)
        if self.callback:
            self.callback(self.current)

    def commit(self, error=None):
        future, scope, address = self.pending
        if not future.set_running_or_notify_cancel():
            return
        if error is not None:
            future.set_exception(error)
        else:
            self.publish(scope, address)
            future.set_result(self.current)


@pytest.mark.parametrize("rejected", [False, True])
def test_explicit_selection_awaits_gui_commit_without_echo_cancellation(rejected):
    async def exercise():
        monitor = Monitor()
        bridge = PyCabSelectionBridge(monitor)
        backend = DemoBackend()
        changed = asyncio.Event()

        def observe(event):
            if event.kind == "selection" and event.state.selection == CommandContext("train", 1):
                changed.set()

        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                ScriptedProvider(),
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            session = SessionController(
                interpreter, request_selection=bridge.request_selection, on_event=observe
            )
            await bridge.attach(session)
            assert session.state.selection == CommandContext("engine", 60)
            task = asyncio.create_task(session.submit("select engine 737"))
            await asyncio.wait_for(monitor.requested.wait(), 2)
            assert session.state.selection == CommandContext("engine", 60)
            error = RuntimeError("private unsaved draft") if rejected else None
            await asyncio.to_thread(monitor.commit, error)
            reply = await asyncio.wait_for(task, 2)
            assert reply.error is rejected and "private" not in reply.text
            expected = 60 if rejected else 737
            assert session.state.selection == CommandContext("engine", expected)
            assert not backend.events
            # External GUI selection callbacks never call request_selection again.
            await asyncio.to_thread(monitor.publish, "TRAIN", 1)
            await asyncio.wait_for(changed.wait(), 2)
            assert session.state.selection == CommandContext("train", 1)
            assert monitor.pending[1:] == ("ENGINE", 737)
            await bridge.close()
            await session.close()
            assert monitor.unsubscribed == 1

    asyncio.run(exercise())


def test_gui_changes_cancel_approval_and_reject_old_audio_generation():
    async def exercise():
        monitor = Monitor()
        bridge = PyCabSelectionBridge(monitor)
        entered = asyncio.Event()
        changed = asyncio.Event()

        async def approve(_):
            entered.set()
            await asyncio.Event().wait()

        def observe(event):
            if event.kind == "selection" and event.state.selection is None:
                changed.set()

        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                ScriptedProvider(),
                write=True,
                fast_controls=True,
                approve=approve,
                remember_control_target=True,
            )
            session = SessionController(
                interpreter, request_selection=bridge.request_selection, on_event=observe
            )
            await bridge.attach(session)
            old = session.state.generation
            active = asyncio.create_task(session.submit("Reset"))
            await asyncio.wait_for(entered.wait(), 2)
            await asyncio.to_thread(monitor.publish, "SWITCH", 1)
            await asyncio.wait_for(changed.wait(), 2)
            with pytest.raises(asyncio.CancelledError):
                await active
            with pytest.raises(asyncio.CancelledError):
                await session.submit("Reset", expected_generation=old)
            assert not backend.events
            await bridge.close()
            await session.close()

    asyncio.run(exercise())


def test_detach_cancels_queued_selection_and_retries_failed_unsubscribe(caplog):
    async def exercise():
        monitor = Monitor()
        original = monitor.subscribe
        attempts = 0

        def subscribe(callback):
            stop = original(callback)

            def flaky():
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise RuntimeError("private cleanup payload")
                stop()

            return flaky

        monitor.subscribe = subscribe
        bridge = PyCabSelectionBridge(monitor)
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, ScriptedProvider()),
                request_selection=bridge.request_selection,
            )
            await bridge.attach(session)
            task = asyncio.create_task(session.submit("select engine 737"))
            await asyncio.wait_for(monitor.requested.wait(), 2)
            await bridge.close()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert monitor.pending[0].cancelled()
            await asyncio.to_thread(monitor.commit)
            assert monitor.current.tmcc_id == 60
            await bridge.close()
            assert attempts == 2 and monitor.unsubscribed == 1
            await session.close()
            assert not (await client.call_tool("list_engines", {})).is_error

    asyncio.run(exercise())
    assert "private cleanup payload" not in caplog.text


def test_current_public_pycab_monitor_contract_without_a_gui_or_native_runtime():
    pycab = pytest.importorskip("pytrain_ui")

    async def exercise():
        monitor = pycab.CabSelectionMonitor()
        queued = []
        requested = asyncio.Event()

        def dispatch(action):
            queued.append(action)
            requested.set()

        monitor.bind_controller(
            lambda scope, address: monitor.report_selection(scope.name, address), dispatch
        )
        monitor.report_selection("ENGINE", 60)
        bridge = PyCabSelectionBridge(monitor)
        async with Client(create_server(DemoBackend(), demo=True)) as client:
            session = SessionController(
                CommandInterpreter(client, ScriptedProvider()),
                request_selection=bridge.request_selection,
            )
            await bridge.attach(session)
            task = asyncio.create_task(session.submit("select train 1"))
            await asyncio.wait_for(requested.wait(), 2)
            await asyncio.to_thread(queued.pop(0))
            reply = await asyncio.wait_for(task, 2)
            assert not reply.error and session.state.selection == CommandContext("train", 1)
            assert monitor.current.tmcc_id == 1 and monitor.current.scope.name == "TRAIN"
            await bridge.close()
            await session.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("rejected", [False, True])
def test_named_control_waits_for_display_commit_and_retains_approval(rejected):
    async def exercise():
        monitor = Monitor()
        bridge = PyCabSelectionBridge(monitor)
        backend = DemoBackend()
        approval = AsyncMock(return_value=True)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                ScriptedProvider(),
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=approval,
            )
            session = SessionController(
                interpreter,
                request_selection=bridge.request_selection,
                follow_control_target=True,
            )
            await bridge.attach(session)
            task = asyncio.create_task(session.submit("start engine 737"))
            await asyncio.wait_for(monitor.requested.wait(), 2)
            assert not backend.events
            approval.assert_not_called()
            assert session.state.selection == CommandContext("engine", 60)
            error = RuntimeError("private unsaved panel") if rejected else None
            await asyncio.to_thread(monitor.commit, error)
            reply = await asyncio.wait_for(task, 2)
            if rejected:
                assert reply.result.status == "blocked"
                assert not backend.events
                approval.assert_not_called()
                assert session.state.selection == CommandContext("engine", 60)
            else:
                assert reply.result.status == "completed"
                assert backend.events[-1]["tmcc_id"] == 737
                approval.assert_awaited_once()
                assert session.state.selection == CommandContext("engine", 737)
            await session.close()
            assert interpreter.approve is approval
            await bridge.close()

    asyncio.run(exercise())


def test_immediate_host_commit_is_not_mistaken_for_an_external_selection():
    from concurrent.futures import Future
    from dataclasses import dataclass
    from unittest.mock import Mock

    @dataclass
    class Snapshot:
        scope: str = "ENGINE"
        tmcc_id: int = 60
        revision: int = 0

    class ImmediateMonitor:
        current = Snapshot()
        callback = None

        def subscribe(self, callback):
            self.callback = callback
            return lambda: None

        def request_selection(self, scope, address):
            future = Future()
            self.current = Snapshot(scope, address, self.current.revision + 1)
            # A queued GUI handler may commit before request_selection returns.
            self.callback(self.current)
            future.set_result(self.current)
            return future

    async def exercise():
        monitor = ImmediateMonitor()
        external = Mock()
        controller = SimpleNamespace(select=AsyncMock())
        bridge = PyCabSelectionBridge(monitor, on_external_selection=external)
        await bridge.attach(controller)
        target = CommandContext("engine", 737)
        assert await bridge.request_selection(target) == target
        await asyncio.sleep(0)
        external.assert_not_called()
        assert controller.select.await_count == 1  # Only initial host synchronization.
        await bridge.close()

    asyncio.run(exercise())


def test_roster_search_capability_is_optional_and_preserves_selection():
    async def exercise():
        monitor = Monitor()
        bridge = PyCabSelectionBridge(monitor)
        controller = SimpleNamespace(select=AsyncMock())
        await bridge.attach(controller)
        before = monitor.current
        with pytest.raises(AIError, match="does not support roster search"):
            await bridge.request_roster_search("engine", "GP35")
        calls = []

        def search(scope, query):
            calls.append((scope, query))
            future = Future()
            future.set_result(None)
            return future

        monitor.request_roster_search = search
        await bridge.request_roster_search("engine", "Union Pacific GP35")
        assert calls == [("ENGINE", "Union Pacific GP35")]
        assert monitor.current == before and controller.select.await_count == 1
        await bridge.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("scope,address", [("switch", 1), ("route", 2), ("accessory", 3)])
def test_layout_selection_commit_is_not_treated_as_an_external_change(scope, address):
    async def exercise():
        monitor = Monitor()
        cancelled = []
        bridge = PyCabSelectionBridge(monitor, on_external_selection=lambda: cancelled.append(True))
        controller = SimpleNamespace(select=AsyncMock(), select_layout=AsyncMock())
        await bridge.attach(controller)
        task = asyncio.create_task(bridge.request_layout_selection(scope, address))
        await monitor.requested.wait()
        monitor.commit()
        await task
        await asyncio.sleep(0)
        assert monitor.current.scope == ("ACC" if scope == "accessory" else scope.upper())
        assert monitor.current.tmcc_id == address
        assert not cancelled
        controller.select_layout.assert_not_awaited()
        await bridge.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("scope,address", [("switch", 1), ("route", 2), ("accessory", 3)])
def test_layout_commit_rejects_an_unexpected_target_and_detects_external_changes(scope, address):
    async def exercise():
        monitor = Monitor()
        external = Mock()
        bridge = PyCabSelectionBridge(monitor, on_external_selection=external)
        controller = SimpleNamespace(select=AsyncMock(), select_layout=AsyncMock())
        await bridge.attach(controller)
        task = asyncio.create_task(bridge.request_layout_selection(scope, address))
        await monitor.requested.wait()
        future, requested_scope, _ = monitor.pending
        monitor.publish(requested_scope, address + 1)
        future.set_result(monitor.current)
        with pytest.raises(AIError, match="did not commit"):
            await task
        await asyncio.sleep(0)
        external.assert_called_once_with()
        controller.select_layout.assert_awaited_once_with(scope, address + 1, origin="gui")
        await bridge.close()

    asyncio.run(exercise())
