"""Optional natural-language command processing over an existing MCP client."""

from .interpreter import CommandInterpreter
from .models import AIError, CommandContext, InterpretationResult, ModelProvider

__all__ = [
    "AIError",
    "CommandContext",
    "CommandInterpreter",
    "InterpretationResult",
    "ModelProvider",
]
