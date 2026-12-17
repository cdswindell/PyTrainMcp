"""No API/audio/hardware: local intents share the real interpreter safety pipeline."""

import asyncio
from functools import partial
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call, run

from pytrain_mcp import chat
from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.fast_controls import local_control
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize(
    "phrase,action",
    [
        ("Reset.", "reset"),
        ("reset her", "reset"),
        ("Ring the bell once.", "bell_ding"),
        ("ring her bell once", "bell_ding"),
        ("Please turn the bell off!", "bell_off"),
        ("bell on", "bell_on"),
        ("Start up silently", "startup_immediate"),
        ("start up without dialog", "startup_immediate"),
        ("fire up immediately", "startup_immediate"),
        ("startup delayed", "startup_delayed"),
        ("shut her down silently", "shutdown_immediate"),
        ("shutdown immediate", "shutdown_immediate"),
        ("shut down without dialogue", "shutdown_immediate"),
        ("Stop", "stop"),
        ("stop this engine", "stop"),
        ("set her to slow speed", "railroad_slow"),
        ("set speed to 10 steps", "speed"),
        ("set it to 0", "speed"),
    ],
)
def test_selected_commands_use_zero_model_requests_and_fresh_identity(phrase, action):
    provider = ScriptedProvider()  # Any attempt to use the provider fails.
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
    assert dict(result.timings)["model"] == 0
    assert all(seconds >= 0 for _, seconds in result.timings)
    assert not provider.requests
    controls = [e for e in result.executions if not e.invocation.read_only]
    assert len(controls) == 1
    assert controls[0].status == "simulated"
    assert controls[0].output["action"] == action
    assert controls[0].output["tmcc_id"] == 60
    assert len([e for e in result.executions if e.invocation.name == "get_component_state"]) == 2
    approval.assert_awaited_once()
    assert "simulated" in result.text.lower()


@pytest.mark.parametrize(
    "phrase",
    [
        "don't reset",
        "reset and start up",
        "reset in 10 seconds",
        "reset twice",
        "ring the bell twice",
        "stop engine 88",
        "set her to -5",
        "set speed to 10 mph",
        "start up my Amtrak switcher",
        "shut Biden down silently",
        "if it stops, reset",
        "what happens if I reset?",
        "start train 1",
        "set this train to slow speed",
        "reset the train",
        "ring Amtrak's bell once",
        "set speed to 5 then 10",
    ],
)
def test_nonexact_requests_are_never_partially_executed(phrase):
    assert local_control(phrase, CommandContext("engine", 60)) is None
    provider = ScriptedProvider(ModelTurn("Please clarify."))
    result, backend = asyncio.run(
        run(
            provider,
            phrase,
            fast_controls=True,
            write=True,
            context=CommandContext("engine", 60),
            approve=AsyncMock(return_value=True),
        )
    )
    assert not result.local_control and result.model_requests == 1
    assert not backend.events


@pytest.mark.parametrize(
    "write,context,fast",
    [
        (False, CommandContext("engine", 60), True),
        (True, None, True),
        (True, CommandContext("engine", 60), False),
    ],
)
def test_readonly_missing_target_and_optout_keep_model_path(write, context, fast):
    provider = ScriptedProvider(ModelTurn("Which engine?"))
    result, backend = asyncio.run(
        run(provider, "Reset", write=write, context=context, fast_controls=fast)
    )
    assert not result.local_control and result.model_requests == 1
    assert not backend.events


@pytest.mark.parametrize("approved", [False, True])
def test_fast_speed_increase_keeps_console_approval(monkeypatch, approved):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(return_value="yes" if approved else "no")
    preview = AsyncMock(
        return_value={
            "scope": "engine",
            "tmcc_id": 60,
            "requested_speed": 20,
            "current_speed": 0,
            "target_speed": 0,
        }
    )
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "set speed to 20",
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 60),
            approve=partial(chat._approve_live, read_line=reader, preview_speed=preview),
        )
    )
    assert result.status == ("completed" if approved else "blocked")
    assert any(e.status == "simulated" for e in result.executions) is approved
    reader.assert_awaited_once()
    preview.assert_awaited_once()
    assert result.model_requests == 0


def test_fast_reduction_skips_prompt_after_fresh_preview(monkeypatch):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True)
    reader = AsyncMock(side_effect=AssertionError("A reduction must not prompt"))
    preview = AsyncMock(
        return_value={
            "scope": "engine",
            "tmcc_id": 60,
            "requested_speed": 10,
            "current_speed": 20,
            "target_speed": 20,
        }
    )
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "set speed to 10",
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 60),
            approve=partial(chat._approve_live, read_line=reader, preview_speed=preview),
        )
    )
    assert result.status == "completed"
    assert result.executions[-1].output["data"] == 10
    reader.assert_not_called()
    preview.assert_awaited_once()


def test_fast_control_cannot_bypass_identity_change_during_approval():
    backend = DemoBackend()

    async def approve(_):
        backend._rows["engine"][0]["road_name"] = "Changed locomotive"
        return True

    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "Reset",
            demo=backend,
            fast_controls=True,
            write=True,
            approve=approve,
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "blocked" and not backend.events
    assert "identity changed" in result.text


def test_fast_control_uses_latest_verified_named_target_instead_of_old_selection():
    async def exercise():
        backend = DemoBackend()
        target = backend._rows["engine"][1]["tmcc_id"]
        provider = ScriptedProvider(
            ModelTurn(calls=(call("start_engine", {"tmcc_id": target}),)), ModelTurn("Queued.")
        )
        async with Client(create_server(backend, write=True, demo=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                fast_controls=True,
                remember_control_target=True,
                approve=AsyncMock(return_value=True),
            )
            selected = CommandContext("engine", 60)
            first = await interpreter.execute("Start the other locomotive", context=selected)
            assert first.status == "completed" and first.model_requests == 2
            second = await interpreter.execute("shut her down silently", context=selected)
            assert second.local_control and second.model_requests == 0
        assert [e["tmcc_id"] for e in backend.events] == [target, target]

    asyncio.run(exercise())


def test_failed_fast_write_is_not_retried_or_reinterpreted():
    class FailingBackend(DemoBackend):
        async def execute(self, *args, **kwargs):
            raise RuntimeError("Transport failed")

    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "Reset",
            demo=FailingBackend(),
            write=True,
            fast_controls=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "error" and result.model_requests == 0
    assert len([e for e in result.executions if not e.invocation.read_only]) == 1
    assert result.executions[-1].status == "uncertain"
    assert "may still execute" in result.text


def test_fast_console_default_optout_and_voice_timing(monkeypatch, capsys):
    class Provider(ScriptedProvider):
        async def check_model(self):
            pass

        async def aclose(self):
            pass

    async def exercise(fast):
        provider = Provider(
            ModelTurn(calls=(call("reset_engine", {"tmcc_id": 60}),)), ModelTurn("Queued.")
        )
        monkeypatch.setattr(chat, "OpenAIProvider", lambda **kwargs: provider)
        args = chat._parse_args(
            ["-demo", "-write", "-engine", "60", "-command", "Reset"]
            + ([] if fast else ["-no-fast-controls"])
        )
        reports = []

        async def console(args, interpreter, **kwargs):
            return await chat._console(
                args, interpreter, on_timing=lambda *row: reports.append(row)
            )

        assert await chat._run(args, console=console) == 0
        assert len(provider.requests) == (0 if fast else 1)
        assert {row[0] for row in reports} == {
            "interpretation/control including approval",
            "MCP discovery/state/control",
            "model",
            "approval including speed preview",
        }

    asyncio.run(exercise(True))
    assert "local path | model requests: 0" in capsys.readouterr().err
    asyncio.run(exercise(False))
    assert "model path | model requests: 2" in capsys.readouterr().err


@pytest.mark.parametrize("confirm_all,tty", [(True, True), (False, False)])
def test_fast_reset_preserves_strict_approval_and_tty_gate(monkeypatch, confirm_all, tty):
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: tty)
    reader = AsyncMock(return_value="no")
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "Reset",
            write=True,
            fast_controls=True,
            context=CommandContext("engine", 60),
            approve=partial(chat._approve_live, read_line=reader, confirm_all=confirm_all),
        )
    )
    assert result.status == "blocked" and not backend.events
    assert result.local_control and result.model_requests == 0
    assert reader.await_count == (1 if tty else 0)


def test_fast_train_control_retains_scope_and_validates_identity():
    backend = DemoBackend()
    target = backend._rows["train"][0]["tmcc_id"]
    result, backend = asyncio.run(
        run(
            ScriptedProvider(),
            "reset this train",
            write=True,
            fast_controls=True,
            context=CommandContext("train", target),
            approve=AsyncMock(return_value=True),
            demo=backend,
        )
    )
    assert result.status == "completed"
    assert backend.events == [{"scope": "train", "tmcc_id": target, "action": "reset", "data": 0}]
    assert result.local_control and result.model_requests == 0


def test_local_plan_cannot_use_unavailable_tool_or_fall_back_to_model():
    approval = AsyncMock(return_value=True)
    provider = ScriptedProvider()
    result, backend = asyncio.run(
        run(
            provider,
            "Reset",
            write=True,
            server_write=False,
            fast_controls=True,
            context=CommandContext("engine", 60),
            approve=approval,
        )
    )
    assert result.status == "blocked" and not backend.events
    assert result.local_control and result.model_requests == 0
    assert not provider.requests
    approval.assert_not_called()
