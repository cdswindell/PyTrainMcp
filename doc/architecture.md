# Architecture

PyTrainMcp is a local MCP server over an independent native PyTrain client,
explicit direct-Base runtime, or the runtime of an embedding application. It does not use PyTrainApi, a shell-command
bridge, or a second encoding grammar. PyTrain owns protocol encoding, transport,
ramp scheduling, sequence timing, state synchronization and native shutdown.

## Catalog and typed commands

The pure static catalog joins semantic command IDs with parser provenance,
aliases/defaults/ranges, native enum family/member, protocols/scopes, timing,
read/query classification and coverage. The original focused manifest and the
sound/effects manifests are validated against installed native definitions.
CLI intervals may be narrower than native ones (BLEND_DIRECT 0–7 vs0–15); the
shared dispatcher enforces the CLI interval and checks it fits the native range.

The catalog includes focused operating actions and the expanded D–G entries. Three AUX3 choices are explicitly unsupported; two entries
are native information/status queries. These are command entries, not MCP tool
counts. Generic servers expose 39 tools: 15 read/query and 24 opt-in controls.
The language interpreter allowlists 15 reads and 21 controls, including native
RESET and explicit engine stop/shutdown broadcasts. Attached servers add a
read-only speed-preview helper; standalone native servers also add a local echo
diagnostic tool. These helpers are outside the language tool allowlists.
`list_capabilities` supports family filtering and compact summary; family tools
use literal command choices from the manifest and reject cross-family actions.

No PyTrain import is needed to import manifests, serve demo tools, validate
catalog actions, or resolve identities. Native enum metadata is loaded lazily.
The facade validates existing exact scope/address and protocol before building
a request through CommandReq, multibyte definitions, or a canonical sequence.

## Native lifecycle and execution

A dedicated MCP subprocess owns one native runtime. The lifespan initializes
inside SDK stdout diversion and keeps protocol stdout separate from diagnostics.
PyTrain starts headless/API mode with synchronization and self-update suppression;
exactly one server/discovery/direct-Base mode is selected. Startup/read/shutdown
deadlines and serialized access prevent overlapping abandoned operations.
Read snapshots exclude deleted/replaced/alias states; unavailable scope data is
not an empty roster. Unknown measurements stay unknown.

Write access is disabled unless `--write` is present. Registered read-only
GET_INFO/GET_STATUS requests remain query operations and can be submitted without
write access. A submitted native query can receive its response asynchronously;
submission is not a returned device reading. Other actuator commands remain
gated. Native sends occur once without automatic retries; ambiguous delivery
errors never claim physical success.

Numeric/named speed changes use PyTrain's live momentum-aware ramp. Immediate
or absolute mode uses SET_SPEED_RPM and cancels existing ramps. Optional Legacy
`dialogue=true` uses RAMP_SPEED_DIALOG_SEQ; it rejects immediate mode or unknown
state rather than silently falling back. Dialogue-only announcements remain
separate from physical lifecycle/throttle commands.

Timing fields map to upstream request.send. Native command intervals and fixed
sequence schedules remain authoritative. Fixed tone/crossing/ramp sequences do
not accept arbitrary timing overrides. MCP does not introduce another scheduler.

## Embedding in a host application

`NativeBackend.attach(runtime, write=False, startup_timeout=30, read_timeout=5)`
is a non-owning backend for an already constructed PyTrain client or server.
The caller may use it as an async context manager or call `start()` and
`aclose()` explicitly. `create_attached_server(runtime, ...)` registers the
same MCP tools and manages attachment through the SDK lifespan. Use an
in-memory `mcp.Client` for same-process callers. No stdio diversion,
environment changes, client registration, startup arguments or native
shutdown are performed by the attachment.

The backend checks that the object is the current PyTrain singleton, the
runtime's command buffer is the existing native buffer, and the runtime
has a state store and is not shutting down. PyTrain 2.17.12 has no public
normal-shutdown-in-progress property, so the backend also checks the existing
`_shutdown_started` lifecycle flag. Sync is required before reporting state
or sending commands; resync temporarily blocks operations. Commands use the
same native request builder and dispatch path as the standalone server.

The host must keep its PyTrain instance alive until all MCP operations have
finished and the attachment has closed. Native calls run on a background
daemon thread; a timeout or cancellation cannot interrupt work already inside
PyTrain. A timed-out/cancelled operation invalidates that attachment; commands
already submitted may still execute under PyTrain's normal timing and ramp
rules. Do not automatically retry uncertain writes or tear down/recreate the
host runtime while a native call is in progress. Closing the MCP attachment
does not cancel native ramps, delayed commands, or other host operations.
An attachment is single-use and its async operations belong to one event
loop; create a new backend for a new session. For GUI hosts, keep the MCP
client on a worker event loop rather than blocking the GUI event loop.

External MCP hosts in another process still use the dedicated stdio server's
`--server`/discovery modes; they cannot directly attach to an in-process
Python object. The manual GUI controls need not route through MCP.

## Identity and simulation

Engine/train snapshots include normalized Bluetooth IDs and explicit identity
status. Exact requested TMCC addresses take precedence; matching road names or
numbers do not prove one locomotive. Consistent BT evidence can correlate 2D/4D
records, while conflicting metadata/multiple 4D candidates remain ambiguous.
A Bluetooth ID is not a TMCC address or globally guaranteed unique hardware ID.

Demo uses catalog validation and deterministic event/state records with no
native dependency or hardware connection. Timed requests are recorded, not
executed by real-time timers; delayed effects are not immediately applied.
Simulated control selections do not pretend to confirm physical movement,
light output, sound, doors, couplers, or asynchronous device responses.

## Natural-language client

`pytrain_mcp.ai` is a provider-neutral MCP client-side layer, separate from
command translation and native runtime ownership. CommandInterpreter discovers
typed tool schemas from an already connected MCP Client, filters them against
the supported layout tool names and annotations, and requests function calls
from a ModelProvider. The OpenAI Responses adapter uses non-strict function
schemas to preserve MCP optional fields/defaults; the interpreter validates
arguments locally against their JSON schemas, and the MCP/native backend
retains its own validation and submission rules.

Write invocation needs explicit write enablement and an asynchronous application
approval function. The console's local policy prompts only for speed increases (or positive speed
changes that cannot be classified). Other available controls run without a
prompt; `-confirm-all` restores confirmation for every live write. The demo can
automatically approve simulated operations. Model sessions and bounded tool
loops are scoped to one utterance, with optional host-supplied engine/train
selection or the separately revalidated last approved target when enabled.
Targets are never inferred from model prose. Failed or ambiguous
identity resolution, rejected or invalid calls, repeated writes or tool errors
stop execution for that utterance. Submitted results and unresolved delivery
are distinct from physical confirmation. No background AI activity is scheduled.

`pytrain-chat` uses the existing stdio launcher for native layouts and an
in-memory demo MCP client. The source console explicitly starts its sibling
`cli/pytrain-mcp.py` with the current Python interpreter, so the subprocess
also imports the checkout rather than an installed version. Installed console
entry points continue to use the module launcher. Without a mode flag it discovers a PyTrain server.
Both launchers share a bounded startup-options parser, including explicit
Base discovery, optional SER2 and native echo/debug. The standalone MCP server,
chat console and voice console all default to client discovery when no connection
mode is specified; Base/server mode remains explicit. Native diagnostics remain
separate from the stdio protocol. Both terminal adapters now use the
[shared session controller](session-controller.md). A PyCab voice adapter can use
the embedded server and this controller, with GUI selection synchronized through
the [public PyCab monitor](steam-deck-integration.md). Provider and microphone concerns
remain separate; no AI dependencies are required to operate the MCP server.
See [Natural-language integration](natural-language.md).

## Extension boundary

Upcoming B/H–O coverage uses typed adapters for remaining driving commands,
route/accessory programming, LCS/PDI, record/configuration, diagnostics,
administration and deployment. A raw CLI subprocess is not the implementation
of these APIs. The roadmap tracks remaining families explicitly. Remote/voice
clients can reuse the interpreter, schemas and dispatch without changing manual controllers.


## Semantic reset/stop and broadcast adapters

Named semantic operations are distinct from scalar enum commands. Full RESET
preserves native dependency generation; RESET_ONLY suppresses generated
dependents but shares wire bytes and can still be decoded as RESET on echo.
Reset, native stop and emergency stop preempt ramp owners through the native
state API. Emergency uses the PyCab-style context dialogue where applicable,
immediate speed zero and a delayed acknowledgement. No dialogue-first sleep
delays the zero-speed command.

Explicit engine-address broadcasts validate protocol and sequencing, bypass
the engine-99 roster lookup, preserve the native shutdown prefixes and preempt
ramp owners. They do not issue TRAIN99 or layout power commands. Attachment
lifecycle checks guard request construction, preemption and send boundaries.
The manual controls remain independent of the AI interpreter.

Consist reads retain the condensed components map and add reported ordered
membership, head address, position/orientation, programmed address/record
number, flags and exact identity evidence. Unknown membership differs from
known empty membership; unresolved/record-mismatched members remain visible.
Upstream D4 decoding may omit unavailable records. These are read-only
descriptions, not creation or programming of trains. See the README for
semantic operation details and limitations.


## Bounded conversational context

The text console enables interpreter-local query history (six exchanges,
12,000 JSON-encoded characters); embedded interpreters remain stateless unless
configured with `history_turns`. Each request creates a new provider session.
History includes only completed query questions and answers, supplied as
untrusted background alongside the current request. It does not include prior
function calls, receipts, reasoning, or approvals. Current facts still require
fresh tool reads. Whole exchanges are evicted to enforce both bounds. Selection
changes, explicit console clearing, control attempts, errors, and cancellation
clear history. Existing schema/identity validation and live approval boundaries
remain in the per-request execution path. History is memory-only and is sent to
the configured AI provider with subsequent requests.


## Remembered control identity

The console separately enables `remember_control_target`; embedded interpreters
default it off. A single target is retained only after a completed request with
approved controls submitted/simulated for one engine/train. It stores scope,
exact address, identity metadata, Bluetooth evidence and train membership rather
than the earlier request, action, or authorization. Fresh bounded MCP reads
revalidate it before interpretation and around every approval. Identity changes,
errors, denial, uncertainty, cancellation, clearing, or selection changes discard
it. Multiple targets/non-engine controls leave no implicit target. A new host
selection clears this memory; a named approved control replaces an older
conversational target. Hosts should call `clear_context()` for explicit
reselection events, including the same address. The prompt visibly labels the
last controlled target. Local checks block engine/train proposals that conflict
with the verified target for a pronoun reference. No prior authorization is
reused. These checks cannot recall a command already submitted or eliminate state changes after the snapshot.

## Standalone native logging

The dedicated native MCP server initializes PyTrain's `LoggingManager` before
constructing the MCP server. MCP and PyTrain then share the root logger and its
single PyTrain console handler, directed to stderr, plus PyTrain's deferred
rotating file log. This avoids duplicate startup messages while protecting the
stdio protocol. Native debug/echo behavior remains under PyTrain's startup
options. Demo mode does not import PyTrain for logging, and attached runtimes
retain their host's logging configuration.


## Runtime command echo

Standalone native servers register one additional session diagnostic tool,
`set_command_echo(enabled: bool)`, independent of layout write permission.
`pytrain-chat` handles `/echo` and equivalent on/off phrases locally and calls
this tool directly; it is not in the AI interpreter's tool allowlists. The
adapter uses the owned runtime's public `echo` property under the normal
lifecycle/read-timeout guards, updating TMCC/PDI listener subscriptions without
sending layout controls or launching another runtime. Generic/attached servers
expose no echo tool unless the host explicitly supplies an `echo_control`
callback; NativeBackend rejects diagnostic mutations on borrowed runtimes.
Demo mode reports echo unavailable. Echo settings do not clear query or control
context, and native output remains on stderr.


## Session startup submissions

An interpreter with control context enabled retains a bounded inventory of 64
approved startup identities, separately from the single current/pronoun target.
Only submitted/simulated startups in completed requests enter the inventory;
approved shutdown removes the matching identity. Corroborated aliases are
collapsed with the existing Bluetooth/metadata correlation rules. This tracks
session submissions, not physical engine running state or other controllers.
A named resolver result can be narrowed locally from the fresh roster candidates
only when one verified session identity matches and its full identity group has
no collision/conflict/address ambiguity. The trace retains original candidates
and marks the local source. The provider receives compact untrusted receipt data;
name resolution, per-call validation, fresh identity checks, target binding and
approval remain mandatory. Focus changes retain the inventory; clearing/restart
and cancellation drop it. Unknown/stale or uncertain affected entries are removed,
and no action is retried from this inventory.


## Standalone voice input

The voice console injects an asynchronous utterance reader into the text console;
it does not implement another command executor. Recorder/Transcriber interfaces
separate bounded microphone capture from OpenAI transcription and interpretation.
The terminal reader uses cancellable Unix descriptor readiness rather than a
blocked executor input thread. Only an explicitly stopped, complete utterance is
uploaded; overflow, timeout, silence and cancellation discard it. PCM/WAV bytes
stay in memory locally. The transcription client and interpreter provider reuse
connections, and both model preflights precede layout startup. Completed text is
shown and enters the same context, schema, identity and approval path. Phase
measurements distinguish capture/transcription from interpretation and approval.
No partial transcript or transcription error is executed. Streaming, TTS and
PyCab/Deck-specific input bindings remain separate follow-up work.


## Console confirmation policy

`ai.approval.requires_confirmation` classifies validated controls locally.
Only speed increases prompt by default. A native read-only
`preview_engine_speed` tool returns fresh current/pending steps and the desired
steps resolved with the same upstream tables and limits used by dispatch.
The console compares against the lower current/pending speed. Unknown positive
changes prompt; zero and stop-hold do not. Preview never sends a command and is
not exposed as a model-selected tool. Embedded hosts keep their own callbacks.
Interactive input, write permission, schemas, identity and reference checks
still apply. `-confirm-all` prompts for every live control.

Explicit select/choose/focus-on requests bypass the language model and invoke
the existing resolver through `CommandInterpreter.resolve_selection`. Only a
unique resolver result becomes console focus. Ambiguity clears focus. The next
control receives this host selection and undergoes the usual identity checks.


## Local control planning and latency

`ai.fast_controls.local_control` parses complete command forms and bounded fully recognized compounds.
Selected-target sessions propose one normal control call. Named-target sessions
first propose `resolve_engine`, consume its selected result, then propose one
control call and format the accepted MCP receipt. Resolution output passes through
normal ambiguity/correlation/session-startup checks, and the selected identity
must match the fresh pre-approval snapshot. Literal name resolution supersedes an
older selection; it does not reinterpret pronouns within roster names. The interpreter runs that call through its
existing validation, limits, reference binding, approval, dispatch and uncertain
receipt paths. Local plans always revalidate identity before/after approval,
including when remembered-target tracking is disabled. Effective context is
computed after revalidating a remembered identity, so a newer named control wins
over an older host selection. The model is not used as a retry for a local error.

Standalone consoles enable this option by default with `-no-fast-controls` as an
opt-out. Embedded interpreters retain `fast_controls=False`. Missing unnamed
selection, unsupported wording and unrecognized compounds defer in full to the
provider session. Missing/ambiguous literal names block locally without retry or
substitution of another target. Explicit engine/train IDs use resolver exact-ID
precedence; bare numbers remain roster queries. Read-only mode never creates a local write plan. There is no
model/tool-catalog cache, weakened check, speculative action or partial transcript.

`InterpretationResult` includes model request count, local-plan flag and monotonic
phase durations. Voice timing diagnostics report MCP discovery/state/control,
model, and approval including speed preview separately from the total. A local
control has zero model requests. Inference timings measure API waits; local
schema validation overhead remains in the total. Live latency is measured by the
user's console, not inferred from offline test speed.


`ai.fast_sounds_lights` parses complete horn/whistle and lighting intents and
returns a literal owner slot to the shared local planner. The existing selected
or named-target binder then applies the same resolution and execution pipeline.
Distinct horn blasts use a single `blow_engine_horn(blasts=N)` call. The server
schedules one native send per burst with explicit duration and start offset,
leaving a quiet gap between bursts. Upstream `repeat` alone queues copies at the
same delay and remains available for low-level packet repetition. Multiple blasts
reject custom timing and crossing/quilling/cycle variants before scheduling.
Each burst retains the backend's exact-ID/runtime/protocol checks. Partial
scheduling failure is reported as uncertain; no local/model retry occurs.
Crossing sequences reject repetition locally. Lighting words map to semantic
catalog IDs only when the requested variant is present; protocol enforcement
stays in the backend. No general headlight, toggle, flash or pulse behavior is
invented for unsupported catalog entries. Unknown/conditional phrases defer in full.


`ai.fast_driving` shares literal property-owner extraction with sound/lighting
parsing and adds absolute direction, native momentum presets/numeric levels and
explicit train brake levels. Relative, conditional, unrecognized compound and underspecified
brake requests defer intact. Reserved property words cannot become speed-command
name slots when a driving level is invalid. Generic leading/trailing component
labels are normalized with scope-conflict detection before name resolution.

Native direction commands provide their own stopping behavior. The former
reported-speed-zero check in `controls.build_request` and the corresponding model
instruction were removed at the user's direction. The fast planner submits a
single direction tool call, never a separate implicit stop or throttle change.
Identity, schema, scope, protocol, write authorization, approval policy and receipt
handling remain shared with other controls. The voice startup banner now reflects
read-only, demo, default speed-increase approval, or confirm-all mode accurately.


`ai.fast_plans.PreparedControls` preflights every clause before yielding one batch
of write proposals. Name/ID resolution and per-target identity snapshots are
retained across the preflight pass; changed repeated identities block the batch.
Control schemas, duplicate invocations and reserved identity-check budget are
validated before any write. The interpreter still executes in order and stops
on denial/error; no cross-command transaction or physical-completion wait exists.
Switch/route IDs are checked against `get_component_state` and identity revalidated
before/after approval. Engine/train fingerprints are tracked per target rather
than one global resolver result. Target inheritance is deterministic within the
compiled clauses; a layout-scope clause does not silently become an engine target.

`ai.fast_auxiliary` maps explicit couplers, smoke and RPM/labor/effects/volume
words. Smoke selection uses preflight protocol data. New static catalog entries
map native RPM aliases and Legacy labor sequences into the existing sound tool;
there is no arbitrary CLI or new throttle operation. Labor state must be known,
and native send-time recalculation retains clamping. Overall volume uses existing
native master-volume increment/decrement aliases. Console tool budget sixteen
accommodates three preflighted clauses plus remembered-target and per-write reads;
embedded defaults remain unchanged. Stage-specific initialization errors report
class, never payload.


## Explicit shutdown-all console control

`shutdown_all_engines` and `stop_all_engines` are the only broadcasts in the
interpreter's write allowlist. `broadcast_shutdown_arguments` recognizes complete explicit global
shutdown wording and supplies immediate Legacy plus TMCC arguments. The fast
session submits one broadcast without an engine resolver or stale remembered-target
read. The native backend retains its existing address-99 construction, ramp
preemption, protocol/runtime validation and uncertain-delivery handling.

Model proposals are also gated by this same explicit standalone intent. A named
subset, individual engine, question or compound cannot select broadcast shutdown.
The full model batch rejects other writes and semantically duplicate broadcasts
before any write occurs. Normal write and console approval gates still apply;
default non-speed policy skips the prompt, while confirm-all remains opt-in.
Approved attempts clear startup/last-target assumptions even on uncertain delivery;
successful application is processed in submission order for memory consistency.
No native layout control is exercised by offline tests.


`broadcast_stop_arguments` independently recognizes complete global stop requests.
Its expected tool is `stop_all_engines`, with both Legacy and TMCC selected; the
interpreter rejects shutdown as a substitute and vice versa. Both broadcast tools
share canonical duplicate detection and reject unrelated write proposals.
The fast receipt distinguishes stop-all from shutdown-all. Both bypass stale
individual-target reads and clear last-control assumptions on approved attempts;
only shutdown invalidates startup submissions. Native broadcast construction and
ramp-preemption behavior are unchanged. Broadcasts remain standalone controls.
