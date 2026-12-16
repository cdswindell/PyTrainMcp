"""Shared typed command timing; scheduling stays inside PyTrain."""

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError

from .backend import BackendError


class CommandTiming(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repeat: Annotated[int, Field(strict=True, ge=1)] = 1
    delay: Annotated[FiniteFloat, Field(strict=True, ge=0)] = 0.0
    duration: Annotated[FiniteFloat, Field(strict=True, ge=0)] = 0.0
    interval: Annotated[int, Field(strict=True, ge=50)] | None = None


def validate_timing(action: str, timing: dict[str, Any] | None) -> dict[str, Any]:
    try:
        value = CommandTiming.model_validate(timing or {})
    except ValidationError:
        raise BackendError("Invalid command timing.") from None
    result = value.model_dump(exclude_none=True, exclude_defaults=True)
    if result and action not in {"horn", "horn_two", "quilling", "bell_ding", "bell_slider"}:
        raise BackendError(
            "Custom timing is supported for horn and bell ding/slider commands only."
        )
    return result
