"""Global stop is speed zero with ramp preemption, not shutdown or HALT."""

import asyncio
from functools import partial
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call, run

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.fast_controls import broadcast_stop_arguments, local_control
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize(
    "phrase",
    [
        "stop all engines",
        "Stop all the engines.",
        "please stop all my locomotives now",
        "stop every engine immediately",
        "Could you please stop all engines?",
    ],
)
def test_global_stop_uses_one_no_prompt_broadcast_without_roster(monkeypatch, phrase):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(side_effect=AssertionError("Stop-all must not prompt"))
    backend = DemoBackend()
    backend._rows["engine"] = []
    provider = ScriptedProvider()
    result, backend = asyncio.run(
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
    assert [e.invocation.name for e in result.executions] == ["stop_all_engines"]
    assert len(backend.events) == 1
    assert backend.events[0]["operation"] == "stop"
    assert backend.events[0]["protocols"] == ["legacy", "tmcc"]
    assert backend.events[0]["sequence"] == "auto"
    assert backend.events[0]["scope"] == "engine" and backend.events[0]["tmcc_id"] == 99
    assert "Stop-all broadcast simulated" in result.text
    reader.assert_not_called()


@pytest.mark.parametrize(
    "phrase",
    [
        "stop Biden",
        "stop all Amtrak engines",
        "what does stop all engines mean?",
        "don't stop all engines",
        "stop all engines if needed",
        "stop all engines then start Biden",
        "halt all engines",
        "stop all trains",
    ],
)
def test_only_explicit_standalone_stop_all_can_authorize_broadcast(phrase):
    assert broadcast_stop_arguments(phrase) is None
    assert local_control(phrase, None) is None or phrase == "stop Biden"
    provider = ScriptedProvider(ModelTurn(calls=(call("stop_all_engines"),)))
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(provider, phrase, write=True, fast_controls=False, approve=approval)
    )
    assert result.status == "blocked" and not backend.events
    approval.assert_not_called()


@pytest.mark.parametrize(
    "text,tool",
    [("stop all engines", "shutdown_all_engines"), ("shutdown all engines", "stop_all_engines")],
)
def test_stop_and_shutdown_cannot_be_substituted_by_the_model(text, tool):
    provider = ScriptedProvider(ModelTurn(calls=(call(tool),)))
    result, backend = asyncio.run(
        run(provider, text, write=True, fast_controls=False, approve=AsyncMock(return_value=True))
    )
    assert result.status == "blocked" and not backend.events


@pytest.mark.parametrize("write,server_write", [(False, True), (True, False)])
def test_stop_all_retains_write_gates(write, server_write):
    provider = ScriptedProvider(ModelTurn(calls=(call("stop_all_engines"),)))
    result, backend = asyncio.run(
        run(
            provider,
            "stop all engines",
            write=write,
            server_write=server_write,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "blocked" and not backend.events


@pytest.mark.parametrize("confirm_all,tty", [(True, True), (False, False)])
def test_strict_override_and_interactive_terminal_requirements_remain(
    monkeypatch, confirm_all, tty
):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: tty)
    reader = AsyncMock(return_value="no")
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "stop all engines",
            write=True,
            fast_controls=True,
            approve=partial(chat._approve_live, read_line=reader, confirm_all=confirm_all),
        )
    )
    assert result.status == "blocked" and not backend.events
    assert reader.await_count == (1 if tty else 0)


@pytest.mark.parametrize("uncertain", [False, True])
def test_stop_all_retains_startup_receipts_and_ignores_stale_last_target(uncertain):
    class Backend(DemoBackend):
        calls = 0

        async def broadcast(self, *args, **kwargs):
            self.calls += 1
            if uncertain:
                raise RuntimeError("Transport disconnected")
            return await super().broadcast(*args, **kwargs)

    async def exercise():
        backend = Backend()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                ScriptedProvider(),
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            assert (await interpreter.execute("start engine 60")).status == "completed"
            backend._rows["engine"] = []
            result = await interpreter.execute("stop all engines")
            assert result.status == ("error" if uncertain else "completed")
            assert result.model_requests == 0 and backend.calls == 1
            assert interpreter.session_started_targets == (CommandContext("engine", 60),)
            assert interpreter.last_control_target is None
            assert not any(e.invocation.read_only for e in result.executions)
            if uncertain:
                assert result.executions[-1].status == "uncertain"

    asyncio.run(exercise())


def test_stop_all_available_through_model_with_fast_path_disabled():
    provider = ScriptedProvider(ModelTurn(calls=(call("stop_all_engines"),)), ModelTurn("Queued."))
    result, backend = asyncio.run(
        run(
            provider,
            "stop all engines",
            write=True,
            fast_controls=False,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and backend.events[0]["operation"] == "stop"
    assert result.model_requests == 2


def test_live_console_wires_no_prompt_stop_all(monkeypatch):
    class Provider(ScriptedProvider):
        async def check_model(self):
            pass

        async def aclose(self):
            pass

    provider = Provider()
    backend = DemoBackend()
    monkeypatch.setattr(chat, "OpenAIProvider", lambda **kwargs: provider)
    monkeypatch.setattr(
        chat, "_target", lambda *args, **kwargs: create_server(backend, write=True, demo=True)
    )
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(side_effect=AssertionError("No prompt expected"))
    assert (
        asyncio.run(
            chat._run(
                chat._parse_args(["-write", "-command", "stop all engines"]), approval_reader=reader
            )
        )
        == 0
    )
    assert backend.events[0]["operation"] == "stop" and not provider.requests
    reader.assert_not_called()
