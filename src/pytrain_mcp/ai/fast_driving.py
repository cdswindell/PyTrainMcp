"""Explicit direction, momentum and train-brake intents; no relative driving."""

import re

from .fast_sounds_lights import target_property

_DIRECTION = r"forward|reverse|backward|backwards"
_NUMBERS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
_LEVEL = "[0-7]|" + "|".join(_NUMBERS)


def _level(value):
    return int(value) if value.isdecimal() else _NUMBERS[value]


def driving_intent(text):
    """Return one absolute native intent with an optional literal owner slot."""
    owner = None
    direction = None
    if re.fullmatch(_DIRECTION, text):
        direction = text
    elif match := re.fullmatch(rf"(?:set|change) (.+?) to ({_DIRECTION})", text):
        subject, direction = match.groups()
        if prop := target_property(subject, "direction"):
            _, owner = prop
        else:
            owner = subject
    elif match := re.fullmatch(rf"put (.+?) in ({_DIRECTION})", text):
        owner, direction = match.groups()
    elif match := re.fullmatch(rf"({_DIRECTION}) (.+)", text):
        direction, owner = match.groups()
    if direction is not None:
        direction = "reverse" if direction in ("backward", "backwards") else direction
        return "set_engine_direction", {"direction": direction}, "Direction " + direction, owner
    if match := re.fullmatch(rf"(?:set )?(.+?) (?:to )?(off|low|medium|high|{_LEVEL})", text):
        subject, level = match.groups()
        if prop := target_property(subject, "momentum"):
            _, owner = prop
            value = level if level in ("off", "low", "medium", "high") else _level(level)
            return "set_engine_momentum", {"level": value}, "Momentum " + level, owner
    brake = None
    if match := re.fullmatch(rf"(?:set )?(.+?) (?:to )?(off|full|{_LEVEL})", text):
        brake, level = match.groups()
        value = {"off": 0, "full": 7}.get(level)
        if value is None:
            value = _level(level)
    elif match := re.fullmatch(r"release (.+)", text):
        brake, value = match.group(1), 0
    elif match := re.fullmatch(r"apply full (.+)", text):
        brake, value = match.group(1), 7
    if brake is not None and (prop := target_property(brake, r"(?:train )?brakes?")):
        _, owner = prop
        return "set_train_brake", {"level": value}, f"Train brake {value}", owner
    return None
