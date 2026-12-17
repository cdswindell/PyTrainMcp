"""Bounded control translation; importing this module does not connect to hardware."""

from typing import Any

from .backend import BackendError, Scope
from .catalog import list_capabilities, native_enum, resolve_command


def resolve_speed_steps(snapshot: dict[str, Any], requested: int | str) -> int:
    """Resolve named speeds using the same upstream tables used for dispatch."""
    protocol = snapshot.get("control")
    if protocol not in ("legacy", "tmcc", "cab-1"):
        raise BackendError("Unknown engine control protocol.")
    if isinstance(requested, str):
        from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1_SPEED_MAP
        from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2_SPEED_MAP

        name = requested.upper()
        if name not in (
            "STOP_HOLD",
            "ROLL",
            "SLOW",
            "RESTRICTED",
            "MEDIUM",
            "LIMITED",
            "NORMAL",
            "HIGHBALL",
        ):
            raise BackendError("Unknown railroad speed.")
        requested = (TMCC2_SPEED_MAP if protocol == "legacy" else TMCC1_SPEED_MAP)[name]
    ceiling = 199 if protocol == "legacy" else 31
    for key in ("speed_limit", "max_speed"):
        limit = snapshot.get(key)
        if type(limit) is int and limit >= 0:
            ceiling = min(ceiling, limit)
    if type(requested) is not int or not 0 <= requested <= ceiling:
        raise BackendError("Speed exceeds the supported range or configured limit.")
    return requested


def build_request(
    scope: Scope,
    address: int,
    action: str,
    data: int,
    snapshot: dict[str, Any],
    *,
    mode: str = "ramped",
) -> Any:
    if mode not in ("ramped", "absolute", "immediate"):
        raise BackendError("Unknown speed mode.")

    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.tmcc1.tmcc1_constants import (
        TMCC1AuxCommandEnum,
        TMCC1EngineCommandEnum,
        TMCC1SwitchCommandEnum,
    )
    from pytrain.protocol.tmcc2.tmcc2_constants import (
        TMCC2EngineCommandEnum,
        TMCC2RouteCommandEnum,
    )

    if type(address) is not int or not 1 <= address <= (
        9999 if scope in ("engine", "train") else 99
    ):
        raise BackendError("Invalid component ID.")
    dialogue = action == "speed_dialogue" or action.startswith("railroad_dialogue_")
    if dialogue:
        if snapshot.get("control") != "legacy" or mode != "ramped":
            raise BackendError("Ramp dialogue requires Legacy and ramped mode.")
        action = (
            "speed"
            if action == "speed_dialogue"
            else action.replace("railroad_dialogue_", "railroad_", 1)
        )
    catalog_actions = {entry["command"] for entry in list_capabilities()["commands"]}
    if type(data) is not int or (action != "speed" and action not in catalog_actions and data != 0):
        raise BackendError("Invalid command data.")
    if scope in ("engine", "train"):
        protocol = snapshot.get("control")
        if protocol not in ("legacy", "tmcc", "cab-1"):
            raise BackendError("Unknown engine control protocol.")
        legacy = protocol == "legacy"
        if not legacy and address > 99:
            raise BackendError("TMCC addresses must be at most 99.")
        enum = TMCC2EngineCommandEnum if legacy else TMCC1EngineCommandEnum
        if action in ("engine_sound_labor_up", "engine_sound_labor_down"):
            if type(snapshot.get("labor")) is not int or not 0 <= snapshot["labor"] <= 31:
                raise BackendError(
                    "Labor/effects adjustment requires a known reported labor level."
                )
        if action in catalog_actions:
            from pytrain.protocol.constants import CommandScope

            descriptor = resolve_command(scope, address, action, data, snapshot, mode)
            selected = native_enum(descriptor, protocol)
            member = (
                descriptor.get("native_variants", {})
                .get(protocol, {})
                .get("enum_member", descriptor["enum_member"])
            )
            command = selected[member]
            # Actual native definitions remain authoritative; reject version mismatches.
            parameter = descriptor["parameter"]
            if command.value.is_data and (
                command.value.data_min > parameter["minimum"]
                or command.value.data_max < parameter["maximum"]
            ):
                raise BackendError("Installed PyTrain command parameter definitions changed.")
            return CommandReq.build(
                command,
                address,
                data=data,
                scope=CommandScope.TRAIN if scope == "train" else CommandScope.ENGINE,
            )
        names = {
            "speed": "ABSOLUTE_SPEED",
            "stop": "STOP_IMMEDIATE",
            "forward": "FORWARD_DIRECTION",
            "reverse": "REVERSE_DIRECTION",
            "bell_toggle": "RING_BELL",
            "horn": "BLOW_HORN_ONE",
            "startup_immediate": "START_UP_IMMEDIATE",
        }
        if legacy:
            names.update(bell_on="BELL_ON", bell_off="BELL_OFF", startup_delayed="START_UP_DELAYED")
        if action.startswith("railroad_"):
            data = resolve_speed_steps(snapshot, action.removeprefix("railroad_"))
            action = "speed"
        if action == "speed":
            data = resolve_speed_steps(snapshot, data)
    elif scope == "switch":
        enum, names = TMCC1SwitchCommandEnum, {"thru": "THRU", "out": "OUT"}
    elif scope == "route":
        enum, names = TMCC2RouteCommandEnum, {"fire": "FIRE"}
    elif scope == "accessory":
        enum = TMCC1AuxCommandEnum
        names = {
            "aux1_on": "AUX1_ON",
            "aux1_off": "AUX1_OFF",
            "aux1": "AUX1_OPT_ONE",
            "aux2_on": "AUX2_ON",
            "aux2_off": "AUX2_OFF",
            "aux2": "AUX2_OPT_ONE",
        }
    else:
        raise BackendError("Unsupported control scope.")
    if action not in names:
        raise BackendError("Unsupported command for this component.")
    from pytrain.protocol.constants import CommandScope

    native_scope = CommandScope.TRAIN if scope == "train" else CommandScope.ENGINE
    if scope in ("engine", "train") and action in ("speed", "stop"):
        from pytrain.protocol.sequence.sequence_constants import SequenceCommandEnum

        ramped = mode == "ramped" and action != "stop"
        command = (
            (
                SequenceCommandEnum.RAMP_SPEED_DIALOG_SEQ
                if dialogue
                else SequenceCommandEnum.RAMP_SPEED_SEQ
            )
            if ramped
            else SequenceCommandEnum.SET_SPEED_RPM
        )
        request = CommandReq.build(command, address, data=data, scope=native_scope)
        if ramped and not request.is_ramp:
            raise BackendError(
                "Ramping requires known engine/train state and current speed. "
                "Use explicit immediate mode to bypass ramping."
            )
        request.mcp_target_speed = data
        return request
    native_scope = None if scope != "train" else native_scope
    return CommandReq.build(getattr(enum, names[action]), address, data=data, scope=native_scope)
