# Architecture

PyTrainMcp is a local stdio MCP server over an independent native PyTrain client
or explicit direct-Base runtime. It does not use PyTrainApi, a shell-command
bridge, or a second encoding grammar. PyTrain owns protocol encoding, transport,
ramp scheduling, sequence timing, state synchronization and native shutdown.

## Catalog and typed commands

The pure static catalog joins semantic command IDs with parser provenance,
aliases/defaults/ranges, native enum family/member, protocols/scopes, timing,
read/query classification and coverage. The original focused manifest and the
sound/effects manifests are validated against installed native definitions.
CLI intervals may be narrower than native ones (BLEND_DIRECT 0–7 vs0–15); the
shared dispatcher enforces the CLI interval and checks it fits the native range.

The catalog currently includes 217 semantic entries: 24 original focused actions
plus 193 D–G entries. Three AUX3 choices are explicitly unsupported; two entries
are native information/status queries. These are command entries, not MCP tool
counts. The server exposes33 tools: 15 read/query tools and18 opt-in controls.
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

## Extension boundary

Upcoming B/H–O coverage uses typed adapters for remaining driving commands,
route/accessory programming, LCS/PDI, record/configuration, diagnostics,
administration and deployment. A raw CLI subprocess is not the implementation
of these APIs. The roadmap tracks remaining families explicitly. Remote/voice
clients can reuse schemas and dispatch later without changing manual controllers.
