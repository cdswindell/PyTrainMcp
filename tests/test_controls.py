"""Write tools are tested with in-memory transport and no live command delivery."""

import asyncio
from unittest.mock import Mock

import pytest
from mcp import Client

from pytrain_mcp.backend import BackendError
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


def test_write_tools_opt_in_metadata_and_validation():
    async def run():
        backend = DemoBackend()
        async with Client(create_server(backend)) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert "set_engine_speed" not in names
        async with Client(create_server(backend, write=True, demo=True)) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert (
                tools["set_engine_speed"].input_schema["properties"]["mode"]["default"] == "ramped"
            )
            for name in (
                "set_engine_speed",
                "set_railroad_speed",
                "stop_engine",
                "set_switch",
                "fire_route",
                "control_accessory",
                "set_engine_bell",
                "start_engine",
            ):
                assert tools[name].annotations.read_only_hint is False
            for args in (
                {"tmcc_id": True, "speed": 10},
                {"tmcc_id": 60, "speed": 200},
                {"tmcc_id": 60, "speed": 10, "mode": "bogus"},
                {"tmcc_id": 60, "speed": 10, "scope": "block"},
            ):
                assert (await client.call_tool("set_engine_speed", args)).is_error
            result = await client.call_tool("set_engine_bell", {"tmcc_id": 60, "state": "on"})
            assert result.structured_content["status"] == "simulated"
            result = await client.call_tool(
                "set_railroad_speed", {"tmcc_id": 1, "scope": "train", "speed": "normal"}
            )
            assert result.structured_content["simulated"] is True

    asyncio.run(run())


def test_real_encoding_protocol_limits_and_named_speeds():
    pytest.importorskip("pytrain")
    from pytrain.protocol.constants import CommandScope

    build_request = _direct_request

    for protocol, normal, ceiling in (("legacy", 145, 199), ("tmcc", 25, 31)):
        snapshot = {"control": protocol, "speed": 0}
        req = build_request("engine", 4, "railroad_normal", 0, snapshot)
        assert req.data == normal
        assert req.scope == CommandScope.ENGINE
        req = build_request("train", 4, "railroad_normal", 0, snapshot)
        assert req.data == normal
        assert req.scope == CommandScope.TRAIN
        assert req.as_bytes != build_request("engine", 4, "speed", normal, snapshot).as_bytes
        for action, data, change in (
            ("speed", ceiling + 1, {}),
            ("forward", 0, {"speed": 5}),
            ("reverse", 0, {"speed": None}),
            ("railroad_normal", 0, {"speed_limit": normal - 1}),
            ("speed", True, {}),
            ("bogus", 0, {}),
        ):
            with pytest.raises(BackendError):
                build_request("engine", 4, action, data, snapshot | change)
        assert build_request("engine", 4, "stop", 0, snapshot).data == 0
    for scope, action in (
        ("switch", "thru"),
        ("switch", "out"),
        ("route", "fire"),
        ("accessory", "aux1_on"),
        ("accessory", "aux2"),
    ):
        assert build_request(scope, 4, action, 0, {}).as_bytes
    with pytest.raises(BackendError):
        build_request("engine", 4, "bell_on", 0, {"control": "tmcc"})
    with pytest.raises(BackendError):
        build_request("engine", 4, "speed", 1, {"control": None})


def test_native_submits_once_and_rejects_disabled_missing_and_alias_ids(monkeypatch):
    from test_native import SCOPES, Runtime, State

    import pytrain_mcp.controls as controls
    from pytrain_mcp.native import NativeBackend

    request = Mock(data=0)
    builder = Mock(return_value=request)
    monkeypatch.setattr(controls, "build_request", builder)

    async def run():
        runtime = Runtime(states=[State("ENGINE", 4, raw={"control": "legacy", "speed": 0})])
        backend = NativeBackend(
            server="localhost",
            runtime_factory=lambda *a, **k: runtime,
            scope_map=SCOPES,
            write=True,
        )
        await backend.start()
        try:
            result = await backend.execute("engine", 4, "bell_on")
            assert result["status"] == "submitted"
            builder.assert_called_with(
                "engine", 4, "bell_on", 0, builder.call_args.args[4], mode="ramped"
            )
            request.send.assert_called_once_with()
            runtime.store.states[("ENGINE", 1234)] = runtime.store.states[("ENGINE", 4)]
            for address in (1234, 99, True):
                with pytest.raises(BackendError):
                    await backend.execute("engine", address, "bell_on")
            request.send.assert_called_once_with()
            request.send.side_effect = RuntimeError("private connection info")
            with pytest.raises(BackendError):
                await backend.execute("engine", 4, "bell_on")
            assert request.send.call_count == 2  # no retry after an uncertain send
        finally:
            await backend.aclose()
        disabled = NativeBackend(server="localhost")
        with pytest.raises(BackendError):
            await disabled.execute("engine", 4, "bell_on")

    asyncio.run(run())


def test_all_railroad_speeds_match_pytrain_tables():
    pytest.importorskip("pytrain")
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1_SPEED_MAP
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2_SPEED_MAP

    build_request = _direct_request

    names = ("stop_hold", "roll", "slow", "restricted", "medium", "limited", "normal", "highball")
    for protocol, table in (
        ("legacy", TMCC2_SPEED_MAP),
        ("tmcc", TMCC1_SPEED_MAP),
        ("cab-1", TMCC1_SPEED_MAP),
    ):
        for scope in ("engine", "train"):
            for name in names:
                request = build_request(scope, 4, "railroad_" + name, 0, {"control": protocol})
                assert request.data == table[name.upper()]


def _direct_request(scope, address, action, data, snapshot):
    from unittest.mock import patch

    from pytrain.db.component_state_store import ComponentStateStore
    from pytrain.db.engine_state import EngineState

    from pytrain_mcp.controls import build_request

    state = Mock(
        spec=EngineState,
        is_legacy=snapshot.get("control") == "legacy",
        speed=snapshot.get("speed", 0),
        speed_max=199,
    )
    with patch.object(ComponentStateStore, "get_state", return_value=state):
        request = build_request(scope, address, action, data, snapshot, mode="immediate")
    if hasattr(request, "mcp_target_speed"):
        request.data = request.mcp_target_speed
    return request


def test_ramping_and_direct_modes_use_upstream_lifecycle(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.db.component_state_store import ComponentStateStore
    from pytrain.db.engine_state import EngineState
    from pytrain.protocol.sequence.sequence_constants import SequenceCommandEnum
    from pytrain.protocol.sequence.speed_ramp import ramp_delay, ramp_increment

    from pytrain_mcp.controls import build_request

    for scope in ("engine", "train"):
        state = Mock(
            spec=EngineState,
            speed=0,
            is_legacy=True,
            is_remote_ramping=False,
            momentum=0,
            speed_max=199,
        )
        monkeypatch.setattr(ComponentStateStore, "get_state", lambda *a, **k: state)
        for action, data, target in (
            ("speed", 80, 80),
            ("railroad_normal", 0, 145),
            ("speed", 0, 0),
            ("railroad_stop_hold", 0, 0),
        ):
            req = build_request(scope, 4, action, data, {"control": "legacy"})
            assert req.command == SequenceCommandEnum.RAMP_SPEED_SEQ
            assert req.target_speed == target
            req.send()  # real upstream hook, mocked ramp owner: no hardware writes
            state.ramp_to.assert_called_with(target, dialog=False)
        for mode in ("absolute", "immediate"):
            req = build_request(scope, 4, "speed", 80, {"control": "legacy"}, mode=mode)
            assert req.command == SequenceCommandEnum.SET_SPEED_RPM
            req._on_before_send()  # cancellation occurs before speed/RPM dispatch
            state.cancel_ramps.assert_called()
            assert req.requests[0].request.data == 80
        stop = build_request(scope, 4, "stop", 0, {"control": "legacy"})
        assert stop.command == SequenceCommandEnum.SET_SPEED_RPM
        state.momentum = 0
        fast_increment, fast_delay = ramp_increment(state, True), ramp_delay(state, True)
        state.momentum = 7
        assert ramp_increment(state, True) < fast_increment
        assert ramp_delay(state, True) > fast_delay
        state.speed = None
        with pytest.raises(BackendError, match="requires known"):
            build_request(scope, 4, "speed", 80, {"control": "legacy"})
        with pytest.raises(BackendError, match="mode"):
            build_request(scope, 4, "speed", 80, {"control": "legacy"}, mode="bogus")


def test_startup_matches_cli_parser_enums_and_scope():
    pytest.importorskip("pytrain")
    from pytrain.cli.engine import EngineCli
    from pytrain.protocol.constants import CommandScope
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

    from pytrain_mcp.controls import build_request

    parser = EngineCli.command_parser()
    for sequence, flag in (("delayed", "-sud"), ("immediate", "-sui")):
        option = parser.parse_args(["37", flag]).option
        for scope, native_scope in (("engine", CommandScope.ENGINE), ("train", CommandScope.TRAIN)):
            req = build_request(scope, 37, "startup_" + sequence, 0, {"control": "legacy"})
            assert req.command == TMCC2EngineCommandEnum[option]
            assert req.scope == native_scope
            assert req.data == 0
            assert req.as_bytes
    d4 = build_request("engine", 737, "startup_delayed", 0, {"control": "legacy"})
    assert (
        d4.as_bytes
        != build_request("engine", 37, "startup_delayed", 0, {"control": "legacy"}).as_bytes
    )
    for protocol in ("tmcc", "cab-1"):
        req = build_request("engine", 37, "startup_immediate", 0, {"control": protocol})
        assert req.command == TMCC1EngineCommandEnum.START_UP_IMMEDIATE
        with pytest.raises(BackendError):
            build_request("engine", 37, "startup_delayed", 0, {"control": protocol})


def test_startup_tool_default_dispatch_and_validation():
    class Backend(DemoBackend):
        def __init__(self):
            self.execute = Mock(side_effect=self.record)
            self.calls = []

        async def record(self, scope, tmcc_id, action, data=0, mode="ramped"):
            self.calls.append((scope, tmcc_id, action, data))
            return {"status": "submitted"}

    async def run():
        backend = Backend()
        async with Client(create_server(backend, write=True)) as client:
            result = await client.call_tool("start_engine", {"tmcc_id": 37})
            assert not result.is_error
            assert backend.calls == [("engine", 37, "startup_auto", 0)]
            await client.call_tool(
                "start_engine", {"tmcc_id": 1, "scope": "train", "sequence": "immediate"}
            )
            assert backend.calls[-1] == ("train", 1, "startup_immediate", 0)
            for args in (
                {"tmcc_id": True},
                {"tmcc_id": 0},
                {"tmcc_id": 37, "sequence": "bogus"},
                {"tmcc_id": 37, "scope": "switch"},
            ):
                assert (await client.call_tool("start_engine", args)).is_error
            assert len(backend.calls) == 2

    asyncio.run(run())
