"""Independent fixed-byte expectations; builders never open transport or touch roster."""

import pytest

from pytrain_mcp.backend import BackendError
from pytrain_mcp.safety_commands import (
    build_broadcast,
    build_native_stop,
    build_reset,
    validate_broadcast,
)


def test_broadcast_expected_wire_bytes_without_roster_or_transport(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.comm.comm_buffer import CommBuffer
    from pytrain.db.component_state_store import ComponentStateStore

    monkeypatch.setattr(CommBuffer, "build", lambda *a, **k: pytest.fail("transport accessed"))
    monkeypatch.setattr(
        ComponentStateStore, "get_state", lambda *a, **k: pytest.fail("roster accessed")
    )
    stop = build_broadcast("stop", ["tmcc", "legacy", "cab-1"])
    assert [r.as_bytes for r in stop] == [bytes.fromhex("fe31e0"), bytes.fromhex("f8c600")]
    assert [r.command.name for r in stop] == ["ABSOLUTE_SPEED", "ABSOLUTE_SPEED"]
    assert all(r.scope.name == "ENGINE" and r.address == 99 for r in stop)
    shutdown = build_broadcast("shutdown", ["legacy", "tmcc"])
    assert [r.as_bytes for r in shutdown] == [bytes.fromhex("f8c715"), bytes.fromhex("fe3195")]
    assert [r.command.name for r in shutdown] == ["SHUTDOWN_DELAYED", "SHUTDOWN_IMMEDIATE"]
    assert shutdown[1].command_def.is_aux1_prefixed
    immediate = build_broadcast("shutdown", ["legacy"], "immediate")
    assert immediate[0].as_bytes == bytes.fromhex("f8c7fe")


def test_reset_and_distinct_stop_impacts_and_expected_bytes():
    pytest.importorskip("pytrain")
    for protocol, reset_bytes, stop_bytes in (
        ("tmcc", "fe0210", "fe0260"),
        ("legacy", "f80910", "f808fb"),
    ):
        reset = build_reset("engine", 4, {"control": protocol})
        assert reset.as_bytes == bytes.fromhex(reset_bytes)
        assert reset.command.name == "RESET"
        assert not reset.command_def.is_ignore_impacts
        assert reset.command_def.interval == 100
        stop = build_native_stop("engine", 4, {"control": protocol})
        assert stop.as_bytes == bytes.fromhex(stop_bytes)
        assert stop.command.name == "STOP_IMMEDIATE"
    assert build_reset("train", 4, {"control": "legacy"}).as_bytes == bytes.fromhex("f90910")
    assert build_reset("engine", 737, {"control": "legacy"}).as_bytes == bytes.fromhex(
        "f8011030373337"
    )
    for address in (10, 99):
        with pytest.raises(BackendError):
            build_native_stop("train", address, {"control": "tmcc"})


@pytest.mark.parametrize(
    "operation,protocols,sequence",
    [
        ("halt", ["legacy"], "auto"),
        ("stop", [], "auto"),
        ("shutdown", "legacy", "auto"),
        ("stop", ["unknown"], "auto"),
        ("shutdown", ["legacy", "tmcc"], "delayed"),
        ("stop", ["tmcc"], "immediate"),
    ],
)
def test_invalid_broadcast_selection(operation, protocols, sequence):
    with pytest.raises(BackendError):
        validate_broadcast(operation, protocols, sequence)


def test_tmcc_shutdown_retains_native_aux1_prefix_with_in_memory_buffer():
    pytest.importorskip("pytrain")
    from pytrain.protocol.command_req import CommandReq

    packets = []

    class Buffer:
        def enqueue_command(self, packet, delay):
            packets.append(packet.as_bytes if isinstance(packet, CommandReq) else packet)

    req = build_broadcast("shutdown", ["tmcc"])[0]
    # Exercise the actual native prefix logic against an inert fake buffer, never transport.
    CommandReq._enqueue_command(
        req,
        repeat=1,
        delay=0,
        duration=0,
        baudrate=9600,
        port="unused",
        server=None,
        buffer=Buffer(),
        request=req,
        trigger_effects=False,
    )
    assert packets == [bytes.fromhex("fe3189"), bytes.fromhex("fe3195")]
