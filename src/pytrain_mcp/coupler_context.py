"""One-turn local coupler clarification; no model prose, approvals or execution."""

import re
from dataclasses import dataclass
from time import monotonic

from .ai.fast_controls import local_control
from .ai.models import AIError


@dataclass(frozen=True)
class PendingCoupler:
    owner: str
    expires_at: float

    def complete(self, reply):
        side = coupler_side(reply)
        if monotonic() > self.expires_at or side is None:
            return None
        return f"open {side} coupler on {self.owner}"


def coupler_side(reply):
    match = re.fullmatch(
        r"\s*(?:the )?(front|rear|back)(?: coupler)?(?: please)?[.!?]*\s*",
        reply,
        re.IGNORECASE,
    )
    if match is None:
        return None
    return "rear" if match[1].casefold() == "back" else match[1].casefold()


def pending_coupler(command, context=None):
    match = re.fullmatch(
        r"\s*(?:please )?(?:open|fire|release) (?:the )?coupler(?: (?:on|for) (.+?))?[.!?]*\s*",
        command,
        re.IGNORECASE | re.DOTALL,
    )
    if match is None:
        return None
    owner = match[1]
    if owner is None:
        if context is None:
            return None
        owner = f"{context.scope} {context.tmcc_id}"
    # Validate the entire target with the existing literal planner, without
    # borrowing a selected engine or sending a resolver/control request.
    plan = local_control(f"open front coupler on {owner}", None)
    resolution = getattr(plan, "resolution", None)
    if (
        not resolution
        or getattr(plan, "tool", None) != "control_engine_function"
        or hasattr(plan, "plans")
        or resolution.get("scope") not in ("engine", "train")
    ):
        raise AIError("Specify one explicit engine/train for the coupler request.")
    return PendingCoupler(owner, monotonic() + 120.0)
