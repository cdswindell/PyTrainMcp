"""Actual native enqueue effects and MCP orchestration against inert transports."""

import asyncio
from unittest.mock import Mock

import pytest
from mcp import Client

from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize("protocol", ["legacy", "tmcc"])
def test_real_reset_enqueue_retains_dependents_but_reset_only_suppresses_generation(
    monkeypatch, protocol
):
    pytest.importorskip("pytrain")
    from pytrain.comm.comm_buffer import CommBuffer
    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

    E = TMCC2EngineCommandEnum if protocol == "legacy" else TMCC1EngineCommandEnum

    packets = []

    class Buffer:
        def enqueue_command(self, req, delay):
            packets.append(req)

    monkeypatch.setattr(CommBuffer, "build", lambda *a, **k: Buffer())
    CommandReq.build(E.RESET, 4).send()
    emitted = [req.as_bytes if isinstance(req, CommandReq) else req for req in packets]
    expected_hex = (
        ("f80910", "f808fb", "f80800", "f80900", "f809a0", "f809cc", "f809f4")
        if protocol == "legacy"
        else ("fe0210", "fe0260", "fe0200", "fe0213", "fe0216")
    )
    expected = {bytes.fromhex(value) for value in expected_hex}
    assert expected <= set(emitted)
    assert len(emitted) == len(set(emitted))
    full_bytes = packets[0].as_bytes
    packets.clear()
    CommandReq.build(E.RESET_ONLY, 4).send()
    assert len(packets) == 1
    assert packets[0].as_bytes == full_bytes
    # Same wire echo can still be decoded as RESET; no claim that state stays unchanged.


def test_native_stop_emergency_and_broadcast_preempt_before_sends(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.comm.comm_buffer import CommBuffer
    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.sequence.speed_ramp import RampRegistry
    from test_native import SCOPES, Runtime, State

    from pytrain_mcp.native import NativeBackend

    events = []
    monkeypatch.setattr(
        CommandReq,
        "send",
        lambda self, **kw: events.append(
            ("send", self.command.name, self.scope.name, self.address, kw)
        ),
    )
    monkeypatch.setattr(
        CommBuffer, "cancel_delayed_requests", lambda *a, **k: events.append(("cancel_pending",))
    )
    registry = Mock()
    registry.abort_all.side_effect = lambda **kw: events.append(("abort_all",))
    monkeypatch.setattr(RampRegistry, "build", lambda: registry)

    async def run():
        engine = State("ENGINE", 737, raw={"control": "legacy", "speed": 0})
        tmcc = State("ENGINE", 4, raw={"control": "tmcc", "speed": 0})
        train = State("TRAIN", 20, raw={"control": "legacy", "speed": 0})
        for state in (engine, tmcc, train):
            state.cancel_ramps = Mock(side_effect=lambda *a, **k: events.append(("cancel",)))
        runtime = Runtime(states=[engine, tmcc, train])
        backend = NativeBackend(
            server="localhost",
            runtime_factory=lambda *a, **k: runtime,
            scope_map=SCOPES,
            write=True,
        )
        await backend.start()
        try:
            for action, expected in (("reset", "RESET"), ("native_stop", "STOP_IMMEDIATE")):
                events.clear()
                await backend.execute("engine", 737, action)
                assert events[0] == ("cancel",)
                assert events[1][1] == expected
            events.clear()
            await backend.execute("engine", 737, "emergency_stop")
            assert [event[0] for event in events] == ["send", "cancel", "send", "send"]
            assert events[0][1] == events[-1][1] == "EMERGENCY_CONTEXT_DEPENDENT"
            assert events[2][1] == "ABSOLUTE_SPEED" and events[2][-1] == {}
            assert events[-1][-1] == {"delay": 0.2}
            # No component99 exists. Broadcast neither looks it up nor creates it.
            events.clear()
            await backend.broadcast("stop", ["legacy", "tmcc"])
            sends = [e for e in events if e[0] == "send"]
            assert len(sends) == 2 and all(
                e[1:4] == ("ABSOLUTE_SPEED", "ENGINE", 99) for e in sends
            )
            assert events[:3] == [("cancel",)] * 3
            assert ("abort_all",) in events and ("cancel_pending",) in events
            assert events.index(("cancel_pending",)) < events.index(sends[0])
            assert all(e[1] not in ("HALT", "SYSTEM_HALT") for e in sends)
        finally:
            await backend.aclose()

    asyncio.run(run())


def test_semantic_tools_simulate_without_broadcast_roster_or_fuel_claims():
    async def run():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True)) as client:
            for name, args in (
                ("reset_engine", {"tmcc_id": 60}),
                ("stop_engine", {"tmcc_id": 60, "kind": "native"}),
                ("emergency_stop_engine", {"tmcc_id": 60}),
                ("stop_all_engines", {}),
                ("shutdown_all_engines", {}),
                ("set_sound_sequence_control", {"tmcc_id": 60, "enabled": True}),
                ("trigger_refueling_sound", {"tmcc_id": 60}),
            ):
                result = await client.call_tool(name, args)
                assert not result.is_error, result
                if name == "shutdown_all_engines":
                    assert result.structured_content["sequence"] == "immediate"
            assert (await client.call_tool("trigger_refueling_sound", {"tmcc_id": 737})).is_error
            assert (
                await client.call_tool("shutdown_all_engines", {"sequence": "delayed"})
            ).is_error
            assert (await backend.get_component("engine", 60)).get("fuel_level") is None

    asyncio.run(run())
