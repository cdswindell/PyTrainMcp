"""Ordered read-only consist snapshots; no membership programming or native sends."""

import asyncio

import pytest
from test_native import SCOPES, Runtime, State

from pytrain_mcp.native import NativeBackend


def test_ordered_hybrid_consist_preserves_unresolved_and_member_identity():
    pytest.importorskip("pytrain")
    from pytrain.db.components import ConsistComponent

    head = State("ENGINE", 737, raw={"control": "legacy", "record_no": 0})
    head.bt_int = 0x12AB
    head.road_name, head.road_number = "Amtrak", "0737"
    linked = State("ENGINE", 4, raw={"control": "tmcc"})
    accessory = State("ENGINE", 5, raw={"control": "legacy"})
    conflict = State("ENGINE", 6, raw={"control": "legacy", "record_no": 9})
    train = State("TRAIN", 20, raw={"components": {737: "Head", 88: "Middle"}})
    train.consist_components = [
        ConsistComponent(737, 0x41, 0),
        ConsistComponent(88, 0x36),
        ConsistComponent(4, 0x0B),
        ConsistComponent(5, 0x80),
        ConsistComponent(6, 0x43, 8),
    ]
    train.head_tmcc_id = 737
    runtime = Runtime(states=[head, linked, accessory, conflict, train])

    async def run():
        backend = NativeBackend(
            server="localhost", runtime_factory=lambda *a, **k: runtime, scope_map=SCOPES
        )
        await backend.start()
        try:
            result = await backend.get_component("train", 20)
            assert result["components"] == {"737": "Head", "88": "Middle"}
            assert result["head_tmcc_id"] == 737
            members = result["consist_members"]
            assert [m["tmcc_id"] for m in members] == [737, 88, 4, 5, 6]
            assert [m["index"] for m in members] == list(range(5))
            assert members[0]["identity"]["bt_id"] == "12AB"
            assert members[0]["record_no"] == 0
            assert members[0]["position"].lower() == "head"
            assert members[1]["orientation"].lower() == "reverse"
            assert members[1]["horn_masked"] and members[1]["dialogue_masked"]
            assert members[1]["identity"] is None
            assert members[1]["resolution"] == "missing_or_changed_state"
            assert members[2]["is_train_link"]
            assert members[2]["identity"]["control"] == "tmcc"
            assert members[3]["is_accessory"]
            assert members[3]["identity"]["scope"] == "engine"
            assert members[4]["resolution"] == "record_mismatch"
            assert "omit" in result["consist_note"]
            listed = await backend.list_components("train")
            assert listed[0]["consist_members"] == members
        finally:
            await backend.aclose()

    asyncio.run(run())


def test_unknown_empty_and_alias_member_states_are_distinct():
    from types import SimpleNamespace

    train = State("TRAIN", 1)
    train.consist_components = None
    runtime = Runtime(states=[train])

    async def run():
        backend = NativeBackend(
            server="localhost", runtime_factory=lambda *a, **k: runtime, scope_map=SCOPES
        )
        await backend.start()
        try:
            assert (await backend.get_component("train", 1))["consist_members"] is None
            train.consist_components = []
            assert (await backend.get_component("train", 1))["consist_members"] == []
            train.is_known = False
            assert (await backend.get_component("train", 1))["consist_members"] is None
            train.is_known = True
            train.consist_components = [
                SimpleNamespace(tmcc_id=37),
                SimpleNamespace(tmcc_id=None, rec_no=2),
            ]
            # An incidental alias must never substitute a different control address.
            runtime.store.states[("ENGINE", 37)] = State("ENGINE", 737)
            members = (await backend.get_component("train", 1))["consist_members"]
            assert members[0]["identity"] is None
            assert members[0]["tmcc_id"] == 37
            assert members[1]["record_no"] == 2
            assert members[1]["resolution"] == "missing_address"
        finally:
            await backend.aclose()

    asyncio.run(run())
