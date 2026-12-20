"""Native lifecycle hooks use inert runtimes and fake requests only."""

import asyncio
from unittest.mock import Mock

import pytest
from test_native import Runtime, State, make_backend

from pytrain_mcp.backend import BackendError


class Watch:
    def __init__(self, events):
        self.events = events
        self.state = "pending"

    def begin(self):
        self.events.append("begin")

    def cancel(self):
        self.events.append("cancel")

    def snapshot(self):
        self.events.append("snapshot")
        return {
            "receipt_id": "receipt",
            "status": self.state,
            "scope": "engine",
            "tmcc_id": 60,
            "operation": "shutdown",
        }


def setup(monkeypatch, *, fail=None, early=False):
    from pytrain_mcp import controls

    events = []
    watch = Watch(events)
    monitor = Mock()

    def arm(*args, **kwargs):
        events.append("arm")
        if fail == "arm":
            raise RuntimeError("observation failure")
        return watch

    monitor.arm.side_effect = arm
    if fail in ("begin", "snapshot", "cancel"):
        setattr(watch, fail, Mock(side_effect=RuntimeError("observation failure")))

    class Request:
        data = 0

        def send(self, **kwargs):
            events.append("send")
            if early:
                watch.state = "confirmed"
            if fail == "send":
                raise BackendError("primary send failure")

    monkeypatch.setattr(controls, "build_request", lambda *a, **k: Request())
    runtime = Runtime(states=[State("ENGINE", 60, raw={"control": "legacy", "speed": 0})])
    backend = make_backend(runtime, discover=True, write=True, command_echo_monitor=monitor)
    return backend, monitor, watch, events


@pytest.mark.parametrize("early", [False, True])
def test_lifecycle_arms_begins_before_send_and_returns_snapshot(monkeypatch, early):
    backend, monitor, _, events = setup(monkeypatch, early=early)

    async def exercise():
        await backend.start()
        try:
            return await backend.execute("engine", 60, "shutdown_delayed")
        finally:
            await backend.aclose()

    receipt = asyncio.run(exercise())
    assert events == ["arm", "begin", "send", "snapshot"]
    assert receipt["command_echo"]["status"] == ("confirmed" if early else "pending")
    assert monitor.arm.call_args.kwargs == {
        "scope": "engine",
        "tmcc_id": 60,
        "action": "shutdown_delayed",
    }
    monitor.close.assert_not_called()  # Borrowed observer belongs to host.


@pytest.mark.parametrize("stage", ["arm", "begin", "snapshot"])
def test_observation_failure_never_blocks_or_retries_send(monkeypatch, stage):
    backend, _, _, events = setup(monkeypatch, fail=stage)

    async def exercise():
        await backend.start()
        try:
            return await backend.execute("engine", 60, "startup_delayed")
        finally:
            await backend.aclose()

    receipt = asyncio.run(exercise())
    assert events.count("send") == 1
    assert receipt["status"] == "submitted"
    assert receipt["command_echo"]["status"] == "unavailable"


def test_primary_send_failure_is_preserved_and_watch_canceled(monkeypatch):
    backend, _, _, events = setup(monkeypatch, fail="send")

    async def exercise():
        await backend.start()
        try:
            with pytest.raises(BackendError, match="primary send failure"):
                await backend.execute("engine", 60, "shutdown_immediate")
        finally:
            await backend.aclose()

    asyncio.run(exercise())
    assert events == ["arm", "begin", "send", "cancel"]


def test_untracked_command_does_not_arm_observer(monkeypatch):
    backend, monitor, _, events = setup(monkeypatch)

    async def exercise():
        await backend.start()
        try:
            return await backend.execute("engine", 60, "bell_ding", data=3)
        finally:
            await backend.aclose()

    receipt = asyncio.run(exercise())
    assert "command_echo" not in receipt
    assert events == ["send"]
    monitor.arm.assert_not_called()


def test_final_guard_failure_cancels_before_begin_and_send(monkeypatch):
    backend, _, _, events = setup(monkeypatch)

    async def exercise():
        await backend.start()
        original = backend._guard

        def guard(runtime):
            if events and events[-1] == "arm":
                raise BackendError("primary final guard failure")
            return original(runtime)

        monkeypatch.setattr(backend, "_guard", guard)
        try:
            with pytest.raises(BackendError, match="primary final guard failure"):
                await backend.execute("engine", 60, "shutdown_delayed")
        finally:
            await backend.aclose()

    asyncio.run(exercise())
    assert events == ["arm", "cancel"]


def test_cancel_error_does_not_replace_primary_send_failure(monkeypatch):
    backend, _, watch, events = setup(monkeypatch, fail="send")
    watch.cancel = Mock(side_effect=RuntimeError("secondary observer cleanup"))

    async def exercise():
        await backend.start()
        try:
            with pytest.raises(BackendError, match="primary send failure"):
                await backend.execute("engine", 60, "shutdown_delayed")
        finally:
            await backend.aclose()

    asyncio.run(exercise())
    assert events.count("send") == 1
    watch.cancel.assert_called_once()


def test_attach_and_attached_server_forward_borrowed_monitor(monkeypatch):
    from pytrain_mcp import server
    from pytrain_mcp.native import NativeBackend

    runtime, monitor = object(), object()
    backend = NativeBackend.attach(runtime, command_echo_monitor=monitor)
    assert backend._command_echo_monitor is monitor
    assert backend._owns_runtime is False
    created = []
    actual_attach = NativeBackend.attach

    def attach(*args, **kwargs):
        result = actual_attach(*args, **kwargs)
        created.append(result)
        return result

    monkeypatch.setattr(NativeBackend, "attach", attach)
    monkeypatch.setattr(server, "create_server", lambda backend, **kwargs: backend)
    result = server.create_attached_server(runtime, command_echo_monitor=monitor)
    assert result is created[0]
    assert result._command_echo_monitor is monitor
