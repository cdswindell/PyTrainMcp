"""Provider-neutral tool calling contract used by the text interpreter."""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


class AIError(RuntimeError):
    """Safe error suitable for displaying to a user."""


class UnresolvedSelection(AIError):
    """A completed name lookup needs an editable roster search, not a guessed target."""

    def __init__(self, scope: str, query: str, message: str | None = None):
        self.scope, self.query = scope, query
        super().__init__(
            message or "No unique engine/train matched; specify its full name or TMCC ID."
        )


class AmbiguousSelection(UnresolvedSelection):
    """Several verified candidates need an operator choice, not a guessed selection."""

    def __init__(self, scope: str, query: str, choices: tuple[str, ...]):
        super().__init__(
            scope,
            query,
            "Several "
            + scope
            + "s match: "
            + "; ".join(choices)
            + ". Choose from the roster or specify a TMCC ID.",
        )


@dataclass(frozen=True)
class CommandContext:
    """Optional selection supplied by the host, not an AI-generated selection."""

    scope: Literal["engine", "train"]
    tmcc_id: int

    def __post_init__(self):
        if (
            self.scope not in ("engine", "train")
            or type(self.tmcc_id) is not int
            or not 1 <= self.tmcc_id <= 9999
        ):
            raise ValueError("Selection requires engine/train scope and a TMCC ID from 1 to 9999.")


@dataclass(frozen=True)
class RosterMatch:
    """A live roster query and its optional unambiguous operating target."""

    query: str
    selection: CommandContext | None = None
    suggested: bool = False


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    read_only: bool


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: str  # JSON object from the model; not trusted until validated.


@dataclass(frozen=True)
class ModelTurn:
    text: str = ""
    calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True)
class ToolOutput:
    call_id: str
    output: dict[str, Any]


class ModelSession(Protocol):
    async def next(self, outputs: tuple[ToolOutput, ...]) -> ModelTurn: ...


class ModelProvider(Protocol):
    def session(
        self, instructions: str, prompt: str, tools: tuple[ToolSpec, ...]
    ) -> ModelSession: ...


@dataclass(frozen=True)
class ToolInvocation:
    name: str
    arguments: dict[str, Any]
    read_only: bool
    call_id: str


@dataclass(frozen=True)
class ToolExecution:
    invocation: ToolInvocation
    status: Literal["completed", "simulated", "submitted", "blocked", "error", "uncertain"]
    output: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class InterpretationResult:
    text: str
    status: Literal["completed", "blocked", "error", "limit"]
    executions: tuple[ToolExecution, ...] = ()
    timings: tuple[tuple[str, float], ...] = ()
    model_requests: int = 0
    local_control: bool = False
