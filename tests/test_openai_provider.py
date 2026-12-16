"""OpenAI adapter contract; no real credentials or paid API requests."""

import asyncio
import json
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp import Client

from pytrain_mcp.ai import CommandInterpreter
from pytrain_mcp.ai.models import AIError, ToolOutput, ToolSpec
from pytrain_mcp.ai.providers.openai import OpenAIProvider, function_tool
from pytrain_mcp.demo import DemoBackend
from pytrain_mcp.server import create_server

TOOL = ToolSpec(
    "get_engine_state",
    "Inspect reported speed",
    {"type": "object", "properties": {"tmcc_id": {"type": "integer"}}, "required": ["tmcc_id"]},
    True,
)


def test_function_tool_preserves_mcp_schema():
    mapped = function_tool(TOOL)
    assert mapped == {
        "type": "function",
        "name": TOOL.name,
        "description": TOOL.description,
        "parameters": TOOL.parameters,
        "strict": False,
    }


def test_openai_adapter_correlates_tool_output_and_preserves_reasoning():
    reasoning = SimpleNamespace(type="reasoning", encrypted_content="opaque")
    tool_call = SimpleNamespace(
        type="function_call", name="get_engine_state", arguments='{"tmcc_id":60}', call_id="abc"
    )
    response = SimpleNamespace(status="completed", output=[reasoning, tool_call], output_text="")
    done = SimpleNamespace(status="completed", output=[], output_text="Engine 60 is stopped.")
    client = SimpleNamespace(
        responses=SimpleNamespace(create=AsyncMock(side_effect=[response, done]))
    )

    async def exercise():
        provider = OpenAIProvider(model="test-model", client=client)
        session = provider.session("instructions", "What speed?", (TOOL,))
        result = await session.next(())
        assert result.calls[0].call_id == "abc"
        assert result.calls[0].arguments == '{"tmcc_id":60}'
        result = await session.next((ToolOutput("abc", {"speed": 0}),))
        assert result.text == done.output_text
        first, second = client.responses.create.call_args_list
        assert first.kwargs["model"] == "test-model"
        assert first.kwargs["instructions"] == "instructions"
        assert first.kwargs["store"] is False
        assert first.kwargs["parallel_tool_calls"] is False
        assert first.kwargs["include"] == ["reasoning.encrypted_content"]
        assert first.kwargs["tools"] == [function_tool(TOOL)]
        assert first.kwargs["input"] == [{"role": "user", "content": "What speed?"}]
        assert second.kwargs["input"][1:3] == [reasoning, tool_call]
        output = second.kwargs["input"][-1]
        assert output["type"] == "function_call_output"
        assert output["call_id"] == "abc" and json.loads(output["output"]) == {"speed": 0}
        await provider.aclose()  # does not close the caller-owned SDK client

    asyncio.run(exercise())


def test_provider_failure_does_not_leak_upstream_details():
    mock = AsyncMock(side_effect=RuntimeError("private API key or roster data"))
    provider = OpenAIProvider(client=SimpleNamespace(responses=SimpleNamespace(create=mock)))
    with pytest.raises(AIError, match="OpenAI request failed") as error:
        asyncio.run(provider.session("test", "test", (TOOL,)).next(()))
    assert "private" not in str(error.value)


def test_incomplete_response_cannot_propose_a_tool():
    response = SimpleNamespace(status="incomplete", output=[], output_text="")
    mock = AsyncMock(return_value=response)
    provider = OpenAIProvider(client=SimpleNamespace(responses=SimpleNamespace(create=mock)))
    with pytest.raises(AIError, match="incomplete"):
        asyncio.run(provider.session("test", "test", (TOOL,)).next(()))


def test_installed_openai_sdk_http_contract():
    if os.environ.get("PYTRAIN_MCP_REQUIRE_OPENAI_TESTS") == "1":
        import openai
    else:
        openai = pytest.importorskip("openai")
    import httpx

    requests = []

    def reply(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            output = [
                {
                    "id": "fc_test",
                    "type": "function_call",
                    "call_id": "call_test",
                    "name": "get_engine_state",
                    "arguments": '{"tmcc_id":60}',
                    "status": "completed",
                }
            ]
        else:
            output = [
                {
                    "type": "message",
                    "id": "msg_test",
                    "role": "assistant",
                    "status": "completed",
                    "content": [
                        {"type": "output_text", "text": "Engine is stopped.", "annotations": []}
                    ],
                }
            ]
        return httpx.Response(
            200,
            json={
                "id": "resp_test",
                "object": "response",
                "created_at": 0,
                "model": "gpt-5-mini",
                "status": "completed",
                "output": output,
                "parallel_tool_calls": False,
                "tools": [],
                "tool_choice": "auto",
            },
        )

    async def exercise():
        transport = httpx.MockTransport(reply)
        async with openai.AsyncOpenAI(
            api_key="not-a-real-key",
            max_retries=0,
            http_client=httpx.AsyncClient(transport=transport),
        ) as client:
            model = OpenAIProvider(client=client)
            async with Client(create_server(DemoBackend(), demo=True)) as mcp:
                result = await CommandInterpreter(mcp, model, demo=True).execute(
                    "What is the speed of engine 60?"
                )
                assert result.status == "completed"
                assert result.text == "Engine is stopped."
                assert result.executions[0].output["component"]["speed"] == 0
        assert requests[1]["input"][-1]["call_id"] == "call_test"
        assert json.loads(requests[1]["input"][-1]["output"])["component"]["speed"] == 0
        assert len(requests[0]["tools"]) == 15
        assert requests[0]["store"] is False

    asyncio.run(exercise())
