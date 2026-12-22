"""Public host, speech and command-service contracts, independent of Qt and MCP SDK types."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypedDict

if TYPE_CHECKING:
    from .ai.models import ToolInvocation


class Transcriber(Protocol):
    """Accept a bounded 16 kHz mono PCM16 WAV; return text without submitting controls."""

    async def transcribe(self, audio: bytes) -> str: ...


class ManagedTranscriber(Transcriber, Protocol):
    """Worker-owned warm recognizer; shutdown releases only its own resources."""

    async def start(self) -> None: ...
    async def aclose(self) -> None: ...


class SelectionSnapshot(Protocol):
    """Atomic scope/address/revision, comparable across capture and submission."""

    @property
    def scope(self) -> object: ...
    @property
    def tmcc_id(self) -> int | None: ...
    @property
    def revision(self) -> int: ...


class SelectionHost(Protocol):
    """Borrowed host: commit selection on its UI thread and return promptly."""

    @property
    def current(self) -> SelectionSnapshot: ...
    def subscribe(self, callback: Callable[[SelectionSnapshot], None]) -> Callable[[], None]: ...
    # Future is invariant; the bridge validates the committed snapshot at runtime.
    def request_selection(self, scope: str, tmcc_id: int) -> Future[Any]: ...


class RosterSearchHost(SelectionHost, Protocol):
    """Optional UI capability: show a filtered roster without selecting a row."""

    def request_roster_search(self, scope: str, query: str) -> Future[None]: ...


class ActivityRosterHost(SelectionHost, Protocol):
    """Optional live roster filter; independent of text search and target selection."""

    def request_roster_activity(
        self, scope: str, activity: Literal["active", "moving"]
    ) -> Future[None]: ...


class VoiceEvent(TypedDict, total=False):
    kind: Literal["state", "message", "transcript", "error", "approval", "command_status", "focus"]
    message: str
    pane: str
    ready: bool
    request_id: int
    receipt_id: str
    command_generation: int
    initial: bool
    name: str
    arguments: dict[str, Any]
    recognition_seconds: float
    command_seconds: float
    model_requests: int
    local_control: bool


class VoicePublisher(Protocol):
    """Called on the worker; the host marshals the event onto its UI thread."""

    def __call__(self, event: VoiceEvent) -> None: ...


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]
    read_only_hint: bool | None


@dataclass(frozen=True)
class ToolPage:
    tools: tuple[ToolDefinition, ...]
    next_cursor: str | None = None


@dataclass(frozen=True)
class CommandResult:
    structured_content: dict[str, Any] | None
    is_error: bool = False


class CommandServices(Protocol):
    """Borrowed command port, not authorization to bypass interpreter/backend checks.

    Implementations expose the same schemas and backend validation for every
    transport. They must never retry a possibly submitted control automatically.
    The caller owns connection/runtime lifetime; the session never closes them.
    """

    async def list_tools(self, cursor: str | None = None) -> ToolPage: ...
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> CommandResult: ...
    async def preview_speed(self, invocation: ToolInvocation) -> dict[str, Any] | None: ...
    async def set_echo(self, enabled: bool) -> bool: ...
