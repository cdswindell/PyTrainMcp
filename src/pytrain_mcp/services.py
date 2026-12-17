"""UI-neutral MCP helpers; borrowing a client does not own its lifecycle."""

from .ai import AIError


class MCPServices:
    def __init__(self, client):
        self.client = client

    async def preview_speed(self, invocation):
        args = invocation.arguments
        result = await self.client.call_tool(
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
        result = await self.client.call_tool("set_command_echo", {"enabled": enabled})
        if result.is_error or not isinstance(result.structured_content, dict):
            raise AIError(
                "Could not change command echo. Check or restart the native MCP connection."
            )
        actual = result.structured_content.get("enabled")
        if actual is not enabled:
            raise AIError("PyTrain did not confirm the requested command echo setting.")
        return actual
