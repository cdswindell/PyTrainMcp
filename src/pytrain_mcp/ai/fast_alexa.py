"""Map recognized Alexa utterances to existing, validated MCP operations."""

import json
import re

from .alexa_grammar import number_value, recognize_alexa
from .models import AIError, ModelTurn, ToolCall

_SCOPES = {"0": "engine", "1": "train", "2": "switch", "3": "accessory", "4": "route"}
_SPEEDS = dict(
    zip(
        range(200, 208),
        ("stop_hold", "roll", "restricted", "slow", "medium", "limited", "normal", "highball"),
        strict=True,
    )
)
_UNAVAILABLE = {
    "AccessoryIntent": "ASC2 accessory on/off control",
    "PowerDistrictIntent": "BPC2 power-district control",
    "BoostSpeedIntent": "held boost control",
    "BrakeSpeedIntent": "held brake control",
    "RefuelIntent": "held reset/refueling control",
    "SetPyTrainServerIntent": "changing the Alexa HTTP API server",
    "ProtocolIntent": "changing the Alexa HTTP API protocol",
    "ResetApiServerIntent": "resetting the Alexa HTTP API server configuration",
}


def alexa_navigation(text):
    intent = recognize_alexa(text)
    if intent is None:
        return None
    if intent.name == "AMAZON.HelpIntent":
        return "help", None
    if intent.name == "AMAZON.StopIntent":
        return "quit", None
    if intent.name == "AMAZON.CancelIntent":
        return "help", "Cancelled this request. No layout command was sent."
    if intent.name in {"SetPyTrainServerIntent", "ProtocolIntent", "ResetApiServerIntent"}:
        return "error", "This app uses its configured PyTrain connection; change it in settings."
    return None


def _duration(value):
    match = re.fullmatch(r"(.+?) (seconds?|minutes?|hours?)", value)
    if match is None:
        raise AIError("Specify a whole-number duration in seconds, minutes or hours.")
    number = number_value(match[1])
    if number is None or number <= 0:
        raise AIError("Specify a positive whole-number duration.")
    return number * {"s": 1, "m": 60, "h": 3600}[match[2][0]]


def alexa_control(text):
    """Return (tool, args, label, owner), rejecting recognized unsupported semantics."""
    intent = recognize_alexa(text)
    if intent is None:
        return None
    name, slots = intent.name, intent.slots
    if name in _UNAVAILABLE:
        raise AIError(
            f"Recognized {_UNAVAILABLE[name]}, but this MCP voice interface does not "
            "support it yet. No substitute command was sent."
        )
    if name == "AmbiguousIntent":
        raise AIError(
            "That short command has multiple meanings. Specify the action, such as "
            "shutdown engine 12 or set smoke on engine 12 to off."
        )
    if name == "ThrowSwitchIntent" and ("switch" not in slots or "position" not in slots):
        raise AIError("Specify a switch ID and position, for example: throw switch 12 out.")
    owner = None
    if "engine" in slots:
        # Scoped numbers are explicit TMCC IDs, as in the existing fast path.
        # Unscoped numbers remain resolver queries and can be road numbers.
        owner = (
            f"{_SCOPES[slots['scope']]} {slots['engine']}" if "scope" in slots else slots["engine"]
        )
    tool = label = None
    args = {}
    if name == "HaltIntent":
        return "halt_layout", {}, "Global HALT", None
    if name == "FireRouteIntent":
        return "fire_route", {"tmcc_id": int(slots["route"])}, "Route activation", None
    if name == "ThrowSwitchIntent":
        return (
            "set_switch",
            {
                "tmcc_id": int(slots["switch"]),
                "position": "out" if slots["position"] == "1" else "thru",
            },
            "Switch",
            None,
        )
    if name in ("ResetIntent", "StopImmediateIntent"):
        tool = "reset_engine" if name == "ResetIntent" else "stop_engine"
        label = "Reset" if name == "ResetIntent" else "Stop"
    elif name == "StartUpShutDownIntent":
        tool = "start_engine" if slots["state"] == "1" else "shutdown_engine"
        label = "Startup" if slots["state"] == "1" else "Shutdown"
        args["sequence"] = {"1": "delayed", "2": "immediate", "0": "immediate"}.get(
            slots.get("dialog"), "auto"
        )
    elif name == "SpeedIntent":
        speed = int(slots["speed"])
        tool = "set_railroad_speed" if speed in _SPEEDS else "set_engine_speed"
        args["speed"] = _SPEEDS.get(speed, speed)
        args["dialogue"] = slots.get("dialog") == "1"
        args["mode"] = "immediate" if slots.get("dialog") == "2" else "ramped"
        label = "Speed " + str(args["speed"])
    elif name == "SmokeLevelIntent":
        state = {"0": "off", "1": "low", "2": "medium", "3": "high", "4": "on"}[slots["smoke"]]
        tool, args, label = "control_engine_effect", {"_smoke": state}, "Smoke " + state
    elif name == "OpenCouplerIntent":
        side = "rear" if slots["coupler"] == "1" else "front"
        tool = "control_engine_function"
        args["command"] = "coupler_" + side + "_coupler"
        label = side.capitalize() + " coupler"
    elif name == "ChangeVolumeIntent":
        direction = "down" if slots["volume"] == "1" else "up"
        tool, label = "control_engine_sound", "Volume " + direction
        args["command"] = "engine_sound_volume_" + direction
    elif name == "MomentumIntent":
        tool, label = "set_engine_momentum", "Momentum " + slots["momentum"]
        args["level"] = int(slots["momentum"])
    elif name == "SetDirectionIntent":
        if slots["direction"] == "2":
            raise AIError("Direction toggle is not available. Specify forward or reverse.")
        tool, label = "set_engine_direction", "Direction"
        args["direction"] = "reverse" if slots["direction"] == "1" else "forward"
    elif name == "RingBellIntent":
        tool, label = "set_engine_bell", "Bell"
        args["state"] = {"0": "toggle", "1": "ding", "2": "on", "3": "off"}[slots["ring"]]
    elif name == "SoundHornIntent":
        tool, label = "blow_engine_horn", "Horn"
        args["variant"] = "grade_crossing" if slots["horn"] == "2" else "one"
    elif name == "SequenceControlIntent":
        tool, label = "set_sound_sequence_control", "Sound sequence control"
        args["enabled"] = slots["state"] == "1"
    if tool is None:
        return None
    if "duration" in slots:
        duration = _duration(slots["duration"])
        # Only these existing native tools implement timed keypresses. A bell
        # 'on for N seconds' needs a future off action, not a held on opcode.
        if (
            tool == "blow_engine_horn"
            and args["variant"] == "one"
            or (tool == "set_engine_bell" and args["state"] == "ding")
        ):
            args["timing"] = {"duration": duration}
        else:
            raise AIError("That timed variant is not supported; no untimed substitute was sent.")
    return tool, args, label, owner


class AlexaReadSession:
    resolution = None

    def __init__(self, intent):
        self.intent = intent
        self.sent = False

    async def next(self, outputs):
        name, slots = self.intent.name, self.intent.slots
        if not self.sent:
            self.sent = True
            if name == "FindTmccIdIntent":
                tool, args = (
                    "resolve_engine",
                    {
                        "query": slots["engine"],
                        "scope": _SCOPES.get(slots.get("scope"), "engine"),
                    },
                )
            else:
                tool, args = (
                    "get_component_state",
                    {
                        "scope": _SCOPES.get(slots.get("scope_ex"), "engine"),
                        "tmcc_id": int(slots["tmcc_id"]),
                    },
                )
            return ModelTurn(calls=(ToolCall("alexa-read", tool, json.dumps(args)),))
        if len(outputs) != 1:
            raise AIError("No complete layout query result was returned.")
        data = outputs[0].output
        if name == "FindTmccIdIntent":
            selected = data.get("selected")
            rows = [selected] if isinstance(selected, dict) else data.get("candidates", [])
            rows = [row for row in rows if isinstance(row, dict)]
            if not rows:
                return ModelTurn("No matching engine/train found. Selection unchanged.")
            matches = "; ".join(_identity_label(row) for row in rows[:20])
            prefix = "Matching target: " if selected else "Please clarify the target. Candidates: "
            return ModelTurn(prefix + matches + ". Selection unchanged.")
        row = data.get("component")
        if not isinstance(row, dict):
            raise AIError("No component state was returned.")
        details = []
        for field in (
            "speed",
            "target_speed",
            "direction",
            "momentum",
            "train_brake",
            "smoke",
            "state",
            "active",
        ):
            if row.get(field) is not None:
                value = str(row[field]).replace("_", " ")
                units = " steps" if field in ("speed", "target_speed") else ""
                details.append(field.replace("_", " ") + " " + value + units)
        state = ", ".join(details) if details else "no additional state reported"
        prefix = "Simulated state for " if row.get("simulated") else "Reported state for "
        return ModelTurn(prefix + _identity_label(row) + ": " + state + ".")


def _identity_label(row):
    label = str(row.get("road_name") or row.get("scope") or "component")
    if row.get("road_number"):
        label += " #" + str(row["road_number"])
    return label + " (TMCC ID " + str(row.get("tmcc_id")) + ")"


def alexa_read_session(text):
    intent = recognize_alexa(text)
    if intent and intent.name in ("GetStatusIntent", "FindTmccIdIntent"):
        return AlexaReadSession(intent)
    return None
