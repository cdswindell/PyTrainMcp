"""Pure fake subscriptions/clocks/timers: no PyTrain runtime or network."""

from types import SimpleNamespace

import pytest

from pytrain_mcp.command_echo import CommandEchoMonitor


class Command:
    scope = SimpleNamespace(name="ENGINE")
    address = 737
    command = "SHUTDOWN_DELAYED"
    data = 0
    is_data = False
    is_tmcc_rx = True
    as_bytes = b"shutdown737"


class Timer:
    def __init__(self, delay, callback):
        self.delay, self.callback = delay, callback
        self.cancelled = False

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True


class Dispatcher:
    def __init__(self):
        self.owners = []
        self.fail_unsubscribe = False

    def subscribe(self, callback, *topic):
        self.owners.append((callback, topic))

    def unsubscribe(self, callback, *topic):
        if self.fail_unsubscribe:
            raise RuntimeError("unsubscribe failed")
        self.owners.remove((callback, topic))

    def emit(self, command):
        for callback, _ in list(self.owners):
            callback(command)


def fixture(**kwargs):
    dispatcher = Dispatcher()
    events = []
    now = [10.0]
    monitor = CommandEchoMonitor(
        events.append,
        dispatcher=dispatcher,
        decoder=lambda wire: Command(),
        timer_factory=Timer,
        clock=lambda: now[0],
        **kwargs,
    )
    return monitor, dispatcher, events, now


def arm(monitor):
    return monitor.arm(Command(), scope="engine", tmcc_id=737, action="shutdown_delayed")


def test_exact_rx_confirms_once_during_send_window_and_topic_is_specific():
    monitor, dispatcher, events, _ = fixture()
    watch = arm(monitor)
    assert dispatcher.owners[0][1] == (Command.scope, 737, "SHUTDOWN_DELAYED")
    dispatcher.emit(Command())
    assert events == []  # Before begin: ignored even if already subscribed.
    watch.begin()
    dispatcher.emit(Command())
    dispatcher.emit(Command())
    assert events == [watch.receipt_id]
    assert watch.snapshot() == {
        "receipt_id": watch.receipt_id,
        "status": "confirmed",
        "scope": "engine",
        "tmcc_id": 737,
        "operation": "shutdown",
    }
    assert monitor.status(watch.receipt_id) == "confirmed"
    monitor.close()
    assert not dispatcher.owners


@pytest.mark.parametrize(
    "field,value",
    [
        ("is_tmcc_rx", False),
        ("is_tmcc_rx", 1),
        ("address", 88),
        ("command", "SHUTDOWN_IMMEDIATE"),
        ("data", 1),
        ("as_bytes", b"old"),
        ("scope", SimpleNamespace(name="TRAIN")),
    ],
)
def test_nonmatching_or_outbound_events_never_confirm(field, value):
    monitor, dispatcher, events, _ = fixture()
    watch = arm(monitor)
    watch.begin()
    command = Command()
    setattr(command, field, value)
    # Data is significant only on a data-bearing command.
    if field == "data":
        command.is_data = True
    dispatcher.emit(command)
    assert watch.snapshot()["status"] == "pending" and not events
    monitor.close()


def test_data_topic_and_canonical_decoder_alias_are_used():
    dispatcher = Dispatcher()
    decoded = Command()
    decoded.is_data, decoded.data = True, 3
    monitor = CommandEchoMonitor(
        lambda _: None, dispatcher=dispatcher, decoder=lambda wire: decoded, timer_factory=Timer
    )
    original = Command()
    original.command = "ALIAS"
    watch = monitor.arm(original, scope="engine", tmcc_id=737, action="shutdown_delayed")
    assert dispatcher.owners[0][1] == (Command.scope, 737, "SHUTDOWN_DELAYED", 3)
    watch.begin()
    dispatcher.emit(decoded)
    assert watch.snapshot()["status"] == "confirmed"
    monitor.close()


def test_expired_canceled_and_closed_watches_ignore_late_events():
    monitor, dispatcher, events, now = fixture()
    watch = arm(monitor)
    watch.begin()
    now[0] += 10
    assert monitor.status(watch.receipt_id) == "unavailable"
    dispatcher.emit(Command())
    second = arm(monitor)
    second.begin()
    second.cancel()
    dispatcher.emit(Command())
    monitor.close()
    assert not events
    assert arm(monitor).snapshot()["status"] == "unavailable"
    assert monitor.status("missing") is None


def test_failed_unsubscribe_retains_owner_and_close_retries():
    monitor, dispatcher, events, _ = fixture()
    watch = arm(monitor)
    watch.begin()
    dispatcher.fail_unsubscribe = True
    watch.cancel()
    monitor.close()
    assert len(dispatcher.owners) == 1
    dispatcher.emit(Command())
    assert not events
    dispatcher.fail_unsubscribe = False
    monitor.close()
    assert not dispatcher.owners


def test_capacity_is_bounded_even_when_unsubscribe_fails():
    monitor, dispatcher, _, _ = fixture(max_records=2)
    first, second = arm(monitor), arm(monitor)
    dispatcher.fail_unsubscribe = True
    first.cancel()
    second.cancel()
    assert arm(monitor).snapshot()["status"] == "unavailable"
    assert len(dispatcher.owners) == len(monitor._records) == 2
    dispatcher.fail_unsubscribe = False
    monitor.close()
    assert not dispatcher.owners


def test_subscription_and_timer_failures_are_unavailable():
    class Broken(Dispatcher):
        def subscribe(self, callback, *topic):
            super().subscribe(callback, *topic)
            raise RuntimeError("failed after registration")

    dispatcher = Broken()
    monitor = CommandEchoMonitor(
        lambda _: None, dispatcher=dispatcher, decoder=lambda wire: Command(), timer_factory=Timer
    )
    assert arm(monitor).snapshot()["status"] == "unavailable"
    assert not dispatcher.owners
    monitor.close()
    monitor, dispatcher, _, _ = fixture()
    monitor._timer_factory = lambda *args: (_ for _ in ()).throw(RuntimeError("timer"))
    watch = arm(monitor)
    watch.begin()
    assert watch.snapshot()["status"] == "unavailable"
    assert not dispatcher.owners


def test_callback_failure_does_not_revert_confirmation():
    monitor, dispatcher, _, _ = fixture()
    monitor._on_confirmed = lambda _: (_ for _ in ()).throw(RuntimeError("UI"))
    watch = arm(monitor)
    watch.begin()
    dispatcher.emit(Command())
    assert watch.snapshot()["status"] == "confirmed"
    monitor.close()


def test_default_dispatcher_lookup_never_builds(monkeypatch):
    from pytrain_mcp import command_echo

    monkeypatch.setattr(command_echo, "_dispatcher", lambda: None)
    monitor = CommandEchoMonitor(
        lambda _: None, decoder=lambda wire: Command(), timer_factory=Timer
    )
    assert arm(monitor).snapshot()["status"] == "unavailable"
    monitor.close()


@pytest.mark.parametrize("scope", ["engine", "train"])
@pytest.mark.parametrize("protocol", ["legacy", "tmcc", "cab-1"])
@pytest.mark.parametrize("action", ["startup_auto", "shutdown_auto", "shutdown_immediate"])
def test_real_native_lifecycle_echo_decoding_preserves_alias_scope_and_full_address(
    scope, protocol, action
):
    pytest.importorskip("pytrain")
    from pytrain.protocol.command_req import CommandReq

    from pytrain_mcp.controls import build_request

    address = 737 if protocol == "legacy" else 8
    request = build_request(scope, address, action, 0, {"control": protocol})
    dispatcher = Dispatcher()
    confirmed = []
    monitor = CommandEchoMonitor(confirmed.append, dispatcher=dispatcher, timer_factory=Timer)
    try:
        watch = monitor.arm(request, scope=scope, tmcc_id=address, action=action)
        watch.begin()
        received = CommandReq.from_bytes(request.as_bytes, from_tmcc_rx=True)
        dispatcher.emit(received)
        assert confirmed == [watch.receipt_id]
        assert watch.snapshot()["status"] == "confirmed"
    finally:
        monitor.close()
    assert not dispatcher.owners
