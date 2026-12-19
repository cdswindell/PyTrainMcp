"""Global HALT uses the canonical native request and requires an explicit phrase."""

import asyncio
from functools import partial
from unittest.mock import AsyncMock, Mock

import pytest
from test_interpreter import ScriptedProvider, call, run

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext
from pytrain_mcp.ai.fast_controls import halt_arguments, local_control
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.backend import BackendError
from pytrain_mcp.demo import DemoBackend


@pytest.mark.parametrize(
    "phrase",
    [
        "halt",
        "all stop",
        "Emergency!",
        "emergency shutdown",
        "Houston, we have a problem.",
        "houston we have a problem",
        "Please all stop!",
    ],
)
def test_halt_needs_no_target_model_or_confirmation(monkeypatch, phrase):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(side_effect=AssertionError("HALT must not prompt"))
    backend = DemoBackend()
    backend._rows["engine"] = []
    backend.get_component = AsyncMock(side_effect=AssertionError("HALT needs no roster"))
    provider = ScriptedProvider()
    result, _ = asyncio.run(
        run(
            provider,
            phrase,
            demo=backend,
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 737),
            approve=partial(chat._approve_live, read_line=reader),
        )
    )
    assert result.status == "completed" and result.local_control and result.model_requests == 0
    assert not provider.requests
    assert [e.invocation.name for e in result.executions] == ["halt_layout"]
    assert backend.events == [{"operation": "halt", "status": "simulated", "command": "HALT"}]
    reader.assert_not_called()


@pytest.mark.parametrize(
    "phrase",
    [
        "don't halt",
        "what does emergency mean?",
        "halt Biden",
        "all stop if needed",
        "emergency then start Biden",
        "emergency and reset",
        "stop all engines",
        "shutdown all engines",
        "Houston we don't have a problem",
    ],
)
def test_only_standalone_halt_phrases_can_authorize_global_halt(phrase):
    assert halt_arguments(phrase) is None
    plan = local_control(phrase, None)
    assert plan is None or plan.tool != "halt_layout"
    provider = ScriptedProvider(ModelTurn(calls=(call("halt_layout"),)))
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            write=True,
            fast_controls=False,
            approve=approval,
        )
    )
    assert result.status == "blocked" and not backend.events
    approval.assert_not_called()


@pytest.mark.parametrize("write,server_write", [(False, True), (True, False)])
def test_halt_preserves_both_write_gates(write, server_write):
    result, backend = asyncio.run(
        run(
            ScriptedProvider(ModelTurn(calls=(call("halt_layout"),))),
            "all stop",
            write=write,
            server_write=server_write,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "blocked" and not backend.events


def test_halt_delivery_error_is_not_retried_or_replaced_with_another_command():
    backend = DemoBackend()
    backend.halt = AsyncMock(side_effect=BackendError("uncertain"))
    result, _ = asyncio.run(
        run(
            ScriptedProvider(),
            "emergency",
            demo=backend,
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "error" and not backend.events
    backend.halt.assert_awaited_once_with()


def test_native_halt_preempts_ramps_and_delayed_requests_before_canonical_send(monkeypatch):
    pytest.importorskip("pytrain")
    from pytrain.comm.comm_buffer import CommBuffer
    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.sequence.speed_ramp import RampRegistry
    from test_native import Runtime, make_backend

    from pytrain_mcp.safety_commands import build_halt

    request = build_halt()
    assert request.as_bytes == bytes.fromhex("feffff")
    assert request.command.name == "HALT"
    events = []
    registry = Mock()
    registry.abort_all.side_effect = lambda **kw: events.append("abort")
    monkeypatch.setattr(RampRegistry, "build", lambda: registry)
    cancel = Mock(side_effect=lambda *a, **kw: events.append("cancel"))
    monkeypatch.setattr(CommBuffer, "cancel_delayed_requests", cancel)
    monkeypatch.setattr(CommandReq, "send", lambda self: events.append(self.as_bytes))

    async def exercise():
        backend = make_backend(Runtime(), discover=True, write=True)
        await backend.start()
        try:
            assert (await backend.halt())["status"] == "submitted"
            assert events == ["abort", "cancel", bytes.fromhex("feffff")]
            registry.abort_all.assert_called_once_with(
                reason="MCP HALT",
                target_speed=0,
                hard_stop=True,
            )
            cancel.assert_called_once_with(99)
        finally:
            await backend.aclose()
        events.clear()
        backend = make_backend(Runtime(), discover=True, write=False)
        await backend.start()
        try:
            with pytest.raises(BackendError, match="disabled"):
                await backend.halt()
            assert not events
        finally:
            await backend.aclose()

    asyncio.run(exercise())


def test_halt_ignores_and_clears_stale_remembered_target():
    from mcp import Client

    from pytrain_mcp.ai import CommandInterpreter
    from pytrain_mcp.server import create_server

    async def exercise():
        backend = DemoBackend()
        async with Client(create_server(backend, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                ScriptedProvider(),
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            assert (await interpreter.execute("start engine 737")).status == "completed"
            assert interpreter._last_control_target is not None
            backend.get_component = AsyncMock(side_effect=AssertionError("No HALT target lookup"))
            assert (await interpreter.execute("all stop")).status == "completed"
            assert interpreter._last_control_target is None
            backend.get_component.assert_not_called()
            assert backend.events[-1]["operation"] == "halt"

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "replacement", ["stop_all_engines", "shutdown_all_engines", "reset_engine"]
)
def test_model_cannot_substitute_another_control_for_halt(replacement):
    args = {"tmcc_id": 737} if replacement == "reset_engine" else {}
    provider = ScriptedProvider(ModelTurn(calls=(call(replacement, args),)))
    result, backend = asyncio.run(
        run(
            provider,
            "all stop",
            write=True,
            fast_controls=False,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "blocked" and not backend.events
