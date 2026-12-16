# PyTrainMcp

An independent [Model Context Protocol](https://modelcontextprotocol.io/) (MCP)
server for [PyTrain](https://github.com/cdswindell/PyLegacy), the Lionel
Legacy/TMCC model railroad control system.

PyTrainMcp connects **directly to PyTrain**. It can run as a PyTrain client
connected to an existing server, or explicitly start PyTrain in direct Base mode.
It does not require PyTrainApi, Alexa, or PyCab. The MCP tools sit above a
separate native backend, intended to be reusable by future applications.

## Status: queries with opt-in layout controls

Version 0.1.0 provides roster/state queries by default. Start with `--write`
to expose engine/train speed, named railroad speed, stop, direction, bell and
horn/whistle commands, switch positioning, route activation, and accessory AUX
commands. Roster editing and server administration are not exposed.

Reported speeds are PyTrain speed steps, not actual movement measurements.
Unknown data remains unknown. Roster synchronization is required before native
queries succeed. A synchronized snapshot does not prove every physical device
is reachable, and multiple scope queries are not atomic.

## Get started

Python 3.11–3.14 is the supported range. The project uses the official MCP
Python SDK v2. No AI SDK or credentials are needed for the server itself.

### Try the demo without any hardware

On macOS or Linux:

```bash
git clone https://github.com/cdswindell/PyTrainMcp.git
cd PyTrainMcp
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
pytrain-mcp --help
```

A demo server can be launched by an MCP host using:

```bash
pytrain-mcp --demo
```

This is an MCP stdio subprocess, not an interactive terminal application. It
waits for protocol messages; use an MCP client to discover and call its tools.
It has no network connection to PyTrain, and all roster data is simulated.

### Connect to a real layout

Install the optional native dependency (standard PyTrain distribution):

```bash
python -m pip install -e '.[native,dev]'
```

Select exactly one connection mode. For an existing running PyTrain server, use
its address, adding a custom TCP port only if needed:

```bash
pytrain-mcp --server 192.168.1.100
```

The address above is an example; replace it with your server's address.

Alternatively, explicitly request PyTrain server discovery on a trusted LAN:

```bash
pytrain-mcp --discover
```

Or start PyTrain directly against a Base 3:

```bash
pytrain-mcp --base 192.168.1.101
```

**Direct Base mode starts its own PyTrain server.** Do not select this mode if a
PyTrain server is already controlling that Base. For the initial test, use the
existing server in client mode instead. Upstream startup can register a PyTrain
client or initialize a Base connection; read-only describes the exposed MCP
tools, not complete absence of network traffic.

Use `--startup-timeout 60` if initial synchronization takes longer than the
default 30 seconds. Use one MCP subprocess per native PyTrain instance; do not
try to reconnect repeatedly in the same process.

On a Steam Deck, do not install both `pytrain-ogr` and `pytrain-ogr-deck` into
the same environment: they provide the same Python package. The Deck-specific
distribution and its Flatpak integration will be validated separately before
voice integration. **No changes to PyCab are needed or made by this project.**

## Tools

| Tool | Arguments | Description |
|---|---|---|
| `list_engines` | None | Engine roster and state |
| `find_engines` | `query` | Case-insensitive road name/number search |
| `get_engine_state` | `tmcc_id` | Exact engine TMCC ID |
| `list_trains` | None | Train roster and state |
| `get_train_state` | `tmcc_id` | Exact train TMCC ID |
| `list_switches` | None | Switch roster and state |
| `list_routes` | None | Route roster and state |
| `list_accessories` | None | Accessory roster and state |
| `list_blocks` | None | Block list and state |
| `get_component_state` | `scope`, `tmcc_id` | Exact ID by component scope (block ID for blocks) |
| `get_layout_status` | None | Per-scope counts and engine/train reported speed summary |

All tools return structured output and advertise their read-only behavior.
Engine IDs and road numbers are distinct: search by name/road number first, and
use the returned TMCC identifier to retrieve precise state.

Example natural-language requests in a compatible AI host:

* “List the engines on my layout.”
* “Find my Santa Fe locomotives.”
* “What state does PyTrain report for engine 60?”
* “How many engines have nonzero reported speed? Which speeds are unknown?”

## Enable layout controls

Add `--write` to the MCP host launch arguments and restart the connection:

```toml
[mcp_servers.pytrain]
command = "/path/to/venv/bin/pytrain-mcp"
args = ["--discover", "--write"]
```

| Tool | Parameters |
|---|---|
| `set_engine_speed` | `tmcc_id`, `speed`, optional `scope`, `mode` |
| `set_railroad_speed` | `tmcc_id`, `speed`, optional `scope`, `mode` |
| `stop_engine` | `tmcc_id`, optional `scope` |
| `set_engine_direction` | `tmcc_id`, `direction` (`forward`/`reverse`), optional `scope` |
| `set_engine_bell` | `tmcc_id`, `state` (`on`/`off`/`toggle`), optional `scope` |
| `blow_engine_horn` | `tmcc_id`, optional `scope` |
| `start_engine` | `tmcc_id`, optional `scope`, `sequence` (`delayed`/`immediate`) |
| `set_switch` | `tmcc_id`, `position` (`thru`/`out`) |
| `fire_route` | `tmcc_id` |
| `control_accessory` | `tmcc_id`, `command` (`aux1_on`, `aux1_off`, `aux1`, `aux2_on`, `aux2_off`, `aux2`) |

The motive tools accept `scope="engine"` (default) or `scope="train"`, using
exact roster addresses. Named speeds are `stop_hold`, `roll`, `slow`, `restricted`, `medium`,
`limited`, `normal`, and `highball`. They use PyTrain's `TMCC1_SPEED_MAP` / `TMCC2_SPEED_MAP` tables
rather than guessed scale mph: normal is Legacy step 145 or TMCC step
25. Numeric speeds use Legacy 0–199 or TMCC/CAB-1 0–31. Both forms honor the
reported maximum and speed limit. Direction changes require a reported speed
of zero; TMCC/CAB-1 bell commands support toggle only.

Speed changes use `mode="ramped"` by default, for numeric targets and railroad
names, including speed zero / `stop_hold`, in both engine and train scopes.
This delegates to PyTrain's canonical `RAMP_SPEED_SEQ` / `RampSpeedReq`:
its live ramp reads momentum on each step, adjusts step size and delay,
tracks live speed limits, and retargets the existing per-engine/train ramp.
MCP does not create a second ramp scheduler. Unknown current speed/state cannot
be ramped: MCP returns an error instead of allowing PyTrain's direct fallback.

Use `mode="immediate"` or `mode="absolute"` to bypass ramping. These are MCP
aliases for PyTrain's `SET_SPEED_RPM` path, which cancels the active ramp before
sending speed and appropriate RPM commands. Note that PyTrain CLI's own
`-absolute` spelling still ramps; its `-immediate` option is the direct path.
`stop_engine` is an explicitly immediate targeted stop and cancels its active
ramp; use `set_engine_speed` with zero for a gradual stop.

`start_engine` uses the startup commands defined by `EngineCli`'s parser:
`sequence="delayed"` maps to `-start_up_delayed` / `START_UP_DELAYED`,
the Legacy prime-mover startup sequence. The default `sequence="auto"` chooses delayed for Legacy or immediate for TMCC/CAB-1.
`sequence="immediate"` maps to
`-start_up_immediate` / `START_UP_IMMEDIATE`. TMCC/CAB-1 supports immediate only;
delayed startup on those protocols returns an unsupported-command error.
Startup targets the exact engine or train address, sends no speed change, and
reports submission rather than confirmed physical startup.

Successful native results report `submitted`: commands were queued through
PyTrain, not physically confirmed. Failed or timed-out delivery may be uncertain;
read state before retrying. There are no automatic write retries. Demo commands
return simulated acknowledgements/events; focused families also update simulated state.
No hardware commands are sent.
Tests exercise encoding and mocked dispatch without issuing live layout commands.

PyTrain's command enums are the authoritative vocabulary and encoder.
`cli/pytrain.py` imports and dispatches the complete CLI parser family;
`EngineCli` supplies engine/train commands and protocol/scope rules, while
`DialogsCli`, `SoundsCli`, `EffectsCli`, `LightingCli`, accessory/switch/route
parsers, and ASC2/AMC2/BPC2 parsers describe additional command syntax.
These parsers and enum/PDI definitions should guide typed MCP coverage.
The CLI also includes record, cache, raw PDI, and administration operations;
these are not exposed through arbitrary CLI execution by the current MCP tools. The next
coverage expansion should use those definitions and the PDI command definitions
for LCS modules, including their parameter ranges and protocol support. Dialogue,
lighting, smoke, other engine/train features, and PDI/LCS writes are not yet
exposed by this initial control set.

## AI integration

See [AI integration](docs/ai-integration.md) for connecting a local MCP host,
testing tools directly, and the path to a voice-enabled client. Start with
`--demo` before changing its configuration to a live native connection.

This first version supports local stdio only. It does not start an MCP HTTP
listener and does not require public port forwarding. PyTrain's own network
services are subject to its existing security model; use a trusted LAN.

## Development

```bash
python -m pip install -e '.[dev]'
python -m pytest
ruff check .
ruff format --check .
tox -p
python -m build
```

The default test suite uses simulated or fake PyTrain runtimes, never sends
commands to physical equipment, and exercises the real MCP protocol. GitHub
Actions tests Python 3.11, 3.12, 3.13, and 3.14.

* [Architecture](docs/architecture.md)
* [Roadmap](docs/roadmap.md)

License: LGPL-3.0-only, consistent with PyTrain. See [LICENSE](LICENSE) and
[COPYING](COPYING).

## Catalog, identity, and expanded operating controls

`list_capabilities` returns the versioned focused catalog, existing controls, and
explicitly planned families. `describe_command(action)` reports protocol/scope,
parameter ranges, CLI provenance, timing support, and native enum metadata when
PyTrain is installed. These read tools work without `--write`; they describe
capabilities without authorizing or sending a command.

`resolve_engine(query=..., tmcc_id=..., scope=...)` reports selected/candidate
records and identity evidence without sending commands. Exact TMCC IDs always
win. Engine/train snapshots expose `bt_id` plus `bt_id_status`; this is PyTrain's
16-bit Bluetooth identifier, not a TMCC address or a guaranteed global hardware
identity. Zero/FFFF, missing, null, invalid, and unknown IDs stay distinguishable.
Consistent Bluetooth IDs corroborate two-/four-digit records; conflicting
names/numbers or multiple four-digit records remain ambiguous. A four-digit
address is preferred only within a consistent correlated group. Matching names
or road numbers alone never merge records.

| Tool | Added parameters and behavior |
|---|---|
| `set_engine_momentum` | `level`: low/medium/high on both protocols; numeric0–7 or off requires Legacy |
| `set_train_brake` | `level`0–7, Legacy only; engine or train scope |
| `start_engine`, `shutdown_engine` | `sequence`: auto(default), delayed, immediate; auto picks Legacy delayed or TMCC/CAB-1 immediate |
| `set_engine_bell` | `state`: toggle/on/off/ding/slider/cycle; ding `value`0–3(default3); slider2–5(default2) |
| `blow_engine_horn` | `variant`: one(default), two, quilling, grade_crossing, cycle; quilling `intensity`0–15(default1) |

All these controls accept exact `tmcc_id` and `scope="engine"` or `"train"`.
TMCC/CAB-1 bell supports toggle only; on/off, ding, slider, and tone cycling
require Legacy. Horn one/two support both protocols; quilling, crossing, and
horn-tone cycling require Legacy. Explicit unsupported variants reject rather
than silently substituting a different command. Momentum changes use PyTrain's
commands; subsequent/live ramps continue reading upstream momentum state.

Horn one/two/quilling and bell ding/slider accept an optional `timing` object:
`repeat` integer>=1, `delay`/`duration` finite nonnegative seconds, and `interval`
integer milliseconds>=50. Defaults are repeat1, delay0, duration0. PyTrain owns
the scheduling and command-specific intervals override the generic interval.
Tone cycles and grade-crossing sequences retain their canonical upstream
schedule and reject custom timing. No independent MCP scheduler is introduced.

Focused demo controls use the same catalog validation, update deterministic
simulated momentum/brake/lifecycle/bell state where observable, and record
command events. Timing is recorded rather than elapsed in real time; delayed
commands are not immediately applied. Other preexisting demo controls retain
acknowledgement-only behavior. No demo operation sends a hardware command.
The catalog lists remaining B controls (boost/brake/labor/RPM/etc.) and other
CLI families as planned, rather than claiming full CLI coverage.
