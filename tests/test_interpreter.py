"""Provider-neutral commands against the real in-memory MCP demo server."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp import Client

from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.models import ModelTurn, ToolCall
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server


def call(name, args=None, id="call-1"):
    return ToolCall(id, name, json.dumps(args or {}))


class ScriptedProvider:
    def __init__(self, *turns):
        self.turns = list(turns)
        self.requests = []
        self.outputs = []

    def session(self, instructions, prompt, tools):
        self.requests.append((instructions, prompt, tools))
        return self

    async def next(self, outputs):
        self.outputs.append(outputs)
        return self.turns.pop(0)


async def run(provider, command="test command", *, demo=None, server_write=True, **kwargs):
    demo = demo or DemoBackend()
    context = kwargs.pop("context", None)
    async with Client(create_server(demo, demo=True, write=server_write)) as client:
        interpreter = CommandInterpreter(client, provider, demo=True, **kwargs)
        result = await interpreter.execute(command, context=context)
    return result, demo


def test_read_query_and_schema_discovery():
    provider = ScriptedProvider(
        ModelTurn(calls=(call("list_engines"),)),
        ModelTurn("There are three simulated engines."),
    )
    result, backend = asyncio.run(run(provider, "Which engines are on the layout?"))
    assert result.status == "completed"
    assert result.text.startswith("There are three")
    assert len(result.executions) == 1
    assert result.executions[0].output["count"] == 3
    assert provider.outputs[1][0].output["components"][0]["tmcc_id"] == 60
    assert backend.events == []
    tools = {tool.name: tool for tool in provider.requests[0][2]}
    assert len(tools) == 15
    assert all(tool.read_only for tool in tools.values())
    assert tools["get_engine_state"].parameters["additionalProperties"] is False


def test_resolve_then_write_with_confirmation_and_selection():
    provider = ScriptedProvider(
        ModelTurn(calls=(call("resolve_engine", {"query": "Santa Fe"}),)),
        ModelTurn(calls=(call("set_engine_momentum", {"tmcc_id": 60, "level": 6}, "call-2"),)),
        ModelTurn("Momentum command simulated."),
    )
    approval = AsyncMock(return_value=True)
    result, demo = asyncio.run(
        run(
            provider,
            "Set the Santa Fe's momentum to six.",
            write=True,
            approve=approval,
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "completed"
    assert result.executions[-1].status == "simulated"
    assert demo.events[-1]["action"] == "momentum"
    assert demo.events[-1]["data"] == 6
    assert len(provider.requests[0][2]) == 38
    assert "set_sound_sequence_control" in {tool.name for tool in provider.requests[0][2]}
    assert '"scope": "engine", "tmcc_id": 60' in provider.requests[0][0]
    approval.assert_awaited_once()
    invocation = approval.call_args.args[0]
    assert invocation.arguments["scope"] == "engine"


@pytest.mark.parametrize("approval", [None, False])
def test_write_requires_explicit_approval(approval):
    provider = ScriptedProvider(ModelTurn(calls=(call("blow_engine_horn", {"tmcc_id": 60}),)))
    callback = None if approval is None else AsyncMock(return_value=approval)
    result, demo = asyncio.run(run(provider, write=True, approve=callback))
    assert result.status == "blocked"
    assert demo.events == []
    assert result.executions[0].status == "blocked"


@pytest.mark.parametrize(
    "proposed",
    [
        call("set_engine_speed", {"tmcc_id": 60, "speed": 10}),
        call("unknown_admin_tool", {}),
        call("list_engines", {"unexpected": True}),
        call("get_engine_state", {"tmcc_id": True}),
        call("get_engine_state", {"tmcc_id": -1}),
        call("get_engine_state", {"tmcc_id": "60"}),
        ToolCall("a", "get_engine_state", '{"tmcc_id":60,"tmcc_id":88}'),
        ToolCall("a", "get_engine_state", '{"tmcc_id":NaN}'),
        ToolCall("a", "get_engine_state", '{"tmcc_id":1e999}'),
        ToolCall("a", "get_engine_state", "[]"),
        ToolCall("a", "get_engine_state", "not json"),
    ],
)
def test_rejects_unavailable_or_malformed_calls(proposed):
    provider = ScriptedProvider(ModelTurn(calls=(proposed,)))
    result, demo = asyncio.run(run(provider))
    assert result.status == "blocked"
    assert result.executions == ()
    assert demo.events == []


def test_server_without_write_cannot_be_overridden():
    provider = ScriptedProvider(ModelTurn(calls=(call("blow_engine_horn", {"tmcc_id": 60}),)))
    approval = AsyncMock(return_value=True)
    result, demo = asyncio.run(run(provider, server_write=False, write=True, approve=approval))
    assert result.status == "blocked"
    approval.assert_not_called()
    assert not demo.events


def test_ambiguous_name_aborts_remaining_writes_even_in_same_batch():
    demo = DemoBackend()
    demo._rows["engine"][1]["road_name"] = "Santa Fe"
    provider = ScriptedProvider(
        ModelTurn(
            calls=(
                call("resolve_engine", {"query": "Santa Fe"}),
                call("blow_engine_horn", {"tmcc_id": 60}, "call-2"),
            )
        )
    )
    approval = AsyncMock(return_value=True)
    result, _ = asyncio.run(run(provider, demo=demo, write=True, approve=approval))
    assert result.status == "blocked"
    assert "60, 737" in result.text
    approval.assert_not_called()
    assert not demo.events


def test_batch_invalid_call_prevents_earlier_write():
    provider = ScriptedProvider(
        ModelTurn(
            calls=(
                call("blow_engine_horn", {"tmcc_id": 60}),
                call("get_engine_state", {"tmcc_id": 0}, "call-2"),
            )
        )
    )
    approval = AsyncMock(return_value=True)
    result, demo = asyncio.run(run(provider, write=True, approve=approval))
    assert result.status == "blocked"
    approval.assert_not_called()
    assert not demo.events


def test_duplicate_write_default_scope_is_deduplicated():
    provider = ScriptedProvider(
        ModelTurn(calls=(call("blow_engine_horn", {"tmcc_id": 60}),)),
        ModelTurn(calls=(call("blow_engine_horn", {"tmcc_id": 60, "scope": "engine"}, "call-2"),)),
    )
    result, demo = asyncio.run(run(provider, write=True, approve=AsyncMock(return_value=True)))
    assert result.status == "blocked"
    assert len(demo.events) == 1


def test_duplicate_id_and_call_budget_fail_before_batch():
    provider = ScriptedProvider(ModelTurn(calls=(call("list_engines"), call("list_trains"))))
    result, _ = asyncio.run(run(provider))
    assert result.status == "blocked"
    assert not result.executions
    provider = ScriptedProvider(
        ModelTurn(calls=(call("list_engines"), call("list_trains", id="call-2")))
    )
    result, _ = asyncio.run(run(provider, max_tool_calls=1))
    assert result.status == "limit"
    assert not result.executions


def test_native_validation_error_never_retried_or_followed_by_write():
    provider = ScriptedProvider(
        ModelTurn(
            calls=(
                call("set_engine_momentum", {"tmcc_id": 99, "level": 6}),
                call("blow_engine_horn", {"tmcc_id": 60}, "call-2"),
            )
        )
    )
    result, demo = asyncio.run(run(provider, write=True, approve=AsyncMock(return_value=True)))
    assert result.status == "error"
    assert result.executions[0].status == "uncertain"
    assert not demo.events
    assert len(provider.outputs) == 1


def test_timeout_does_not_execute_more_tools():
    class Slow(ScriptedProvider):
        async def next(self, outputs):
            await asyncio.sleep(1)

    result, demo = asyncio.run(run(Slow(), model_timeout=0.01))
    assert result.status == "error"
    assert not demo.events


def test_write_timeout_is_uncertain_and_not_retried():
    async def exercise():
        async with Client(create_server(DemoBackend(), demo=True, write=True)) as actual:
            client = SimpleNamespace(list_tools=actual.list_tools, call_tool=AsyncMock())
            client.call_tool.side_effect = TimeoutError
            provider = ScriptedProvider(
                ModelTurn(calls=(call("blow_engine_horn", {"tmcc_id": 60}),)),
                ModelTurn("should not run"),
            )
            result = await CommandInterpreter(
                client, provider, write=True, approve=AsyncMock(return_value=True)
            ).execute("Horn.")
            assert result.status == "error"
            assert result.executions[0].status == "uncertain"
            client.call_tool.assert_awaited_once()
            assert len(provider.outputs) == 1

    asyncio.run(exercise())


def test_approval_callback_cannot_mutate_the_request():
    async def approve(invocation):
        invocation.arguments["tmcc_id"] = 737
        return True

    provider = ScriptedProvider(
        ModelTurn(calls=(call("set_engine_momentum", {"tmcc_id": 60, "level": 4}),)),
        ModelTurn("Done."),
    )
    result, demo = asyncio.run(run(provider, write=True, approve=approve))
    assert result.status == "completed"
    assert demo.events[0]["tmcc_id"] == 60


@pytest.mark.parametrize(
    "scope,address", [("switch", 1), ("engine", True), ("train", 0), ("engine", 10000)]
)
def test_invalid_selected_target(scope, address):
    with pytest.raises(ValueError):
        CommandContext(scope, address)


def test_unknown_write_receipt_stops_utterance():
    async def exercise():
        async with Client(create_server(DemoBackend(), demo=True, write=True)) as actual:
            mock = AsyncMock(return_value=SimpleNamespace(is_error=False, structured_content={}))
            client = SimpleNamespace(list_tools=actual.list_tools, call_tool=mock)
            provider = ScriptedProvider(
                ModelTurn(calls=(call("blow_engine_horn", {"tmcc_id": 60}),)),
                ModelTurn("Should not run"),
            )
            result = await CommandInterpreter(
                client, provider, write=True, approve=AsyncMock(return_value=True)
            ).execute("Horn.")
            assert result.status == "error"
            assert result.executions[0].status == "uncertain"
            mock.assert_awaited_once()
            assert len(provider.outputs) == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("approve", [False, True])
def test_amtrak_switcher_startup_resolves_metadata_before_approval(approve):
    demo = DemoBackend()
    demo._rows["engine"] = [
        {
            "scope": "engine",
            "tmcc_id": address,
            "road_name": "Amtrak SW1",
            "road_number": "0737",
            "bt_id": "ABCD",
            "engine_type": "Diesel switcher",
            "control": "legacy",
            "speed": 0,
        }
        for address in (37, 737)
    ]
    provider = ScriptedProvider(
        ModelTurn(calls=(call("resolve_engine", {"query": "Amtrak switcher"}),)),
        ModelTurn(calls=(call("start_engine", {"tmcc_id": 737}, "start"),)),
        ModelTurn("Startup submitted."),
    )
    approval = AsyncMock(return_value=approve)
    result, demo = asyncio.run(
        run(provider, "Start up my Amtrak switcher", demo=demo, write=True, approve=approval)
    )
    assert result.status == ("completed" if approve else "blocked")
    assert result.executions[0].output["selected"]["tmcc_id"] == 737
    approval.assert_awaited_once()
    assert approval.call_args.args[0].arguments["tmcc_id"] == 737
    assert len(demo.events) == (1 if approve else 0)


@pytest.mark.parametrize(
    "tool,verb,action",
    [
        ("start_engine", "Start up", "startup_immediate"),
        ("shutdown_engine", "Shut her down", "shutdown_immediate"),
    ],
)
@pytest.mark.parametrize(
    "modifier",
    [
        "silently",
        "without dialog",
        "without dialogue",
        "without announcements",
        "immediate",
        "immediately",
    ],
)
def test_silent_lifecycle_guidance_and_single_native_dispatch(tool, verb, action, modifier):
    provider = ScriptedProvider(
        ModelTurn(calls=(call(tool, {"tmcc_id": 60, "sequence": "immediate"}),)),
        ModelTurn("Command queued."),
    )
    result, backend = asyncio.run(
        run(
            provider,
            f"{verb} {modifier}",
            write=True,
            approve=AsyncMock(return_value=True),
            context=CommandContext("engine", 60),
        )
    )
    assert result.status == "completed"
    instructions, _, tools = provider.requests[0]
    assert f'"{modifier}"' in instructions
    assert "Do not send sound-off or sound-on commands" in instructions
    description = next(t.description for t in tools if t.name == tool)
    assert f'"{modifier}"' in description
    assert "IMMEDIATE" in description
    assert "DELAYED" in description
    assert [event["action"] for event in backend.events] == [action]
