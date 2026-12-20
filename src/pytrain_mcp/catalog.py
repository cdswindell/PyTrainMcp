"""Versioned semantic catalog. Importing it requires no PyTrain/hardware runtime."""

from copy import deepcopy
from typing import Any

from .backend import BackendError
from .effects_catalog import EXTENDED_COMMANDS as _EFFECTS
from .safety_commands import SEMANTIC_OPERATIONS
from .sound_catalog import EXTENDED_COMMANDS as _SOUNDS

_ALL = ("legacy", "tmcc", "cab-1")
_COMMANDS: dict[str, dict[str, Any]] = {}


def _add(action, member, family, *, protocols=_ALL, minimum=0, maximum=0, sequence=False):
    _COMMANDS[action] = {
        "command": action,
        "family": family,
        "enum_member": member,
        "enum_family": "sequence" if sequence else "engine",
        "protocols": list(protocols),
        "scopes": ["engine", "train"],
        "parameter": {"type": "integer", "minimum": minimum, "maximum": maximum},
        "source": "protocol/sequence" if sequence else "cli/engine.py",
        "coverage": "implemented",
        "timing": action
        in ("horn", "horn_two", "quilling", "bell_toggle", "bell_ding", "bell_slider"),
    }


for name in ("low", "medium", "high"):
    _add("momentum_" + name, "MOMENTUM_" + name.upper(), "momentum")
_add("momentum", "MOMENTUM", "momentum", protocols=("legacy",), maximum=7)
_add("train_brake", "TRAIN_BRAKE", "train_brake", protocols=("legacy",), maximum=7)
for family, prefix in (("startup", "START_UP"), ("shutdown", "SHUTDOWN")):
    _add(family + "_immediate", prefix + "_IMMEDIATE", family)
    _add(family + "_delayed", prefix + "_DELAYED", family, protocols=("legacy",))
    _add(family + "_auto", prefix + "_AUTO", family)
for action, member in (
    ("bell_toggle", "RING_BELL"),
    ("horn", "BLOW_HORN_ONE"),
    ("horn_two", "BLOW_HORN_TWO"),
):
    _add(action, member, "bell" if action.startswith("bell") else "horn")
for action, member, low, high in (
    ("bell_on", "BELL_ON", 0, 0),
    ("bell_off", "BELL_OFF", 0, 0),
    ("bell_ding", "BELL_ONE_SHOT_DING", 0, 3),
    ("bell_slider", "BELL_SLIDER_POSITION", 2, 5),
    ("quilling", "QUILLING_HORN", 0, 15),
):
    _add(
        action,
        member,
        "horn" if action == "quilling" else "bell",
        protocols=("legacy",),
        minimum=low,
        maximum=high,
    )
for action, member, family in (
    ("bell_cycle", "CYCLE_BELL_TONE", "bell"),
    ("horn_cycle", "CYCLE_HORN_TONE", "horn"),
    ("grade_crossing", "GRADE_CROSSING_SEQ", "horn"),
):
    _add(action, member, family, protocols=("legacy",), sequence=True)


_CLI_OPTIONS = {
    "momentum": ["momentum", "-absolute"],
    "momentum_low": ["momentum", "-low"],
    "momentum_medium": ["momentum", "-medium"],
    "momentum_high": ["momentum", "-high"],
    "train_brake": ["-train_brake", "-tb", "-brake"],
    "startup_delayed": ["-sud", "-start_up_delayed"],
    "startup_immediate": ["-sui", "-start_up_immediate"],
    "shutdown_delayed": ["-sdd", "-shutdown_delayed"],
    "shutdown_immediate": ["-sdi", "-shutdown_immediate"],
    "bell_toggle": ["bell", "-ring"],
    "bell_on": ["bell", "-on"],
    "bell_off": ["bell", "-off"],
    "bell_ding": ["bell", "-ding"],
    "bell_slider": ["bell", "-slider"],
    "horn": ["horn", "-1"],
    "horn_two": ["horn", "-2"],
    "quilling": ["horn", "-intensity"],
    "grade_crossing": ["horn", "-grade_crossing"],
}
for _direction in ("up", "down"):
    _add("engine_sound_rpm_" + _direction, "RPM_" + _direction.upper(), "engine_sound")
    _add(
        "engine_sound_labor_" + _direction,
        "LABOR_EFFECT_" + _direction.upper(),
        "engine_sound",
        protocols=("legacy",),
        sequence=True,
    )

for _action, _entry in _COMMANDS.items():
    _entry["cli_options"] = _CLI_OPTIONS.get(_action, [])
    _entry["fixed_sequence_timing"] = _entry["enum_family"] == "sequence"


# Static pure manifests keep offline discovery independent of native dependencies.

for _entry in [*_EFFECTS, *_SOUNDS]:
    if _entry["command"] in _COMMANDS:
        raise RuntimeError("Duplicate semantic command ID.")
    _COMMANDS[_entry["command"]] = deepcopy(_entry)


def native_enum(entry: dict[str, Any], protocol: str):
    """Resolve only enum types registered in the static trusted manifest."""
    from pytrain.protocol.multibyte import multibyte_constants
    from pytrain.protocol.sequence.sequence_constants import SequenceCommandEnum
    from pytrain.protocol.tmcc1.tmcc1_constants import TMCC1EngineCommandEnum
    from pytrain.protocol.tmcc2.tmcc2_constants import TMCC2EngineCommandEnum

    variant = entry.get("native_variants", {}).get(protocol, entry)
    family = variant["enum_family"]
    if family == "engine":
        return TMCC2EngineCommandEnum if protocol == "legacy" else TMCC1EngineCommandEnum
    if family == "sequence":
        return SequenceCommandEnum
    return getattr(multibyte_constants, family)


def resolve_command(scope, address, action, data, snapshot, mode="ramped") -> dict[str, Any]:
    """Validate focused command families without importing the optional native library."""
    if action not in _COMMANDS:
        raise BackendError("Unknown catalog command.")
    if scope not in ("engine", "train") or type(address) is not int or not 1 <= address <= 9999:
        raise BackendError("Invalid control scope or TMCC ID.")
    protocol = snapshot.get("control")
    if action in ("startup_auto", "shutdown_auto"):
        action = action.removesuffix("_auto") + (
            "_delayed" if protocol == "legacy" else "_immediate"
        )
    entry = deepcopy(_COMMANDS[action])
    if protocol not in entry["protocols"] or (protocol != "legacy" and address > 99):
        raise BackendError("Command is unsupported by this control protocol/address.")
    parameter = entry["parameter"]
    if type(data) is not int or not parameter["minimum"] <= data <= parameter["maximum"]:
        raise BackendError("Command data is outside the supported range.")
    if mode not in ("ramped", "absolute", "immediate"):
        raise BackendError("Unknown speed mode.")
    return entry


def list_capabilities() -> dict[str, Any]:
    """Focused implemented catalog plus explicit extension inventory."""
    return {
        "catalog_version": 3,
        "semantic_operations": deepcopy(SEMANTIC_OPERATIONS),
        "commands": deepcopy(list(_COMMANDS.values())),
        "existing_controls": [
            "speed",
            "railroad_speed",
            "stop",
            "direction",
            "switch",
            "route",
            "accessory_aux",
        ],
        "planned_families": [
            "remaining_driving_boost_brake_relative_labor_direction_stall",
            "complete_accessories_routes",
            "lcs_pdi",
            "roster_configuration",
            "diagnostics_administration",
        ],
        "note": "Focused catalog. Existing controls remain available; other families are planned.",
    }


def describe_command(command: str) -> dict[str, Any]:
    for entry in SEMANTIC_OPERATIONS:
        if command == entry["command"]:
            return deepcopy(entry)
    if command not in _COMMANDS:
        raise BackendError("Unknown catalog command.")
    result = deepcopy(_COMMANDS[command])
    # Native metadata supplements the manifest when installed; demo stays dependency-free.
    try:
        __import__("pytrain.protocol.command_req")
    except ImportError:
        return result
    metadata = {}
    for protocol in result["protocols"]:
        if command in ("startup_auto", "shutdown_auto"):
            member = result["enum_member"].removesuffix("_AUTO") + (
                "_DELAYED" if protocol == "legacy" else "_IMMEDIATE"
            )
        else:
            member = result["enum_member"]
        enum = native_enum(result, protocol)
        member = result.get("native_variants", {}).get(protocol, {}).get("enum_member", member)
        definition = enum[member].value
        metadata[protocol] = {
            "enum_member": member,
            "data_min": definition.data_min,
            "data_max": definition.data_max,
            "interval_ms": definition.interval,
        }
    result["native_metadata"] = metadata
    return result
