"""Exact single-intent controls with selected or freshly resolved targets."""

import json
import re

from .alexa_grammar import address_value, is_number_phrase, number_value, recognize_alexa
from .fast_alexa import alexa_control
from .fast_auxiliary import auxiliary_intent
from .fast_driving import driving_intent
from .fast_layout import LAYOUT_TOOLS, layout_intent
from .fast_plans import PreparedControls, plan_scope
from .fast_sounds_lights import sound_lighting_intent
from .models import AIError, CommandContext, ModelTurn, ToolCall
from .tool_policy import BROADCAST_TOOLS, GLOBAL_TOOLS

_MODIFIER = r"silently|without dialog(?:ue)?|without announcements|immediate(?:ly)?|delayed"
_SPEED = r"[0-9]{1,3}|stop_hold|roll|slow|restricted|medium|limited|normal|highball"


def halt_arguments(command):
    """Only complete, explicit global HALT phrases authorize this operation."""
    text = " ".join(command.casefold().strip().split()).rstrip(".!?")
    text = re.sub(r"^please ", "", text)
    text = re.sub(r",? please$", "", text)
    if re.fullmatch(r"halt|all stop|emergency(?: shutdown)?|houston,? we have a problem", text):
        return {}
    intent = recognize_alexa(text)
    return {} if intent is not None and intent.name == "HaltIntent" else None


def broadcast_shutdown_arguments(command):
    """Require a complete, explicit layout-wide request; no subsets or questions."""
    text = " ".join(command.casefold().strip().split()).rstrip(".!?")
    text = re.sub(r"^(?:(?:can|could|would) you (?:please )?|please )", "", text)
    text = re.sub(r",? please$", "", text)
    target = r"(?:all(?: the| my)? (?:engines|locomotives)|every (?:engine|locomotive))"
    modifier = r"silently|without dialog(?:ue)?|without announcements|immediate(?:ly)?"
    if re.fullmatch(
        rf"(?:(?:shut down|shutdown) {target}|shut {target} down)(?: (?:{modifier}))?", text
    ):
        return {"protocols": ["legacy", "tmcc"], "sequence": "immediate"}
    return None


def broadcast_stop_arguments(command):
    """Native speed-zero broadcast only for a complete explicit global stop."""
    text = " ".join(command.casefold().strip().split()).rstrip(".!?")
    text = re.sub(r"^(?:(?:can|could|would) you (?:please )?|please )", "", text)
    text = re.sub(r",? please$", "", text)
    target = r"(?:all(?: the| my)? (?:engines|locomotives)|every (?:engine|locomotive))"
    if re.fullmatch(rf"stop {target}(?: immediately| now)?", text):
        return {"protocols": ["legacy", "tmcc"]}
    return None


def _selected_control(command: str, context: CommandContext | None):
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
            rf"(?:start(?:[ -]up)?|startup|fire up)(?: {target})?(?: ({_MODIFIER}))?", text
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


def _single_control(command: str, context: CommandContext | None, layout_references=None):
    """Plan a complete selected or named intent; never execute a parsed prefix."""
    text = " ".join(command.casefold().strip().split()).rstrip(".!?")
    text = re.sub(r"^please ", "", text)
    text = re.sub(r",? please$", "", text)
    if (arguments := halt_arguments(command)) is not None:
        return LocalControlSession("halt_layout", arguments, "Global HALT")
    if arguments := broadcast_shutdown_arguments(command):
        return LocalControlSession("shutdown_all_engines", arguments, "Shutdown all engines")
    if arguments := broadcast_stop_arguments(command):
        return LocalControlSession("stop_all_engines", arguments, "Stop all engines")
    if intent := layout_intent(text, layout_references or {}):
        tool, args, label, identity = intent
        plan = LocalControlSession(tool, args, label)
        plan.reference_identity = identity
        plan.layout_query = args.pop("_query", None)
        return plan
    if intent := (sound_lighting_intent(text) or driving_intent(text) or auxiliary_intent(text)):
        tool, args, label, owner = intent
        references = {"her", "his", "its", "him", "it"}
        if context is not None:
            components = ("engine", "locomotive") if context.scope == "engine" else ("train",)
            references |= {
                f"{prefix} {component}"
                for prefix in ("this", "that", "the", "my")
                for component in components
            }
        if owner is None or owner in references:
            if context is None:
                return None
            args.update(scope=context.scope, tmcc_id=context.tmcc_id)
            return LocalControlSession(tool, args, label)
        resolution = _target_resolution(owner)
        if resolution is None:
            return None
        return LocalControlSession(tool, args, label, resolution=resolution)
    selected = _selected_control(command, context)
    if selected is not None:
        return selected
    text = " ".join(command.casefold().strip().split()).rstrip(".!?")
    text = re.sub(r"^please ", "", text)
    text = re.sub(r",? please$", "", text)
    tool = label = None
    args = {}
    target = None
    lifecycle = re.fullmatch(
        rf"(start(?:[ -]up)?|startup|fire up|shut down|shutdown) (.+?)(?: ({_MODIFIER}))?", text
    )
    shutdown = re.fullmatch(rf"shut (.+?) down(?: ({_MODIFIER}))?", text)
    if lifecycle or shutdown:
        if lifecycle:
            verb, target, modifier = lifecycle.groups()
            starting = verb in ("start", "start up", "start-up", "startup", "fire up")
        else:
            target, modifier = shutdown.groups()
            starting = False
        tool, label = ("start_engine", "Startup") if starting else ("shutdown_engine", "Shutdown")
        args["sequence"] = (
            "auto" if modifier is None else "delayed" if modifier == "delayed" else "immediate"
        )
    elif match := re.fullmatch(r"(reset|stop) (.+)", text):
        verb, target = match.groups()
        tool, label = ("reset_engine", "Reset") if verb == "reset" else ("stop_engine", "Stop")
    elif match := re.fullmatch(r"set (.+?) to speed (.+?)(?: steps)?", text):
        target, spoken_speed = match.groups()
        speed = number_value(spoken_speed)
        if speed is None:
            return None
        if not 0 <= speed <= 199:
            raise AIError("Specify speed steps between 0 and 199.")
        tool, label = "set_engine_speed", "Speed " + str(speed)
        args["speed"] = speed
    elif match := re.fullmatch(rf"set (.+?) to ({_SPEED})(?: speed| steps)?", text):
        target, speed = match.groups()
        tool = "set_engine_speed" if speed.isascii() and speed.isdecimal() else "set_railroad_speed"
        args["speed"] = int(speed) if tool == "set_engine_speed" else speed
        label = "Speed " + speed
    elif match := re.fullmatch(r"ring (.+?)(?:'s|’s) bell once", text):
        target = match.group(1)
        tool, label = "set_engine_bell", "Bell ding"
        args["state"] = "ding"
    elif match := re.fullmatch(r"turn (.+?)(?:'s|’s) bell (on|off)", text):
        target, state = match.groups()
        tool, label = "set_engine_bell", "Bell " + state
        args["state"] = state
    if target is None:
        return None
    resolution = _target_resolution(target)
    if resolution is None:
        return None
    return LocalControlSession(tool, args, label, resolution=resolution)


def _alexa_plan(command, context):
    intent = alexa_control(command)
    if intent is None:
        return None
    tool, args, label, owner = intent
    if tool in GLOBAL_TOOLS or tool in LAYOUT_TOOLS:
        return LocalControlSession(tool, args, label)
    if owner is None:
        if context is None:
            raise AIError("Select an engine/train or specify its name or TMCC ID.")
        args.update(scope=context.scope, tmcc_id=context.tmcc_id)
        return LocalControlSession(tool, args, label)
    resolution = _target_resolution(owner)
    if resolution is None:
        raise AIError("Specify an unambiguous engine/train target.")
    return LocalControlSession(tool, args, label, resolution=resolution)


def local_control(command: str, context: CommandContext | None, *, layout_references=None):
    """Recognize all clauses without executing any prefix or guessing targets."""
    if "\n" in command or "\r" in command:
        return None
    text = " ".join(command.casefold().strip().split()).rstrip(".!?")
    whole = _alexa_plan(text, context)
    if whole is None:
        try:
            # A cardinal such as "one thousand and one" is one complete target.
            whole = _single_control(text, context, layout_references)
        except AIError:
            if not re.search(r"\s(?:and|then)\s|;", text):
                raise
            # Validate every compound clause below before submitting any prefix.
    clauses = (
        [text] if whole is not None else re.split(r"\s*,?\s+(?:and then|then|and)\s+|;\s*", text)
    )
    if not 1 <= len(clauses) <= 3 or any(not clause for clause in clauses):
        return None
    plans = []
    references = dict(layout_references or {})
    virtual = context
    previous_layout = False
    for clause in clauses:
        plan = (
            whole
            if whole is not None
            else (_alexa_plan(clause, virtual) or _single_control(clause, virtual, references))
        )
        if plan is None:
            return None
        if plan.tool in GLOBAL_TOOLS and len(clauses) != 1:
            return None  # Global controls must be standalone, never inferred clauses.
        scope = plan_scope(plan)
        plan.inherit = scope in ("engine", "train") and plan.resolution is None
        if previous_layout and plan.inherit:
            return None  # "it" after a switch/route must not silently mean an engine.
        plans.append(plan)
        previous_layout = scope in ("switch", "route", "accessory")
        if previous_layout:
            references[scope] = {
                "scope": scope,
                "tmcc_id": plan.args.get("tmcc_id"),
                "query": getattr(plan, "layout_query", None),
            }
        else:
            virtual = CommandContext(scope, 1) if plan.resolution is not None else virtual
    needs_preflight = len(plans) > 1 or any(
        plan.tool in LAYOUT_TOOLS
        or "_smoke" in plan.args
        or plan.args.get("command", "").startswith("engine_sound_labor_")
        for plan in plans
    )
    return PreparedControls(plans, context) if needs_preflight else plans[0]


def _target_resolution(target):
    """Accept literal name slots, rejecting references and compound/timed clauses."""
    target = re.sub(r"^(?:the|my) ", "", target)
    explicit = re.fullmatch(
        r"(engine|locomotive|train|tmcc(?: id)?) (?:tmcc(?: id)? |number )?(.+)", target
    )
    if explicit:
        address = address_value(explicit.group(2))
        if address is not None and 1 <= address <= 9999:
            return {
                "tmcc_id": address,
                "query": None,
                "scope": "train" if explicit.group(1) == "train" else "engine",
            }
        if is_number_phrase(explicit.group(2)):
            raise AIError("Specify a complete engine/train TMCC ID between 1 and 9999.")
    if not re.fullmatch(r"[\w][\w '’-]*", target):
        return None
    words = set(re.findall(r"[^\W_]+", target))
    if words & {
        "and",
        "then",
        "if",
        "unless",
        "when",
        "after",
        "before",
        "until",
        "while",
        "not",
        "don",
        "never",
        "without",
        "with",
        "except",
        "but",
        "or",
        "all",
        "every",
        "both",
        "each",
        "once",
        "twice",
        "times",
        "second",
        "seconds",
        "minute",
        "minutes",
        "hour",
        "hours",
        "in",
        "her",
        "him",
        "his",
        "its",
        "it",
        "this",
        "that",
        "these",
        "other",
        "another",
        "previous",
        "last",
        "those",
        "speed",
        "moving",
        "direction",
        "momentum",
        "brake",
        "brakes",
        "silently",
        "immediate",
        "immediately",
        "delayed",
        "please",
    }:
        return None
    scope = "engine"
    prefix = re.fullmatch(r"(engine|locomotive|train) (.+)", target)
    if prefix:
        scope = "train" if prefix.group(1) == "train" else "engine"
        target = prefix.group(2)
    suffix = re.fullmatch(r"(.+?) (engine|locomotive|train)", target)
    if suffix:
        suffix_scope = "train" if suffix.group(2) == "train" else "engine"
        if prefix and scope != suffix_scope:
            return None
        scope, target = suffix_scope, suffix.group(1)
    if target in {"engine", "locomotive", "train"}:
        return None
    exact = re.fullmatch(r"(?:tmcc(?: id)? )?([0-9]{1,4})", target)
    # Bare numbers are roster queries (e.g. road numbers), never inferred IDs.
    if exact and (prefix or target.startswith("tmcc ")):
        return {"tmcc_id": int(exact.group(1)), "query": None, "scope": scope}
    return {"query": target, "tmcc_id": None, "scope": scope}


class LocalControlSession:
    """Propose through the interpreter's normal pipeline; report only its receipt."""

    def __init__(self, tool, args, label, *, resolution=None):
        self.tool, self.args, self.label = tool, args, label
        self.resolution = resolution
        self.stage = "resolve" if resolution is not None else "control"

    async def next(self, outputs):
        if self.stage == "resolve":
            self.stage = "resolved"
            return ModelTurn(
                calls=(ToolCall("local-resolve", "resolve_engine", json.dumps(self.resolution)),)
            )
        if self.stage == "resolved":
            if len(outputs) != 1:
                raise AIError("No unique local control target was resolved.")
            row = outputs[0].output.get("selected")
            if not isinstance(row, dict):
                raise AIError("No unique local control target was resolved.")
            target = CommandContext(row.get("scope"), row.get("tmcc_id"))
            if target.scope != self.resolution["scope"]:
                raise AIError("The resolved target scope did not match the request.")
            self.args.update(scope=target.scope, tmcc_id=target.tmcc_id)
            self.stage = "control"
        if self.stage == "control":
            self.stage = "receipt"
            return ModelTurn(calls=(ToolCall("local-control", self.tool, json.dumps(self.args)),))
        if len(outputs) != 1 or outputs[0].output.get("status") not in ("submitted", "simulated"):
            raise AIError("The local control did not return a recognized receipt.")
        if self.tool == "halt_layout":
            if outputs[0].output["status"] == "simulated":
                return ModelTurn("Global HALT simulated. No physical command was sent.")
            return ModelTurn("Global HALT sent.")
        if self.tool in BROADCAST_TOOLS:
            operation = "Shutdown-all" if self.tool == "shutdown_all_engines" else "Stop-all"
            if outputs[0].output["status"] == "simulated":
                return ModelTurn(
                    f"{operation} broadcast simulated for Legacy and TMCC/CAB-1 engines. "
                    "No physical command was sent."
                )
            return ModelTurn(f"{operation} broadcast sent for Legacy and TMCC/CAB-1 engines. ")
        target = f"{self.args['scope']} {self.args['tmcc_id']}"
        label = (
            "Bell for 3 seconds (assuming initially off)"
            if outputs[0].output.get("tmcc_fallback") is True
            else self.label
        )
        if outputs[0].output["status"] == "simulated":
            return ModelTurn(f"{label} simulated for {target}. No physical command was sent.")
        return ModelTurn(f"{label} sent for {target}.")
