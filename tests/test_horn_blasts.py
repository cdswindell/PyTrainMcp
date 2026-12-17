"""Distinct horn patterns are scheduled, not native repeat retries or audible claims."""

import asyncio
from unittest.mock import AsyncMock, Mock, patch

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, run

from pytrain_mcp.ai import CommandContext
from pytrain_mcp.backend import BackendError
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize(
    "args",
    [
        {"blasts": 0},
        {"blasts": 21},
        {"blasts": True},
        {"blasts": 2, "blast_seconds": 0},
        {"blasts": 2, "pause_seconds": 0},
        {"blasts": 2, "variant": "grade_crossing"},
        {"blasts": 2, "variant": "quilling"},
        {"blasts": 2, "timing": {"repeat": 2}},
    ],
)
def test_invalid_or_ambiguous_pattern_is_rejected_before_any_submission(args):
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool("blow_engine_horn", {"tmcc_id": 60, **args})
        assert result.is_error and not backend.events

    asyncio.run(exercise())


def test_partial_pattern_failure_is_uncertain_and_never_retried():
    class FailingBackend(DemoBackend):
        calls = 0

        async def execute(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 2:
                raise BackendError("Disconnected")
            return await super().execute(*args, **kwargs)

    backend = FailingBackend()
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "blow the horn 3 times",
            demo=backend,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 60),
            approve=AsyncMock(return_value=True),
        )
    )
    assert backend.calls == 2 and len(backend.events) == 1
    assert result.status == "error" and result.executions[-1].status == "uncertain"
    assert result.model_requests == 0
    assert "may still execute" in result.text


def test_real_native_queue_contains_bursts_separated_by_silence():
    pytest.importorskip("pytrain")
    from pytrain.comm.comm_buffer import CommBuffer
    from pytrain.protocol.command_req import CommandReq

    from pytrain_mcp.controls import build_request

    buffer = Mock()

    class InertNativeBackend(DemoBackend):
        async def execute(self, scope, tmcc_id, action, data=0, **kwargs):
            request = build_request(
                scope, tmcc_id, action, data, await self.get_component(scope, tmcc_id)
            )
            request.send(**kwargs.get("timing", {}))
            return await super().execute(scope, tmcc_id, action, data, **kwargs)

    async def exercise():
        backend = InertNativeBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool("blow_engine_horn", {"tmcc_id": 60, "blasts": 2})
        assert not result.is_error
        assert result.structured_content["schedule"] == [
            {"delay": 0.0, "duration": 0.3},
            {"delay": 1.0, "duration": 0.3},
        ]
        assert "not confirmed" in result.structured_content["note"]

    with (
        patch.object(CommBuffer, "build", return_value=buffer),
        patch.object(CommandReq, "results_in", return_value=set()),
    ):
        asyncio.run(exercise())
    offsets = [call.args[1] for call in buffer.enqueue_command.call_args_list]
    assert offsets == pytest.approx([0.0, 0.1, 0.2, 1.0, 1.1, 1.2])


def test_low_level_repeat_remains_packet_repetition_for_existing_clients():
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool(
                "blow_engine_horn", {"tmcc_id": 60, "timing": {"repeat": 2}}
            )
        assert not result.is_error and len(backend.events) == 1
        assert backend.events[0]["timing"] == {"repeat": 2}

    asyncio.run(exercise())
