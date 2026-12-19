"""Backend contract, isolated from MCP transport concerns."""

from __future__ import annotations

from typing import Any, Literal, Protocol

Scope = Literal["engine", "train", "switch", "route", "accessory", "block"]


class BackendError(RuntimeError):
    """A safe, user-facing backend error."""


class Backend(Protocol):
    async def execute(
        self,
        scope: Scope,
        tmcc_id: int,
        action: str,
        data: int = 0,
        mode: str = "ramped",
        timing: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    async def halt(self) -> dict[str, Any]: ...

    async def broadcast(
        self, operation: str, protocols: list[str], sequence: str | None = None
    ) -> dict[str, Any]: ...

    async def list_components(self, scope: Scope) -> list[dict[str, Any]]: ...

    async def get_component(self, scope: Scope, tmcc_id: int) -> dict[str, Any]: ...
