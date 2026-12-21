"""Warm worker serializes utterances, rejects stale targets and owns teardown."""

import asyncio
from dataclasses import dataclass
from queue import Empty, Queue
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from pytrain_mcp.pycab_voice import LocalVoiceWorker


@dataclass(frozen=True)
class Snapshot:
    scope: str = "ENGINE"
    tmcc_id: int = 737
    revision: int = 0


class Monitor:
    current = Snapshot()


def next_event(events, kind, predicate=lambda _e: True):
    seen = []
    for _ in range(20):
        try:
            value = events.get(timeout=4)
        except Empty:
            raise AssertionError(f"Missing {kind}; received {seen}") from None
        seen.append(value)
        if value["kind"] == kind and predicate(value):
            return value
    raise AssertionError("Expected worker event was not delivered")


def test_warm_once_and_no_speech_does_not_reach_session():
    events = Queue()
    transcriber = SimpleNamespace(
        start=AsyncMock(),
        aclose=AsyncMock(),
        transcribe=AsyncMock(side_effect=["Ring the bell once.", "[BLANK_AUDIO]"]),
    )
    session = SimpleNamespace(
        state=SimpleNamespace(generation=0),
        close=AsyncMock(),
        submit=AsyncMock(return_value=SimpleNamespace(text="Bell sent.")),
        cancel=AsyncMock(),
    )

    async def factory(_approve):
        return session

    worker = LocalVoiceWorker(
        None,
        None,
        Monitor(),
        events.put,
        transcriber_factory=lambda: transcriber,
        session_factory=factory,
    )
    worker.start()
    try:
        next_event(events, "state", lambda e: e.get("ready"))
        ticket = worker.begin()
        assert ticket is not None and worker.begin() is None
        worker.submit(ticket, b"first")
        worker.submit(ticket, b"duplicate")
        next_event(events, "message", lambda e: e["message"] == "Bell sent.")
        next_event(events, "state", lambda e: e.get("ready"))
        worker.submit(worker.begin(), b"second")
        next_event(events, "message", lambda e: "No speech" in e["message"])
        next_event(events, "state", lambda e: e.get("ready"))
        assert transcriber.start.await_count == 1
        assert transcriber.transcribe.await_count == 2
        assert session.submit.await_count == 1
        assert session.submit.call_args.kwargs["expected_generation"] == 0
    finally:
        worker.close()
        worker._thread.join(timeout=4)
    assert not worker._thread.is_alive()
    assert transcriber.aclose.await_count == 1
    assert session.close.await_count == 1


def test_target_change_during_inference_discards_transcript():
    events, entered, release = Queue(), Event(), Event()
    monitor = Monitor()

    async def transcribe(_audio):
        entered.set()
        await asyncio.to_thread(release.wait, 3)
        return "Start engine 737."

    transcriber = SimpleNamespace(start=AsyncMock(), aclose=AsyncMock(), transcribe=transcribe)
    session = SimpleNamespace(
        state=SimpleNamespace(generation=0),
        close=AsyncMock(),
        submit=AsyncMock(),
        cancel=AsyncMock(),
    )

    async def factory(_approve):
        return session

    worker = LocalVoiceWorker(
        None,
        None,
        monitor,
        events.put,
        transcriber_factory=lambda: transcriber,
        session_factory=factory,
    )
    worker.start()
    try:
        next_event(events, "state", lambda e: e.get("ready"))
        worker.submit(worker.begin(), b"audio")
        assert entered.wait(3)
        monitor.current = Snapshot(tmcc_id=88, revision=1)
        release.set()
        next_event(events, "state", lambda e: e.get("ready"))
        assert session.submit.await_count == 0
    finally:
        release.set()
        worker.close()
        worker._thread.join(timeout=4)
    assert not worker._thread.is_alive()


def test_real_session_follows_named_target_and_submits_speed_without_prompt(monkeypatch):
    from concurrent.futures import Future

    from pytrain_mcp import pycab_voice
    from pytrain_mcp.demo import DemoBackend
    from pytrain_mcp.server import create_server

    class AutoMonitor(Monitor):
        def __init__(self):
            self.current = Snapshot(scope="ENGINE", tmcc_id=60, revision=0)
            self.callback = None

        def subscribe(self, callback):
            self.callback = callback
            return lambda: setattr(self, "callback", None)

        def request_selection(self, scope, address):
            future = Future()

            def commit():
                self.current = Snapshot(scope, address, self.current.revision + 1)
                self.callback(self.current)
                future.set_result(self.current)

            asyncio.get_running_loop().call_soon(commit)
            return future

    backend = DemoBackend()
    backend.execute = AsyncMock(wraps=backend.execute)
    monkeypatch.setattr(
        pycab_voice,
        "create_attached_server",
        lambda _runtime, **_kwargs: create_server(backend, write=True, demo=True),
    )
    events = Queue()
    observed = []

    def publish(event):
        observed.append(event)
        events.put(event)

    transcriber = SimpleNamespace(
        start=AsyncMock(),
        aclose=AsyncMock(),
        transcribe=AsyncMock(side_effect=["start engine 737", "set speed to 50"]),
    )
    worker = LocalVoiceWorker(
        None, object(), AutoMonitor(), publish, transcriber_factory=lambda: transcriber
    )
    worker.start()
    try:
        next_event(events, "state", lambda e: e.get("ready"))
        worker.submit(worker.begin(), b"startup")
        next_event(events, "message")
        next_event(events, "state", lambda e: e.get("ready"))
        assert backend.events[-1]["tmcc_id"] == 737
        assert worker.monitor.current.tmcc_id == 737
        assert not any(e["kind"] == "approval" for e in observed)
        worker.submit(worker.begin(), b"increase")
        next_event(events, "message")
        next_event(events, "state", lambda e: e.get("ready"))
        assert backend.execute.call_args.args == ("engine", 737, "speed", 50)
        assert backend.execute.call_args.kwargs == {"mode": "ramped"}
        assert not any(e["kind"] == "approval" for e in observed)
    finally:
        worker.close()
        worker._thread.join(timeout=4)
    assert not worker._thread.is_alive()


def test_close_interrupts_startup_without_publishing_ready():
    events, entered, released = Queue(), Event(), Event()

    class Transcriber:
        closed = False

        async def start(self):
            entered.set()
            await asyncio.to_thread(released.wait, 3)

        def cancel_startup(self):
            released.set()

        async def aclose(self):
            self.closed = True

    transcriber = Transcriber()
    worker = LocalVoiceWorker(
        None, None, Monitor(), events.put, transcriber_factory=lambda: transcriber
    )
    worker.start()
    assert entered.wait(3)
    worker.close()
    worker._thread.join(timeout=4)
    assert not worker._thread.is_alive()
    assert transcriber.closed
    while not events.empty():
        assert events.get_nowait().get("ready") is not True


def test_cancelled_capture_reopens_worker_without_accepting_its_old_ticket():
    events = Queue()
    transcriber = SimpleNamespace(
        start=AsyncMock(),
        aclose=AsyncMock(),
        transcribe=AsyncMock(return_value="Ring the bell once."),
    )
    session = SimpleNamespace(
        state=SimpleNamespace(generation=0),
        close=AsyncMock(),
        submit=AsyncMock(return_value=SimpleNamespace(text="Sent.")),
        cancel=AsyncMock(),
    )

    async def factory(_approve):
        return session

    worker = LocalVoiceWorker(
        None,
        None,
        Monitor(),
        events.put,
        transcriber_factory=lambda: transcriber,
        session_factory=factory,
    )
    worker.start()
    try:
        next_event(events, "state", lambda e: e.get("ready"))
        old_ticket = worker.begin()
        worker.cancel()
        next_event(events, "state", lambda e: e.get("ready"))
        new_ticket = worker.begin()
        assert new_ticket is not None and new_ticket != old_ticket
        worker.submit(old_ticket, b"discard")
        worker.submit(new_ticket, b"current")
        next_event(events, "message")
        next_event(events, "state", lambda e: e.get("ready"))
        transcriber.transcribe.assert_awaited_once_with(b"current")
    finally:
        worker.close()
        worker._thread.join(timeout=4)
    assert not worker._thread.is_alive()


def test_services_factory_uses_shared_host_path_without_attaching_another_runtime(monkeypatch):
    from contextlib import asynccontextmanager

    from pytrain_mcp import pycab_voice
    from tests.test_shared_interfaces import QueryServices

    class Host(Monitor):
        unsubscribed = False

        def subscribe(self, _callback):
            def unsubscribe():
                self.unsubscribed = True

            return unsubscribe

    def forbidden(*_args, **_kwargs):
        raise AssertionError("An injected services port must not attach a runtime")

    monkeypatch.setattr(pycab_voice, "create_attached_server", forbidden)
    released = Event()

    @asynccontextmanager
    async def services():
        try:
            yield QueryServices()
        finally:
            released.set()

    events = Queue()
    host = Host()
    transcriber = SimpleNamespace(
        start=AsyncMock(), aclose=AsyncMock(), transcribe=AsyncMock(return_value="enable echo")
    )
    worker = LocalVoiceWorker(
        None,
        None,
        host,
        events.put,
        transcriber_factory=lambda: transcriber,
        services_factory=services,
    )
    worker.start()
    try:
        next_event(events, "state", lambda e: e.get("ready"))
        worker.submit(worker.begin(), b"capture")
        result = next_event(events, "message")
        assert result["message"] == "PyTrain command echo enabled."
        next_event(events, "state", lambda e: e.get("ready"))
    finally:
        worker.close()
        worker._thread.join(timeout=4)
    assert not worker._thread.is_alive()
    assert released.is_set() and host.unsubscribed
    transcriber.aclose.assert_awaited_once()


def test_worker_separates_recognition_and_command_processing_timing(monkeypatch):
    from pytrain_mcp import pycab_voice

    clock = iter([10.0, 10.12, 10.15, 10.19])
    monkeypatch.setattr(pycab_voice, "perf_counter", lambda: next(clock))
    events, observed = Queue(), []

    def publish(event):
        observed.append(event)
        events.put(event)

    transcriber = SimpleNamespace(
        start=AsyncMock(),
        aclose=AsyncMock(),
        transcribe=AsyncMock(return_value="Select engine 737"),
    )
    session = SimpleNamespace(
        state=SimpleNamespace(generation=0),
        close=AsyncMock(),
        cancel=AsyncMock(),
        submit=AsyncMock(
            return_value=SimpleNamespace(kind="selection", text="Selected engine 737.")
        ),
    )

    async def factory(_approve):
        return session

    worker = LocalVoiceWorker(
        None,
        None,
        Monitor(),
        publish,
        transcriber_factory=lambda: transcriber,
        session_factory=factory,
    )
    worker.start()
    try:
        next_event(events, "state", lambda event: event.get("ready"))
        worker.submit(worker.begin(), b"fake-audio")
        finished = next_event(events, "state", lambda event: "command_seconds" in event)
        assert finished["recognition_seconds"] == pytest.approx(0.12)
        assert finished["command_seconds"] == pytest.approx(0.04)
        assert finished["model_requests"] == 0 and finished["local_control"]
        heard = next(i for i, event in enumerate(observed) if event["kind"] == "transcript")
        processing = next(
            i for i, event in enumerate(observed) if event.get("message") == "Sending command…"
        )
        assert heard < processing
    finally:
        worker.close()
        worker._thread.join(timeout=4)
    assert not worker._thread.is_alive()


@pytest.mark.parametrize(
    "phrase", ["Switch focus", "Change active Pane", "Toggle the focused panel", "Swap panes"]
)
def test_focus_requests_are_local_complete_utterances(phrase):
    from pytrain_mcp.pycab_voice import focus_request

    assert focus_request(phrase) == "toggle"


def test_focus_does_not_capture_layout_switches_or_compounds():
    from pytrain_mcp.feedback import command_feedback
    from pytrain_mcp.pycab_voice import focus_request

    for phrase in (
        "Throw switch 12 out",
        "Do not switch focus",
        "Switch focus and start engine 88",
    ):
        assert focus_request(phrase) is None
    assert command_feedback("Bell queued. Physical execution is not confirmed.") == "Bell sent."
