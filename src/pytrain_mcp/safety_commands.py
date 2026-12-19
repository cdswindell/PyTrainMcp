"""Explicit reset, native stop and engine-address broadcast request builders.

These functions build requests only. They do not access a roster or send data.
"""

from collections.abc import Sequence
from typing import Any

from .backend import BackendError


def _target(scope: str, address: int, snapshot: dict[str, Any]):
    from pytrain.protocol.constants import CommandScope
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

    protocol = snapshot.get("control")
    if scope not in ("engine", "train") or protocol not in ("legacy", "tmcc", "cab-1"):
        raise BackendError("Unknown target scope or control protocol.")
    maximum = 9999 if protocol == "legacy" else (9 if scope == "train" else 99)
    if type(address) is not int or not 1 <= address <= maximum:
        raise BackendError("Invalid address for this scope and protocol.")
    enum = TMCC2EngineCommandEnum if protocol == "legacy" else TMCC1EngineCommandEnum
    return enum, CommandScope.TRAIN if scope == "train" else CommandScope.ENGINE


def build_halt():
    """Build the same global HALT request as the PyCab controller."""
    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1HaltCommandEnum

    return CommandReq.build(TMCC1HaltCommandEnum.HALT)


def build_reset(scope: str, address: int, snapshot: dict[str, Any]):
    """Full RESET retains upstream impacts; it is not RESET_ONLY or factory reset."""
    from pytrain.protocol.command_req import CommandReq

    enum, native_scope = _target(scope, address, snapshot)
    return CommandReq.build(enum.RESET, address, scope=native_scope)


def build_native_stop(scope: str, address: int, snapshot: dict[str, Any]):
    """Legacy STOP_IMMEDIATE has its own opcode; TMCC stop is an ABS_SPEED0 alias."""
    from pytrain.protocol.command_req import CommandReq

    enum, native_scope = _target(scope, address, snapshot)
    return CommandReq.build(enum.STOP_IMMEDIATE, address, scope=native_scope)


def validate_broadcast(
    operation: str, protocols: Sequence[str], sequence: str = "auto"
) -> list[str]:
    if operation not in ("stop", "shutdown") or sequence not in ("auto", "delayed", "immediate"):
        raise BackendError("Unsupported broadcast operation or shutdown sequence.")
    if isinstance(protocols, (str, bytes)) or not isinstance(protocols, Sequence) or not protocols:
        raise BackendError("Select at least one broadcast protocol.")
    normalized = []
    for protocol in protocols:
        if protocol not in ("legacy", "tmcc", "cab-1"):
            raise BackendError("Unknown broadcast protocol.")
        item = "tmcc" if protocol == "cab-1" else protocol
        if item not in normalized:
            normalized.append(item)
    if operation == "stop" and sequence != "auto":
        raise BackendError("Stop broadcast has no shutdown sequence.")
    if operation == "shutdown" and sequence == "delayed" and "tmcc" in normalized:
        raise BackendError("TMCC supports immediate shutdown only; use auto for mixed protocols.")
    return normalized


def build_broadcast(operation: str, protocols: Sequence[str], sequence: str = "auto") -> list[Any]:
    """Build address99 ENGINE broadcasts, with no roster lookup or train99 misuse.

    Engines assigned to consists remain receivers of engine broadcasts. This does
    not fan out to train IDs, halt layout power, or claim physical delivery.
    """
    from pytrain.protocol.command_req import CommandReq
    from pytrain.protocol.constants import CommandScope
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

    selected = validate_broadcast(operation, protocols, sequence)
    requests = []
    for protocol in selected:
        enum = TMCC2EngineCommandEnum if protocol == "legacy" else TMCC1EngineCommandEnum
        if operation == "stop":
            command = enum.ABSOLUTE_SPEED
        elif protocol == "legacy" and sequence != "immediate":
            command = enum.SHUTDOWN_DELAYED
        else:
            command = enum.SHUTDOWN_IMMEDIATE
        requests.append(CommandReq.build(command, 99, data=0, scope=CommandScope.ENGINE))
    return requests


SEMANTIC_OPERATIONS = [
    {
        "command": "global_halt",
        "tool": "halt_layout",
        "scopes": ["layout"],
        "coverage": "implemented",
        "source": "TMCC1HaltCommandEnum.HALT (PyCab HALT)",
        "note": "Global HALT; preempts ramps and pending requests without a roster target.",
    },
    {
        "command": "reset",
        "tool": "reset_engine",
        "protocols": ["legacy", "tmcc", "cab-1"],
        "source": "EngineCommandEnum.RESET / DependencyCache",
        "coverage": "implemented",
        "note": "Full RESET retains generated dependents; not factory reset or held refill.",
    },
    {
        "command": "native_stop",
        "tool": "stop_engine(kind=native)",
        "protocols": ["legacy", "tmcc", "cab-1"],
        "source": "EngineCommandEnum.STOP_IMMEDIATE",
        "coverage": "implemented",
        "note": "Legacy distinct opcode; TMCC zero-speed alias. Preempts ramp ownership.",
    },
    {
        "command": "emergency_stop",
        "tool": "emergency_stop_engine",
        "protocols": ["legacy", "tmcc", "cab-1"],
        "source": "PyCab adapters.commands emergency sequence",
        "coverage": "implemented",
        "note": "Legacy dialogue, zero speed, reply after 0.2 seconds; TMCC zero only.",
    },
    {
        "command": "broadcast_stop",
        "tool": "stop_all_engines",
        "coverage": "implemented",
        "source": "Engine address99 ABSOLUTE_SPEED0",
        "note": "No roster99, TRAIN99, HALT or layout power command.",
    },
    {
        "command": "broadcast_shutdown",
        "tool": "shutdown_all_engines",
        "coverage": "implemented",
        "source": "Engine address99 SHUTDOWN enums",
        "note": "Immediate default; explicit auto uses Legacy delayed and TMCC immediate.",
    },
    {
        "command": "sound_sequence_control",
        "tool": "set_sound_sequence_control",
        "protocols": ["legacy"],
        "source": "TMCC2RailSoundsEffectsControl.SEQUENCE_CONTROL_ON/OFF",
        "coverage": "implemented",
        "note": "Direct onboard sound control instead of held AUX1; no driving automation.",
    },
    {
        "command": "refueling_sound",
        "tool": "trigger_refueling_sound",
        "protocols": ["legacy"],
        "source": "TMCC2EngineCommandEnum.REFUELLING",
        "coverage": "implemented",
        "note": "Known stopped target required. Sound-only; no fuel/coal refill inference.",
    },
]

for _operation in SEMANTIC_OPERATIONS:
    _operation["read_only"] = False
    _operation.setdefault(
        "scopes",
        ["engine"] if _operation["command"].startswith("broadcast_") else ["engine", "train"],
    )
    _operation["timing"] = False
