"""Integrated shared dispatch and typed MCP schemas, without hardware sends."""

import asyncio
from unittest.mock import Mock

import pytest
from mcp import Client

from pytrain_mcp.backend import BackendError
from pytrain_mcp.catalog import describe_command, resolve_command
from pytrain_mcp.controls import build_request
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


def test_every_extended_entry_through_shared_resolver_and_request(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.db.component_state_store import ComponentStateStore

    monkeypatch.setattr(ComponentStateStore, "get_state", lambda *a, **k: None)
    from pytrain_mcp.effects_catalog import EXTENDED_COMMANDS as effects
    from pytrain_mcp.sound_catalog import EXTENDED_COMMANDS as sounds

    for entry in effects + sounds:
        action = entry["command"]
        describe_command(action)
        for protocol in ("legacy", "tmcc", "cab-1"):
            for scope in ("engine", "train"):
                data = entry.get("default", entry["parameter"].get("default", 0))
                if protocol not in entry["protocols"]:
                    with pytest.raises(BackendError):
                        build_request(scope, 4, action, data, {"control": protocol})
                    continue
                for address in (4, 737) if protocol == "legacy" else (4,):
                    descriptor = resolve_command(
                        scope, address, action, data, {"control": protocol}
                    )
                    req = build_request(scope, address, action, data, {"control": protocol})
                    assert req.command.name == descriptor["enum_member"]
                    assert req.address == address
                for invalid in (
                    True,
                    entry["parameter"]["minimum"] - 1,
                    entry["parameter"]["maximum"] + 1,
                ):
                    with pytest.raises(BackendError):
                        resolve_command(scope, 4, action, invalid, {"control": protocol})


def test_typed_family_tools_defaults_queries_and_demo_events():
    async def run():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True)) as client:
            result = await client.call_tool(
                "list_capabilities", {"family": "lighting", "summary": True}
            )
            assert result.structured_content["catalog"]["command_count"] == 36
            assert "commands" not in result.structured_content["catalog"]
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert tools["query_engine_information"].annotations.read_only_hint
            assert not tools["set_engine_lighting"].annotations.read_only_hint
            for tool, command in (
                ("control_engine_function", "numeric_numeric"),
                ("set_engine_lighting", "lighting_cab_auto"),
                ("control_engine_sound", "volume_blend_direct"),
                ("trigger_engine_dialogue", "dialogue_engineer_shutdown"),
                ("control_engine_effect", "effects_stock_fred_on"),
            ):
                result = await client.call_tool(tool, {"tmcc_id": 60, "command": command})
                assert not result.is_error, result
            assert backend.events[0]["data"] == 7
            result = await client.call_tool(
                "query_engine_information", {"tmcc_id": 60, "query": "status"}
            )
            assert not result.is_error, result
            assert (
                await client.call_tool(
                    "set_engine_lighting", {"tmcc_id": 88, "command": "lighting_cab_auto"}
                )
            ).is_error
            assert (
                await client.call_tool(
                    "control_engine_sound", {"tmcc_id": 60, "command": "volume_get_status"}
                )
            ).is_error

    asyncio.run(run())


def test_ramp_with_dialogue_uses_canonical_sequence(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.db.component_state_store import ComponentStateStore
    from pytrain.db.engine_state import EngineState
    from pytrain.protocol.sequence.sequence_constants import SequenceCommandEnum

    state = Mock(spec=EngineState, speed=0, is_legacy=True)
    monkeypatch.setattr(ComponentStateStore, "get_state", lambda *a, **k: state)
    for scope in ("engine", "train"):
        for action, data, target in (
            ("speed_dialogue", 80, 80),
            ("railroad_dialogue_normal", 0, 145),
        ):
            req = build_request(scope, 4, action, data, {"control": "legacy"})
            assert req.command == SequenceCommandEnum.RAMP_SPEED_DIALOG_SEQ
            assert req.target_speed == target
            for kwargs, snapshot in (
                ({"mode": "immediate"}, {"control": "legacy"}),
                ({}, {"control": "tmcc"}),
            ):
                with pytest.raises(BackendError):
                    build_request(scope, 4, action, data, snapshot, **kwargs)


def test_native_read_requests_allowed_without_write_profile(monkeypatch):
    from test_native import SCOPES, Runtime, State

    import pytrain_mcp.controls as controls
    from pytrain_mcp.native import NativeBackend

    req = Mock(data=0)
    monkeypatch.setattr(controls, "build_request", Mock(return_value=req))

    async def run():
        runtime = Runtime(states=[State("ENGINE", 4, raw={"control": "legacy"})])
        backend = NativeBackend(
            server="localhost", runtime_factory=lambda *a, **k: runtime, scope_map=SCOPES
        )
        await backend.start()
        try:
            await backend.execute("engine", 4, "volume_get_status")
            req.send.assert_called_once_with()
            with pytest.raises(BackendError, match="disabled"):
                await backend.execute("engine", 4, "lighting_cab_on")
            req.send.assert_called_once()
        finally:
            await backend.aclose()

    asyncio.run(run())
