"""Distinct Legacy bell dings: exact schedules and inert safety regressions."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, run

from pytrain_mcp.ai import CommandContext
from pytrain_mcp.backend import BackendError
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize(
    "changes",
    [
        {"rings": 0},
        {"rings": 21},
        {"rings": True},
        {"rings": 3.0},
        {"rings": "3"},
        {"rings": 3, "state": "on"},
        {"rings": 3, "state": "slider"},
        {"rings": 3, "timing": {}},
        {"rings": 3, "timing": {"repeat": 3}},
        {"interval_seconds": 0.99},
        {"interval_seconds": 5.01},
        {"interval_seconds": True},
        {"interval_seconds": "1.2"},
    ],
)
def test_invalid_bell_patterns_never_submit(changes):
    async def exercise():
        backend = DemoBackend()
        backend.execute = AsyncMock(wraps=backend.execute)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool(
                "set_engine_bell", {"tmcc_id": 60, "state": "ding", **changes}
            )
        assert result.is_error
        backend.execute.assert_not_awaited()
        assert not backend.events

    asyncio.run(exercise())


def test_three_dings_keep_data_three_and_have_separate_delays():
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool(
                "set_engine_bell", {"tmcc_id": 60, "state": "ding", "rings": 3}
            )
        assert not result.is_error
        assert [(e["action"], e["data"], e["timing"]) for e in backend.events] == [
            ("bell_ding", 3, {}),
            ("bell_ding", 3, {"delay": 1.2}),
            ("bell_ding", 3, {"delay": 2.4}),
        ]

    asyncio.run(exercise())


def test_single_ding_preserves_existing_value_and_custom_timing():
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool(
                "set_engine_bell",
                {"tmcc_id": 60, "state": "ding", "value": 2, "timing": {"delay": 0.5}},
            )
        assert not result.is_error
        assert len(backend.events) == 1
        assert backend.events[0]["data"] == 2
        assert backend.events[0]["timing"] == {"delay": 0.5}

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phrase,rings,target",
    [
        ("Ring the bell 3 times.", 3, 60),
        ("Ring the bell three times.", 3, 60),
        ("Ring the bell twice.", 2, 60),
        ("Ring her bell three times.", 3, 60),
        ("Ring the bell on engine 737 three times.", 3, 737),
        ("Ring the bell on my Demo Berkshire three times.", 3, 737),
        ("Ring the bell once.", 1, 60),
    ],
)
def test_bell_count_fast_path_preserves_target_and_uses_no_model(phrase, rings, target):
    provider = ScriptedProvider()
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            fast_controls=True,
            write=True,
            approve=approval,
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "completed"
    assert result.local_control and result.model_requests == 0
    assert not provider.requests
    dings = [e for e in backend.events if e.get("action") == "bell_ding"]
    assert len(dings) == rings
    assert all(e["tmcc_id"] == target and e["data"] == 3 for e in dings)
    assert [e["timing"].get("delay", 0) for e in dings] == [round(i * 1.2, 6) for i in range(rings)]
    approval.assert_awaited_once()


def test_second_ding_failure_is_uncertain_and_never_retried():
    class FailingBackend(DemoBackend):
        attempts = 0

        async def execute(self, *args, **kwargs):
            self.attempts += 1
            if self.attempts == 2:
                raise BackendError("injected second scheduling failure")
            return await super().execute(*args, **kwargs)

    backend = FailingBackend()
    provider = ScriptedProvider()
    result, _ = asyncio.run(
        run(
            provider,
            "Ring the bell three times.",
            demo=backend,
            fast_controls=True,
            write=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "error"
    controls = [e for e in result.executions if not e.invocation.read_only]
    assert len(controls) == 1 and controls[0].status == "uncertain"
    assert backend.attempts == 2 and len(backend.events) == 1
    assert not provider.requests


@pytest.mark.parametrize("protocol", ["legacy", "tmcc"])
def test_native_bell_queue_preserves_protocol_pattern(monkeypatch, protocol):
    pytest.importorskip("pytrain")
    from pytrain.comm.comm_buffer import CommBuffer
    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum
    from test_native import Runtime, State, make_backend

    queued = []

    class Buffer:
        def enqueue_command(self, request, delay):
            queued.append((request, delay))

    monkeypatch.setattr(CommBuffer, "build", lambda *a, **k: Buffer())
    monkeypatch.setattr(CommandReq, "results_in", staticmethod(lambda request: set()))

    async def exercise():
        address = 60 if protocol == "legacy" else 8
        state = State("ENGINE", address, raw={"control": protocol, "speed": 0})
        backend = make_backend(Runtime(states=[state]), discover=True, write=True)
        await backend.start()
        try:
            async with Client(create_server(backend, write=True)) as client:
                result = await client.call_tool(
                    "set_engine_bell", {"tmcc_id": address, "state": "ding", "rings": 3}
                )
            assert not result.is_error
        finally:
            await backend.aclose()

    asyncio.run(exercise())
    assert [delay for _, delay in queued] == ([0, 1.2, 2.4] if protocol == "legacy" else [0, 3])
    for request, _ in queued:
        assert request.command == (
            TMCC2EngineCommandEnum.BELL_ONE_SHOT_DING
            if protocol == "legacy"
            else TMCC1EngineCommandEnum.RING_BELL
        )
        assert request.address == (60 if protocol == "legacy" else 8)
        assert request.data == (3 if protocol == "legacy" else 0)


@pytest.mark.parametrize(
    "changes",
    [{"state": "on"}, {"state": "off"}, {"value": 3}, {"timing": {}}, {"interval_seconds": 2.0}],
)
def test_tmcc_fallback_rejects_unsupported_options_without_writes(changes):
    async def exercise():
        backend = DemoBackend()
        backend._rows["engine"].append(
            {"scope": "engine", "tmcc_id": 8, "control": "tmcc", "speed": 0}
        )
        backend.execute = AsyncMock(wraps=backend.execute)
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool(
                "set_engine_bell", {"tmcc_id": 8, "state": "ding", **changes}
            )
        assert result.is_error
        if changes.get("state") not in ("on", "off"):
            backend.execute.assert_not_awaited()
        assert not backend.events

    asyncio.run(exercise())


def test_tmcc_three_ring_request_is_two_toggles_not_three_dings():
    async def exercise():
        backend = DemoBackend()
        backend._rows["engine"].append(
            {"scope": "engine", "tmcc_id": 8, "control": "tmcc", "speed": 0}
        )
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool(
                "set_engine_bell", {"tmcc_id": 8, "state": "ding", "rings": 3}
            )
        assert not result.is_error
        assert [
            (e["action"], e["tmcc_id"], e["timing"].get("delay", 0)) for e in backend.events
        ] == [("bell_toggle", 8, 0), ("bell_toggle", 8, 3)]
        receipt = result.structured_content
        assert receipt["requested_rings"] == 3
        assert receipt["tmcc_fallback"] is True
        assert "starts off" in receipt["note"]
        assert "already" in receipt["note"] and "not confirmed" in receipt["note"]

    asyncio.run(exercise())


def test_maximum_count_and_custom_gap_are_distinct_from_ding_value():
    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            result = await client.call_tool(
                "set_engine_bell",
                {"tmcc_id": 60, "state": "ding", "rings": 20, "value": 1, "interval_seconds": 5.0},
            )
        assert not result.is_error
        assert len(backend.events) == 20
        assert [e["timing"].get("delay", 0) for e in backend.events] == list(range(0, 100, 5))
        assert all(e["data"] == 1 for e in backend.events)

    asyncio.run(exercise())


@pytest.mark.parametrize("timing", [{"repeat": 2}, {"duration": 3}, {"interval": 1000}])
def test_toggle_scheduling_accepts_only_delay(timing):
    from pytrain_mcp.timing import validate_timing

    with pytest.raises(BackendError, match="delay only"):
        validate_timing("bell_toggle", timing)
    assert validate_timing("bell_toggle", {"delay": 3}) == {"delay": 3.0}


def test_local_tmcc_result_reports_a_period_instead_of_an_exact_ding_count():
    backend = DemoBackend()
    backend._rows["engine"].append({"scope": "engine", "tmcc_id": 8, "control": "tmcc", "speed": 0})
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "ring the bell three times",
            demo=backend,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 8),
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and result.model_requests == 0
    assert "3 seconds" in result.text and "assuming initially off" in result.text
    assert "3 dings" not in result.text
    assert [event["action"] for event in backend.events] == ["bell_toggle", "bell_toggle"]
