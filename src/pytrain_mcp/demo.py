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
    "train": [
        {
            "tmcc_id": 1,
            "scope": "train",
            "road_name": "Demo Passenger",
            "speed": 0,
            "control": "legacy",
        }
    ],
    "switch": [{"tmcc_id": 1, "scope": "switch", "road_name": "Station turnout", "state": "thru"}],
    "route": [{"tmcc_id": 2, "scope": "route", "road_name": "Station approach", "active": False}],
    "accessory": [{"tmcc_id": 3, "scope": "accessory", "road_name": "Station lights"}],
    "block": [],
}


class DemoBackend:
    """Provide independent snapshots with no network or train-control access."""

    def __init__(self):
        self._rows = deepcopy(_DEMO)
        self.events = []

    async def execute(
        self,
        scope: Scope,
        tmcc_id: int,
        action: str,
        data: int = 0,
        mode: str = "ramped",
        timing: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if mode not in ("ramped", "absolute", "immediate"):
            raise BackendError("Unknown speed mode.")
        from .catalog import list_capabilities, resolve_command
        from .timing import validate_timing

        options = validate_timing(action, timing)
        snapshot = await self.get_component(scope, tmcc_id)
        if (action == "speed_dialogue" or action.startswith("railroad_dialogue_")) and (
            snapshot.get("control") != "legacy" or mode != "ramped"
        ):
            raise BackendError("Ramp dialogue requires Legacy and ramped mode.")
        if action in ("reset", "native_stop", "emergency_stop", "refueling_sound"):
            if snapshot.get("control") not in ("legacy", "tmcc", "cab-1"):
                raise BackendError("Unknown control protocol.")
            if action == "refueling_sound" and (
                snapshot.get("control") != "legacy" or snapshot.get("speed") != 0
            ):
                raise BackendError("Refuelling sound requires a known stopped Legacy engine/train.")
            self.events.append({"scope": scope, "tmcc_id": tmcc_id, "action": action, "data": 0})
        if action in {entry["command"] for entry in list_capabilities()["commands"]}:
            descriptor = resolve_command(scope, tmcc_id, action, data, snapshot, mode)
            action = descriptor["command"]
            row = next(row for row in self._rows[scope] if row["tmcc_id"] == tmcc_id)
            if not options.get("delay"):
                if not descriptor.get("read_only"):
                    row.setdefault("simulated_controls", {})[descriptor["family"]] = {
                        "command": action,
                        "data": data,
                    }
                if action == "momentum":
                    row["momentum"] = data
                elif action.startswith("momentum_"):
                    row["momentum_preset"] = action.removeprefix("momentum_")
                    row["momentum"] = None
                elif action == "train_brake":
                    row["train_brake"] = data
                elif action.startswith("startup_") or action.startswith("shutdown_"):
                    row["started"] = action.startswith("startup_")
                elif action in ("bell_on", "bell_off"):
                    row["bell"] = action == "bell_on"
            self.events.append(
                {
                    "scope": scope,
                    "tmcc_id": tmcc_id,
                    "action": action,
                    "data": data,
                    "timing": options,
                }
            )
        return {
            "scope": scope,
            "tmcc_id": tmcc_id,
            "action": action,
            "data": data,
            **(
                {"mode": "immediate" if action == "stop" or mode != "ramped" else "ramped"}
                if action in ("speed", "stop") or action.startswith("railroad_")
                else {}
            ),
            "status": "simulated",
            "simulated": True,
            "note": "SIMULATED command/event only; timing is recorded, not run in real time.",
            "timing": options,
        }

    async def halt(self):
        event = {"operation": "halt", "status": "simulated", "command": "HALT"}
        self.events.append(event)
        return dict(event)

    async def broadcast(self, operation, protocols, sequence=None):
        if sequence is None:
            sequence = "immediate" if operation == "shutdown" else "auto"
        from .safety_commands import validate_broadcast

        selected = validate_broadcast(operation, protocols, sequence)
        event = {
            "operation": operation,
            "scope": "engine",
            "tmcc_id": 99,
            "protocols": selected,
            "sequence": sequence,
            "status": "simulated",
            "note": "Simulated broadcast event only; no hardware outcomes asserted.",
        }
        self.events.append(event)
        return dict(event)

    async def list_components(self, scope: Scope) -> list[dict[str, Any]]:
        try:
            return [dict(component, simulated=True) for component in deepcopy(self._rows[scope])]
        except KeyError:
            raise BackendError("Unsupported component scope.") from None

    async def get_component(self, scope: Scope, tmcc_id: int) -> dict[str, Any]:
        if type(tmcc_id) is not int or not 1 <= tmcc_id <= 9999:
            raise BackendError("Invalid component ID.")
        for component in await self.list_components(scope):
            if component["tmcc_id"] == tmcc_id:
                return component
        raise BackendError(f"Demo {scope} {tmcc_id} was not found.")
