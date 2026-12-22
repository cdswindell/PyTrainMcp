"""Supported embedding API; platform adapters retain their existing import paths."""

from .ai.models import CommandContext, InterpretationResult, ToolInvocation
from .application import create_command_session
from .interfaces import (
    ActivityRosterHost,
    CommandResult,
    CommandServices,
    ManagedTranscriber,
    SelectionHost,
    SelectionSnapshot,
    ToolDefinition,
    ToolPage,
    Transcriber,
    VoiceEvent,
    VoicePublisher,
)
from .pycab_voice import LocalVoiceWorker as VoiceWorker
from .session import SessionController, SessionEvent, SessionResponse, SessionState

__all__ = [
    "ActivityRosterHost",
    "CommandContext",
    "CommandResult",
    "CommandServices",
    "InterpretationResult",
    "ManagedTranscriber",
    "SelectionHost",
    "SelectionSnapshot",
    "SessionController",
    "SessionEvent",
    "SessionResponse",
    "SessionState",
    "ToolDefinition",
    "ToolInvocation",
    "ToolPage",
    "Transcriber",
    "VoiceEvent",
    "VoicePublisher",
    "VoiceWorker",
    "create_command_session",
]
