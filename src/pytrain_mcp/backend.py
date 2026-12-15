"""Read-only backend contract, isolated from MCP transport concerns."""

from __future__ import annotations

from typing import Any, Literal, Protocol

Scope = Literal["engine", "train", "switch", "route", "accessory", "block"]


class BackendError(RuntimeError):
    """A safe, user-facing backend error."""


class Backend(Protocol):
    async def list_components(self, scope: Scope) -> list[dict[str, Any]]: ...

    async def get_component(self, scope: Scope, tmcc_id: int) -> dict[str, Any]: ...
