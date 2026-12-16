"""Protocol-level tests using the SDK's in-memory Client, with no layout/network I/O."""

import asyncio
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from typing import Any

from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client

from pytrain_mcp.backend import BackendError, Scope
from pytrain_mcp.server import create_server

_ENGINE_DATA = [
    {
        "scope": "engine",
        "tmcc_id": 60,
        "road_name": "Berkshire",
        "road_number": "2021",
        "speed": 30,
    },
    {"scope": "engine", "tmcc_id": 88, "road_name": "Santa Fe", "road_number": "120", "speed": 0},
    {"scope": "engine", "tmcc_id": 737, "road_name": None, "road_number": None, "speed": None},
    {"scope": "engine", "tmcc_id": 25, "road_name": "Unknown", "road_number": "80"},
    {"scope": "engine", "tmcc_id": 26, "speed": 255},
    {"scope": "engine", "tmcc_id": 27, "speed": 200},
]
_TOOLS = {
    "list_engines": "engine",
    "list_trains": "train",
    "list_switches": "switch",
    "list_routes": "route",
    "list_accessories": "accessory",
    "list_blocks": "block",
}
_SECRET = "private-backend-secret"


class StubBackend:
    def __init__(self, failed_scopes: tuple[Scope, ...] = ()) -> None:
        self.failed_scopes = failed_scopes
        self.calls: list[tuple[str, Scope, int | None]] = []
        self.rows = {
            "engine": _ENGINE_DATA,
            "train": [{"scope": "train", "tmcc_id": 4, "speed": None}],
            "switch": [{"scope": "switch", "tmcc_id": 3}],
            "route": [],
            "accessory": [],
            "block": [{"scope": "block", "block_id": 1}],
        }

    async def list_components(self, scope: Scope) -> list[dict[str, Any]]:
        self.calls.append(("list", scope, None))
        if scope in self.failed_scopes:
            raise BackendError(_SECRET)
        return self.rows[scope]

    async def get_component(self, scope: Scope, tmcc_id: int) -> dict[str, Any]:
        self.calls.append(("get", scope, tmcc_id))
        for row in self.rows[scope]:
            if row.get("block_id" if scope == "block" else "tmcc_id") == tmcc_id:
                return row
        raise BackendError(_SECRET)


async def _structured(client: Client, tool: str, args: dict[str, Any] | None = None):
    result = await client.call_tool(tool, args or {})
    assert not result.is_error, result
    assert result.structured_content is not None
    return result.structured_content


def test_tool_discovery_lists_only_read_only_operations():
    async def run():
        backend = StubBackend()
        async with Client(create_server(backend), read_timeout_seconds=5) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert set(tools) == set(_TOOLS) | {
            "get_engine_state",
            "get_train_state",
            "find_engines",
            "get_component_state",
            "get_layout_status",
            "list_capabilities",
            "describe_command",
            "resolve_engine",
            "query_engine_information",
        }
        for tool in tools.values():
            assert tool.description
            assert tool.annotations.read_only_hint is True
            assert tool.output_schema
        assert backend.calls == []

    asyncio.run(run())


def test_lists_states_and_search_are_structured():
    async def run():
        backend = StubBackend()
        async with Client(create_server(backend), read_timeout_seconds=5) as client:
            for tool, scope in _TOOLS.items():
                result = await _structured(client, tool)
                assert result == {
                    "scope": scope,
                    "count": len(backend.rows[scope]),
                    "components": backend.rows[scope],
                }
            state = await _structured(client, "get_engine_state", {"tmcc_id": 737})
            assert state == {"scope": "engine", "component": _ENGINE_DATA[2]}
            train = await _structured(client, "get_train_state", {"tmcc_id": 4})
            assert train == {"scope": "train", "component": backend.rows["train"][0]}
            block = await _structured(
                client, "get_component_state", {"scope": "block", "tmcc_id": 1}
            )
            assert block == {"scope": "block", "component": backend.rows["block"][0]}

            result = await _structured(client, "find_engines", {"query": " BeRkShIrE "})
            assert result == {
                "scope": "engine",
                "count": 1,
                "components": [_ENGINE_DATA[0]],
                "query": "BeRkShIrE",
            }
            result = await _structured(client, "find_engines", {"query": "2021"})
            assert result["components"] == [_ENGINE_DATA[0]]
            result = await _structured(client, "find_engines", {"query": "not found"})
            assert result["count"] == 0
            assert result["components"] == []

    asyncio.run(run())


def test_summary_distinguishes_unknown_speeds_and_failed_scopes_from_empty_ones():
    async def run():
        async with Client(
            create_server(StubBackend(failed_scopes=("switch",))), read_timeout_seconds=5
        ) as client:
            summary = await _structured(client, "get_layout_status")
        assert summary["complete"] is False
        assert summary["scopes"]["engine"] == {
            "available": True,
            "count": 6,
            "reported_speed_positive": 1,
            "reported_speed_zero": 1,
            "reported_speed_unknown": 4,
        }
        assert summary["scopes"]["train"]["reported_speed_unknown"] == 1
        assert summary["scopes"]["route"]["count"] == 0
        assert summary["scopes"]["route"]["available"] is True
        assert summary["scopes"]["switch"]["count"] is None
        assert summary["scopes"]["switch"]["available"] is False
        assert "physical movement" in summary["state_note"]
        assert _SECRET not in str(summary)

        async with Client(create_server(StubBackend()), read_timeout_seconds=5) as client:
            assert (await _structured(client, "get_layout_status"))["complete"] is True

    asyncio.run(run())


def test_invalid_inputs_are_rejected_and_backend_errors_are_sanitized():
    async def run():
        backend = StubBackend(failed_scopes=("engine",))
        async with Client(create_server(backend), read_timeout_seconds=5) as client:
            for tool, args in (
                ("get_engine_state", {"tmcc_id": 0}),
                ("get_engine_state", {"tmcc_id": 10000}),
                ("get_engine_state", {"tmcc_id": True}),
                ("get_component_state", {"scope": "bogus", "tmcc_id": 1}),
                ("find_engines", {"query": ""}),
                ("find_engines", {"query": "   "}),
            ):
                result = await client.call_tool(tool, args)
                assert result.is_error
            assert backend.calls == []
            for tool, args in (
                ("list_engines", {}),
                ("get_engine_state", {"tmcc_id": 9999}),
            ):
                result = await client.call_tool(tool, args)
                assert result.is_error
                assert result.structured_content is None
                assert _SECRET not in str(result)

    asyncio.run(run())


def test_lifespan_runs_before_tools_and_closes_when_connection_ends():
    events = []

    @asynccontextmanager
    async def lifespan(_server):
        events.append("start")
        try:
            yield
        finally:
            events.append("close")

    async def run():
        backend = StubBackend()
        server = create_server(backend, lifespan=lifespan)
        assert events == []
        async with Client(server, read_timeout_seconds=5) as client:
            assert events == ["start"]
            await _structured(client, "list_engines")
        assert events == ["start", "close"]

    asyncio.run(run())


def test_stdio_lifespan_diverts_native_startup_and_shutdown_prints():
    code = r"""
import os
import sys
from contextlib import asynccontextmanager
from pytrain_mcp.server import create_server

class Backend:
    async def list_components(self, scope):
        print("direct-tool-stdout", flush=True)
        return []
    async def get_component(self, scope, tmcc_id):
        raise NotImplementedError

@asynccontextmanager
async def lifespan(_server):
    print("native-start", flush=True)
    print("native-buffered-print")
    os.write(1, b"native-fd-write\n")
    try:
        yield
    finally:
        print("native-stop")
        sys.stdout.flush()

create_server(Backend(), lifespan=lifespan).run()
"""

    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-c", code],
            env={"PYTHONPATH": os.environ.get("PYTHONPATH", "")},
        )
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errlog:
            async with Client(
                stdio_client(params, errlog=errlog), read_timeout_seconds=5
            ) as client:
                assert await _structured(client, "list_engines") == {
                    "scope": "engine",
                    "count": 0,
                    "components": [],
                }
            errlog.seek(0)
            logs = errlog.read()
        assert "native-start" in logs
        assert "native-buffered-print" in logs
        assert "native-fd-write" in logs
        assert "direct-tool-stdout" in logs
        assert "native-stop" in logs

    asyncio.run(run())


def test_demo_identifies_simulated_state():
    async def run():
        async with Client(
            create_server(StubBackend(), demo=True), read_timeout_seconds=5
        ) as client:
            assert "SIMULATED DEMO DATA" in client.instructions
            summary = await _structured(client, "get_layout_status")
            assert "SIMULATED DEMO DATA" in summary["state_note"]

    asyncio.run(run())
