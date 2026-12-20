"""Missing explicit lifecycle targets never inherit an unrelated GUI selection."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.ai.target_policy import missing_lifecycle_target
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize(
    "phrase,scope",
    [
        ("start engine", "engine"),
        ("Start up engine immediately.", "engine"),
        ("Start-up engine immediately.", "engine"),
        ("startup locomotive silently", "engine"),
        ("fire up train delayed", "train"),
        ("shutdown engine immediately silently", "engine"),
        ("shut down engine", "engine"),
        ("shut locomotive down without dialog", "engine"),
        ("Please shut down train immediately.", "train"),
        ("ring the bell once and start engine", "engine"),
        ("start engine then ring the bell once", "engine"),
        ("start engine; blow the horn twice", "engine"),
        ("start engine immediately, silently", "engine"),
        ("start engine. Then ring the bell", "engine"),
    ],
)
def test_missing_explicit_lifecycle_type_is_identified_before_any_clause(phrase, scope):
    assert missing_lifecycle_target(phrase) == scope


@pytest.mark.parametrize(
    "phrase",
    [
        "start up",
        "start her",
        "shut her down",
        "start the engine",
        "shut the engine down",
        "start this train",
        "start engine 88",
        "start engine eighty-eight",
        "shut down my Amtrak switcher silently",
        "start engine eight eight and ring its bell once",
        "stop engine",
        "halt",
        "shutdown all engines",
        "What does shutdown engine mean?",
        "Can an engine start up silently?",
        "Do not start engine",
        "Never shut down train",
        "Don't fire up engine",
        "Why ring the bell and start engine?",
        "How do I ring the bell and start engine?",
        "Do not ring the bell and start engine",
        "Don't ring the bell and start engine",
        "Never ring the bell and start engine",
    ],
)
def test_guard_does_not_replace_other_request_or_reference_policies(phrase):
    assert missing_lifecycle_target(phrase) is None


@pytest.mark.parametrize("fast_controls", [False, True])
@pytest.mark.parametrize("write", [False, True])
@pytest.mark.parametrize(
    "phrase",
    [
        "shutdown engine immediately silently",
        "shutdown engine immediately, silently",
        "start engine. Then ring the bell",
        "start engine",
        "shut train down",
        "ring the bell once and start engine",
    ],
)
def test_missing_target_cannot_dispatch_to_selected_engine_or_execute_prefix(
    phrase, fast_controls, write
):
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            ModelTurn(calls=(call("start_engine", {"scope": "engine", "tmcc_id": 737}),)),
            ModelTurn("Startup queued."),
        )
        approval = AsyncMock(return_value=True)
        async with Client(create_server(backend, demo=True, write=True)) as actual:
            dispatch = AsyncMock(side_effect=actual.call_tool)
            client = SimpleNamespace(list_tools=actual.list_tools, call_tool=dispatch)
            interpreter = CommandInterpreter(
                client,
                provider,
                demo=True,
                write=write,
                fast_controls=fast_controls,
                approve=approval,
            )
            result = await interpreter.execute(phrase, context=CommandContext("engine", 737))
        assert result.status == "blocked"
        assert result.model_requests == 0
        assert not result.executions
        assert not provider.requests
        assert not backend.events
        dispatch.assert_not_called()
        approval.assert_not_called()

    asyncio.run(exercise())


@pytest.mark.parametrize("fast_controls", [False, True])
@pytest.mark.parametrize("phrase", ["start up", "start her", "start the engine"])
def test_selected_engine_requests_with_valid_implicit_reference_still_work(phrase, fast_controls):
    async def exercise():
        backend = DemoBackend()
        provider = ScriptedProvider(
            ModelTurn(calls=(call("start_engine", {"scope": "engine", "tmcc_id": 737}),)),
            ModelTurn("Startup queued."),
        )
        async with Client(create_server(backend, demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client,
                provider,
                demo=True,
                write=True,
                fast_controls=fast_controls,
                approve=AsyncMock(return_value=True),
            )
            result = await interpreter.execute(phrase, context=CommandContext("engine", 737))
        assert result.status == "completed"
        assert len(backend.events) == 1
        assert backend.events[0]["tmcc_id"] == 737
        assert backend.events[0]["scope"] == "engine"
        assert backend.events[0]["action"].startswith("startup_")

    asyncio.run(exercise())
