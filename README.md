# PyTrainMcp

An independent [Model Context Protocol](https://modelcontextprotocol.io/) (MCP)
server for [PyTrain](https://github.com/cdswindell/PyLegacy), the Lionel
Legacy/TMCC model railroad control system.

PyTrainMcp connects **directly to PyTrain**. It can run as a PyTrain client
connected to an existing server, explicitly start PyTrain in direct Base mode,
or attach in-process to a runtime already owned by a host application.
It does not require PyTrainApi, Alexa, or PyCab. The MCP tools sit above a
separate native backend, intended to be reusable by future applications.

## Status: queries with opt-in layout controls

PyTrainMcp provides roster/state queries by default. Start with `--write`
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
python -m pip install -r requirements.txt  # In your activated Python environment.
python cli/pytrain-mcp.py --help
```

Run directly from a GitHub checkout using `cli/pytrain-chat.py` or
`cli/pytrain-mcp.py` (with `python`, or directly on macOS/Linux). Both
load the checkout's `src` directory; no installation of PyTrainMcp,
editable or otherwise, is needed. Use your existing virtual environment,
preferably outside the checkout. `requirements.txt` installs only the
dependencies, including OpenAI for the chat console and no-GPIO PyTrain
(`pytrain-ogr-nogpio>=2.20.1,<4`) for live layouts. To upgrade an existing no-GPIO
environment, run `python -m pip install --upgrade -r requirements.txt`.
Package installations keep native support in the optional `native` extra.
If your environment already contains standard PyTrain or another variant, use
the host installation described below instead of installing a second variant.

If you have installed a built PyTrainMcp package into your environment, use
the equivalent `pytrain-chat` and `pytrain-mcp` console commands instead.
The same options and behavior apply to both launch forms. All named options
accept a single dash (`-write`, `-demo`, `-trace`, `-model`, `-help`, etc.);
existing double-dash forms also work. For example, use
`cli/pytrain-chat.py -write -engine 37 -trace`.

All standalone console commands support `-v`, `-version`, and `--version`:

```bash
pytrain-mcp -v
pytrain-chat -version
pytrain-voice --version
```

For example, a tagged installation reports
`pytrain-chat 0.9.0 (PyTrain v2.20.1)`. MCP uses the version of its imported build
(or live Git checkout); PyTrain reports the version of the module actually loaded
at runtime. A `+` marks a local/development build. If the optional PyTrain module
is absent, the output says `PyTrain not installed`. Version requests exit before
loading `.env`, checking API access, opening a microphone or connecting to a layout.
The source launchers and speech benchmark/preparation utilities share these flags.

A demo server can be launched by an MCP host using:

```bash
python cli/pytrain-mcp.py --demo
```

This is an MCP stdio subprocess, not an interactive terminal application. It
waits for protocol messages; use an MCP client to discover and call its tools.
It has no network connection to PyTrain, and all roster data is simulated.

### Connect to a real layout

The source requirements include PyTrain. To install or upgrade only the native
dependency (no-GPIO PyTrain distribution), use:

```bash
python -m pip install --upgrade 'pytrain-ogr-nogpio>=2.20.1,<4'
```

Select exactly one connection mode. For an existing running PyTrain server, use
its address, adding a custom TCP port only if needed:

```bash
python cli/pytrain-mcp.py --server 192.168.1.100
```

The address above is an example; replace it with your server's address.

Alternatively, explicitly request PyTrain server discovery on a trusted LAN:

```bash
python cli/pytrain-mcp.py --discover
```

Or start PyTrain directly against a Base 3:

```bash
python cli/pytrain-mcp.py -base 192.168.1.101
python cli/pytrain-mcp.py -base                 # Discover the Base 3 automatically.
python cli/pytrain-mcp.py -base -ser2          # Also connect to an LCS SER2 module.
```

The standalone MCP launcher accepts the PyTrain-style aliases `-client`,
`-server`, and `-base` alongside its existing long options. Add `-echo`
or `-debug` for native diagnostics (written to stderr, not the MCP stream).
With no connection arguments, `pytrain-mcp`, `pytrain-chat`, and `pytrain-voice`
all default to client mode and automatically discover an existing PyTrain server.
They do not start a Base/server connection unless explicitly requested with `-base`.

**Direct Base mode starts its own PyTrain server.** Do not select this mode if a
PyTrain server is already controlling that Base. For the initial test, use the
existing server in client mode instead. Upstream startup can register a PyTrain
client or initialize a Base connection; read-only describes the exposed MCP
tools, not complete absence of network traffic.

Use `--startup-timeout 60` if initial synchronization takes longer than the
default 30 seconds. A standalone MCP subprocess owns one native runtime; do not
try to reconnect repeatedly in the same process.

On a Steam Deck or in another host with PyTrain already installed, install the
built `pytrain-mcp` package without the `native` extra (use `[voice]` for voice
dependencies). Source checkout requirements use the no-GPIO variant for Mac and Deck clients. Do not install multiple PyTrain
distributions (e.g. `pytrain-ogr`, `pytrain-ogr-nogpio`, `pytrain-ogr-deck`)
into a single environment; they provide the same Python package.

### Attach to an existing PyTrain runtime (Python API)

If your application already owns an active PyTrain client or server, use its
existing object instead of starting a second native runtime or MCP subprocess.
For example, an application such as PyCab can pass its PyTrain instance to
`create_attached_server`:

```python
from mcp import Client
from pytrain_mcp.server import create_attached_server


async def read_layout(runtime):
    # runtime is the PyTrain instance already initialized by the host.
    async with Client(create_attached_server(runtime)) as client:
        result = await client.call_tool("list_engines", {})
        if not result.is_error:
            print(result.structured_content)
```

For direct Python use without MCP transport, the same backend is available:

```python
from pytrain_mcp.native import NativeBackend


async def read_engine(runtime, tmcc_id):
    async with NativeBackend.attach(runtime) as backend:
        return await backend.get_component("engine", tmcc_id)
```

Both APIs default to read-only tools; pass `write=True` explicitly to enable
layout control. The attachment waits for initial roster synchronization
(default: 30 seconds, configurable using `startup_timeout`). The backend does
not construct PyTrain, change environment settings, register another client
or shut down the host runtime when the MCP session ends. Both operating modes
share the host's existing state store and native command buffer.

The host must initialize PyTrain before attaching, own its lifecycle, keep the
MCP session and operations on one asyncio loop, and close the attachment before
shutting down/replacing its runtime. Do not use the standalone stdio launcher
for embedding. This is an in-process API, not a way to share Python objects
with a different process or remote machine; those clients still use `--server`.
Create a new attachment/server for a new session; the old backend is single-use.
See [Architecture](doc/architecture.md#embedding-in-a-host-application) for
lifecycle and timing details. The [shared session controller](doc/session-controller.md)
serves both terminal consoles and future GUI adapters. See the
[PyCab/Steam Deck integration plan](doc/steam-deck-integration.md) for selection
synchronization, the optional `.env` gate and Flatpak bundling. **No changes to
PyCab or its Flatpak manifest have been made in this milestone.**

## Voice console (Phase 2, first milestone)

The standalone `pytrain-voice` console records on demand, transcribes through
OpenAI, and uses the same interpreter, session targets and live approvals as
text chat. Enter starts/stops recording; typed commands still work. Audio is
bounded and held in RAM. See [voice setup, privacy and tests](doc/voice.md).

```bash
python -m pip install -r requirements-voice.txt
cli/pytrain-voice.py -demo -voice-timings
```

The first milestone targets Mac/Linux terminals. Deck hardware-button mapping,
streaming transcription and spoken responses remain follow-up work; no PyCab
changes are included.

## Natural-language console (Phase 1)

The optional `pytrain-chat` application turns typed questions and instructions
into the existing MCP operations via the OpenAI Responses API. Start with the
fictional demo layout (the AI API itself needs an internet connection):

```bash
python -m pip install -r requirements.txt
# Set OPENAI_API_KEY in your environment or a local .env file:
# OPENAI_API_KEY=your-key-here
# Never commit the key; .env is ignored by Git.
python cli/pytrain-chat.py --demo --write --trace
```

The console automatically loads `.env` from the checkout root for source
launches, or the current directory for the installed `pytrain-chat` command.
Existing environment variables take precedence. Restrict access with
`chmod 600 .env`; see [setup details](doc/natural-language.md#set-up-on-macos-or-linux).
The console checks model access before connecting to the layout and stops if
the check fails. The default model is `gpt-6.1-terra`;
choose another function-calling Responses model using `--model` or
`PYTRAIN_MCP_MODEL`. API usage is separate from your ChatGPT subscription.
Demo writes affect simulated state/events only. Examples:

* Which engines are on the layout?
* Set the Santa Fe's momentum to high.
* Turn on the bell on engine 60.
* Which routes are configured?
* What is the speed of this engine? (Select one with `/engine 60` first.)

Query follow-ups such as "exclude switchers" use up to six recent query
exchanges within 12,000 characters. `/clear` forgets history and selection;
`--history-turns 0` disables history. Control attempts and errors clear it, and
only speed increases (or unclassifiable positive changes) require confirmation. See
[conversational context](doc/natural-language.md#conversational-follow-ups).
After a successful approved engine/train control, the console separately remembers
that target for "shut her down"-style follow-ups and shows `[last engine ID]`.
Identity is revalidated and the local approval policy is applied to every control. `/clear`
forgets it; `-no-control-context` disables it. See
[control follow-ups](doc/natural-language.md#follow-ups-to-approved-controls).
Up to 64 approved startup identities are retained separately, so "shut down the
Amtrak" can refer to the one started earlier even after switching focus to Biden.
Fresh identity checks and approval still apply; multiple matching session engines
remain ambiguous. See [session startup context](doc/natural-language.md#engines-started-during-this-session).

While connected, `/echo` or `enable command echo` enables native command echo;
`/echo off` or `disable command echo` disables it. This is a local diagnostic
setting that works without layout write permission or AI inference; it preserves
your selection. See [command echo](doc/natural-language.md#toggle-pytrain-command-echo-while-running).

The console supports `/engine ID`, `/train ID`, `/clear`, `/help`, `/quit`,
`--engine ID`/ `--train ID`, and an optional one-shot command.
Use `/quit`, `quit`, or `q` to exit (case-insensitive):

```bash
python cli/pytrain-chat.py --demo --trace --command "Which engines are moving?"
```

Use your running PyTrain server once the demo is working:
```bash
# Install PyTrain separately only if it is not already available.
python cli/pytrain-chat.py                             # Discover a PyTrain server.
python cli/pytrain-chat.py -client                     # Same as no connection arguments.
python cli/pytrain-chat.py -server 192.168.1.100 --trace
python cli/pytrain-chat.py -server 192.168.1.100 --write --engine 60 --trace
```

Replace the example address with your PyTrain server. For standalone server
operation, use `pytrain-chat -base [IP]` (discover Base 3 if IP is omitted);
add `-ser2` to also attach an LCS SER2 module. Use direct Base mode only
when there is no existing PyTrain server managing the Base. Add `-echo`
for received-command echoing or `-debug` for PyTrain debug logging (native
output is sent to stderr). Existing long options `--discover`, `--server`,
and `--base` remain supported, as do `--demo` and chat-specific options.
Live mode starts the existing native MCP subprocess. Reads are enabled by default;
Simple selected-target commands such as `Reset` and `Ring the bell once`, plus
named controls such as `Fire up Biden` and `start my Amtrak switcher`, use local
parsing and receipt acknowledgments with zero interpretation-model requests.
Named controls use fresh roster resolution; identity and speed-approval checks
still apply. Complex requests use the model. `-no-fast-controls` disables this;
see [supported forms and latency diagnostics](doc/voice.md#faster-selected-target-controls).
Horn/whistle and explicit lighting commands also use the fast path, including
`Blow Biden's horn` and `Turn the cab lights on`. See the
[sound and lighting examples](doc/voice.md#horn-whistle-and-lighting-fast-controls).
Absolute direction, momentum and explicit train braking also use local parsing:
`Put her in reverse`, `Set momentum to high`, and `Release the brakes`. Direction
relies on native stopping behavior and does not require a prior speed-zero report.
See [driving examples](doc/voice.md#direction-momentum-and-train-brake-fast-controls).
Couplers, smoke, RPM/labor/effects/volume steps, explicit switch/route IDs and up to
three fully recognized compound clauses also use the fast path. `Louder`/`quieter`
adjust overall volume. `Then` orders submissions without waiting for physical or
dialog completion. See [compound examples](doc/voice.md#compound-fast-requests).
`Shutdown all engines` is now a standalone fast command: immediate Legacy and
TMCC/CAB-1 engine broadcast, without a default confirmation prompt in interactive
`-write` mode. It requires no engine selection; `-confirm-all` still asks.
Physical shutdown is not confirmed by submission.
`Stop all engines` likewise uses a standalone no-prompt fast broadcast in
interactive `-write` mode. It sends native speed zero and preempts ramps without
shutdown or HALT; actual stopping is not confirmed by submission. See
[stop-all details](doc/voice.md#stop-all-engines).

`-write` enables controls. Only speed increases, or positive speed changes that
cannot be classified, prompt in interactive sessions. Other available controls,
including startup, shutdown, reset and speed reductions, skip the prompt. Use `-confirm-all` for confirmation on every live write. All target,
schema and identity checks remain. See the [confirmation policy](doc/natural-language.md#confirmation-policy).
The standalone voice console shares this policy; PyCab integration remains future work.
Prompts, tool descriptions, selected component and needed MCP tool results
(e.g. roster names and state) are sent to the AI provider. No API key goes
into the MCP tool arguments. Use demo first and only choose live mode if
you are comfortable sending that data to the configured provider.

See [Natural-language integration](doc/natural-language.md) for configuration,
examples, application embedding and testing.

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

Roster/query tools return structured output and advertise read-only behavior.
Control tools are separately annotated and enabled with `--write`.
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
for LCS modules, including their parameter ranges and protocol support. Remaining driving features and PDI/LCS writes are still planned.
Sound/dialogue/lighting/smoke/effects coverage is described below.

## AI integration

See [AI integration](doc/ai-integration.md) for connecting a local MCP host,
testing tools directly, and the path to a voice-enabled client. Start with
`--demo` before changing its configuration to a live native connection.

This first version supports local stdio only. It does not start an MCP HTTP
listener and does not require public port forwarding. PyTrain's own network
services are subject to its existing security model; use a trusted LAN.

## Development

```bash
python -m pip install -r requirements-dev.txt
PYTHONPATH=src python -m pytest
ruff check .
ruff format --check .
tox -p
python -m build
```

The default test suite uses simulated or fake PyTrain runtimes, never sends
commands to physical equipment, and exercises the real MCP protocol. GitHub
Actions tests packaged installs on Python 3.11, 3.12, 3.13, and 3.14,
and a dependency-only source checkout on Python 3.12. Native tests need
PyTrain; tests using the optional OpenAI SDK need that SDK. The default tox
matrix tests the installed package without optional native dependencies.
For a full native test run in your existing environment, install PyTrain if
needed and run `PYTHONPATH=src PYTRAIN_MCP_REQUIRE_NATIVE_TESTS=1 PYTRAIN_MCP_REQUIRE_OPENAI_TESTS=1 python -m pytest`.

* [Shared session controller](doc/session-controller.md)
* [PyCab / Steam Deck integration](doc/steam-deck-integration.md)
* [Architecture](doc/architecture.md)
* [Roadmap](doc/roadmap.md)

License: LGPL-3.0-only, consistent with PyTrain. See [LICENSE](LICENSE) and
[COPYING](COPYING).

## Catalog, identity, and expanded operating controls

`list_capabilities` returns the versioned focused catalog, existing controls, and
explicitly planned families. `describe_command(action)` reports protocol/scope,
parameter ranges, CLI provenance, timing support, and native enum metadata when
PyTrain is installed. These read tools work without `--write`; they describe
capabilities without authorizing or sending a command.

`resolve_engine(query=..., tmcc_id=..., scope=...)` reports selected/candidate
records and identity evidence without sending commands. Descriptive queries
such as "Amtrak switcher" match name/number words together with reported engine
type/class; they never infer missing types from model names. Exact TMCC IDs always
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
integer milliseconds>=50. Defaults are repeat1, delay0, duration0.
For distinct horn/whistle blasts use `blasts=N` (1–20), not `timing.repeat`.
Multiple blasts use 0.3-second bursts separated by 0.7-second pauses by default;
`blast_seconds` (0.1–2) and `pause_seconds` (0.1–5) are adjustable. Multiple blasts
support variants one/two and reject custom timing. Queued timing is not proof of
audible execution. Raw repeat remains packet repetition without a quiet gap. PyTrain owns
the scheduling and command-specific intervals override the generic interval.
Tone cycles and grade-crossing sequences retain their canonical upstream
schedule and reject custom timing. No independent MCP scheduler is introduced.

Focused demo controls use the same catalog validation, update deterministic
simulated momentum/brake/lifecycle/bell state where observable, and record
command events. Timing is recorded rather than elapsed in real time; delayed
commands are not immediately applied. Other preexisting demo controls retain
acknowledgement-only behavior. No demo operation sends a hardware command.
The catalog lists remaining B controls (boost/brake/labor/etc.) and other
CLI families as planned, rather than claiming full CLI coverage.


## D–G: couplers, sound/dialogue, lighting, and effects

There were 33 MCP tools after the D–G milestone (15 read/query, 18 control) and 217 catalog entries. The 193
new D–G entries include 188 supported control operations, 2 information/status
queries, and 3 unsupported AUX3 choices. AUX3 option1 is supported; on/off/option2
are offered by the upstream parser but lack native encoders and are rejected.

Use `list_capabilities(summary=true)` for families/counts, then
`list_capabilities(family="lighting")` or `describe_command(action="lighting_cab_auto")`
for exact command IDs, aliases, defaults, ranges and protocol support. Family
controls expose those IDs as typed choices and keep exact TMCC ID/scope handling.

| Tool | Coverage/example command |
|---|---|
| `control_engine_function` | Physical couplers, AUX1/2/3, numeric: `coupler_front_coupler`, `aux_aux1_option_one`, `numeric_numeric`(default 7) |
| `control_engine_sound` | Engine sound/volume and RailSounds effects: `volume_blend_direct`, `railsounds_wheel_slip` |
| `trigger_engine_dialogue` | Engineer/tower/conductor/sequence: `dialogue_engineer_all_clear` |
| `set_engine_lighting` | Every lighting.py variant: `lighting_cab_auto`, `lighting_ditch_on` |
| `control_engine_effect` | Smoke, coal, pantographs, stock car scenes/options, subway doors: `effects_stock_fred_on` |
| `query_engine_information` | Read-only `query="info"` or `"status"`; device response is asynchronous |

All control tools accept `scope="engine"` or `"train"`; parameterized commands
accept `value` with parser defaults/ranges. Volume BLEND_DIRECT deliberately uses
CLI 0–7 even though its native encoder supports0–15. Multibyte effects/lighting/
dialogue require Legacy. Smoke uses different TMCC/Legacy command definitions;
consult catalog rather than assuming universal on/off support. Existing timing
objects work where descriptors permit them; fixed sequences retain their timing.

For numeric or railroad speed controls, `dialogue=true` requests the canonical
Legacy momentum-aware ramp-with-dialogue sequence. Default is false. Immediate/
absolute mode and TMCC/CAB-1 reject that option. Announcements alone do not start,
stop, or move an engine. Coupler impact sounds do not open physical couplers.

Demo validates these families and records deterministic simulated commands/events
and control selections. It does not run real-time timers, emit sounds, move
couplers, or invent device replies. Tests reconcile full selected parser actions,
aliases/defaults/ranges and native encodings without hardware commands.

## Reset, emergency, broadcasts, and existing consists

The server now exposes 40 tools (15 read/query, 25 control). Catalog version 3
retains 217 scalar command descriptors and adds eight semantic operation
descriptors, all available through `list_capabilities` and `describe_command`.

| Tool/option | Behavior |
|---|---|
| `reset_engine` | One full native RESET, including PyTrain dependent-command generation and ramp preemption; not factory reset or held refuelling |
| `stop_engine(kind="zero")` | Existing default: immediate absolute speed zero via SET_SPEED_RPM |
| `stop_engine(kind="native")` | Distinct Legacy STOP_IMMEDIATE opcode; TMCC native stop is a speed-zero alias |
| `emergency_stop_engine` | PyCab-style Legacy context dialogue, immediate speed zero, same dialogue after 0.2 seconds; TMCC zero without Legacy dialogue |
| `halt_layout` | Global native HALT, matching the PyCab controller; no engine selection required |
| `stop_all_engines` | Explicit engine-address 99 raw speed-zero broadcasts, mixed Legacy/TMCC by default |
| `shutdown_all_engines` | Explicit engine-address 99 shutdown, **immediate by default**; optional auto/delayed choices retain protocol validation |
| `set_sound_sequence_control(enabled=...)` | Direct documented Legacy RailSounds Sequence Control On/Off; no held AUX1 or driving automation |
| `trigger_refueling_sound` | Native Legacy REFUELLING sound on a known stopped target; no claim of fuel/coal refill |

The exact standalone phrases `halt`, `all stop`, `emergency`, `emergency shutdown`,
and `Houston, we have a problem` map to `halt_layout` through the local path,
without model interpretation or a confirmation prompt under the normal policy.
HALT preempts native ramps and pending requests before sending PyCab's canonical
TMCC1 HALT. Write permission and host validity are still required. Negations,
questions and compound requests do not authorize HALT.

Broadcast tools bypass an engine-99 roster lookup, preempt known engine/train
ramp owners and relevant pending requests through upstream APIs, and send no
TRAIN99, HALT, or layout-power command. Engine-address broadcasts include
engines assigned to consists; no per-member command fan-out is introduced.
Mixed protocol selection is explicit and deduplicates CAB-1/TMCC equivalents.
Results confirm submission, not that every device physically responded.

Full RESET and RESET_ONLY share wire bytes but differ in PyTrain's handling:
RESET permits the dependency matrix to generate speed/direction/RPM/labor/bell
packets as appropriate; RESET_ONLY suppresses generated dependents. A wire echo
can still be decoded as RESET, so RESET_ONLY does not promise unchanged local
or physical state. The reset tool sends full RESET once. No persistent held-RESET
API or separate scheduler is added. Existing finite AUX1 timing remains available
for engine-specific manual gestures. A refuelling sound is not assumed equivalent
to held RESET/AUX1,0, and no fuel level is invented.

Train reads preserve the condensed `components` map and add ordered
`consist_members`, head address, programmed member address/record number,
position/orientation, horn/dialogue masks, TrainLink/accessory flags, and resolved
engine identity/Bluetooth/protocol evidence. Unknown membership remains `null`,
known empty membership remains `[]`, and unresolved/record-mismatched members
remain visible. Resolution never changes a programmed member 37 into 737 merely
because four-digit addresses are generally preferred. Upstream D4 decoding can
omit unavailable record references before public train state exposes them; the
response discloses that limitation rather than inventing omitted members.

These additions are read-only train understanding, not train creation, assignment,
or programming. Boost and Brake operating support remains deferred for the
user's further research. Tests use inert buffers and mocked transports; no layout
commands are sent by the suite.

## Shared environment settings

With the updated PyTrain package installed, the app merges `LIONEL_API_KEY`,
`PROD_INFO_URL`, and `OPENAI_API_KEY` from the configuration cache's `shared.env`
before reading its local `.env`. Other settings remain local. Point every app at
the same absolute `PYTRAIN_CACHE_DIR`; the common file is
`$PYTRAIN_CACHE_DIR/config/shared.env` (`CONFIG_CACHE_DIR` overrides this location).
Seed it with `pytrain-env seed --from /path/to/.env`; repeat for additional source
files to fill missing keys, or add `--replace` to update existing shared values.
Explicit process environment overrides still win at runtime. Restart consumers
after changes. The existing trusted-LAN cache connection pulls only these three keys from the
selected PyTrain server; it adds no encryption, certificates, or client setup. See [PyTrain shared environment documentation](https://github.com/cdswindell/PyLegacy/blob/master/doc/shared-environment.md).

### Embedding and Python releases

Use the [shared embedding API](doc/shared-interfaces.md) for host selection,
transcription and command-service contracts. Existing Mac/Deck adapter imports
remain compatible. See [Python releases](doc/releases.md) for build-only workflow
validation, version/tag checks and PyPI Trusted Publishing. Native speech runtimes
and model caches remain part of application packaging, not the Python wheel.
