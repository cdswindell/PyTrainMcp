"""Literal sound/lighting intents; targets are bound by the shared local planner."""

import re

from ..catalog import list_capabilities
from .alexa_grammar import number_value

_LIGHTS = {
    "cab": "cab",
    "car": "car",
    "ditch": "ditch",
    "doghouse": "doghouse",
    "locomotive marker": "loco_marker",
    "loco marker": "loco_marker",
    "tender marker": "tender_marker",
    "ground": "ground",
    "hazard": "hazard",
    "mars": "mars",
    "rule 17": "rule_17",
    "rule seventeen": "rule_17",
    "strobe": "strobe_light",
    "work": "work",
}
_LIGHT_PATTERN = "(?:" + "|".join(re.escape(k) for k in _LIGHTS) + r") lights?"
_STATE = r"on|off|auto|automatic"


def target_property(text, pattern):
    """Extract property and an optional literal owner; preserve the whole slot."""
    for expression in (
        rf"(?P<owner>.+?)(?:'s|’s) (?P<property>{pattern})",
        rf"(?P<owner>her|his|its) (?P<property>{pattern})",
        rf"(?:the )?(?P<property>{pattern})(?: (?:on|for) (?P<owner>.+))?",
    ):
        if match := re.fullmatch(expression, text):
            return match.group("property"), match.group("owner")
    return None


def sound_lighting_intent(text):
    """Return (tool, arguments, label, owner), or None for unsupported full text."""
    count = 1
    body = text
    counted = False
    if match := re.fullmatch(r"(.+?) (at once|once|twice|[a-z0-9-]+ times?)", body):
        body, repeat = match.groups()
        count = {"at once": 1, "once": 1, "twice": 2}.get(repeat)
        if count is None:
            count = number_value(re.sub(r" times?$", "", repeat))
        if count is None or not 1 <= count <= 20:
            return None
        counted = True
    if counted and (bell := re.fullmatch(r"(?:ring|ding|sound) (.+)", body)):
        if prop := target_property(bell.group(1), r"bell"):
            _, owner = prop
            args = {"state": "ding"}
            if count != 1:
                args["rings"] = count
            return "set_engine_bell", args, f"Bell ({count} dings)", owner
    sound = re.fullmatch(r"(?:(?:blow|sound|honk|toot) )?(.+)", body)
    if sound:
        prop = target_property(sound.group(1), r"(?:(?:grade )?crossing )?(?:horn|whistle)")
        if prop:
            name, owner = prop
            crossing = "crossing" in name
            if crossing and count != 1:
                return None
            args = {"variant": "grade_crossing" if crossing else "one"}
            if count != 1:
                args["blasts"] = count
            return (
                "blow_engine_horn",
                args,
                name.capitalize() + (f" ({count} blasts)" if count > 1 else ""),
                owner,
            )
    light = None
    if match := re.fullmatch(rf"turn ({_STATE}) (.+)", text):
        state, light = match.groups()
    elif match := re.fullmatch(rf"turn (.+) ({_STATE})", text):
        light, state = match.groups()
    elif match := re.fullmatch(rf"set (.+) to ({_STATE})", text):
        light, state = match.groups()
    elif match := re.fullmatch(r"toggle (.+)", text):
        light, state = match.group(1), "toggle"
    if light is None or not (prop := target_property(light, rf"(?:{_LIGHT_PATTERN}|headlights?)")):
        return None
    name, owner = prop
    if name in ("headlight", "headlights"):
        if state not in ("on", "off", "toggle"):
            return None
        return (
            "control_engine_function",
            {"command": "aux_aux2_option_one"},
            "Headlight toggle",
            owner,
        )
    kind = re.sub(r" lights?$", "", name)
    state = "auto" if state == "automatic" else state
    command = "lighting_" + _LIGHTS[kind] + "_" + state
    # Never invent a native variant (e.g. ditch auto or work toggle).
    supported = {
        row["command"] for row in list_capabilities()["commands"] if row["family"] == "lighting"
    }
    if command not in supported:
        return None
    return "set_engine_lighting", {"command": command}, name.capitalize() + " " + state, owner
