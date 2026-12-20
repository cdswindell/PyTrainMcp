"""Bounded RX-only command observation, never physical execution confirmation.

No wire nonce exists: an identical delayed or external command arriving inside
an armed window cannot be uniquely attributed to this sender.
"""

from collections import OrderedDict
from threading import RLock, Timer
from time import monotonic
from uuid import uuid4


def _dispatcher():
    from pytrain.comm.command_listener import CommandDispatcher

    return CommandDispatcher.get() if CommandDispatcher.is_built() else None


def _decode(wire):
    from pytrain.protocol.command_req import CommandReq

    return CommandReq.from_bytes(wire)


class _Watch:
    def __init__(self, monitor, scope, address, operation):
        self.monitor = monitor
        self.receipt_id = uuid4().hex
        self.scope, self.address, self.operation = scope, address, operation
        self.state = "unavailable"
        self.started = None
        self.timer = None
        self.dispatcher = None
        self.topic = None
        self.wire = None
        self.subscribed = False

    def snapshot(self):
        self.monitor._expire(self)
        with self.monitor._lock:
            return {
                "receipt_id": self.receipt_id,
                "status": self.state,
                "scope": self.scope,
                "tmcc_id": self.address,
                "operation": self.operation,
            }

    def begin(self):
        self.monitor._begin(self)

    def cancel(self):
        self.monitor._finish(self, "unavailable")

    def observe(self, command):
        self.monitor._observe(self, command)


class CommandEchoMonitor:
    def __init__(
        self,
        on_confirmed,
        *,
        dispatcher=None,
        decoder=None,
        timer_factory=Timer,
        clock=monotonic,
        timeout=10.0,
        max_records=32,
    ):
        if timeout <= 0 or not 1 <= max_records <= 32:
            raise ValueError("Invalid echo observation bounds")
        self._on_confirmed = on_confirmed
        self._dispatcher = dispatcher
        self._decoder = decoder or _decode
        self._timer_factory, self._clock = timer_factory, clock
        self._timeout, self._limit = timeout, max_records
        self._lock = RLock()
        self._records = OrderedDict()
        self._closed = False

    def _detach(self, watch):
        # Never call a dispatcher while holding our lock: dispatchers invoke
        # subscribers while owning their own channel lock.
        with self._lock:
            subscribed, dispatcher, topic = watch.subscribed, watch.dispatcher, watch.topic
        if subscribed:
            try:
                dispatcher.unsubscribe(watch.observe, *topic)
            except Exception:
                return  # Retain the owner and retry on arm/close.
            with self._lock:
                watch.subscribed = False

    def _finish(self, watch, state):
        with self._lock:
            if watch.state != "pending":
                timer = None
            else:
                watch.state = state
                timer, watch.timer = watch.timer, None
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                pass
        self._detach(watch)

    def _expire(self, watch):
        with self._lock:
            expired = (
                watch.state == "pending"
                and watch.started is not None
                and self._clock() - watch.started >= self._timeout
            )
        if expired:
            self._finish(watch, "unavailable")

    def arm(self, request, *, scope, tmcc_id, action):
        watch = _Watch(self, scope, tmcc_id, action.split("_", 1)[0])
        with self._lock:
            records = list(self._records.values())
        for old in records:
            self._expire(old)
            if old.state != "pending":
                self._detach(old)
        with self._lock:
            for key, old in list(self._records.items()):
                if len(self._records) < self._limit:
                    break
                if old.state != "pending" and not old.subscribed:
                    del self._records[key]
            if self._closed or len(self._records) >= self._limit:
                return watch
            self._records[watch.receipt_id] = watch
        try:
            if not action.startswith(("startup_", "shutdown_")):
                return watch
            wire = bytes(request.as_bytes)
            canonical = self._decoder(wire)
            if canonical.address != tmcc_id or canonical.scope.name.lower() != scope:
                return watch
            topic = (canonical.scope, canonical.address, canonical.command)
            if canonical.is_data:
                topic += (canonical.data,)
            dispatcher = self._dispatcher if self._dispatcher is not None else _dispatcher()
            if dispatcher is None:
                return watch
            with self._lock:
                if self._closed:
                    return watch
                watch.wire, watch.topic, watch.dispatcher = wire, topic, dispatcher
                watch.state = "pending"
            dispatcher.subscribe(watch.observe, *topic)
            with self._lock:
                watch.subscribed = True
                inactive = self._closed or watch.state != "pending"
            if inactive:
                watch.cancel()
        except Exception:
            # A failing subscribe may have registered first: retain its owner.
            with self._lock:
                watch.subscribed = watch.dispatcher is not None
            watch.cancel()
        return watch

    def _begin(self, watch):
        with self._lock:
            if self._closed or watch.state != "pending" or watch.started is not None:
                return
            watch.started = self._clock()
            try:
                timer = self._timer_factory(self._timeout, lambda: self._expire(watch))
                timer.daemon = True
                watch.timer = timer
            except Exception:
                timer = None
        if timer is None:
            watch.cancel()
            return
        try:
            timer.start()
        except Exception:
            watch.cancel()

    def _observe(self, watch, command):
        try:
            wire = bytes(command.as_bytes)
            eligible = command.is_tmcc_rx is True
            topic = (command.scope, command.address, command.command)
            if command.is_data:
                topic += (command.data,)
        except Exception:
            return
        with self._lock:
            if watch.started is not None and self._clock() - watch.started >= self._timeout:
                if watch.state == "pending":
                    watch.state = "unavailable"
            match = (
                not self._closed
                and watch.state == "pending"
                and watch.started is not None
                and eligible
                and wire == watch.wire
                and topic == watch.topic
            )
            if not match:
                return
            watch.state = "confirmed"
            timer, watch.timer = watch.timer, None
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                pass
        # Callback can run under the dispatcher's channel lock. Detach later:
        # completed owners are retried by arm/close, never block dispatch here.
        try:
            self._on_confirmed(watch.receipt_id)
        except Exception:
            pass

    def status(self, receipt_id):
        with self._lock:
            watch = self._records.get(receipt_id)
        return watch.snapshot()["status"] if watch is not None else None

    def close(self):
        with self._lock:
            self._closed = True
            watches = list(self._records.values())
        for watch in watches:
            watch.cancel()
        with self._lock:
            return all(not watch.subscribed for watch in watches)
