"""Deterministic, explicitly simulated layout used for offline MCP experiments."""

from copy import deepcopy
from typing import Any

from .backend import BackendError, Scope

# These values are invented examples, not a snapshot of any user's layout.
_DEMO: dict[Scope, list[dict[str, Any]]] = {
    "engine": [
        {
            "tmcc_id": 60,
            "scope": "engine",
            "road_name": "Santa Fe",
            "road_number": "60",
            "control": "legacy",
            "speed": 0,
            "target_speed": 0,
            "direction": "forward",
            "momentum": 3,
            "smoke": "off",
        },
        {
            "tmcc_id": 737,
            "scope": "engine",
            "road_name": "Demo Berkshire",
            "road_number": "737",
            "control": "legacy",
            "speed": 25,
            "target_speed": 30,
            "direction": "forward",
            "momentum": 2,
            "smoke": None,
        },
        {
            "tmcc_id": 88,
            "scope": "engine",
            "road_name": "Demo Hudson",
            "road_number": "2021",
            "control": "tmcc",
            "speed": None,
            "target_speed": None,
            "direction": None,
        },
    ],
    "train": [{"tmcc_id": 1, "scope": "train", "road_name": "Demo Passenger", "speed": 0}],
    "switch": [{"tmcc_id": 1, "scope": "switch", "road_name": "Station turnout", "state": "thru"}],
    "route": [{"tmcc_id": 2, "scope": "route", "road_name": "Station approach", "active": False}],
    "accessory": [{"tmcc_id": 3, "scope": "accessory", "road_name": "Station lights"}],
    "block": [],
}


class DemoBackend:
    """Provide independent snapshots with no network or train-control access."""

    async def list_components(self, scope: Scope) -> list[dict[str, Any]]:
        try:
            return [dict(component, simulated=True) for component in deepcopy(_DEMO[scope])]
        except KeyError:
            raise BackendError("Unsupported component scope.") from None

    async def get_component(self, scope: Scope, tmcc_id: int) -> dict[str, Any]:
        if type(tmcc_id) is not int or not 1 <= tmcc_id <= 9999:
            raise BackendError("Invalid component ID.")
        for component in await self.list_components(scope):
            if component["tmcc_id"] == tmcc_id:
                return component
        raise BackendError(f"Demo {scope} {tmcc_id} was not found.")
