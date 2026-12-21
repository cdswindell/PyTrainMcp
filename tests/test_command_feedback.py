"""All command families share concise feedback; query data and receipts stay intact."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp import Client
from test_interpreter import ScriptedProvider, call

from pytrain_mcp.ai import CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


@pytest.mark.parametrize(
    "tool,args",
    [
        ("start_engine", {"tmcc_id": 60}),
        ("shutdown_engine", {"tmcc_id": 60}),
        ("reset_engine", {"tmcc_id": 60}),
        ("query_engine_information", {"tmcc_id": 60, "query": "info"}),
        ("stop_engine", {"tmcc_id": 60}),
        ("set_engine_bell", {"tmcc_id": 60, "state": "ding"}),
        ("blow_engine_horn", {"tmcc_id": 60}),
        ("set_engine_momentum", {"tmcc_id": 60, "level": 2}),
        ("set_train_brake", {"tmcc_id": 60, "level": 2}),
        ("set_engine_direction", {"tmcc_id": 60, "direction": "reverse"}),
        ("set_switch", {"tmcc_id": 1, "position": "out"}),
        ("fire_route", {"tmcc_id": 2}),
        ("control_accessory", {"tmcc_id": 3, "command": "aux1_on"}),
    ],
)
def test_successful_model_command_feedback_is_generic(tool, args):
    async def exercise():
        provider = ScriptedProvider(
            ModelTurn(calls=(call(tool, args),)),
            ModelTurn("Command queued. Physical execution is not confirmed."),
        )
        async with Client(create_server(DemoBackend(), demo=True, write=True)) as client:
            interpreter = CommandInterpreter(
                client, provider, write=True, approve=AsyncMock(return_value=True)
            )
            result = await interpreter.execute("test command")
            assert result.status == "completed", result.text
            assert result.text == "Command sent."
            receipts = [event for event in result.executions if event.invocation.name == tool]
            assert len(receipts) == 1 and receipts[0].output["status"] == "simulated"
            assert receipts[0].status == "simulated"

    asyncio.run(exercise())


def test_read_only_answers_are_not_rewritten_as_command_receipts():
    async def exercise():
        provider = ScriptedProvider(ModelTurn("The roster name is Queued Train."))
        async with Client(create_server(DemoBackend(), demo=True)) as client:
            result = await CommandInterpreter(client, provider).execute("What is that train named?")
            assert result.text == "The roster name is Queued Train."

    asyncio.run(exercise())
