"""UI-independent command sessions over a host-owned interpreter and MCP client."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import dataclass
from time import monotonic
from typing import Literal

from .ai import AIError, CommandContext, CommandInterpreter, InterpretationResult
from .ai.alexa_grammar import address_value, is_number_phrase
from .ai.fast_alexa import alexa_navigation
from .ai.fast_controls import local_control
from .ai.fast_layout import LAYOUT_TOOLS
from .ai.models import UnresolvedSelection
from .ai.tool_policy import GLOBAL_TOOLS
from .coupler_context import coupler_side, pending_coupler
from .model_names import canonical_model_query

log = logging.getLogger(__name__)

SESSION_HELP = (
    "Enter a natural-language command or question. /engine ID, /train ID, "
    "/clear, /echo [on|off], /help or /quit (also quit or q). "
    "Query follow-ups use recent history; /clear forgets all targets and history."
)


def parse_selection(text: str) -> CommandContext | None:
    if text == "/clear":
        return None
    parts = text.split()
    if len(parts) != 2 or parts[0] not in ("/engine", "/train"):
        raise ValueError("Use /engine ID, /train ID or /clear.")
    try:
        address = int(parts[1])
        if not 1 <= address <= 9999:
            raise ValueError
    except ValueError:
        raise ValueError("TMCC ID must be between 1 and 9999.") from None
    return CommandContext(parts[0][1:], address)


def echo_request(text: str) -> bool | None:
    """Recognize complete local diagnostic requests, never partial AI commands."""
    text = " ".join(text.casefold().split()).rstrip(".!?")
    text = re.sub(r"^please\s+", "", text)
    if text in {"/noecho", "/echooff"}:
        return False
    if text.startswith("/echo"):
        text = text[1:]
    feature = r"(?:pytrain )?(?:command )?echo(?:ing)?"
    if re.fullmatch(feature, text):
        return True
    for enabled, state, verbs in (
        (True, "on", "enable|start|turn on"),
        (False, "off", "disable|stop|turn off"),
    ):
        if any(
            re.fullmatch(pattern, text)
            for pattern in (
                rf"{feature} {state}",
                rf"(?:{verbs}) (?:the )?{feature}",
                rf"turn (?:the )?{feature} {state}",
            )
        ):
            return enabled
    return None


def roster_target_query(target, *, scope="engine"):
    """Separate equipment category words from a named roster search."""
    if re.search(r"\btrains?\b", target, re.IGNORECASE):
        scope = "train"
    query = re.sub(
        r"\b(?:engines?|locomotives?|trains?|equipment)\b", " ", target, flags=re.IGNORECASE
    )
    return {"scope": scope, "query": canonical_model_query(" ".join(query.split()))}


def selection_request(command):
    match = re.fullmatch(
        r"\s*(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
        r"(?:select|choose|focus on)\s+(.+?)[.!?]*\s*",
        command,
        re.IGNORECASE,
    )
    if not match:
        return None
    target = re.sub(r"^(?:the|my)\s+", "", match.group(1), flags=re.IGNORECASE).strip()
    exact = re.fullmatch(
        r"(engine|locomotive|train)\s+(?:(?:TMCC(?: ID)?|number)\s+)?#?(.+)", target, re.IGNORECASE
    )
    if exact:
        address = address_value(exact.group(2))
        if address is not None and 1 <= address <= 9999:
            return {
                "scope": "train" if exact.group(1).casefold() == "train" else "engine",
                "tmcc_id": address,
            }
        if is_number_phrase(exact.group(2)):
            raise ValueError("Specify a complete engine/train TMCC ID between 1 and 9999.")
    result = roster_target_query(target)
    if not result["query"]:
        raise ValueError("Specify an engine/train name or TMCC ID.")
    return result


def roster_activity_request(command):
    """Parse whole read-only activity filters without consuming command prefixes."""
    prefix = (
        r"\s*(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
        r"(?:show|list|find)\s+(?:me\s+)?(?:(?:all\s+)?(?:my|the)\s+|all\s+)?"
    )
    nouns = r"engines?|locomotives?|trains?"
    activity = r"active|moving|at\s+speed"
    match = re.fullmatch(
        prefix + rf"(?:(?P<activity>{activity})\s+(?P<scope>{nouns})|"
        rf"(?P<scope_after>{nouns})\s+(?:that\s+are\s+)?(?P<activity_after>{activity}))[.!?]*\s*",
        command,
        re.IGNORECASE,
    )
    if match is None:
        return None
    noun = (match["scope"] or match["scope_after"]).casefold()
    mode = (match["activity"] or match["activity_after"]).casefold()
    return {
        "scope": "train" if noun.startswith("train") else "engine",
        "activity": "active" if mode == "active" else "moving",
    }


def roster_search_request(command, *, allow_shorthand=False, allow_name_conjunction=False):
    """Parse named engine/train display requests without assuming a match count."""
    match = re.fullmatch(
        r"\s*(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
        r"(?:show|list|find)\s+(?:me\s+)?(?:(?:all\s+)?(?:my|the)\s+|all\s+)?"
        r"(.+?)\s+(engines?|locomotives?|trains?|cars?|equipment)[.!?]*\s*",
        command,
        re.IGNORECASE,
    )
    if match:
        query, noun = match.groups()
    elif allow_shorthand:
        shorthand = re.fullmatch(
            r"\s*(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
            r"(?:show|list|find)\s+(?:me\s+)?(?:(?:all\s+)?(?:my|the)\s+|all\s+)?"
            r"(.+?)[.!?]*\s*",
            command,
            re.IGNORECASE,
        )
        if shorthand is None:
            return None
        query = canonical_model_query(shorthand.group(1))
        noun = "engines"
    else:
        return None
    if re.search(r"\b(?:then|if|unless|except|not|never|but|or)\b|[;\r\n]", query, re.IGNORECASE):
        return None
    if not allow_name_conjunction and re.search(r"\band\b", query, re.IGNORECASE):
        return None
    # ASR often writes numeric model plurals with a possessive apostrophe.
    # Keep this normalization in browse requests, never physical-control targets.
    query = re.sub(r"\b([\w-]*[0-9][\w-]*)['’]s\b", r"\1s", query, flags=re.IGNORECASE)
    result = roster_target_query(
        query, scope="train" if noun.casefold().startswith("train") else "engine"
    )
    return (
        result
        if result["query"]
        and result["query"].casefold() not in {"my", "the", "all", "all my", "all the"}
        else None
    )


@dataclass(frozen=True)
class SessionState:
    selection: CommandContext | None
    last_control_target: CommandContext | None
    echo: bool
    phase: Literal["idle", "processing", "closed"]
    generation: int = 0

    @property
    def target_label(self) -> str:
        if self.last_control_target is not None:
            return f"last {self.last_control_target.scope} {self.last_control_target.tmcc_id}"
        if self.selection is not None:
            return f"{self.selection.scope} {self.selection.tmcc_id}"
        return "no selection"


@dataclass(frozen=True)
class SessionResponse:
    kind: Literal["result", "selection", "roster", "echo", "help", "quit", "error"]
    text: str = ""
    error: bool = False
    result: InterpretationResult | None = None

    @property
    def exit_code(self) -> int:
        return 1 if self.error else 0


@dataclass(frozen=True)
class SessionEvent:
    kind: Literal["state", "selection", "response", "timing", "cancelled"]
    state: SessionState | None = None
    response: SessionResponse | None = None
    origin: str | None = None
    phase: str | None = None
    seconds: float | None = None


class SessionController:
    """Own UI session state; borrow an interpreter, providers and runtime.

    All methods run on one asyncio worker loop. UI adapters marshal events to
    their UI thread. Selection changes cancel active and invalidate queued work;
    cancellation cannot roll back an already submitted command. This class never
    reads stdin, prints, opens a microphone, creates a provider or owns PyTrain.
    """

    def __init__(
        self,
        interpreter: CommandInterpreter,
        *,
        selection: CommandContext | None = None,
        demo: bool = False,
        echo: bool = False,
        set_echo: Callable[[bool], Awaitable[bool]] | None = None,
        request_selection: Callable[[CommandContext], Awaitable[CommandContext]] | None = None,
        request_layout_selection: Callable[[str, int], Awaitable[None]] | None = None,
        request_roster_search: Callable[[str, str], Awaitable[None]] | None = None,
        request_roster_activity: Callable[[str, str], Awaitable[None]] | None = None,
        on_event: Callable[[SessionEvent], None] | None = None,
        follow_control_target: bool = False,
    ):
        if selection is not None and not isinstance(selection, CommandContext):
            raise ValueError("Selection must be an engine/train CommandContext.")
        self.interpreter = interpreter
        self._selection = selection
        self._selection_failed = False
        self._pending_coupler = None
        self._clarification = None
        self.demo, self._echo = demo, echo
        self._set_echo = set_echo
        self._request_layout_selection = request_layout_selection
        self._request_selection = request_selection
        self._request_roster_search = request_roster_search
        self._request_roster_activity = request_roster_activity
        self._on_event = on_event
        self._follow_control_target = follow_control_target
        self._original_approve = None
        self._approval_wrapper = None
        if follow_control_target and request_selection is None:
            raise ValueError("Following control targets requires a display-selection handler.")
        if request_selection is not None:
            self._original_approve = interpreter.approve
            self._approval_wrapper = self._approve_focused_target
            interpreter.approve = self._approval_wrapper
        self._phase = "idle"
        self._closed = False
        self._generation = 0
        self._changes = 0
        self._lock = asyncio.Lock()
        self._active: asyncio.Task | None = None
        if selection is not None:
            self.interpreter.clear_reference()

    @property
    def state(self) -> SessionState:
        return SessionState(
            self._selection,
            self.interpreter.last_control_target,
            self._echo,
            self._phase,
            self._generation,
        )

    def _emit(self, event: SessionEvent) -> None:
        if self._on_event is not None:
            try:
                self._on_event(deepcopy(event))
            except Exception as exc:
                log.warning("Session event observer failed (%s).", type(exc).__name__)

    def _commit_selection(self, context, *, clear_all=False, origin="application"):
        self._clarification = None
        self._pending_coupler = None
        self._generation += 1
        self._selection = context
        if context is not None:
            self._selection_failed = False
        if clear_all:
            self.interpreter.clear_context()
        else:
            self.interpreter.clear_reference()
        self._emit(SessionEvent("selection", state=self.state, origin=origin))

    async def _approve_focused_target(self, invocation):
        if self._original_approve is None:
            return False
        if (
            self._selection_failed
            and invocation.name not in GLOBAL_TOOLS
            and invocation.name not in LAYOUT_TOOLS
        ):
            return False
        if self._follow_control_target and invocation.arguments.get("scope") in ("engine", "train"):
            context = CommandContext(invocation.arguments["scope"], invocation.arguments["tmcc_id"])
            if context != self._selection:
                try:
                    await self._requested_selection(context)
                except (AIError, ValueError) as exc:
                    self._selection_failed = True
                    self.interpreter.clear_reference()
                    self._emit(
                        SessionEvent("response", response=SessionResponse("error", str(exc), True))
                    )
                    return False
        layout_scope = LAYOUT_TOOLS.get(invocation.name)
        if (
            self._follow_control_target
            and layout_scope in ("switch", "route", "accessory")
            and self._request_layout_selection is not None
        ):
            try:
                address = invocation.arguments["tmcc_id"]
                await self._request_layout_selection(layout_scope, address)
                self._commit_selection(None, origin="command")
                self.interpreter.adopt_layout_selection(layout_scope, address)
            except Exception as exc:
                self._emit(
                    SessionEvent("response", response=SessionResponse("error", str(exc), True))
                )
                return False
        return await self._original_approve(invocation)

    async def _cancel_active(self):
        task = self._active
        if task is None or task.done():
            return
        if task is asyncio.current_task():
            raise RuntimeError(
                "A session callback must not select or close its own active request."
            )
        if not task.cancelling():
            task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            log.warning("Session cancellation cleanup failed (%s).", type(exc).__name__)

    async def cancel(self):
        """Invalidate queued work and cooperatively cancel the active request."""
        self._clarification = None
        self._pending_coupler = None
        self._changes += 1
        self._generation += 1
        try:
            await self._cancel_active()
            self.interpreter.clear_reference()
            self._emit(SessionEvent("state", state=self.state))
        finally:
            self._changes -= 1

    async def _change_selection(self, context, *, clear_all=False, origin="application"):
        if self._closed:
            raise RuntimeError("Session is closed.")
        if context is not None and not isinstance(context, CommandContext):
            raise ValueError("Selection must be an engine/train CommandContext.")
        self._changes += 1
        self._generation += 1
        ticket = self._generation
        try:
            await self._cancel_active()
            async with self._lock:
                if ticket != self._generation or self._closed:
                    return False
                self._commit_selection(context, clear_all=clear_all, origin=origin)
                return True
        finally:
            self._changes -= 1

    async def select(self, context: CommandContext | None, *, origin="application") -> bool:
        """Adopt a host GUI selection; never call the selection-request hook."""
        return await self._change_selection(context, origin=origin)

    async def select_layout(self, scope, address, *, origin="gui"):
        """Adopt a host layout selection without changing any operating component."""
        if scope not in ("switch", "route", "accessory"):
            raise ValueError("Choose switch, route, or accessory scope.")
        if address is not None and (type(address) is not int or not 1 <= address <= 99):
            raise ValueError("Layout component IDs must be between 1 and 99.")
        if await self._change_selection(None, origin=origin):
            self.interpreter.adopt_layout_selection(scope, address)
            return True
        return False

    async def clear(self):
        return await self._change_selection(None, clear_all=True)

    async def close(self):
        if self._closed:
            return
        self._closed = True
        await self.cancel()
        self.interpreter.clear_context()
        if (
            self._approval_wrapper is not None
            and self.interpreter.approve is self._approval_wrapper
        ):
            self.interpreter.approve = self._original_approve
        self._phase = "closed"
        self._emit(SessionEvent("state", state=self.state))

    async def submit(
        self, command: str, *, navigation: bool = True, expected_generation: int | None = None
    ) -> SessionResponse:
        """Process completed text; input adapters retain recording/transcription."""
        if self._closed:
            raise RuntimeError("Session is closed.")
        if expected_generation is not None and type(expected_generation) is not int:
            raise ValueError("expected_generation must be an integer.")
        if self._changes or (
            expected_generation is not None and expected_generation != self._generation
        ):
            raise asyncio.CancelledError
        ticket = self._generation
        async with self._lock:
            if ticket != self._generation or self._closed or self._changes:
                raise asyncio.CancelledError
            self._phase = "processing"
            task = self._active = asyncio.create_task(self._handle(command, navigation))
            self._emit(SessionEvent("state", state=self.state))
            try:
                response = await task
                self._emit(SessionEvent("response", response=response))
                return response
            except asyncio.CancelledError:
                self._emit(SessionEvent("cancelled", state=self.state))
                raise
            finally:
                self._active = None
                self._phase = "closed" if self._closed else "idle"
                self._emit(SessionEvent("state", state=self.state))

    async def _requested_selection(self, context):
        if self._request_selection is not None:
            try:
                committed = await self._request_selection(context)
            except AIError:
                raise
            except Exception:
                raise AIError("Could not change the displayed engine/train selection.") from None
            if committed != context:
                raise AIError("The displayed selection did not match the requested engine/train.")
        self._commit_selection(context, origin="command")

    async def _offer_roster_search(self, scope, query):
        match = await self.interpreter.resolve_roster_match(query=query, scope=scope)
        await self._request_roster_search(scope, match.query if match else query)

    async def _handle(self, command, navigation):
        if not isinstance(command, str) or not command.strip() or len(command) > 4000:
            return SessionResponse("error", "Enter a command of 1–4000 characters.", True)
        text = command.strip()
        # Local speech can prefix a single utterance with a list marker. Keep
        # negations, numeric signs and multi-line/list output unchanged.
        if "\n" not in text and "\r" not in text:
            text = re.sub(r"^-[ \t]*(?=[A-Za-z])", "", text, count=1)
            # The recognizer can separate command words with commas. Preserve
            # commas between digits, including numeric/grouping punctuation.
            text = re.sub(
                r"(?<=[A-Za-z0-9]),(?=[ \t]+[A-Za-z])|"
                r"(?<=[A-Za-z]),(?=[ \t]+[0-9])",
                "",
                text,
            )
            if not navigation:
                # Recover a show/joe homophone only for complete display requests.
                # The voice adapter retains the original recognized transcript.
                display = re.sub(
                    r"^joe(?=\s+(?:me\s+)?(?:my|the)\s+)",
                    "Show",
                    text,
                    count=1,
                    flags=re.IGNORECASE,
                )
                if display != text and roster_search_request(display) is not None:
                    text = display
        suspected_display = None
        if not navigation:
            # A second ASR error can replace the possessive in the known show/joe
            # prefix. Do not rewrite arbitrary input: require a live roster below.
            recovered = re.sub(
                r"^(?:joe\s+(?:my|mike)|show\s+mike|(?:show|joe|go)(?:my|mai))\s+",
                "Show my ",
                text,
                count=1,
                flags=re.IGNORECASE,
            )
            if recovered != text and (
                re.match(r"^joe\s+my\b", text, re.IGNORECASE) is None
                or roster_search_request(recovered, allow_name_conjunction=True) is not None
            ):
                suspected_display = recovered
        clarification = self._clarification
        self._clarification = None
        clarification_context = (
            clarification[0]
            if clarification is not None and monotonic() <= clarification[1]
            else None
        )
        if clarification is not None and clarification_context is None:
            self.interpreter.clear_reference()
        pending = self._pending_coupler
        self._pending_coupler = None
        completed = pending.complete(text) if pending is not None else None
        if completed is not None:
            text = completed
        elif coupler_side(text) is not None:
            return SessionResponse(
                "error", "No active coupler clarification. Repeat the full coupler request.", True
            )
        try:
            request = pending_coupler(text, self._selection or self.interpreter.last_control_target)
        except (AIError, ValueError) as exc:
            return SessionResponse("error", str(exc), True)
        if request is not None:
            self._pending_coupler = request
            return SessionResponse(
                "help", f"Which coupler on {request.owner}: front or rear (back)?"
            )
        command = text
        alexa = alexa_navigation(text)
        if alexa is not None:
            kind, message = alexa
            if kind == "quit" and not navigation:
                return SessionResponse("help", "Voice request finished. The controller stays open.")
            return SessionResponse(
                kind, message or (SESSION_HELP if kind == "help" else ""), kind == "error"
            )
        if navigation and text.casefold() in {"/quit", "quit", "q"}:
            return SessionResponse("quit")
        if navigation and text == "/help":
            return SessionResponse("help", SESSION_HELP)
        activity = roster_activity_request(command)
        if activity is not None and self._request_roster_activity is not None:
            try:
                await self._request_roster_activity(activity["scope"], activity["activity"])
            except asyncio.CancelledError:
                raise
            except Exception:
                return SessionResponse(
                    "error",
                    "Could not open the activity-filtered roster. Selection did not change.",
                    True,
                )
            return SessionResponse(
                "roster", f"Showing {activity['activity']} {activity['scope']}s in the roster."
            )
        if activity is not None and self._request_roster_search is not None:
            return SessionResponse(
                "error", "This host does not support activity-filtered rosters.", True
            )
        browse_match = None
        prefix_recovered = False
        browse = roster_search_request(command)
        if browse is not None and self._request_roster_search is not None:
            try:
                browse_match = await self.interpreter.resolve_roster_match(**browse)
            except AIError:
                return SessionResponse(
                    "error", "Could not look up the roster. Selection did not change.", True
                )
            if browse_match is not None:
                browse["query"] = browse_match.query
        if browse is None and self._request_roster_search is not None:
            shorthand = roster_search_request(
                command, allow_shorthand=True, allow_name_conjunction=True
            )
            if shorthand is not None:
                try:
                    explicit_scope = re.search(
                        r"\b(?:engines?|locomotives?|trains?|equipment)\b", command, re.IGNORECASE
                    )
                    scopes = (shorthand["scope"],) if explicit_scope else ("engine", "train")
                    for scope in scopes:
                        browse_match = await self.interpreter.resolve_roster_match(
                            query=shorthand["query"],
                            scope=scope,
                            allow_spelling=not bool(
                                re.search(r"\band\b", shorthand["query"], re.IGNORECASE)
                            ),
                        )
                        if browse_match is not None:
                            browse = {"scope": scope, "query": browse_match.query}
                            break
                except AIError:
                    return SessionResponse(
                        "error", "Could not look up the roster. Selection did not change.", True
                    )
        if (
            (browse is None or browse_match is None)
            and suspected_display is not None
            and self._request_roster_search is not None
        ):
            candidate = roster_search_request(
                suspected_display, allow_shorthand=True, allow_name_conjunction=True
            )
            if candidate is not None:
                try:
                    for scope in (
                        (candidate["scope"],)
                        if re.search(
                            r"\b(?:engines?|locomotives?|trains?|equipment)\b",
                            suspected_display,
                            re.IGNORECASE,
                        )
                        else ("engine", "train")
                    ):
                        match = await self.interpreter.resolve_roster_match(
                            **dict(candidate, scope=scope)
                        )
                        if match is not None:
                            prefix_recovered = True
                            browse, browse_match = (
                                dict(candidate, scope=scope, query=match.query),
                                match,
                            )
                            break
                except AIError:
                    return SessionResponse(
                        "error", "Could not look up the roster. Selection did not change.", True
                    )
        if browse is not None and self._request_roster_search is not None:
            scope, query = browse["scope"], browse["query"]
            uncertain = prefix_recovered or bool(browse_match and browse_match.suggested)
            if uncertain:
                self._selection_failed = True
                self.interpreter.clear_reference()
            show = re.match(
                r"\s*(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?show\b",
                command,
                re.IGNORECASE,
            )
            if (
                show
                and not uncertain
                and self._request_selection is not None
                and browse_match is not None
                and browse_match.selection is not None
            ):
                context = browse_match.selection
                try:
                    await self._requested_selection(context)
                except AIError as exc:
                    self._selection_failed = True
                    self.interpreter.clear_reference()
                    return SessionResponse("error", str(exc) + " Selection did not change.", True)
                return SessionResponse("selection", f"Selected {context.scope} {context.tmcc_id}.")
            try:
                await self._request_roster_search(scope, query)
            except Exception:
                log.warning("Could not open the host roster search.")
                return SessionResponse(
                    "error", "Could not open the roster. Selection did not change.", True
                )
            message = (
                f"Possible roster match: {query}."
                if uncertain
                else f"Showing the {scope} roster for {query}."
            )
            return SessionResponse("roster", message + " Choose a row to select an engine/train.")

        selection = None
        try:
            selection = selection_request(command)
            if selection is not None:
                context = await self.interpreter.resolve_selection(**selection)
                await self._requested_selection(context)
        except (AIError, ValueError) as exc:
            self._selection_failed = True
            if isinstance(exc, UnresolvedSelection) and self._request_roster_search is not None:
                try:
                    await self._offer_roster_search(exc.scope, exc.query)
                except Exception:
                    log.warning("Could not open the host roster search.")
            if self._request_selection is None:
                self._commit_selection(None, origin="command")
            else:
                self.interpreter.clear_reference()
            return SessionResponse(
                "error",
                str(exc) + " Selection did not change. Select an engine/train again "
                "before issuing controls.",
                True,
            )
        if selection is not None:
            return SessionResponse("selection", f"Selected {context.scope} {context.tmcc_id}.")
        echo = echo_request(command)
        echo_slash = text.casefold().partition(" ")[0] in {"/echo", "/echooff", "/noecho"}
        if echo is not None or echo_slash:
            if echo is None:
                return SessionResponse("error", "Use /echo [on|off].", True)
            if self.demo:
                return SessionResponse(
                    "error", "PyTrain command echo is unavailable in demo mode; use -trace.", True
                )
            if self._set_echo is None:
                return SessionResponse(
                    "error", "Command echo is unavailable in this console connection.", True
                )
            try:
                actual = await self._set_echo(echo)
                if actual is not echo:
                    raise AIError("PyTrain did not confirm the command echo setting.")
            except Exception:
                return SessionResponse(
                    "error",
                    "Could not change command echo. Check or restart the native MCP connection.",
                    True,
                )
            self._echo = actual
            self._emit(SessionEvent("state", state=self.state))
            return SessionResponse(
                "echo", f"PyTrain command echo {'enabled' if actual else 'disabled'}."
            )
        if navigation and text.startswith("/"):
            try:
                context = parse_selection(text)
                if text == "/clear":
                    self._commit_selection(None, clear_all=True, origin="command")
                else:
                    await self._requested_selection(context)
            except (AIError, ValueError) as exc:
                self._selection_failed = True
                self.interpreter.clear_reference()
                return SessionResponse("error", str(exc), True)
            return SessionResponse("selection")
        if re.fullmatch(
            r"(?:please )?(?:do (?:it|that)(?: again)?|"
            r"repeat(?: (?:it|that|the last command))?)[.!?]*",
            text.casefold(),
        ):
            return SessionResponse(
                "error",
                "Specify the action to perform; a previous command is not repeated.",
                True,
            )
        if self._selection_failed and self.interpreter.write:
            try:
                bare_lifecycle = re.fullmatch(
                    r"(?:please )?(?:start(?:[ -]up)?|startup|fire up|shut down|shutdown)[.!?]*",
                    command.casefold(),
                )
                plan = None if bare_lifecycle else local_control(command, None)
            except (AIError, ValueError):
                # Incomplete/pronoun requests retain the ordinary blocked-result flow.
                plan = None
            try:
                first = getattr(plan, "plans", [plan])[0] if plan is not None else None
                resolution = getattr(first, "resolution", None)
                if resolution is not None and resolution.get("scope") in ("engine", "train"):
                    context = await self.interpreter.resolve_selection(**resolution)
                    await self._requested_selection(context)
            except (AIError, ValueError) as exc:
                self._selection_failed = True
                self.interpreter.clear_reference()
                if isinstance(exc, UnresolvedSelection) and self._request_roster_search is not None:
                    try:
                        await self._offer_roster_search(exc.scope, exc.query)
                    except Exception:
                        log.warning("Could not open the host roster search.")
                return SessionResponse(
                    "error",
                    str(exc) + " Select an engine/train successfully before issuing controls.",
                    True,
                )
        started = time.perf_counter()
        try:
            result = await self.interpreter.execute(
                command, context=clarification_context or self._selection
            )
        except (AIError, ValueError) as exc:
            return SessionResponse("error", str(exc), True)
        finally:
            self._emit(
                SessionEvent(
                    "timing",
                    phase="interpretation/control including approval",
                    seconds=time.perf_counter() - started,
                )
            )
        for phase, seconds in result.timings:
            self._emit(SessionEvent("timing", phase=phase, seconds=seconds))
        claims_selection = re.match(
            r"^(?:(?:i(?: have|['’]ve)?|we(?: have|['’]ve)?)\s+)?"
            r"(?:successfully\s+)?(?:selected|chosen|now showing|displaying)\b",
            result.text.strip().lstrip("*_# \t"),
            re.IGNORECASE,
        )
        if (
            result.status == "completed"
            and not result.local_control
            and claims_selection
            and all(event.invocation.read_only for event in result.executions)
        ):
            resolved = {
                (row.get("scope"), row.get("tmcc_id"))
                for event in result.executions
                if event.invocation.name == "resolve_engine"
                for row in [
                    event.output.get("selected") if isinstance(event.output, dict) else None
                ]
                if isinstance(row, dict)
            }
            current = (self._selection.scope, self._selection.tmcc_id) if self._selection else None
            if current is None or resolved != {current}:
                self._selection_failed = True
                self.interpreter.clear_reference()
                if self._request_selection is None:
                    self._commit_selection(None, origin="command")
                return SessionResponse(
                    "error",
                    "The engine was resolved, but the displayed selection did not change. "
                    "Use 'Select engine ID' or choose from the roster before issuing controls.",
                    True,
                )
        if (
            self._selection_failed
            and result.status == "blocked"
            and any(
                event.status == "blocked"
                and not event.invocation.read_only
                and event.invocation.name not in GLOBAL_TOOLS
                and event.invocation.name not in LAYOUT_TOOLS
                for event in result.executions
            )
        ):
            return SessionResponse(
                "result",
                "The previous selection failed. Select an engine/train successfully "
                "before issuing controls; the previous target cannot be used.",
                True,
                result,
            )
        if (
            result.status == "completed"
            and "?" in result.text
            and all(event.invocation.read_only for event in result.executions)
        ):
            targets = {
                (row.get("scope"), row.get("tmcc_id"))
                for event in result.executions
                if event.invocation.name == "resolve_engine" and isinstance(event.output, dict)
                for row in [event.output.get("selected")]
                if isinstance(row, dict) and row.get("scope") in ("engine", "train")
            }
            target = (
                CommandContext(*next(iter(targets)))
                if len(targets) == 1
                else (clarification_context or self._selection if not targets else None)
            )
            if target is not None:
                self._clarification = (target, monotonic() + 120.0)
                self.interpreter.bind_clarification(target)
        return SessionResponse("result", result=result, error=result.status != "completed")
