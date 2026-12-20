"""Native provider tests use no PyTrain import, sockets, GPIO or real equipment."""

import asyncio
import os
import threading
from collections.abc import Iterable
from typing import Any

import pytest

from pytrain_mcp.backend import BackendError, Scope
from pytrain_mcp.native import NativeBackend

SCOPES: dict[Scope, str] = {
    "engine": "ENGINE",
    "train": "TRAIN",
    "accessory": "ACC",
    "switch": "SWITCH",
    "route": "ROUTE",
    "block": "BLOCK",
}


class State:
    def __init__(
        self,
        scope: str,
        address: int,
        *,
        raw: dict[str, Any] | None = None,
        deleted: bool = False,
        known: bool = True,
    ):
        self.scope = scope
        self.address = address
        self.road_name = "Test engine"
        self.road_number = "0088"
        self.is_deleted = deleted
        self.is_known = known
        self.synchronizer = threading.Condition()
        self.is_unknown = False
        self.is_rpm = True
        self.record_no = raw.get("record_no") if raw else None
        self.aux_state = None
        self.raw = raw or {}

    def as_dict(self) -> dict[str, Any]:
        return dict(self.raw)


class Store:
    def __init__(self, states: Iterable[State] = ()):
        self.states = {(s.scope, s.address): s for s in states}
        self.errors_left = 0
        self.list_calls = 0

    def query(self, scope: str, address: int) -> State | None:
        # An upstream road-number alias or other incidental key is possible.
        return self.states.get((scope, address))

    def get_all(self, scope: str) -> list[State]:
        self.list_calls += 1
        if self.errors_left:
            self.errors_left -= 1
            raise RuntimeError("dictionary changed size during iteration")
        return [state for (s, _), state in self.states.items() if s == scope]

    def get_state(self, *args, **kwargs):
        raise AssertionError("A native read must not call a potentially creating lookup")


class Runtime:
    def __init__(self, *, synced=True, is_client=True, states: list[State] | None = None):
        self.store = Store(states or [])
        self.synced = synced
        self.is_client = is_client
        self.admin_exit_requested = False
        self.shutdown_calls = 0

    def is_synchronized(self):
        return self.synced

    def shutdown(self):
        self.shutdown_calls += 1


def make_backend(runtime: Runtime, **kwargs) -> NativeBackend:
    return NativeBackend(runtime_factory=lambda _, **kwargs: runtime, scope_map=SCOPES, **kwargs)


@pytest.mark.parametrize(
    ("kwargs", "suffix"),
    [
        ({"server": "localhost"}, ["-server", "localhost"]),
        ({"server": "127.0.0.1:5160"}, ["-server", "127.0.0.1", "-server_port", "5160"]),
        ({"discover": True}, ["-client"]),
        ({"base": "192.168.1.50:5000"}, ["-base", "192.168.1.50:5000"]),
        ({"base": ""}, ["-base"]),
        ({"base": "", "ser2": True}, ["-base", "-ser2"]),
        (
            {"base": "192.168.1.50", "ser2": True, "echo": True, "debug": True},
            ["-base", "192.168.1.50", "-ser2", "-echo", "-debug"],
        ),
        ({"discover": True, "echo": True, "debug": True}, ["-client", "-echo", "-debug"]),
    ],
)
def test_native_mode_arguments_and_lifecycle(monkeypatch, kwargs, suffix):
    monkeypatch.delenv("PYTRAIN_DISABLE_SELF_UPDATE", raising=False)
    calls = []
    runtime = Runtime(is_client="base" not in kwargs)

    def factory(args, *, gui_owns_admin_lifecycle):
        assert gui_owns_admin_lifecycle is True
        assert os.environ["PYTRAIN_DISABLE_SELF_UPDATE"] == "1"
        calls.append(args)
        return runtime

    backend = NativeBackend(
        runtime_factory=factory,
        scope_map=SCOPES,
        **kwargs,
    )
    assert not calls
    assert "PYTRAIN_DISABLE_SELF_UPDATE" not in os.environ

    async def check():
        await backend.start()
        await backend.aclose()
        await backend.aclose()
        with pytest.raises(BackendError, match="cannot be restarted"):
            await backend.start()

    asyncio.run(check())
    assert calls == [["-api", "-headless", "-no_wait", "-no_cache_sync", *suffix]]
    assert runtime.shutdown_calls == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"server": "localhost", "discover": True},
        {"base": "10.0.0.1", "server": "localhost"},
        {"discover": True, "ser2": True},
        {"server": "localhost", "ser2": True},
        {"runtime": object(), "echo": True},
        {"runtime": object(), "debug": True},
        {"runtime": object(), "ser2": True},
        {"server": "-base"},
        {"server": "https://example.com"},
        {"server": "localhost:0"},
        {"server": "localhost:70000"},
        {"server": "::1"},
        {"base": "my-base"},
        {"base": "192.168.1.1:abc"},
        {"server": ""},
        {"server": "localhost", "startup_timeout": 0},
        {"server": "localhost", "startup_timeout": float("nan")},
    ],
)
def test_reject_invalid_configuration(kwargs):
    with pytest.raises(ValueError):
        NativeBackend(**kwargs)


def test_roster_aliases_unknowns_deleted_and_exact_queries(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    engine = State(
        "ENGINE",
        88,
        raw={
            "speed": 255,
            "target_speed": 15,
            "record_no": 255,
            "direction": "forward",
            "private_url": "omit me",
        },
    )
    runtime = Runtime(
        states=[
            engine,
            State("ENGINE", 2, raw={"speed": 0}),
            State("ENGINE", 77, deleted=True),
            State("ENGINE", 9999, raw={"speed": 9}),
            State("TRAIN", 88, raw={"speed": 4, "components": {12: "member"}}),
        ],
    )
    runtime.store.states[("ENGINE", 2021)] = engine
    runtime.store.errors_left = 1
    backend = make_backend(runtime, server="localhost")

    async def check():
        await backend.start()
        try:
            roster = await backend.list_components("engine")
            assert [s["tmcc_id"] for s in roster] == [2, 88, 9999]
            assert runtime.store.list_calls == 2
            assert roster[0]["speed"] == 0
            assert roster[1]["speed"] is None
            assert roster[1]["road_number"] == "0088"
            assert roster[1]["target_speed"] == 15
            assert roster[1]["record_no"] == 255
            assert "private_url" not in roster[1]
            assert (await backend.get_component("engine", 88))["scope"] == "engine"
            train = await backend.get_component("train", 88)
            assert train["scope"] == "train"
            assert train["components"] == {"12": "member"}
            for invalid in (2021, 77, 10000, True):
                with pytest.raises(BackendError):
                    await backend.get_component("engine", invalid)
            with pytest.raises(BackendError):
                await backend.get_component("switch", 100)
        finally:
            await backend.aclose()

    asyncio.run(check())


def test_switch_route_accessory_and_unknown_block(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    switch = State("SWITCH", 2, raw={"state": "thru"})
    route = State(
        "ROUTE",
        4,
        raw={
            "active": False,
            "switches": [{"switch": 2, "position": "out", "unwanted": "discard"}],
            "routes": [{"route": 9}],
        },
    )
    accessory = State("ACC", 5, raw={"type": "accessory controller", "state": "off"})
    block = State("BLOCK", 8, raw={"is_occupied": False}, known=False)
    runtime = Runtime(states=[switch, route, accessory, block])
    backend = make_backend(runtime, server="localhost")

    async def check():
        await backend.start()
        try:
            assert (await backend.get_component("switch", 2))["state"] == "thru"
            route_info = await backend.get_component("route", 4)
            assert route_info["active"] is False
            assert route_info["switches"] == [{"switch": 2, "position": "out"}]
            assert route_info["routes"] == [{"route": 9}]
            accessory_info = await backend.get_component("accessory", 5)
            assert accessory_info["scope"] == "accessory"
            assert accessory_info["type"] == "accessory controller"
            assert accessory_info["state"] is None
            block_info = await backend.get_component("block", 8)
            assert block_info["tmcc_id"] == 8
            assert block_info["block_id"] == 8
            assert block_info["is_occupied"] is None
        finally:
            await backend.aclose()

    asyncio.run(check())


def test_fails_closed_before_sync_and_during_resync(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    runtime = Runtime(synced=False)
    backend = make_backend(runtime, server="localhost", startup_timeout=1)

    async def check():
        with pytest.raises(BackendError):
            await backend.list_components("engine")
        startup = asyncio.create_task(backend.start())
        await asyncio.sleep(0.01)
        with pytest.raises(BackendError):
            await backend.list_components("engine")
        runtime.synced = True
        await startup
        try:
            assert await backend.list_components("engine") == []
            runtime.synced = False
            with pytest.raises(BackendError):
                await backend.list_components("engine")
            runtime.synced = True
            assert await backend.list_components("engine") == []
            runtime.admin_exit_requested = True
            with pytest.raises(BackendError):
                await backend.list_components("engine")
        finally:
            await backend.aclose()

    asyncio.run(check())


def test_sync_timeout_shuts_down_the_runtime(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    runtime = Runtime(synced=False)
    backend = make_backend(runtime, server="localhost", startup_timeout=0.05)

    async def check():
        with pytest.raises(BackendError, match="Timed out"):
            await backend.start()
        with pytest.raises(BackendError):
            await backend.list_components("engine")

    asyncio.run(check())
    assert runtime.shutdown_calls == 1


def test_blocked_constructor_does_not_prevent_event_loop_exit(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    entered = threading.Event()
    release = threading.Event()
    runtime = Runtime()

    def factory(_, **kwargs):
        entered.set()
        release.wait(timeout=2)
        return runtime

    backend = NativeBackend(
        server="localhost",
        runtime_factory=factory,
        scope_map=SCOPES,
        startup_timeout=0.05,
    )

    async def check():
        with pytest.raises(BackendError, match="Timed out"):
            await backend.start()
        await backend.aclose()

    try:
        asyncio.run(check())
        assert entered.is_set()
        assert runtime.shutdown_calls == 0
    finally:
        release.set()
    # The daemon call notices abandonment and cleans up its late return.
    assert _wait_for_shutdown(runtime)


def _wait_for_shutdown(runtime: Runtime) -> bool:
    import time

    deadline = time.monotonic() + 2
    while runtime.shutdown_calls == 0 and time.monotonic() < deadline:
        time.sleep(0.005)
    return runtime.shutdown_calls == 1


def test_native_system_exit_is_translated(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")

    def factory(_, **kwargs):
        raise SystemExit(2)

    backend = NativeBackend(server="localhost", runtime_factory=factory, scope_map=SCOPES)

    async def check():
        with pytest.raises(BackendError):
            await backend.start()

    asyncio.run(check())


def test_snapshot_lock_timeout_fails_closed(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    engine = State("ENGINE", 88)
    runtime = Runtime(states=[engine])
    backend = make_backend(runtime, server="localhost", read_timeout=0.05)

    async def check():
        await backend.start()
        with engine.synchronizer:
            with pytest.raises(BackendError, match="timed out"):
                await backend.list_components("engine")
        with pytest.raises(BackendError):
            await backend.list_components("engine")
        await backend.aclose()

    asyncio.run(check())


def test_unknown_motion_and_route_values_are_not_fabricated(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    engine = State("ENGINE", 60, raw={"rpm": 0, "speed": 0}, known=False)
    train = State("TRAIN", 2, raw={"flags": 0, "components": {}}, known=False)
    route = State("ROUTE", 1, raw={"active": True, "routes": [], "switches": []}, known=False)
    runtime = Runtime(states=[engine, train, route])
    backend = make_backend(runtime, server="localhost")

    async def check():
        await backend.start()
        try:
            engine_info = await backend.get_component("engine", 60)
            assert engine_info["speed"] is None
            assert engine_info["rpm"] is None
            train_info = await backend.get_component("train", 2)
            assert train_info["flags"] is None
            assert train_info["components"] is None
            route_info = await backend.get_component("route", 1)
            assert route_info["active"] is None
            assert route_info["routes"] is None
            assert route_info["switches"] is None
        finally:
            await backend.aclose()

    asyncio.run(check())


def test_remote_exit_owns_teardown(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    runtime = Runtime()
    backend = make_backend(runtime, server="localhost")

    async def check():
        await backend.start()
        # This represents the upstream administrative path taking charge of
        # shutdown, not an MCP tool accepting host-administration requests.
        runtime.admin_exit_requested = True
        with pytest.raises(BackendError, match="unavailable"):
            await backend.list_components("engine")
        await backend.aclose()

    asyncio.run(check())
    assert runtime.shutdown_calls == 0


def test_cancelled_read_fails_closed(monkeypatch):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    engine = State("ENGINE", 88)
    runtime = Runtime(states=[engine])
    backend = make_backend(runtime, server="localhost")

    async def check():
        await backend.start()
        try:
            with engine.synchronizer:
                task = asyncio.create_task(backend.list_components("engine"))
                # The worker has to wait for the component lock.
                await asyncio.sleep(0.05)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            with pytest.raises(BackendError, match="not synchronized"):
                await backend.list_components("engine")
        finally:
            await backend.aclose()

    asyncio.run(check())


@pytest.mark.parametrize("scope,native_scope", [("engine", "ENGINE"), ("train", "TRAIN")])
def test_native_speed_preview_is_exact_and_read_only(monkeypatch, scope, native_scope):
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    state = State(native_scope, 60, raw={"control": "legacy", "speed": 40, "target_speed": 20})
    runtime = Runtime(states=[state])
    runtime.store.states[(native_scope, 737)] = state
    backend = make_backend(runtime, server="localhost")

    async def exercise():
        await backend.start()
        try:
            assert await backend.preview_engine_speed(scope, 60, 10) == {
                "scope": scope,
                "tmcc_id": 60,
                "requested_speed": 10,
                "current_speed": 40,
                "target_speed": 20,
            }
            for address in (737, 88, True):
                with pytest.raises(BackendError):
                    await backend.preview_engine_speed(scope, address, 10)
            state.raw["speed"] = 255
            assert (await backend.preview_engine_speed(scope, 60, 10))["current_speed"] is None
        finally:
            await backend.aclose()

    asyncio.run(exercise())


def test_partial_engine_state_retains_reported_protocol_limits_and_unknown_values():
    state = State(
        "ENGINE",
        88,
        raw={"control": "legacy", "speed": None, "labor": 12, "max_speed": 120, "speed_limit": 80},
        known=False,
    )
    state.road_name = None
    state.road_number = None
    backend = make_backend(Runtime(states=[state]), server="localhost")

    async def exercise():
        await backend.start()
        try:
            row = await backend.get_component("engine", 88)
            assert row["is_known"] is False and row["speed"] is None
            assert row["control"] == "legacy" and row["labor"] is None
            assert row["max_speed"] == 120 and row["speed_limit"] == 80
            preview = await backend.preview_engine_speed("engine", 88, 50)
            assert preview["requested_speed"] == 50 and preview["current_speed"] is None
            with pytest.raises(BackendError, match="limit"):
                await backend.preview_engine_speed("engine", 88, 90)
        finally:
            await backend.aclose()

    asyncio.run(exercise())
