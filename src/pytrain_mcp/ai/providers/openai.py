"""OpenAI Responses API adapter; native commands are executed by the host, never OpenAI."""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from ..models import AIError, ModelTurn, ToolCall, ToolOutput, ToolSpec

DEFAULT_MODEL = "gpt-6.1-terra"


def _failure_detail(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    code = getattr(exc, "code", None)
    if isinstance(exc, TimeoutError):
        detail = "The API request timed out. Check connectivity and --ai-timeout."
    elif code == "insufficient_quota":
        detail = "API quota is unavailable. Check the API project's billing and credits."
    elif status == 401:
        detail = "Authentication failed (HTTP 401). Check OPENAI_API_KEY."
    elif status == 403:
        detail = "Access denied (HTTP 403). Check project and key permissions."
    elif status == 404:
        detail = "Resource unavailable (HTTP 404). Check the model and project access."
    elif status == 429:
        detail = "API limit reached (HTTP 429). Check rate limits, quota and billing."
    elif status == 400:
        detail = "Request rejected (HTTP 400). Check model compatibility and configuration."
    else:
        detail = "Check API credentials, model and connectivity."
    return detail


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
        from pytrain_mcp.http_logging import configure_http_logging

        configure_http_logging()
        self.model = model
        self._timeout = timeout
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

    async def check_model(self) -> None:
        """Check model access without inference or layout data before console startup."""
        try:
            await asyncio.wait_for(self._client.models.retrieve(self.model), timeout=self._timeout)
        except Exception as exc:
            model = json.dumps(self.model, ensure_ascii=True)
            raise AIError(
                f"Model availability check failed for {model}. {_failure_detail(exc)} "
                "Choose an available model with --model MODEL or PYTRAIN_MCP_MODEL. "
                "No layout connection was opened."
            ) from None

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
        except Exception as exc:
            raise AIError(f"OpenAI request failed. {_failure_detail(exc)}") from None
