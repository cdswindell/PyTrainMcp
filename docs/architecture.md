# Architecture

## Design decision

PyTrainMcp is an independent, installable Python package and a **native
PyTrain client or server**, not an adaptation of the REST API. PyTrain remains
responsible for Lionel communication, roster/state synchronization and the
actual command mechanisms. MCP supplies tool discovery, structured input and
output; it supplies neither an AI model nor speech recognition. Neither
PyLegacy nor PyTrainApi needs to change for the first release.

```text
AI host / MCP client
        | MCP over stdio
        v
PyTrainMcp
  typed tools, state projection, backend interface
        |
        +-- DemoBackend: synthetic fixtures, no hardware
        |
        +-- NativeBackend: existing PyTrain runtime
                 |
                 +-- client mode --> running PyTrain server --> Base 3 / LCS
                 |
                 +-- server mode -----------------------------> Base 3
```

The backend protocol defines asynchronous `list_components(scope)` and
`get_component(scope, tmcc_id)`. The MCP layer depends on that protocol,
not on the PyTrain singleton or the layout transport. This allows synthetic
data for deterministic tests and a single native implementation for live
operation, without duplicating the roster or reimplementing TMCC/PDI.

### Runtime selection

The CLI requires an explicit mode. Choose **one**:

| Invocation | Runtime |
|---|---|
| `pytrain-mcp --demo` | Simulated, read-only roster; never connects to hardware. |
| `pytrain-mcp --server HOST[:PORT]` | Native client connected to an existing PyTrain server; preferred on an established layout. |
| `pytrain-mcp --discover` | Native client using PyTrain's existing LAN server discovery; deliberately selected, never automatic. |
| `pytrain-mcp --base IP[:PORT]` | Native server connected directly to an explicitly named Base 3. |

Direct Base mode starts a real PyTrain server: it opens listeners, advertises
the service and requests the roster. Do not start it as a second server
against a Base already owned by another PyTrain server. It is not passive
monitoring. In client mode the normal PyTrain client registers, synchronizes
state and keeps its connection alive. These protocol operations are expected;
read-only means no MCP tool sends a train-motion, switch, route, accessory,
configuration or administrative command. It does not mean no network sends
or that all native PyTrain startup behavior is side-effect-free.

The core MCP SDK package and demo do not import PyTrain. Live mode uses the
optional native dependency or a compatible PyTrain installation; the initial
native dependency baseline is `pytrain-ogr` 2.17.12. A Steam Deck-specific
package integration must wait for compatibility with the Deck build.

## Native lifecycle

Upstream integration points were audited against
[PyLegacy master 24ee9310228f1bd9568d52423b08833a9fedce6b](https://github.com/cdswindell/PyLegacy/tree/24ee9310228f1bd9568d52423b08833a9fedce6b).

- [`cli/pytrain.py`](https://github.com/cdswindell/PyLegacy/blob/24ee9310228f1bd9568d52423b08833a9fedce6b/src/pytrain/cli/pytrain.py):
  `PyTrain(cmd_line=[...])`, `store`, `is_synchronized()` and `shutdown()`.
  API mode starts the command processor in a daemon thread. This historical
  PyTrain flag does not start PyTrainApi or an HTTP server.
- [`db/client_state_listener.py`](https://github.com/cdswindell/PyLegacy/blob/24ee9310228f1bd9568d52423b08833a9fedce6b/src/pytrain/db/client_state_listener.py):
  the client binds a receiving TCP port, registers, requests initial state
  and starts a heartbeat.
- [`comm/comm_buffer.py`](https://github.com/cdswindell/PyLegacy/blob/24ee9310228f1bd9568d52423b08833a9fedce6b/src/pytrain/comm/comm_buffer.py):
  registration, synchronization and disconnection use the existing proxy.
  Registration/version negotiation and retries may block; in particular,
  upstream socket reads do not always have a deadline.
- [`utils/update_policy.py`](https://github.com/cdswindell/PyLegacy/blob/24ee9310228f1bd9568d52423b08833a9fedce6b/src/pytrain/utils/update_policy.py):
  `PYTRAIN_DISABLE_SELF_UPDATE=1` prevents automatic in-place updates.

The backend owns one PyTrain runtime in its dedicated MCP process. It starts
inside the MCP lifespan and passes `-api -headless -no_wait -no_cache_sync`,
plus exactly one of `-server HOST` (and `-server_port PORT` if supplied),
`-client` for discovery, or `-base IP[:PORT]`. The startup-repair flag,
buttons and replay files are not passed. Self-update is disabled before
startup. The native constructor is passed `gui_owns_admin_lifecycle=True`
without a GUI callback, so PyTrain does not execute deferred host-admin
actions; PyTrainMcp itself does not perform those actions. The default 30-second `--startup-timeout` covers both waiting for
startup and initial state readiness. `-no_wait` avoids PyTrain's internal
unbounded roster wait and progress output; the backend waits explicitly for
synchronized state. A daemon startup worker cannot forcibly cancel an
upstream socket read; on timeout, fail the MCP startup and exit the process
rather than instantiate another PyTrain object or pretend the layout is empty.
A process-level watchdog is appropriate if a deployment requires a hard
kill deadline. Discovery may need a larger explicitly configured budget.

Gate reads on readiness and report unavailable or unsynchronized state as
an error, not zero records. Recheck readiness after resync; a blocked state
read times out after 5 seconds and the provider fails closed. Call `shutdown()`
for the owned runtime during MCP teardown; use bounded waits and terminate
rather than revive process-global singletons. Do not restart, update,
upgrade, reboot or shut down the host in response to a PyTrain exit status.
Native administrative messages from an existing server can terminate the
MCP runtime; that is a disconnection to report, not authority to perform a
host administrative action. No model tool can request such operations.

## State projection

Use PyTrain's noncreating read APIs and project state into JSON instead of
returning mutable PyTrain objects:

- [`component_state_store.py`](https://github.com/cdswindell/PyLegacy/blob/24ee9310228f1bd9568d52423b08833a9fedce6b/src/pytrain/db/component_state_store.py):
  `store.query(scope, address)` or `get_state(..., create=False)` for lookup.
  `get_all(scope)` attempts to deduplicate road-number aliases. Avoid default
  `get_state(..., create=True)`, `component()` and dictionary indexing,
  which may create a phantom record as a side effect of looking it up.
- [`component_state.py`](https://github.com/cdswindell/PyLegacy/blob/24ee9310228f1bd9568d52423b08833a9fedce6b/src/pytrain/db/component_state.py):
  `address`, `tmcc_id`, `scope`, `is_deleted`, `last_updated`, `synchronizer`,
  `road_name`, `road_number`, `is_name` and `is_user_defined` are relevant
  state properties. Generated labels and road numbers are possible; they
  are not proof of distinct configured equipment.
- [`engine_state.py`](https://github.com/cdswindell/PyLegacy/blob/24ee9310228f1bd9568d52423b08833a9fedce6b/src/pytrain/db/engine_state.py):
  engine state includes speed step, target, direction, limits, momentum,
  smoke and control type; `TrainState` adds consist information. Four-digit
  database records and two-digit records are represented by PyTrain itself.

Keep scope with identity; an engine and a train with the same number are
not interchangeable. Deduplicate state by canonical scope/address, check
that a detail lookup returns the requested address rather than an internal
road-number alias, and exclude deleted state. Road numbers remain strings,
including leading zeroes. A name search may find multiple candidates; it
must not silently pick one. Keep unknown fields unknown. `get_all()` and
state are shared with background listeners, so take snapshots and handle
concurrent changes; a multi-scope summary is not atomic.

A returned speed is PyTrain's reported or commanded **speed step**, not
verified physical movement or scale MPH. A target is the requested target,
not confirmation that a ramp completed. A synchronized cache describes
what the client knows; it cannot prove that a locomotive is on the track,
that a Base is online at this instant, or that a switch is physically
positioned as reported. Empty rosters after synchronization are distinct
from failed/unsynchronized reads.

## Future control and PyCab integration

Add a separate, typed command facade only after read-only acceptance. Share
that facade across MCP and future voice integrations; do not add a second
command engine or duplicate PyTrain's state tracking. PyCab's existing
controller and GUI paths remain untouched by this project. A later local
voice integration could use PyCab's already-running PyTrain runtime through
an explicitly non-owning adapter to the same facade, avoiding a second
native client/singleton in its process.

Preserve `CommandReq.build(command_enum, address, data, scope).send()` and
existing PyTrain helpers such as `EngineState.ramp_to()` (ramp ownership)
and `speed_max` (configured/default bounds). The facade should resolve a
canonical existing component, verify capabilities, limits and freshness,
require explicit write enablement and enforce operator confirmation and
bounded arguments. No unrestricted CLI, raw TMCC/PDI packets, roster
mutation or administrative tools. Do not report a physical effect unless
independently observed. Manual emergency stop and throttle must bypass AI.

## Transport and security

The initial MCP transport is local stdio; a compatible AI host starts the
MCP subprocess. Reserve stdout for MCP protocol messages and redirect all
native diagnostic/progress output to stderr, including discovery output.
No MCP network listener or remote access is added. PyTrain itself still
opens its normal client/server ports; the native protocol is intended for
trusted layouts, not a public service. Restrict it to a trusted LAN and
use firewall/network isolation as appropriate. Do not run MCP as root.

MCP hosts receive layout state, including configured names and numbers.
Treat model output and component names as data, never executable commands.
Credentials for any later AI provider belong in private application
configuration or secure credential storage, not MCP prompts, tool inputs,
results, logs or source control. A remote MCP transport or voice client
needs separate authentication, transport encryption and authorization;
those are future design gates, not benefits automatically conferred by MCP.
