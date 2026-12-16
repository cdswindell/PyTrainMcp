"""OpenAI Responses API adapter; native commands are executed by the host, never OpenAI."""

from __future__ import annotations

import json
import os
from typing import Any

from ..models import AIError, ModelTurn, ToolCall, ToolOutput, ToolSpec

DEFAULT_MODEL = "gpt-5-mini"


def function_tool(tool: ToolSpec) -> dict[str, Any]:
    # MCP optional/defaulted fields do not satisfy OpenAI's strict-schema
    # requirements as-is. Keep their original meanings; validate locally.
    return {
        "type": "function",
        "name": tool.name,
        "description": tool.description,
        "parameters": tool.parameters,
        "strict": False,
    }


class OpenAIProvider:
    def __init__(self, *, model: str = DEFAULT_MODEL, timeout: float = 30.0, client=None):
        self.model = model
        self._owns_client = client is None
        if client is None:
            try:
                from openai import AsyncOpenAI
            except ImportError:
                raise AIError(
                    "OpenAI support requires pip install -r requirements.txt from the checkout, "
                    "or the openai package extra with a package installation."
                ) from None
            if not os.environ.get("OPENAI_API_KEY", "").strip():
                raise AIError(
                    "Set OPENAI_API_KEY in your environment before starting pytrain-chat."
                )
            try:
                client = AsyncOpenAI(timeout=timeout, max_retries=0)
            except Exception:
                raise AIError("Could not initialize the OpenAI client.") from None
        self._client = client

    async def aclose(self):
        if self._owns_client:
            await self._client.close()

    def session(self, instructions: str, prompt: str, tools: tuple[ToolSpec, ...]):
        return _Session(self._client, self.model, instructions, prompt, tools)


class _Session:
    def __init__(self, client, model, instructions, prompt, tools):
        self.client = client
        self.model = model
        self.instructions = instructions
        self.tools = [function_tool(tool) for tool in tools]
        self.history: list[Any] = [{"role": "user", "content": prompt}]

    async def next(self, outputs: tuple[ToolOutput, ...]) -> ModelTurn:
        self.history.extend(
            {
                "type": "function_call_output",
                "call_id": item.call_id,
                "output": json.dumps(item.output, ensure_ascii=True, allow_nan=False),
            }
            for item in outputs
        )
        try:
            response = await self.client.responses.create(
                model=self.model,
                instructions=self.instructions,
                input=list(self.history),
                tools=self.tools,
                parallel_tool_calls=False,
                store=False,
                include=["reasoning.encrypted_content"],
                max_output_tokens=4096,
            )
            if response.status != "completed":
                raise AIError("The OpenAI response was incomplete; no further commands were sent.")
            # Preserve output items (including encrypted reasoning) for the next
            # function-output request, without storing a remote response ID.
            self.history.extend(response.output)
            calls = tuple(
                ToolCall(item.call_id, item.name, item.arguments)
                for item in response.output
                if item.type == "function_call"
            )
            return ModelTurn(response.output_text or "", calls)
        except AIError:
            raise
        except Exception:
            # Provider error bodies can include credentials, layout data or prompts.
            raise AIError(
                "OpenAI request failed. Check API credentials, model and connectivity."
            ) from None
