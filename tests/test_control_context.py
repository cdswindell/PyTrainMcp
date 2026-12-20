"""Remember a verified control target, never an action or prior authorization."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import AIError, ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


def startup_turns():
    return [ModelTurn(calls=(call("start_engine", {"tmcc_id": 60}),)), ModelTurn("Startup queued.")]


def test_start_then_shut_her_down_revalidates_and_requires_new_approval():
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            *startup_turns(),
            ModelTurn(calls=(call("shutdown_engine", {"tmcc_id": 60}),)),
            ModelTurn("Shutdown queued."),
        )
        approval = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client, provider, write=True, approve=approval, remember_control_target=True
            )
            await interpreter.execute("Start engine 60")
            assert interpreter.last_control_target == CommandContext("engine", 60)
            result = await interpreter.execute("Shut her down")
        assert result.status == "completed"
        assert approval.await_count == 2
        assert len(backend.events) == 2
        assert '"tmcc_id": 60' in provider.requests[1][0]
        assert "last successfully approved control target" in provider.requests[1][0]
        assert provider.requests[1][1] == "Shut her down"
        reads = [event for event in result.executions if event.invocation.read_only]
        assert len(reads) == 3  # Before interpretation, before/after fresh approval.
        assert all(event.invocation.name == "get_component_state" for event in reads)

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "field,value",
    [
        ("road_name", "Replacement engine"),
        ("road_number", "9999"),
        ("bt_id", "ABCD"),
        ("control", "tmcc"),
        ("is_known", False),
    ],
)
def test_metadata_edits_keep_a_remembered_numeric_target(field, value):
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            *startup_turns(),
            ModelTurn(calls=(call("shutdown_engine", {"tmcc_id": 60}),)),
            ModelTurn("Shutdown queued."),
        )
        approval = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client, provider, write=True, approve=approval, remember_control_target=True
            )
            await interpreter.execute("Start engine 60")
            backend._rows["engine"][0][field] = value
            result = await interpreter.execute("Shut her down")
            assert interpreter.last_control_target == CommandContext("engine", 60)
        assert result.status == "completed"
        assert len(provider.requests) == 2
        assert approval.await_count == 2
        assert [event["tmcc_id"] for event in backend.events] == [60, 60]

    asyncio.run(exercise())


def test_metadata_edit_while_approving_keeps_the_numeric_target():
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            ModelTurn(calls=(call("start_engine", {"tmcc_id": 60}),)), ModelTurn("Startup queued.")
        )

        async def approve(invocation):
            backend._rows["engine"][0]["road_name"] = "Replacement engine"
            return True

        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client, provider, write=True, approve=approve, remember_control_target=True
            )
            result = await interpreter.execute("Start engine 60")
            assert interpreter.last_control_target == CommandContext("engine", 60)
        assert result.status == "completed"
        assert backend.events[-1]["tmcc_id"] == 60

    asyncio.run(exercise())


def test_denied_followup_drops_target_and_does_not_reuse_approval():
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            *startup_turns(),
            ModelTurn(calls=(call("shutdown_engine", {"tmcc_id": 60}),)),
            ModelTurn("Please specify a target."),
        )
        approval = AsyncMock(side_effect=[True, False])
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client, provider, write=True, approve=approval, remember_control_target=True
            )
            await interpreter.execute("Start engine 60")
            result = await interpreter.execute("Shut her down")
            assert interpreter.last_control_target is None
            await interpreter.execute("Shut her down")
        assert result.status == "blocked"
        assert approval.await_count == 2
        assert len(backend.events) == 1
        assert "Host selection (data, not a command): null" in provider.requests[-1][0]

    asyncio.run(exercise())


def test_uncertain_write_clears_target_and_is_not_retried():
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            *startup_turns(),
            ModelTurn(calls=(call("shutdown_engine", {"tmcc_id": 60}),)),
            ModelTurn("Please specify a target."),
        )
        async with Client(create_server(backend, demo=True, write=True)) as actual:

            async def dispatch(name, args):
                if name == "shutdown_engine":
                    raise TimeoutError
                return await actual.call_tool(name, args)

            client = SimpleNamespace(
                list_tools=actual.list_tools, call_tool=AsyncMock(side_effect=dispatch)
            )
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                approve=AsyncMock(return_value=True),
                remember_control_target=True,
            )
            await interpreter.execute("Start engine 60")
            result = await interpreter.execute("Shut her down")
            assert interpreter.last_control_target is None
            await interpreter.execute("What happened?")
            shutdowns = [
                call
                for call in client.call_tool.call_args_list
                if call.args[0] == "shutdown_engine"
            ]
            assert len(shutdowns) == 1
        assert result.status == "error"
        assert result.executions[-1].status == "uncertain"

    asyncio.run(exercise())


@pytest.mark.parametrize("reset", ["clear", "explicit"])
def test_clear_or_explicit_selection_replaces_implicit_target(reset):
    async def exercise():
        provider = ScriptedProvider(*startup_turns(), ModelTurn("Selected target."))
        async with Client(create_server(DemoBackend(), demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                approve=AsyncMock(return_value=True),
                remember_control_target=True,
            )
            await interpreter.execute("Start engine 60")
            if reset == "clear":
                interpreter.clear_context()
                context = None
            else:
                context = CommandContext("engine", 737)
            await interpreter.execute("Which engine?", context=context)
            assert interpreter.last_control_target is None
        selection = (
            '"tmcc_id": 737'
            if reset == "explicit"
            else "Host selection (data, not a command): null"
        )
        assert selection in provider.requests[-1][0]
        assert "last successfully approved" not in provider.requests[-1][0]

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "second",
    [
        call("blow_engine_horn", {"tmcc_id": 737}, "second"),
        call("fire_route", {"tmcc_id": 2}, "second"),
    ],
)
def test_multiple_or_other_scope_targets_do_not_create_implicit_selection(second):
    async def exercise():
        provider = ScriptedProvider(
            ModelTurn(calls=(call("blow_engine_horn", {"tmcc_id": 60}), second)), ModelTurn("Done.")
        )
        async with Client(create_server(DemoBackend(), demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                approve=AsyncMock(return_value=True),
                remember_control_target=True,
            )
            result = await interpreter.execute("Explicit controls for two targets")
            assert result.status == "completed"
            assert interpreter.last_control_target is None

    asyncio.run(exercise())


def test_verification_obeys_tool_budget_and_never_approves_if_exhausted():
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(ModelTurn(calls=(call("start_engine", {"tmcc_id": 60}),)))
        approval = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                approve=approval,
                remember_control_target=True,
                max_tool_calls=1,
            )
            result = await interpreter.execute("Start engine 60")
        assert result.status in ("blocked", "limit")
        approval.assert_not_called()
        assert not backend.events

    asyncio.run(exercise())


def test_failed_model_request_clears_target():
    class Failing(ScriptedProvider):
        async def next(self, outputs):
            if len(self.requests) == 2:
                raise AIError("Provider failed")
            return await super().next(outputs)

    async def exercise():
        provider = Failing(*startup_turns())
        async with Client(create_server(DemoBackend(), demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                approve=AsyncMock(return_value=True),
                remember_control_target=True,
            )
            await interpreter.execute("Start engine 60")
            result = await interpreter.execute("Shut her down")
            assert interpreter.last_control_target is None
            assert result.status == "error"

    asyncio.run(exercise())


def test_train_membership_changes_keep_existing_numeric_target():
    async def exercise():
        backend = DemoBackend()
        backend._rows["train"][0]["consist_members"] = [{"tmcc_id": 60}]
        provider = ScriptedProvider(
            ModelTurn(calls=(call("start_engine", {"scope": "train", "tmcc_id": 1}),)),
            ModelTurn("Started."),
            ModelTurn(calls=(call("shutdown_engine", {"scope": "train", "tmcc_id": 1}),)),
            ModelTurn("Shutdown queued."),
        )
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                approve=AsyncMock(return_value=True),
                remember_control_target=True,
            )
            await interpreter.execute("Start train 1")
            assert interpreter.last_control_target == CommandContext("train", 1)
            backend._rows["train"][0]["consist_members"] = [{"tmcc_id": 737}]
            result = await interpreter.execute("Shut it down")
            assert result.status == "completed"
            assert interpreter.last_control_target == CommandContext("train", 1)
        assert len(backend.events) == 2
        assert all(event["scope"] == "train" and event["tmcc_id"] == 1 for event in backend.events)

    asyncio.run(exercise())


def test_cancellation_forgets_control_target():
    async def exercise():
        started = asyncio.Event()

        class Slow(ScriptedProvider):
            async def next(self, outputs):
                if len(self.requests) == 2:
                    started.set()
                    await asyncio.Event().wait()
                return await super().next(outputs)

        provider = Slow(*startup_turns())
        async with Client(create_server(DemoBackend(), demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                write=True,
                approve=AsyncMock(return_value=True),
                remember_control_target=True,
            )
            await interpreter.execute("Start engine 60")
            task = asyncio.create_task(interpreter.execute("Shut her down"))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert interpreter.last_control_target is None

    asyncio.run(exercise())


@pytest.mark.parametrize("proposed_id", [88, 737])
def test_fire_up_biden_then_set_her_slow_does_not_use_older_selection(proposed_id):
    async def exercise():
        backend = DemoBackend()
        backend._rows["engine"][2]["road_name"] = "President Joseph R Biden"
        provider = ScriptedProvider(
            ModelTurn(calls=(call("resolve_engine", {"query": "Biden"}),)),
            ModelTurn(calls=(call("start_engine", {"tmcc_id": 88}, "start"),)),
            ModelTurn("Startup queued."),
            ModelTurn(
                calls=(call("set_railroad_speed", {"tmcc_id": proposed_id, "speed": "slow"}),)
            ),
            ModelTurn("Speed command queued."),
        )
        approval = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as actual:
            dispatch = AsyncMock(side_effect=actual.call_tool)
            client = SimpleNamespace(list_tools=actual.list_tools, call_tool=dispatch)
            interpreter = CommandInterpreter(
                client, provider, write=True, approve=approval, remember_control_target=True
            )
            old_selection = CommandContext("engine", 737)
            await interpreter.execute("Fire Up Biden", context=old_selection)
            assert interpreter.last_control_target == CommandContext("engine", 88)
            result = await interpreter.execute("set her to slow speed", context=old_selection)
        assert '"tmcc_id": 88' in provider.requests[1][0]
        if proposed_id == 88:
            assert result.status == "completed"
            assert approval.await_count == 2
            speed_calls = [
                item for item in dispatch.call_args_list if item.args[0] == "set_railroad_speed"
            ]
            assert len(speed_calls) == 1
            assert speed_calls[0].args[1]["tmcc_id"] == 88
            assert result.executions[-1].output["tmcc_id"] == 88
        else:
            assert result.status == "blocked"
            approval.assert_awaited_once()  # Only the earlier startup was approved.
            assert [event["tmcc_id"] for event in backend.events] == [88]
            assert not any(item.args[0] == "set_railroad_speed" for item in dispatch.call_args_list)

    asyncio.run(exercise())


def test_pronoun_without_any_verified_target_is_blocked_locally():
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(ModelTurn(calls=(call("shutdown_engine", {"tmcc_id": 737}),)))
        approval = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client, provider, write=True, approve=approval, remember_control_target=True
            )
            result = await interpreter.execute("Shut her down")
        assert result.status == "blocked"
        approval.assert_not_called()
        assert not backend.events

    asyncio.run(exercise())


@pytest.mark.parametrize("scope,address", [("engine", 60), ("train", 1)])
def test_exact_engine_train_state_exists_without_known_flag_or_name_evidence(scope, address):
    async def exercise():
        backend = DemoBackend()
        row = next(r for r in backend._rows[scope] if r["tmcc_id"] == address)
        row.update(is_known=False, road_name=None, road_number=None, bt_id=None)
        provider = ScriptedProvider()
        async with Client(create_server(backend, demo=True, write=True)) as client:
            commands = CommandInterpreter(
                client,
                provider,
                write=True,
                fast_controls=True,
                approve=AsyncMock(return_value=True),
                remember_control_target=True,
            )
            context = CommandContext(scope, address)
            result = await commands.execute("Start up", context=context)
            assert result.status == "completed", result.text
            assert not provider.requests
            assert backend.events[-1]["scope"] == scope
            assert backend.events[-1]["tmcc_id"] == address
            backend._rows[scope].remove(row)
            missing = await commands.execute("Shut down", context=context)
            assert missing.status != "completed"
            assert len(backend.events) == 1

    asyncio.run(exercise())
