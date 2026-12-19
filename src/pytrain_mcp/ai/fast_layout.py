"""Explicit layout controls and bounded, scope-specific target references."""

import re

from .models import AIError

LAYOUT_TOOLS = {
    "set_switch": "switch",
    "fire_route": "route",
    "control_accessory": "accessory",
}


def layout_intent(text, references):
    """Return a full intent; missing IDs can use only that scope's verified target."""
    tool = label = scope = None
    args = {}
    address = None
    position = r"thru|through|straight|out|diverge|diverging"
    switch = re.fullmatch(
        rf"(?:(?:set|throw) )?(?:the )?(?:switch|turnout) #?([0-9]{{1,2}}) "
        rf"(?:to )?({position})",
        text,
    )
    reference = re.fullmatch(
        rf"(?:throw|set) (?:(?:(?:the|that|last) )?(?:switch|turnout)|it)?\s*"
        rf"(?:to )?({position})",
        text,
    )
    if switch or reference:
        tool, scope = "set_switch", "switch"
        if switch:
            address, state = switch.groups()
        else:
            state = reference.group(1)
        state = "thru" if state in ("thru", "through", "straight") else "out"
        args["position"] = state
        label = "Switch " + state
    elif route := re.fullmatch(r"(?:fire|activate|set|run) (?:the )?route #?([0-9]{1,2})", text):
        tool, scope, address, label = "fire_route", "route", route.group(1), "Route activation"
    elif re.fullmatch(r"(?:fire|activate|set|run) (?:(?:the|that|last) )?route(?: again)?", text):
        tool, scope, label = "fire_route", "route", "Route activation"
    else:
        accessory = re.fullmatch(
            r"(?:turn |set )?aux(?:iliary)?[ -]?([12]) (on|off)"
            r"(?: (?:on |for )?(?:accessory|acc) #?([0-9]{1,2}))?",
            text,
        )
        owner_first = re.fullmatch(
            r"(?:accessory|acc) #?([0-9]{1,2}) (?:turn |set )?"
            r"aux(?:iliary)?[ -]?([12]) (on|off)",
            text,
        )
        press = re.fullmatch(
            r"(?:press|trigger) aux(?:iliary)?[ -]?([12])"
            r"(?: on (?:accessory|acc) #?([0-9]{1,2}))?",
            text,
        )
        if accessory:
            channel, state, address = accessory.groups()
        elif owner_first:
            address, channel, state = owner_first.groups()
        elif press:
            channel, address = press.groups()
            state = None
        else:
            return None
        tool, scope = "control_accessory", "accessory"
        args["command"] = "aux" + channel + ("_" + state if state else "")
        label = "Accessory " + args["command"]
    identity = None
    if address is None:
        remembered = references.get(scope)
        if remembered is None:
            raise AIError(f"No verified {scope} is remembered. Specify its TMCC ID.")
        address = remembered["tmcc_id"]
        # A preceding clause can supply an ID; its identity is verified by preflight.
        if "road_name" in remembered:
            identity = remembered
    args["tmcc_id"] = int(address)
    return tool, args, label, identity
