"""Literal coupler, smoke, RPM, labor/effects and overall-volume requests."""

import re

from .fast_sounds_lights import target_property


def auxiliary_intent(text):
    if match := re.fullmatch(r"(?:send|issue|post) (.+)", text):
        if prop := target_property(match.group(1), r"aux(?:iliary)?[ -]?(?:[123]|one|two|three)"):
            name, owner = prop
            if owner and re.match(r"(?:the )?(?:accessory|acc|switch|route)\b", owner):
                return None
            channel = re.sub(r"^aux(?:iliary)?[ -]?", "", name)
            channel = {"one": "1", "two": "2", "three": "3"}.get(channel, channel)
            return (
                "control_engine_function",
                {"command": "aux_aux" + channel + "_option_one"},
                "Aux " + channel + " option one",
                owner,
            )
    if match := re.fullmatch(r"(?:send|issue|post) (.+)", text):
        digits = "zero one two three four five six seven eight nine".split()
        pattern = r"(?:numeric|number)[ -]?(?:[0-9]|" + "|".join(digits) + ")"
        if prop := target_property(match.group(1), pattern):
            name, owner = prop
            if owner and re.match(r"(?:the )?(?:accessory|acc|switch|route)\b", owner):
                return None
            value = re.sub(r"^(?:numeric|number)[ -]?", "", name)
            value = int(value) if value.isascii() and value.isdecimal() else digits.index(value)
            return (
                "control_engine_function",
                {"command": "numeric_numeric", "value": value},
                "Numeric " + str(value),
                owner,
            )
    if match := re.fullmatch(r"(?:open|fire|release) (.+)", text):
        if prop := target_property(match.group(1), r"(?:front|rear) coupler"):
            name, owner = prop
            return (
                "control_engine_function",
                {"command": "coupler_" + name.split()[0] + "_coupler"},
                name.capitalize(),
                owner,
            )
    smoke = None
    if match := re.fullmatch(r"(?:turn|set) (.+?) (?:to )?(on|off|low|medium|high|hi)", text):
        smoke, state = match.groups()
    elif match := re.fullmatch(r"turn (on|off) (.+)", text):
        state, smoke = match.groups()
    if smoke is not None and (prop := target_property(smoke, "smoke")):
        state = "high" if state == "hi" else state
        return "control_engine_effect", {"_smoke": state}, "Smoke " + state, prop[1]
    if match := re.fullmatch(r"(?:make (.+?) )?(louder|quieter)", text):
        owner, value = match.groups()
        direction = "up" if value == "louder" else "down"
        return (
            "control_engine_sound",
            {"command": "engine_sound_volume_" + direction},
            "Volume " + direction,
            owner,
        )
    subject = direction = None
    if match := re.fullmatch(r"(?:turn )?(.+?) (up|down)", text):
        subject, direction = match.groups()
    elif match := re.fullmatch(r"turn (up|down) (.+)", text):
        direction, subject = match.groups()
    elif match := re.fullmatch(r"(increase|raise|decrease|lower) (.+)", text):
        verb, subject = match.groups()
        direction = "up" if verb in ("increase", "raise") else "down"
    if subject is None:
        return None
    if not (
        prop := target_property(subject, r"rpm|rpms|labor|effects|(?:overall |master )?volume")
    ):
        return None
    name, owner = prop
    family = (
        "rpm" if name in ("rpm", "rpms") else "labor" if name in ("labor", "effects") else "volume"
    )
    return (
        "control_engine_sound",
        {"command": "engine_sound_" + family + "_" + direction},
        family.capitalize() + " " + direction,
        owner,
    )
