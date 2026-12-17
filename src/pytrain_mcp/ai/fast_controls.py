"""Exact single-intent controls for a host-selected engine/train; no fuzzy matching."""

import json
import re

from .models import AIError, CommandContext, ModelTurn, ToolCall

_MODIFIER = r"silently|without dialog(?:ue)?|without announcements|immediate(?:ly)?|delayed"
_SPEED = r"[0-9]{1,3}|stop_hold|roll|slow|restricted|medium|limited|normal|highball"


def local_control(command: str, context: CommandContext | None):
    """Return one exact intent, or defer the whole utterance to the language model."""
    if context is None:
        return None
    text = " ".join(command.casefold().strip().split()).rstrip(".!?")
    text = re.sub(r"^please ", "", text)
    text = re.sub(r",? please$", "", text)
    component = "(?:engine|locomotive)" if context.scope == "engine" else "train"
    target = rf"(?:her|him|it|(?:this|that|the|my) {component})"
    args = {"scope": context.scope, "tmcc_id": context.tmcc_id}
    tool = None
    label = ""
    if re.fullmatch(rf"reset(?: {target})?", text):
        tool, label = "reset_engine", "Reset"
    elif re.fullmatch(rf"stop(?: {target})?", text):
        tool, label = "stop_engine", "Stop"
    elif re.fullmatch(r"ring (?:the|her|his|its) bell once", text):
        tool, label = "set_engine_bell", "Bell ding"
        args["state"] = "ding"
    elif match := re.fullmatch(r"(?:turn (?:the )?bell (on|off)|bell (on|off))", text):
        tool = "set_engine_bell"
        args["state"] = match.group(1) or match.group(2)
        label = "Bell " + args["state"]
    else:
        start = re.fullmatch(
            rf"(?:start up|startup|fire up)(?: {target})?(?: ({_MODIFIER}))?", text
        )
        shutdown = re.fullmatch(
            rf"(?:shut(?: {target})? down|shutdown(?: {target})?)(?: ({_MODIFIER}))?", text
        )
        if start or shutdown:
            match = start or shutdown
            modifier = match.group(1)
            args["sequence"] = (
                "auto" if modifier is None else "delayed" if modifier == "delayed" else "immediate"
            )
            tool, label = ("start_engine", "Startup") if start else ("shutdown_engine", "Shutdown")
        else:
            match = re.fullmatch(
                rf"set(?: {target})? to ({_SPEED})(?: speed| steps)?", text
            ) or re.fullmatch(rf"set (?:the )?speed (?:to )?({_SPEED})(?: steps)?", text)
            if match:
                speed = match.group(1)
                tool = (
                    "set_engine_speed"
                    if speed.isascii() and speed.isdecimal()
                    else "set_railroad_speed"
                )
                args["speed"] = int(speed) if tool == "set_engine_speed" else speed
                label = "Speed " + speed
    if tool is None:
        return None
    return LocalControlSession(tool, args, label)


class LocalControlSession:
    """Propose through the interpreter's normal pipeline; report only its receipt."""

    def __init__(self, tool, args, label):
        self.tool, self.args, self.label = tool, args, label
        self.proposed = False

    async def next(self, outputs):
        if not self.proposed:
            self.proposed = True
            return ModelTurn(calls=(ToolCall("local-control", self.tool, json.dumps(self.args)),))
        if len(outputs) != 1 or outputs[0].output.get("status") not in ("submitted", "simulated"):
            raise AIError("The local control did not return a recognized receipt.")
        target = f"{self.args['scope']} {self.args['tmcc_id']}"
        if outputs[0].output["status"] == "simulated":
            return ModelTurn(f"{self.label} simulated for {target}. No physical command was sent.")
        return ModelTurn(f"{self.label} queued for {target}. Physical execution is not confirmed.")
