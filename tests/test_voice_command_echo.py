"""Lifecycle UI status follows native echo receipts, never physical-state prose."""

from queue import Queue
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_pycab_voice_worker import Monitor, next_event

from pytrain_mcp.pycab_voice import LocalVoiceWorker


class Echoes:
    def __init__(self, *, on_confirmed):
        self.callback = on_confirmed
        self.states = {"shutdown-a": "pending"}
        self.closed = False

    def status(self, receipt_id):
        return self.states.get(receipt_id)

    def confirm(self, receipt_id):
        self.states[receipt_id] = "confirmed"
        self.callback(receipt_id)

    def close(self):
        self.closed = True


def response(*, status="submitted", include_echo=True):
    receipt = {"scope": "engine", "tmcc_id": 737, "status": status}
    if include_echo:
        receipt["command_echo"] = {"receipt_id": "shutdown-a", "status": "confirmed"}
    result = SimpleNamespace(
        status="completed",
        text="Shutdown queued. Physical execution is not confirmed.",
        local_control=True,
        executions=(
            SimpleNamespace(
                invocation=SimpleNamespace(name="shutdown_engine", read_only=False),
                output=receipt,
            ),
        ),
    )
    return SimpleNamespace(result=result, text="")


def start_worker(reply, *, early_confirmation=False):
    events = Queue()
    transcriber = SimpleNamespace(
        start=AsyncMock(), aclose=AsyncMock(), transcribe=AsyncMock(return_value="Shut down")
    )
    session = SimpleNamespace(
        state=SimpleNamespace(generation=0), close=AsyncMock(), cancel=AsyncMock()
    )
    echoes = []

    def echo_factory(**kwargs):
        value = Echoes(**kwargs)
        echoes.append(value)
        return value

    async def submit(*_args, **_kwargs):
        if early_confirmation:
            echoes[0].confirm("shutdown-a")
        return reply

    session.submit = submit

    async def factory(_approve):
        return session

    worker = LocalVoiceWorker(
        None,
        None,
        Monitor(),
        events.put,
        transcriber_factory=lambda: transcriber,
        session_factory=factory,
        command_echo_factory=echo_factory,
    )
    worker.start()
    next_event(events, "state", lambda event: event.get("ready"))
    worker.submit(worker.begin(), b"fake audio")
    return worker, events, echoes[0]


def stop_worker(worker):
    worker.close()
    worker._thread.join(timeout=4)
    assert not worker._thread.is_alive()


def test_sent_status_waits_for_monitor_confirmation_and_retains_generation():
    worker, events, echoes = start_worker(response())
    try:
        pending = next_event(events, "command_status", lambda event: event.get("initial"))
        assert pending["message"] == "Shutdown sent to Engine 737..."
        assert pending["command_generation"] == worker.command_generation
        # A tool payload saying confirmed cannot bypass the native observer.
        assert "Confirmed" not in pending["message"]
        echoes.confirm("shutdown-a")
        confirmed = next_event(events, "command_status", lambda event: not event.get("initial"))
        assert confirmed["message"] == "Shutdown sent to Engine 737. Confirmed."
        assert confirmed["receipt_id"] == pending["receipt_id"]
        assert confirmed["command_generation"] == pending["command_generation"]
    finally:
        stop_worker(worker)
    assert echoes.closed


def test_echo_arriving_before_response_is_not_lost():
    worker, events, _ = start_worker(response(), early_confirmation=True)
    try:
        initial = next_event(events, "command_status", lambda event: event.get("initial"))
        assert initial["message"] == "Shutdown sent to Engine 737. Confirmed."
    finally:
        stop_worker(worker)


def test_old_or_wrong_receipt_cannot_overwrite_a_new_utterance():
    worker, events, echoes = start_worker(response())
    try:
        next_event(events, "command_status")
        next_event(events, "state", lambda event: event.get("ready"))
        old_generation = worker.command_generation
        assert worker.begin() is not None
        assert worker.command_generation > old_generation
        echoes.confirm("shutdown-a")
        echoes.confirm("another-command")
        barrier = Event()
        worker._loop.call_soon_threadsafe(barrier.set)
        assert barrier.wait(4)
        assert not any(event["kind"] == "command_status" for event in list(events.queue))
    finally:
        stop_worker(worker)


@pytest.mark.parametrize("status", ["expired", "unavailable", "pending"])
def test_unobserved_receipt_never_claims_confirmation(status):
    events = []
    worker = LocalVoiceWorker(None, None, Monitor(), events.append, command_echo_factory=Echoes)
    worker._command_echo.states["shutdown-a"] = status
    try:
        assert worker._present_lifecycle_receipt(response())
        assert events[-1]["message"] == "Shutdown sent to Engine 737..."
    finally:
        worker.close()


def test_no_echo_service_keeps_concise_pending_message():
    events = []
    worker = LocalVoiceWorker(None, None, Monitor(), events.append, command_echo_factory=Echoes)
    try:
        assert worker._present_lifecycle_receipt(response(include_echo=False))
        assert events[-1] == {"kind": "message", "message": "Shutdown sent to Engine 737..."}
    finally:
        worker.close()


def test_simulation_does_not_become_sent_or_confirmed():
    events = []
    worker = LocalVoiceWorker(None, None, Monitor(), events.append, command_echo_factory=Echoes)
    try:
        assert not worker._present_lifecycle_receipt(response(status="simulated"))
        assert not events
    finally:
        worker.close()


def test_echo_close_failure_does_not_prevent_worker_shutdown():
    worker = LocalVoiceWorker(
        None, None, Monitor(), lambda _event: None, command_echo_factory=Echoes
    )
    worker._command_echo.close = lambda: (_ for _ in ()).throw(RuntimeError("unsubscribe failed"))
    worker.close()
    assert worker._closed
