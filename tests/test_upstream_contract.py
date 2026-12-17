"""Optional compatibility checks against installed PyTrain, with no hardware I/O.

The standard MCP test matrix does not need PyTrain's dependencies. Native CI
installs the optional extra and sets PYTRAIN_MCP_REQUIRE_NATIVE_TESTS=1 so a
missing installation (or a failed import of an installed one) fails the job.
"""

import asyncio
import importlib.util
import inspect
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pytrain_mcp.backend import BackendError
from pytrain_mcp.native import NativeBackend


@pytest.fixture
def upstream(monkeypatch):
    if importlib.util.find_spec("pytrain") is None:
        if os.environ.get("PYTRAIN_MCP_REQUIRE_NATIVE_TESTS") == "1":
            pytest.fail("Native contract tests require the optional PyTrain dependency.")
        pytest.skip("Optional PyTrain dependency is not installed.")

    # An import failure with PyTrain installed is a compatibility failure,
    # not grounds to skip. Import core state models, not GPIO/GUI components.
    from pytrain import (
        AccessoryState,
        CommandReq,
        CommandScope,
        ComponentStateStore,
        EngineState,
        PyTrain,
        RouteState,
        SwitchState,
        TMCC1AuxCommandEnum,
        TMCC1SwitchCommandEnum,
        TrainState,
    )
    from pytrain.comm.comm_buffer import CommBuffer
    from pytrain.db.block_state import BlockState
    from pytrain.protocol.constants import LEGACY_CONTROL_TYPE, Direction

    def no_hardware(*args, **kwargs):
        raise AssertionError(
            "Contract tests must not open a native command buffer or transmit commands."
        )

    monkeypatch.setattr(CommBuffer, "build", no_hardware)
    monkeypatch.setattr(CommandReq, "send", no_hardware)
    assert PyTrain.current(False) is None
    assert not CommBuffer.is_built()
    assert not ComponentStateStore.is_built()
    yield SimpleNamespace(
        API=PyTrain,
        Store=ComponentStateStore,
        Engine=EngineState,
        Train=TrainState,
        Switch=SwitchState,
        Route=RouteState,
        Accessory=AccessoryState,
        Block=BlockState,
        scopes={
            "engine": CommandScope.ENGINE,
            "train": CommandScope.TRAIN,
            "switch": CommandScope.SWITCH,
            "route": CommandScope.ROUTE,
            "accessory": CommandScope.ACC,
            "block": CommandScope.BLOCK,
        },
        sync_scope=CommandScope.SYNC,
        legacy_control=LEGACY_CONTROL_TYPE,
        switch_thru=TMCC1SwitchCommandEnum.THRU,
        aux_on=TMCC1AuxCommandEnum.AUX1_OPT_ONE,
        l2r=Direction.L2R,
    )
    assert PyTrain.current(False) is None
    assert not CommBuffer.is_built()
    assert not ComponentStateStore.is_built()


@pytest.mark.parametrize(
    ("mode", "expected_server", "expected_base", "expected_server_port"),
    [
        ({"server": "layout.local:5511"}, "layout.local", None, 5511),
        ({"discover": True}, None, None, None),
        ({"base": "127.0.0.1:5555"}, None, ["127.0.0.1:5555"], None),
        ({"base": ""}, None, [], None),
        ({"base": "", "ser2": True}, None, [], None),
        (
            {"base": "127.0.0.1", "ser2": True, "echo": True, "debug": True},
            None,
            ["127.0.0.1"],
            None,
        ),
        ({"discover": True, "echo": True, "debug": True}, None, None, None),
    ],
)
def test_actual_pytrain_accepts_native_cli_arguments(
    upstream, mode, expected_server, expected_base, expected_server_port
):
    # Parse only, without constructing PyTrain or looking for servers.
    backend = NativeBackend(**mode)
    args = upstream.API.command_line_parser().parse_args(backend._args)
    assert args.api and args.headless and args.no_wait and args.no_cache_sync
    assert not args.repair
    assert args.ser2 == mode.get("ser2", False)
    assert args.echo == mode.get("echo", False)
    assert args.debug == mode.get("debug", False)
    assert args.buttons_file is None and args.replay_file is None
    assert args.server == expected_server
    assert args.base == expected_base
    if expected_server_port is not None:
        assert args.server_port == expected_server_port
    assert "gui_owns_admin_lifecycle" in inspect.signature(upstream.API.__init__).parameters
    assert isinstance(upstream.API.store, property)
    assert isinstance(upstream.API.is_client, property)
    assert isinstance(upstream.API.admin_exit_requested, property)


def test_actual_pytrain_synchronization_contract(upstream):
    fake_store = Mock(spec=upstream.Store)
    # Exercise the real method unbound. It must use a noncreating lookup of
    # the SYNC state, not connect, start a worker or refresh the Base.
    no_runtime = SimpleNamespace(_state_store=fake_store)
    fake_store.get_state.return_value = None
    assert upstream.API.is_synchronized(no_runtime) is False
    fake_store.get_state.assert_called_with(upstream.sync_scope, 99, False)
    status = Mock()
    status.is_synchronized.return_value = False
    fake_store.get_state.return_value = status
    assert upstream.API.is_synchronized(no_runtime) is False
    status.is_synchronized.return_value = True
    assert upstream.API.is_synchronized(no_runtime) is True


def test_native_reads_project_actual_pytrain_state_classes(upstream, monkeypatch):
    # Populate isolated, detached state objects. Setting test values directly
    # avoids native update() methods, which may try to request configuration.
    engine = upstream.Engine()
    engine._address = 737
    engine._road_name = "Test Railroad"
    engine._road_number = "0737"
    engine.initialize(engine.scope, 737)
    engine._is_known = True
    engine.comp_data._control_type = upstream.legacy_control
    engine.comp_data._speed = 25
    engine.comp_data._target_speed = 30
    engine._is_d4 = True
    engine._d4_rec_no = 255  # Valid record number; unlike a byte-valued unknown sentinel.

    unknown_engine = upstream.Engine()
    unknown_engine._address = 5
    unknown_engine.initialize(unknown_engine.scope, 5)
    # PyTrain's placeholder record reports defaults; the backend must not
    # present defaults as observed state before the component is known.
    assert unknown_engine.is_known is False

    train = upstream.Train()
    train._address = 3233
    switch = upstream.Switch()
    switch._address = 8
    switch._state = upstream.switch_thru
    switch._is_known = True
    route = upstream.Route()
    route._address = 9
    accessory = upstream.Accessory()
    accessory._address = 7
    accessory._aux_state = upstream.aux_on
    accessory._is_known = True
    block = upstream.Block()
    block._address = block._block_id = 99
    block._direction = upstream.l2r
    block._occupied = True
    block._occupied_by = engine
    block._block_req = object()
    unknown_block = upstream.Block()
    unknown_block._address = 2

    states = {
        upstream.scopes["engine"]: [engine, unknown_engine],
        upstream.scopes["train"]: [train],
        upstream.scopes["switch"]: [switch],
        upstream.scopes["route"]: [route],
        upstream.scopes["accessory"]: [accessory],
        upstream.scopes["block"]: [block, unknown_block],
    }
    store = Mock(spec=upstream.Store)
    store.get_all.side_effect = lambda scope: states[scope]

    def query(scope, address):
        if scope == upstream.scopes["engine"] and address == 6001:
            return engine  # Simulate the alternate key used for a road number.
        return next((state for state in states[scope] if state.address == address), None)

    store.query.side_effect = query
    runtime = SimpleNamespace(
        store=store,
        is_client=True,
        admin_exit_requested=False,
        is_synchronized=Mock(return_value=True),
        shutdown=Mock(),
    )
    monkeypatch.setenv("PYTRAIN_DISABLE_SELF_UPDATE", "1")
    backend = NativeBackend(
        server="127.0.0.1",
        runtime_factory=lambda _args, **_kwargs: runtime,
        scope_map=upstream.scopes,
    )

    async def exercise_reads():
        await backend.start()
        try:
            engine_list = await backend.list_components("engine")
            assert [state["tmcc_id"] for state in engine_list] == [5, 737]
            unset, configured = engine_list
            assert not unset["is_known"]
            assert unset["speed"] is None and unset["rpm"] is None
            assert configured["is_known"]
            assert configured["road_number"] == "0737"
            assert configured["speed"] == 25 and configured["target_speed"] == 30
            assert configured["control"] == "legacy"
            assert configured["record_no"] == 255
            assert await backend.get_component("engine", 737) == configured
            with pytest.raises(BackendError):
                await backend.get_component("engine", 6001)
            train_state = await backend.get_component("train", 3233)
            assert train_state["components"] is None and train_state["speed"] is None
            assert (await backend.get_component("switch", 8))["state"] == "thru"
            route_state = await backend.get_component("route", 9)
            assert route_state["active"] is None and route_state["switches"] is None
            assert (await backend.get_component("accessory", 7))["aux"] == "aux1_opt_one"
            block_state = await backend.get_component("block", 99)
            assert block_state["block_id"] == 99 and block_state["is_occupied"] is True
            assert block_state["occupied_by"] == {"scope": "engine", "tmcc_id": 737}
            assert (await backend.get_component("block", 2))["is_occupied"] is None
            with pytest.raises(BackendError):
                await backend.get_component("block", 100)
            runtime.is_synchronized.return_value = False
            with pytest.raises(BackendError):
                await backend.list_components("engine")
        finally:
            await backend.aclose()

    asyncio.run(exercise_reads())
    store.get_state.assert_not_called()
    store.component.assert_not_called()
    runtime.shutdown.assert_called_once()


def test_attached_backend_uses_actual_runtime_and_buffer_accessors(upstream, monkeypatch):
    from threading import Lock

    from pytrain.comm.comm_buffer import CommBuffer

    # Allocate, but do not initialize, a native runtime. Its public accessors
    # and real synchronization implementation operate over isolated test state.
    runtime = object.__new__(upstream.API)
    runtime._state_store = Mock(spec=upstream.Store)
    runtime._state_store.get_state.return_value.is_synchronized.return_value = True
    runtime._state_store.get_all.return_value = []
    runtime._admin_state_lock = Lock()
    runtime._exit_requested = False
    runtime._shutdown_started = False
    runtime._tmcc_buffer = object()
    shutdown = Mock(side_effect=AssertionError("borrower attempted to shut down host"))
    with monkeypatch.context() as patch:
        patch.setattr(upstream.API, "_current", runtime)
        patch.setattr(upstream.API, "shutdown", shutdown)
        patch.setattr(CommBuffer, "_instance", runtime.tmcc_buffer)

        async def check():
            async with NativeBackend.attach(runtime) as backend:
                assert await backend.list_components("engine") == []
                runtime._state_store.get_all.assert_called_once_with(upstream.scopes["engine"])
                runtime._shutdown_started = True
                with pytest.raises(BackendError, match="shutting down"):
                    await backend.list_components("engine")
            shutdown.assert_not_called()

        asyncio.run(check())


def test_public_echo_property_updates_listener_subscriptions(upstream):
    api = upstream.API
    runtime = SimpleNamespace(_echo=False, _tmcc_listener=Mock(), _pdi_buffer=Mock())
    runtime._enable_echo = lambda: api._enable_echo(runtime)
    runtime._disable_echo = lambda: api._disable_echo(runtime)
    api.echo.fset(runtime, True)
    api.echo.fset(runtime, True)  # Idempotent: no duplicate subscriptions.
    assert api.echo.fget(runtime) is True
    runtime._tmcc_listener.listen_for.assert_called_once()
    runtime._pdi_buffer.listen_for.assert_called_once()
    api.echo.fset(runtime, False)
    api.echo.fset(runtime, False)
    assert api.echo.fget(runtime) is False
    runtime._tmcc_listener.unsubscribe.assert_called_once()
    runtime._pdi_buffer.unsubscribe.assert_called_once()
