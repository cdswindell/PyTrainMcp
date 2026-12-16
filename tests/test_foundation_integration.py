"""Foundation discovery, typed dispatch, and offline simulation integration."""

import asyncio
from unittest.mock import Mock

import pytest
from mcp import Client

from pytrain_mcp.backend import BackendError
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server
from pytrain_mcp.timing import validate_timing


def test_focused_tools_demo_validation_and_state():
    async def run():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool("list_capabilities", {})
            assert result.structured_content["write_enabled"]
            assert result.structured_content["catalog"]["planned_families"]
            result = await client.call_tool("describe_command", {"action": "train_brake"})
            assert result.structured_content["protocols"] == ["legacy"]
            for tool, args in (
                ("set_engine_momentum", {"tmcc_id": 60, "level": 6}),
                ("set_train_brake", {"tmcc_id": 60, "level": 3}),
                ("shutdown_engine", {"tmcc_id": 60}),
                ("set_engine_bell", {"tmcc_id": 60, "state": "slider", "value": 5}),
                (
                    "blow_engine_horn",
                    {
                        "tmcc_id": 60,
                        "variant": "quilling",
                        "intensity": 8,
                        "timing": {"duration": 2.0, "repeat": 2, "interval": 100},
                    },
                ),
            ):
                result = await client.call_tool(tool, args)
                assert not result.is_error, result
            for args, expected in (
                ({"tmcc_id": 60, "state": "ding"}, 3),
                ({"tmcc_id": 60, "state": "slider"}, 2),
                ({"tmcc_id": 60, "state": "ding", "value": 0}, 0),
            ):
                result = await client.call_tool("set_engine_bell", args)
                assert result.structured_content["data"] == expected
            result = await client.call_tool(
                "blow_engine_horn", {"tmcc_id": 60, "variant": "quilling"}
            )
            assert result.structured_content["data"] == 1
            state = await backend.get_component("engine", 60)
            assert (state["momentum"], state["train_brake"], state["started"]) == (6, 3, False)
            assert backend.events[4]["timing"] == {"duration": 2.0, "repeat": 2, "interval": 100}
            for tool, args in (
                ("set_engine_momentum", {"tmcc_id": 60, "level": True}),
                ("set_train_brake", {"tmcc_id": 60, "level": 8}),
                ("set_train_brake", {"tmcc_id": 88, "level": 3}),
                ("set_engine_bell", {"tmcc_id": 60, "state": "slider", "value": 1}),
                ("blow_engine_horn", {"tmcc_id": 88, "variant": "grade_crossing"}),
                ("blow_engine_horn", {"tmcc_id": 60, "variant": "one", "intensity": 4}),
                ("blow_engine_horn", {"tmcc_id": 60, "timing": {"duration": -1}}),
                ("blow_engine_horn", {"tmcc_id": 60, "variant": "cycle", "timing": {"repeat": 2}}),
            ):
                assert (await client.call_tool(tool, args)).is_error
            result = await client.call_tool("resolve_engine", {"query": "Santa Fe"})
            assert result.structured_content["selected"]["tmcc_id"] == 60
            assert backend.events[-1]["action"] == "quilling"  # invalid writes created no events

    asyncio.run(run())


def test_timing_and_native_forwarding(monkeypatch):
    from test_native import SCOPES, Runtime, State

    import pytrain_mcp.controls as controls
    from pytrain_mcp.native import NativeBackend

    request = Mock(data=0)
    monkeypatch.setattr(controls, "build_request", Mock(return_value=request))

    async def run():
        runtime = Runtime(states=[State("ENGINE", 4, raw={"control": "legacy"})])
        backend = NativeBackend(
            server="localhost",
            runtime_factory=lambda *a, **k: runtime,
            scope_map=SCOPES,
            write=True,
        )
        await backend.start()
        try:
            await backend.execute("engine", 4, "horn", timing={"duration": 2, "interval": 100})
            request.send.assert_called_once_with(duration=2.0, interval=100)
            with pytest.raises(BackendError):
                await backend.execute("engine", 4, "horn_cycle", timing={"repeat": 2})
            request.send.assert_called_once()
        finally:
            await backend.aclose()

    asyncio.run(run())
    for timing in (
        {"repeat": True},
        {"interval": 49},
        {"duration": float("nan")},
        {"delay": float("inf")},
        {"extra": 1},
    ):
        with pytest.raises(BackendError):
            validate_timing("horn", timing)
