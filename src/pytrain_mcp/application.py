"""Compose the common command session over borrowed services and host callbacks."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from .ai import CommandContext, CommandInterpreter
from .ai.approval import ControlApprovalPolicy
from .ai.models import ModelProvider, ToolInvocation
from .interfaces import CommandServices
from .session import SessionController, SessionEvent


def create_command_session(
    services: CommandServices,
    provider: ModelProvider,
    *,
    write: bool = False,
    request_selection: Callable[[CommandContext], Awaitable[CommandContext]] | None = None,
    request_layout_selection: Callable[[str, int], Awaitable[None]] | None = None,
    request_roster_search: Callable[[str, str], Awaitable[None]] | None = None,
    request_roster_activity: Callable[[str, str], Awaitable[None]] | None = None,
    request_approval: Callable[[ToolInvocation], Awaitable[bool]] | None = None,
    is_current: Callable[[], bool] | None = None,
    on_event: Callable[[SessionEvent], None] | None = None,
    follow_control_target: bool = False,
    confirm_speed_increases: bool = True,
    history_turns: int = 6,
) -> SessionController:
    """Keep identity, schema and host validity checks on every command path.

    This factory opens no connection and owns neither services nor provider.
    By default a missing approval callback blocks increases; explicit write permission is
    still required for any control. Voice hosts may explicitly disable speed prompts
    with confirm_speed_increases=False. Backend speed limits remain enforced.
    Host validity is checked around awaited policy.
    """
    policy = ControlApprovalPolicy(
        preview_speed=services.preview_speed,
        request_approval=request_approval,
        confirm_speed_increases=confirm_speed_increases,
    )

    async def approve(invocation):
        if is_current is not None and not is_current():
            return False
        accepted = await policy(invocation)
        return accepted is True and (is_current is None or is_current())

    interpreter = CommandInterpreter(
        None,
        provider,
        services=services,
        write=write,
        approve=approve,
        fast_controls=True,
        remember_control_target=True,
        history_turns=history_turns,
    )
    return SessionController(
        interpreter,
        set_echo=services.set_echo,
        request_selection=request_selection,
        request_layout_selection=request_layout_selection,
        request_roster_search=request_roster_search,
        request_roster_activity=request_roster_activity,
        on_event=on_event,
        follow_control_target=follow_control_target,
    )
