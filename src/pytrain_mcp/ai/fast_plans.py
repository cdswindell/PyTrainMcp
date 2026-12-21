"""Preflight every local clause before returning a validated batch of writes."""

import json

from ..backend import BackendError
from ..catalog import resolve_command
from ..identity import resolve_identity
from .fast_layout import LAYOUT_TOOLS
from .models import AIError, CommandContext, ModelTurn, ToolCall
from .tool_policy import GLOBAL_TOOLS


def layout_identity(data, scope, address):
    # is_known describes operating state, not whether an exact roster entry exists.
    # An existing exact-ID target can be set even when its previous state is unknown.
    row = data.get("component")
    if (
        type(address) is not int
        or not 1 <= address <= 99
        or not isinstance(row, dict)
        or row.get("scope") != scope
        or type(row.get("tmcc_id")) is not int
        or row["tmcc_id"] != address
    ):
        raise AIError("The switch/route target is unavailable. Specify its exact ID again.")
    return {key: row[key] for key in ("scope", "tmcc_id")}


def plan_scope(plan):
    if plan.tool in GLOBAL_TOOLS:
        return "broadcast"
    return LAYOUT_TOOLS.get(plan.tool) or (
        plan.resolution["scope"] if plan.resolution is not None else plan.args["scope"]
    )


class PreparedControls:
    resolution = {}  # All engine targets are explicitly resolved, never model-selected.

    def __init__(self, plans, context):
        self.plans = plans
        self.context = context
        self.layout_identities = {}
        self.layout_names = {}
        self.index = 0
        self.pending = None
        self.writing = False
        self.compound = len(plans) > 1

    async def next(self, outputs):
        if self.writing:
            if len(outputs) != len(self.plans) or any(
                item.output.get("status") not in ("submitted", "simulated") for item in outputs
            ):
                raise AIError("The local controls did not return recognized receipts.")
            simulated = all(item.output["status"] == "simulated" for item in outputs)
            labels = []
            for plan, item in zip(self.plans, outputs, strict=True):
                scope = plan_scope(plan)
                label = (
                    "Bell for 3 seconds (assuming initially off)"
                    if item.output.get("tmcc_fallback") is True
                    else plan.label
                )
                labels.append(f"{label} for {scope} {plan.args['tmcc_id']}")
            ending = "simulated. No physical command was sent." if simulated else "sent in order."
            return ModelTurn("; ".join(labels) + " " + ending)
        if self.pending is not None:
            if len(outputs) != 1:
                raise AIError("No complete target preflight result was returned.")
            plan = self.plans[self.index]
            scope = plan_scope(plan)
            data = outputs[0].output
            if self.pending == "list_routes":
                rows = data.get("components")
                if not isinstance(rows, list):
                    raise AIError("No route roster was returned.")
                routes = [
                    {key: row.get(key) for key in ("scope", "tmcc_id", "road_name")}
                    for row in rows
                    if isinstance(row, dict)
                    and row.get("scope") == "route"
                    and type(row.get("tmcc_id")) is int
                    and 1 <= row["tmcc_id"] <= 99
                ]
                resolved = resolve_identity(routes, query=plan.layout_query, scope="route")
                row = resolved.get("selected")
                if resolved.get("status") != "unique" or not isinstance(row, dict):
                    ids = ", ".join(str(item["tmcc_id"]) for item in resolved["candidates"])
                    raise AIError(
                        "No unique route matched. Candidate TMCC IDs: "
                        + (ids or "none")
                        + ". Specify its ID or full name."
                    )
                plan.args["tmcc_id"] = row["tmcc_id"]
                self.layout_names[(scope, row["tmcc_id"])] = row["road_name"]
                data = {"component": row}
            if scope in ("engine", "train"):
                row = data.get("selected")
                if not isinstance(row, dict):
                    raise AIError("No unique engine/train was resolved.")
                target = CommandContext(row.get("scope"), row.get("tmcc_id"))
                if target.scope != scope:
                    raise AIError("Resolved scope does not match the local request.")
                plan.args.update(scope=target.scope, tmcc_id=target.tmcc_id)
                self.context = target
                if "_smoke" in plan.args:
                    state = plan.args.pop("_smoke")
                    protocol = row.get("control")
                    if protocol == "legacy":
                        state = "medium" if state == "on" else state
                        command = "smoke_smoke_" + state
                    elif protocol in ("tmcc", "cab-1"):
                        state = "off" if state == "off" else "on"
                        command = "smoke_engine_smoke_" + state
                    else:
                        raise AIError("Smoke control requires a known Legacy or TMCC protocol.")
                    plan.label = "Smoke " + state
                    plan.args["command"] = command
                command = plan.args.get("command")
                if command is not None:
                    try:
                        resolve_command(
                            scope, target.tmcc_id, command, plan.args.get("value") or 0, row
                        )
                    except BackendError:
                        raise AIError(
                            "The requested control is unsupported for the target's "
                            "reported protocol or value."
                        ) from None
                    if command in ("engine_sound_labor_up", "engine_sound_labor_down"):
                        if type(row.get("labor")) is not int or not 0 <= row["labor"] <= 31:
                            raise AIError(
                                "Labor/effects adjustment needs a known reported labor level."
                            )
            else:
                key = (scope, plan.args["tmcc_id"])
                identity = layout_identity(data, *key)
                expected = getattr(plan, "reference_identity", None)
                if (
                    expected is not None
                    and expected.get("tmcc_id") is not None
                    and identity != {key: expected[key] for key in ("scope", "tmcc_id")}
                ):
                    raise AIError("The remembered layout target changed. Specify its ID again.")
                if key in self.layout_identities and self.layout_identities[key] != identity:
                    raise AIError("Switch/route identity changed during preflight.")
                self.layout_identities[key] = identity
            self.index += 1
            self.pending = None
        if self.index < len(self.plans):
            plan = self.plans[self.index]
            scope = plan_scope(plan)
            if scope in ("engine", "train"):
                if getattr(plan, "inherit", False):
                    if self.context is None or self.context.scope != scope:
                        raise AIError("Specify an engine/train target for the compound request.")
                    plan.args.update(scope=self.context.scope, tmcc_id=self.context.tmcc_id)
                    args = {"scope": scope, "tmcc_id": self.context.tmcc_id, "query": None}
                else:
                    args = plan.resolution or {
                        "scope": scope,
                        "tmcc_id": plan.args["tmcc_id"],
                        "query": None,
                    }
                name = "resolve_engine"
            elif getattr(plan, "layout_query", None):
                args = {}
                name = "list_routes"
            else:
                args = {"scope": scope, "tmcc_id": plan.args["tmcc_id"]}
                name = "get_component_state"
            self.pending = name
            return ModelTurn(
                calls=(ToolCall(f"local-preflight-{self.index}", name, json.dumps(args)),)
            )
        self.writing = True
        return ModelTurn(
            calls=tuple(
                ToolCall(f"local-control-{index}", plan.tool, json.dumps(plan.args))
                for index, plan in enumerate(self.plans)
            )
        )
