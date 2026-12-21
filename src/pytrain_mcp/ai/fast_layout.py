"""Explicit layout controls and bounded, scope-specific target references."""

import re

from .alexa_grammar import address_value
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
    route_action = r"(?:fire|activate|set|run|align)"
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
    elif route := re.fullmatch(rf"{route_action} (?:the )?route #?([0-9]{{1,2}})", text):
        tool, scope, address, label = "fire_route", "route", route.group(1), "Route activation"
    elif re.fullmatch(rf"{route_action} (?:(?:the|that|last) )?route(?: again)?", text):
        tool, scope, label = "fire_route", "route", "Route activation"
    elif named_route := re.fullmatch(
        rf"{route_action} (?:(?:the|my) )?(?:route (.+)|(.+?) route)", text
    ):
        query = named_route[1] or named_route[2]
        address = address_value(query)
        tool, scope, label = "fire_route", "route", "Route alignment"
        if address is not None:
            if not 1 <= address <= 99:
                raise AIError("Specify a complete route TMCC ID between 1 and 99.")
        elif not any(char.isalpha() for char in query) or re.search(
            r"\b(?:and|then|if|unless|except|not|never|but|or|before|after|until)\b|[;\r\n]",
            query,
        ):
            return None
        else:
            args["_query"] = query
    else:
        channel_pattern = r"[12]|one|two"
        accessory = re.fullmatch(
            rf"(?:turn |set )?aux(?:iliary)?[ -]?({channel_pattern}) (on|off)"
            r"(?: (?:on |for )?(?:accessory|acc) #?(.+))?",
            text,
        )
        owner_first = re.fullmatch(
            r"(?:accessory|acc) #?(.+?) (?:turn |set )?"
            rf"aux(?:iliary)?[ -]?({channel_pattern}) (on|off)",
            text,
        )
        press = re.fullmatch(
            rf"(?:press|trigger) aux(?:iliary)?[ -]?({channel_pattern})"
            r"(?: on (?:accessory|acc) #?(.+))?",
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
        if address is not None:
            address = address_value(address)
            if address is None or not 1 <= address <= 99:
                raise AIError("Specify a complete accessory TMCC ID between 1 and 99.")
        channel = str(address_value(channel))
        tool, scope = "control_accessory", "accessory"
        args["command"] = "aux" + channel + ("_" + state if state else "")
        label = "Accessory " + args["command"]
    identity = None
    if address is None and "_query" not in args:
        remembered = references.get(scope)
        if remembered is None:
            raise AIError(f"No verified {scope} is remembered. Specify its TMCC ID.")
        address = remembered.get("tmcc_id")
        if address is None and remembered.get("query"):
            args["_query"] = remembered["query"]
        # A preceding clause can supply an ID; its identity is verified by preflight.
        identity = remembered
    if address is not None:
        args["tmcc_id"] = int(address)
    return tool, args, label, identity
