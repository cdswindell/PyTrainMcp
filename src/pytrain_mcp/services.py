"""UI-neutral MCP helpers; borrowing a client does not own its lifecycle."""

from copy import deepcopy

from .ai import AIError
from .interfaces import CommandResult, ToolDefinition, ToolPage


class MCPServices:
    def __init__(self, client):
        self.client = client

    async def list_tools(self, cursor=None):
        page = await self.client.list_tools(cursor=cursor)
        return ToolPage(
            tuple(
                ToolDefinition(
                    tool.name,
                    tool.description or tool.name,
                    deepcopy(tool.input_schema),
                    getattr(tool.annotations, "read_only_hint", None),
                )
                for tool in page.tools
            ),
            page.next_cursor,
        )

    async def call_tool(self, name, arguments):
        result = await self.client.call_tool(name, arguments)
        return CommandResult(deepcopy(result.structured_content), result.is_error)

    async def preview_speed(self, invocation):
        args = invocation.arguments
        result = await self.call_tool(
            "preview_engine_speed",
            {
                "scope": args.get("scope", "engine"),
                "tmcc_id": args["tmcc_id"],
                "speed": args["speed"],
            },
        )
        if result.is_error or not isinstance(result.structured_content, dict):
            return None
        return result.structured_content

    async def set_echo(self, enabled):
        result = await self.call_tool("set_command_echo", {"enabled": enabled})
        if result.is_error or not isinstance(result.structured_content, dict):
            raise AIError(
                "Could not change command echo. Check or restart the native MCP connection."
            )
        actual = result.structured_content.get("enabled")
        if actual is not enabled:
            raise AIError("PyTrain did not confirm the requested command echo setting.")
        return actual
