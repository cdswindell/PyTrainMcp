# Shared command sessions

`pytrain_mcp.session.SessionController` is the UI-independent entry point for
completed command text. Both terminal consoles now use it. A GUI can use the same
controller without terminal input, output, microphone access or Qt imports.

The host constructs and owns the MCP client, model/transcription providers and
PyTrain runtime. The controller borrows its `CommandInterpreter`; closing the
controller cancels its pending work and clears its context, without closing the
client or shutting down PyTrain. Use one interpreter per controller, on one
asyncio loop. Keep blocking work off the GUI thread.

## API and events

```python
from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.session import SessionController


async def run_session(client, provider, publish):
    interpreter = CommandInterpreter(client, provider, fast_controls=True)
    session = SessionController(interpreter, on_event=publish)
    try:
        await session.select(CommandContext("engine", 737), origin="application")
        response = await session.submit("Which engine is selected?")
        return response
    finally:
        await session.close()
```

This example is read-only. Enabling writes requires both server/interpreter write
permission and an explicit asynchronous approval callback. Creating a controller
does not authorize controls. `ControlApprovalPolicy` in `ai.approval` shares the
terminal policy with other UIs: fresh backend speed preview allows speed
reductions without a prompt, while increases or unknown positive speed changes
require approval. A required confirmation without a UI callback is denied.
`confirm_all=True` retains strict confirmation. The terminal adapter still
requires a TTY for live approval and keeps its existing prompts.

`MCPServices(client).preview_speed` supplies the read-only speed comparison.
Attached servers now expose `preview_engine_speed` for the host policy, outside
the model tool allowlist. Echo is still host-owned on borrowed runtimes; the
attached server does not expose `set_command_echo`.

`submit()` returns `SessionResponse`: a result containing the existing
`InterpretationResult`, a selection/echo/help/quit response, or an error. Console
rendering remains in `chat.py`. Events report state, selection, response,
cancellation and timing. The observer runs synchronously on the worker loop;
marshal to a GUI using queued signals. Events are copied before delivery and
observer exceptions are isolated. Do not call `select()` or `close()` recursively
from an active request's callback; schedule host-driven changes independently.

State includes explicit selection, last verified control target, echo state,
phase and generation. Slash commands, natural selection, echo, bounded query
history, startup receipts and fast/model dispatch retain their terminal behavior.
`navigation=False` preserves one-shot console semantics. `/clear` clears all
history/targets; GUI selection updates clear the implicit last target while
retaining bounded query history and startup receipts.

A single leading `- ` list marker on a one-line utterance is ignored before
selection and fast/model routing. Some local transcriptions add this formatting.
The voice adapter still displays the original transcript. Negations are retained;
numeric signs, doubled markers and multi-line lists are not unwrapped. This does
not change target verification or permit a partial compound request to run.

## Selection, cancellation and recorded input

`select(context, origin="gui")` adopts an external selection without requesting
a display change. `None` clears implicit engine/train focus, including when the
GUI switches to another component scope. Selection changes cancel active work,
invalidate queued requests and wait for cooperative cleanup before adopting the
latest target. `cancel()` invalidates pending work without changing explicit
selection. An already submitted native command cannot be recalled; uncertain
writes must not be retried automatically. Native timeout/cancellation can
invalidate an attachment; manual PyCab controls remain independent.

A recording adapter should capture `session.state.generation` when recording
starts. After obtaining the final transcript, pass it to
`submit(text, expected_generation=captured_generation)`. A selection/cancellation
change causes `CancelledError` rather than sending that old recording to a new
engine. Never execute partial transcripts. The controller does not record or
transcribe audio; the standalone voice adapter retains its existing input loop.

A host can supply `request_selection(context)` to change its display. It must
return the committed matching `CommandContext`, or raise on refusal. The
controller only adopts a requested target after this completes. With
`follow_control_target=True`, validated named engine/train controls also request
display selection before approval/submission. Refused display changes block the
control. This option does not add authorization; the original approval callback
still runs. It is opt-in, preserving terminal behavior, and requires a display
handler. `close()` restores the original interpreter approval callback.

In a display-backed session, a failed selection leaves the displayed engine
unchanged but blocks subsequent engine/train controls until a successful voice or
GUI selection. This prevents a follow-up such as "Start up" from using the old
engine after a misrecognized name. Global HALT and explicit stop-all/shutdown-all
remain available. The bridge recognizes its own committed display notification
even when the GUI commits before the request call returns.

See [Steam Deck integration](steam-deck-integration.md) for the actual PyCab
selection APIs, optional credential gate and Flatpak packaging plan.

## Verification

Offline tests cover terminal compatibility, explicit write authorization,
selection changes during approval, queued work, rapid selection changes during
cancellation cleanup, stale transcripts, observer isolation, host-selection
refusal and borrowed-client/runtime lifetime. Bridge tests cover GUI-thread
notifications and the public PyCab monitor contract without starting a GUI.
Real microphone, Qt rendering and Deck suspend/resume testing remain separate.

## Layout target references

When target memory is enabled, the interpreter retains at most one switch, route,
and accessory reference independently of engine/train focus. Successful exact
state lookups and acknowledged control submissions can establish a reference.
A list or a query about several components does not choose one. Examples:

- `Throw switch 12 out`, then `throw thru`.
- `Activate route 2`, then `fire route again`.
- `Aux1 on accessory 3`, then `aux2 off`.

Manual GUI selections also supply the scope and ID. The reference supplies only
a target: each request must state a supported action, obtain current identity,
pass schema/authorization checks, and recheck identity after approval. Missing, failed, or uncertain targets require a new explicit choice. Nothing
is automatically retried. `/clear` forgets these references; ordinary engine
focus changes retain the independent per-scope layout references. Ambiguous
phrases such as `do it again` do not repeat a previous action.

Word-separating commas on a single-line utterance are ignored for routing, while
numeric commas and multi-line lists are preserved. The original Heard transcript
remains visible. This handles `- Throw, switch, 12, through.` without converting
misrecognized words into commands.

## Roster searches and engine/train selection

An optional `request_roster_search(scope, query)` host callback opens a filtered
roster when multiple engine/train candidates match or a completed name lookup
finds no match. For a no-match result, the recognized name is put in the search
box unchanged so the operator can edit it; it is not guessed or corrected.
Ambiguous responses list bounded candidate IDs, names and road numbers. It keeps the old target until the operator
chooses a result; normal host selection notifications adopt that choice. A host
without this optional capability still receives the candidate text. Resolving an
engine is distinct from selecting it; model responses that claim an uncommitted
selection are rejected rather than used as a new control target.

In a display-backed session, `Show my Pacific engines`, `Show my Biden engine`,
and equivalent named/model requests resolve against the current roster without a model call. With both GUI
callbacks available, **show** displays a single uniquely resolved engine/train
using the normal acknowledged selection flow. Multiple matches open the roster
with the canonical query in its search box; the operator chooses a row. Equipment
category words and their plurals are removed from the query, and explicit train
requests stay in train scope. A grammatical plural fallback is resolved again
using its canonical query before selecting anything.

`List` and `Find` retain roster browsing even for a single match. Browsing keeps
the current control target and failed-selection guard; a successful unique Show
is a real selection and clears that guard. Lookup never narrows several live
matches using previously started engines. Hosts without GUI selection support
retain roster browsing, and hosts without roster callbacks retain model queries.
No display or roster request sends a physical layout command.

Lookup transport errors, explicit-ID errors and refused display selections do not
become no-match name searches. A failed search callback does not choose a fallback
engine. Global stop controls and the existing selection/identity checks remain
unchanged.

For switches, routes, accessories, engines and trains, reported `is_known`
describes operating state, not whether the exact state-store entry exists.
Fresh scope/ID existence is the target check; an unknown operating state or a
name/road-number edit does not invalidate that numeric target. Missing/deleted
entries and mismatched scope/ID replies are rejected. Names must still resolve
uniquely before selecting a numeric target. Startup-memory name/BT correlations
still use fresh metadata rather than guessing identities. Native snapshots retain reported protocol metadata and configured limits even
when operating state is unknown; unknown motion and operating values remain null. Unsupported protocols, command ranges, permissions,
cancellation and delivery receipts retain their existing checks.

## Missing names and IDs in lifecycle requests

The interpreter checks incomplete explicit engine/train lifecycle targets before
tool discovery or model requests. “Shut down engine immediately silently” must
ask for a target, even when the GUI has engine 737 selected. Selected references
such as “shut her down” remain valid. This guard applies with local fast controls
enabled or disabled and checks compound clauses before any control executes.
It is not an acoustic confidence check and cannot repair or detect a different
valid number produced by transcription.


Named selection and roster searches remove equipment category words (`engine`,
`train`, `locomotive`, and their plurals) from the search text. For example,
“Select my Biden engine” searches for “Biden”; “Select my Pacific engines” searches
for “Pacific”. Train category words retain train scope. Explicit numbered
selections keep their TMCC ID semantics, and failed selections continue to block
controls against an older target.


## Guarded voice display recovery

For voice requests, a complete `Joe my <name> engines` (or train/locomotive)
utterance can recover the show/joe homophone as `Show`. Negated, conditional,
compound, multiline, and incomplete requests are not repaired. The GUI's Heard
line retains the original transcript.

If an engine display query ending in `switch` finds no candidates, the display
lookup can try `switcher`. It requires matching live rows with switcher evidence
in their reported name, engine type, or class. Existing literal matches take
priority; unknown types are not inferred from model names. The usual unique
selection or multiple-match roster flow then applies. This recovery belongs to
display lookup; engine control resolution and physical switch commands retain
their existing matching rules. Transport errors remain errors, never empty rosters
or a reason to try a different identity.
