# Shared embedding interfaces

`pytrain_mcp.api` is the supported import surface for embedding command sessions
and the warm voice worker. `interfaces.py` defines structural Python protocols
without Qt, OpenAI or MCP SDK imports. Existing imports from `voice`, `session`,
`services`, `pycab_selection` and `pycab_voice` remain supported. In particular,
`voice.Transcriber` aliases the shared contract and `api.VoiceWorker` aliases the
existing `LocalVoiceWorker`; this is not a second implementation.

## Responsibilities

| Owner | Responsibility |
| --- | --- |
| PyTrain/PyLegacy | Equipment state, roster, native protocol validation and delivery |
| PyTrainMcp | Warm transcription orchestration, interpretation, identity checks, conversational context and approval policy |
| PyCab | Audio capture, microphone permission, push-to-talk, displayed selection, status and approval UI |

One host runtime is reused. No session or worker starts a second layout client
when given a host-managed services factory. Mac Metal and Deck Vulkan remain
explicit native backends; their configuration, model checks and warm decoding
behavior are unchanged. Android implementation is deferred.

## Contracts

`Transcriber.transcribe(audio)` accepts a bounded WAV containing 16 kHz, mono,
PCM16 audio and returns text, never a control submission. `ManagedTranscriber`
also supplies `start()` and `aclose()` for one warm worker lifetime. A transcriber
may optionally implement `cancel_startup()` for prompt nonblocking interruption.
Capture and permissions belong to the UI adapter; inference belongs to the worker.
Exact no-speech rejection, bounded memory and no automatic cloud-audio fallback
remain in the existing path.

`SelectionHost` supplies an atomic `current` snapshot, `subscribe(callback)` with
an unsubscribe function, and `request_selection(scope, tmcc_id)` returning a
concurrent Future. Snapshots must be immutable and comparable, with a monotonically
increasing revision for committed target changes. A snapshot includes scope,
TMCC ID and revision. The host marshals requested changes to its UI thread and
returns promptly; the worker awaits the Future without blocking the UI. Ordinary
speed feedback must not masquerade as a selection change.

`VoicePublisher` receives the existing dictionary events on the worker thread.
`VoiceEvent` documents state, message, transcript, error and approval fields.
The host queues those events to its UI thread. It returns an approval through
`worker.approve(request_id, accepted)`; a stale request cannot authorize a new
utterance. Host target/focus changes invalidate pending audio and control work.

`CommandServices` supplies paginated tool definitions, structured command results,
fresh speed previews and local echo control. `ToolDefinition`, `ToolPage` and
`CommandResult` contain no SDK-specific objects. `MCPServices` adapts a borrowed
MCP client into this contract and normalizes independent result/schema copies.
The interpreter consumes the contract; a new transport does not need to impersonate
the MCP SDK. No direct native transport is introduced in this change.

Every services implementation must preserve the backend's command validation and
never automatically retry a possibly submitted write. The interface is not a
second authorization path. The interpreter still applies its tool allowlist,
read/write annotations, strict schemas, target identity checks and command limits.
Successful tool-schema checks are reused in a bounded cache keyed by the complete
schema contents. Discovery still reads current metadata each command; changed
schemas are checked anew, and every invocation validates its own arguments.
Invalid schemas and oversized schema entries are never retained in the cache.

## Session composition

```python
from pytrain_mcp.api import create_command_session

# The host supplies its services and provider; this defaults to read-only.
session = create_command_session(services, provider)
try:
    response = await session.submit("Which engines are in the roster?")
finally:
    await session.close()
```

For live sessions, explicitly pass `write=True`, a `request_approval` callback,
and the host's selection/validity callbacks. `follow_control_target=True` requires
`request_selection`, as before. The factory composes the existing interpreter,
SessionController and ControlApprovalPolicy. Speed increases and unknown positive
changes require approval by default; a missing approval handler denies them.
The Mac/Deck `LocalVoiceWorker` explicitly sets `confirm_speed_increases=False`
to submit voice speed changes without prompts. Other consumers retain the default.
This option does not bypass write authorization, schema, identity or backend
speed-limit checks. Reductions, stop, reset, startup and other permitted commands
retain their existing policy.
Host validity is checked around awaited preview/approval work. Session generation
and voice ticket checks continue to reject stale submissions.

The session borrows services and provider; closing it never closes those objects
or shuts down PyTrain. `MCPServices(client)` also never takes client ownership.
The worker's optional `services_factory` returns an asynchronous context manager
that defines attachment lifetime. The default factory uses the existing in-memory
MCP attachment. An injected factory is used instead, without another attachment.
The lower-level `session_factory` hook remains compatible but cannot be supplied
alongside `services_factory`.

## Source and compatibility

The public boundary is deliberately small: `api.py`, `interfaces.py` and
`application.py`. Existing adapters and platform implementation files retain their
paths rather than undergoing a large directory-only refactor. The distribution
includes `py.typed`. Protocol annotations document integration requirements; the
existing runtime validation, cancellation and approval checks enforce behavior.
Shared tests cover SDK-free queries, borrowed lifetime, read-only defaults, speed
increase/reduction policy, stale previews and injected worker services. Existing
interpreter, selection, Mac/Deck voice and native backend suites remain regression
coverage. Native binaries, models and UI packaging are separate from this Python
library release; see [release instructions](releases.md).


## Optional live roster activity

`ActivityRosterHost.request_roster_activity(scope, activity)` returns a concurrent
Future after opening an ENGINE/TRAIN roster with the live `active` or `moving`
filter. It does not commit a selection or encode filter instructions in search
text. The host owns reported-state filtering and ongoing membership updates.
Pass the asynchronous adapter as `request_roster_activity` to
`create_command_session` or `SessionController`. Unsupported hosts fail explicitly;
ordinary text-roster search and selection contracts remain available unchanged.
