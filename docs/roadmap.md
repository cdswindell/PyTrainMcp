# Development roadmap

Keep work in PyTrainMcp and avoid changes to PyLegacy, PyTrainApi or PyCab
until a concrete integration need has been demonstrated. MCP independent
of an iPhone app or Qt development is useful by itself.

## Phase 1 — Read-only foundation

- Standalone installable package and entry point, tox, pytest, Ruff and
  CI for Python 3.11 through 3.14.
- MCP Python SDK with stdio, backend protocol, an explicitly selected
  synthetic demo and optional direct native PyTrain backend. Support existing
  server connection, opt-in discovery and direct Base server modes.
- Typed roster and detail queries, engine search and layout status summary.
  Return unknowns rather than inventing availability or physical readings.
- Mock native startup, readiness, timeout, teardown and failed/missing
  state. Test scope/ID validation, aliases, deleted states, concurrent cache
  access and error behavior. Test no hardware command is sent by read tools.
- Exercise MCP initialization, discovery and tool calls using stdio, with
  diagnostics kept out of protocol output. CI must use no physical hardware,
  live layout or real credentials.

**Acceptance:** start with `--demo` on Mac, run an MCP-compatible client,
then manually test `--server` against a real trusted PyTrain server. Compare
state to existing controllers; verify two- and four-digit IDs and train
aliases, late synchronization, missing components, timeout/disconnect and
local shutdown. Test `--discover` separately. Test `--base` only against a
Base without another active PyTrain server. A mocked test proves the
software contract, not physical hardware behavior. Do not ship control
operations until read-only behavior is verified on the real layout.

## Phase 2 — Opt-in basic locomotive control

Design a shared command facade backed by PyTrain's typed APIs and state
validation, separate from the read interface. Keep read-only the default
and require an explicit operator-enabled write profile.

1. Resolve a canonical existing scope/ID, display it, and ask for
   clarification when names or numbers are ambiguous. Check synchronized,
   nondeleted state and do not equate road number with TMCC ID.
2. Prototype bounded horn/whistle operations; cap durations/repeats and
   test failure, cancellation and confirmation behavior.
3. Add stop and speed-target/ramp operations only after verifying protocol
   speed steps and bounds, configured limits, remote ramp claims and the
   existing `EngineState.ramp_to()` / command mechanisms. Keep deterministic
   validation in the PyTrain-facing layer, not the LLM.
4. Add smoke, lamps and direction with capability checks. Switch/route
   operation requires additional consideration of other trains' paths;
   postpone broad operations, automatic dispatch and routing. Layout topology,
   occupancy and interlocking are needed for safe automated dispatching.

Each write feature needs tests for disabled control, invalid/missing state,
invalid parameters, ambiguity, duplicate or retried calls, cancellation,
transport failure and remote ramp conflicts. Return accepted/requested
commands, not claims of physical movement or completion. Never expose raw
CLI/TMCC/PDI, configuration changes, update/restart or power/admin commands.
The existing direct manual stop must always work independently of AI,
networking to an AI provider or speech recognition.

## Phase 3 — Mac conversational and voice prototype

Experiment with an MCP-compatible desktop/text host to establish the tool
schemas and useful conversations before changing PyCab or writing Swift.
Then prototype deliberate push-to-talk in a separate local application:

- Collect a short utterance, transcribe it, and use a configurable AI host
  to resolve intent and select the appropriate tool. Ask for clarification
  rather than guess an unclear component name, speed, direction or action.
- Show the resolved command and use deterministic confirmations for physical
  operations. Speak/display query results or accepted commands, distinguishing
  rejected, incomplete and unknown outcomes.
- Benchmark latency, microphone noise, speech recognition quality, CPU/memory
  and connectivity. Speech recognition and response audio may be local or
  cloud; MCP supplies neither. Choose based on measured performance and
  privacy preferences. API charges and internet dependency are separate
  concerns from PyTrain itself.
- Store any model-provider credentials in secure configuration. Never send
  credentials as model context or expose them in logs. Make disclosure of
  audio and layout data to a cloud provider explicit.

**Acceptance:** useful text and voice questions with a demo, followed by
verified real-layout read queries. Speech ambiguity and model/network
failures are apparent to the operator before writes are enabled.

## Phase 4 — Steam Deck / PyCab voice integration

The Steam Deck is a natural first railroad controller for voice. Once the
prototype is reliable, add the feature as an optional PyCab integration;
users who do not enable voice retain the same controller mappings and
startup behavior. Test a configurable rear grip or other controller button
as push-to-talk through Steam Input and PyCab's actual event abstraction.

```text
Idle -> Recording -> Transcribing -> Resolving -> Confirmation
 ^                                                |
 |                  Result/error <- Executing <---+
 +------------------------------------------------+
```

Use asynchronous speech/model processing, bounded utterances and immediate
cancellation. Display the transcript, resolved identity, proposed action
and status while keeping manual throttle, brake, horn and stop accessible.
Continue GUI and controller event processing throughout; never block them
on audio or model calls. A later integration may use PyCab's already-owned
PyTrain runtime via the shared facade, rather than create a second native
singleton inside PyCab. Keep the existing PyCab code unchanged until this
integration is designed and tested.

Evaluate microphone/audio access for the existing Flatpak (typically the
PulseAudio socket via PipeWire compatibility) and verify exact dependencies
and permissions on SteamOS in both Desktop and Gaming Mode. Test default
and headset devices, push-to-talk mapping, CPU/memory/latency, packaging
and network-offline behavior. Voice remains optional; no always-listening
mode or broad permission expansion is needed. Current native baseline is
PyTrain 2.17.12; against the available Deck PyPI version (2.16.7 at audit),
compatibility and a Deck-specific dependency extra remain unverified. Do
not alter PyCab release scripts until those tests succeed.

**Acceptance:** responsive manual and GUI operation during voice capture,
clear error and timeout behavior, and physical stop independent of AI.

## Phase 5 — iPhone and authenticated remote access

Reuse the MCP tool schemas, tested command facade and guardrails in a
Swift/iPhone voice controller rather than build a new parsing grammar or
control protocol. Maintain tactile controls and independent manual stop.

Consider authenticated loopback Streamable HTTP only when another process or
device needs it. Remote access requires an explicit network/security design:
authentication, transport encryption, authorized tool scope, origin/proxy
protection, timeouts, operator confirmation and least-privilege credentials.
Do not expose PyTrain's trusted-LAN control protocol or unauthenticated
MCP to the internet. Test client lifecycle, disconnect/reconnect, loss of
network and different AI host choices before distribution.

The roadmap describes proposed features and manual acceptance criteria,
not implemented or hardware-tested voice or control capabilities.
