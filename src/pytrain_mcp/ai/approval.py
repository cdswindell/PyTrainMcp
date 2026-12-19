"""Console policy: confirm speed increases; other available controls need no prompt."""

from copy import deepcopy

from .models import ToolInvocation
from .tool_policy import WRITE_TOOLS

SPEED_TOOLS = frozenset({"set_engine_speed", "set_railroad_speed"})


def requires_confirmation(invocation: ToolInvocation, preview: dict | None = None) -> bool:
    """Use fresh backend speed steps; unknown positive speed changes ask the operator."""
    if invocation.read_only is not False or invocation.name not in WRITE_TOOLS:
        return True
    if invocation.name not in SPEED_TOOLS:
        return False
    requested = invocation.arguments.get("speed")
    if type(requested) is int and requested == 0:
        return False
    if requested == "stop_hold":
        return False
    if not isinstance(preview, dict):
        return True
    if preview.get("scope") != invocation.arguments.get("scope", "engine"):
        return True
    if type(preview.get("tmcc_id")) is not int or preview["tmcc_id"] != invocation.arguments.get(
        "tmcc_id"
    ):
        return True
    target, current = preview.get("requested_speed"), preview.get("current_speed")
    if any(type(value) is not int or not 0 <= value <= 199 for value in (target, current)):
        return True
    if type(requested) is int and target != requested:
        return True
    pending = preview.get("target_speed")
    baseline = min(current, pending) if type(pending) is int and 0 <= pending <= 199 else current
    return target > baseline


class ControlApprovalPolicy:
    """Explicitly opt into the console policy, with host-provided confirmation UI.

    No terminal or GUI assumptions. Hosts authorize live mode before supplying
    this callback to the interpreter; the interpreter otherwise still denies
    all writes. A required confirmation with no handler is denied.
    """

    def __init__(
        self,
        *,
        confirm_all=False,
        confirm_speed_increases=True,
        preview_speed=None,
        request_approval=None,
    ):
        self.confirm_speed_increases = confirm_speed_increases
        self.confirm_all = confirm_all
        self.preview_speed = preview_speed
        self.request_approval = request_approval

    async def __call__(self, invocation):
        proposed = deepcopy(invocation)
        if (
            not self.confirm_all
            and not self.confirm_speed_increases
            and proposed.read_only is False
            and proposed.name in SPEED_TOOLS
        ):
            return True
        preview = None
        if (
            not self.confirm_all
            and proposed.name in SPEED_TOOLS
            and requires_confirmation(proposed)
        ):
            if self.preview_speed is not None:
                try:
                    preview = await self.preview_speed(deepcopy(proposed))
                except Exception:
                    pass
        if not self.confirm_all and not requires_confirmation(proposed, preview):
            return True
        if self.request_approval is None:
            return False
        return await self.request_approval(deepcopy(proposed)) is True
