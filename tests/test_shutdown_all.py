"""Explicit global shutdown uses the existing broadcast, with no default prompt."""

import asyncio
from functools import partial
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call, run

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.fast_controls import broadcast_shutdown_arguments, local_control
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize(
    "phrase",
    [
        "shutdown all engines",
        "Shut down all the engines.",
        "shut all engines down",
        "please shut down all my locomotives silently",
        "shutdown every engine",
        "Could you please shutdown all engines immediately?",
    ],
)
def test_global_shutdown_is_one_no_prompt_broadcast_without_roster(monkeypatch, phrase):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(side_effect=AssertionError("Global shutdown must not prompt"))
    provider = ScriptedProvider()
    backend = DemoBackend()
    backend._rows["engine"] = []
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
    assert [e.invocation.name for e in result.executions] == ["shutdown_all_engines"]
    assert len(backend.events) == 1
    assert backend.events[0]["protocols"] == ["legacy", "tmcc"]
    assert backend.events[0]["sequence"] == "immediate"
    assert backend.events[0]["scope"] == "engine" and backend.events[0]["tmcc_id"] == 99
    assert "simulated" in result.text and "No physical command" in result.text
    reader.assert_not_called()


@pytest.mark.parametrize(
    "phrase",
    [
        "shutdown Biden",
        "shutdown all Amtrak engines",
        "what does shutdown all engines do?",
        "don't shutdown all engines",
        "shutdown all engines if stopped",
        "shutdown all engines then start Biden",
        "shutdown all trains",
    ],
)
def test_other_requests_cannot_trigger_global_shutdown(phrase):
    assert broadcast_shutdown_arguments(phrase) is None
    assert local_control(phrase, None) is None or phrase == "shutdown Biden"
    provider = ScriptedProvider(ModelTurn(calls=(call("shutdown_all_engines"),)))
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(provider, phrase, write=True, fast_controls=False, approve=approval)
    )
    assert result.status == "blocked" and not backend.events
    approval.assert_not_called()


@pytest.mark.parametrize("write,server_write", [(False, True), (True, False)])
def test_broadcast_still_needs_write_permission_on_both_sides(write, server_write):
    provider = ScriptedProvider(ModelTurn(calls=(call("shutdown_all_engines"),)))
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(
            provider,
            "shutdown all engines",
            write=write,
            server_write=server_write,
            fast_controls=True,
            approve=approval,
        )
    )
    assert result.status == "blocked" and not backend.events
    approval.assert_not_called()


@pytest.mark.parametrize("confirm_all,tty", [(True, True), (False, False)])
def test_explicit_strict_policy_and_terminal_gate_are_retained(monkeypatch, confirm_all, tty):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: tty)
    reader = AsyncMock(return_value="no")
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "shutdown all engines",
            write=True,
            fast_controls=True,
            approve=partial(chat._approve_live, read_line=reader, confirm_all=confirm_all),
        )
    )
    assert result.status == "blocked" and not backend.events
    assert reader.await_count == (1 if tty else 0)


def test_model_can_submit_explicit_global_shutdown_with_fast_controls_disabled():
    provider = ScriptedProvider(
        ModelTurn(calls=(call("shutdown_all_engines"),)), ModelTurn("Queued.")
    )
    result, backend = asyncio.run(
        run(
            provider,
            "shutdown all engines",
            write=True,
            fast_controls=False,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "completed" and result.model_requests == 2
    names = {tool.name for tool in provider.requests[0][2]}
    assert "shutdown_all_engines" in names
    assert "stop_all_engines" not in names
    assert backend.events[0]["sequence"] == "immediate"


@pytest.mark.parametrize("args", [{"protocols": ["legacy"]}, {"sequence": "auto"}])
def test_model_cannot_change_scope_or_default_sequence_of_all_engine_shutdown(args):
    provider = ScriptedProvider(ModelTurn(calls=(call("shutdown_all_engines", args),)))
    result, backend = asyncio.run(
        run(
            provider,
            "shutdown all engines",
            write=True,
            fast_controls=False,
            approve=AsyncMock(return_value=True),
        )
    )
    assert result.status == "blocked" and not backend.events


@pytest.mark.parametrize("uncertain", [False, True])
def test_global_shutdown_ignores_missing_remembered_target_and_clears_startup_memory(uncertain):
    class Backend(DemoBackend):
        calls = 0

        async def broadcast(self, *args, **kwargs):
            self.calls += 1
            if uncertain:
                raise RuntimeError("Transport disconnected")
            return await super().broadcast(*args, **kwargs)

    async def exercise():
        backend = Backend()
        provider = ScriptedProvider()
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            assert (await interpreter.execute("start engine 60")).status == "completed"
            assert interpreter.session_started_targets == (CommandContext("engine", 60),)
            backend._rows["engine"] = []
            result = await interpreter.execute("shutdown all engines")
            assert result.status == ("error" if uncertain else "completed")
            assert result.model_requests == 0 and backend.calls == 1
            assert interpreter.session_started_targets == ()
            assert interpreter.last_control_target is None
            assert not any(e.invocation.read_only for e in result.executions)
            if uncertain:
                assert result.executions[-1].status == "uncertain"
                assert "may still execute" in result.text

    asyncio.run(exercise())


def test_console_wires_global_shutdown_default_without_prompt(monkeypatch):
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
    reader = AsyncMock(side_effect=AssertionError("No confirmation expected"))
    args = chat._parse_args(["-write", "-command", "shutdown all engines"])
    assert asyncio.run(chat._run(args, approval_reader=reader)) == 0
    assert len(backend.events) == 1 and not provider.requests
    reader.assert_not_called()


@pytest.mark.parametrize(
    "calls",
    [
        (call("start_engine", {"tmcc_id": 60}, "start"), call("shutdown_all_engines", id="all")),
        (
            call("shutdown_all_engines", id="first"),
            call("shutdown_all_engines", {"protocols": ["tmcc", "legacy"]}, "second"),
        ),
    ],
)
def test_global_shutdown_does_not_authorize_extra_or_duplicate_writes(calls):
    provider = ScriptedProvider(ModelTurn(calls=calls))
    approval = AsyncMock(return_value=True)
    result, backend = asyncio.run(
        run(provider, "shutdown all engines", write=True, fast_controls=False, approve=approval)
    )
    assert result.status == "blocked" and not backend.events
    approval.assert_not_called()
