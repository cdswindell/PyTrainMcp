# Natural-language command processing (Phase 1)

The CLI and reusable interpreter use **existing MCP tool schemas** as the
contract. A language model selects tools and supplies arguments; PyTrainMcp
validates and executes them locally using the existing backend. Neither the
AI provider nor the text console implements Lionel protocols or opens another
Base connection inside PyCab.

## Set up on macOS or Linux

In your PyTrainMcp checkout and activated virtual environment:

```bash
python -m pip install -r requirements.txt
python cli/pytrain-chat.py --help
```

The source launcher imports the checked-out code and starts the sibling
`cli/pytrain-mcp.py` in the same Python environment for native operation.
No editable install of PyTrainMcp is required. If using an installed package,
substitute the `pytrain-chat` command for `python cli/pytrain-chat.py` in
all examples. Both entry points accept the same arguments.

Every named option accepts a single dash, including `-demo`, `-write`, `-model`,
`-ai-timeout`, `-startup-timeout`, `-command`, `-history-turns`, `-trace`,
`-engine`, `-train`, `-no-control-context`, and `-help` (or `-h`). Existing double-dash forms remain
supported. For example:

```bash
cli/pytrain-chat.py -write -engine 37 -trace
cli/pytrain-chat.py -demo -command "Which engines are in the roster?"
```

Connection options also support `-client`, `-discover`, `-server`, `-base`,
`-ser2`, `-echo`, and `-debug`. The standalone MCP launcher follows the same
convention for its options, including `-write`, `-startup-timeout` and `-version`.

1. Create an API project and API key at [OpenAI API keys](https://platform.openai.com/api-keys).
   Enable API billing if needed; API usage is billed independently of ChatGPT.
2. Put your key into the process environment as `OPENAI_API_KEY` (prefer your
   OS or shell secret manager). For a temporary Bash/zsh terminal session,
   enter it without printing or saving it to shell history:

   ```bash
   read -s OPENAI_API_KEY
   export OPENAI_API_KEY
   ```

   Alternatively, create a local `.env` file:

   ```dotenv
   OPENAI_API_KEY=your-key-here
   # Optional:
   PYTRAIN_MCP_MODEL=gpt-6.1-terra
   ```

   `pytrain-chat` loads this file automatically before initializing the AI provider.
   The source launcher uses the checkout root's `.env`, even when launched from
   another directory. The installed command uses only the current directory's
   `.env`; neither searches parent directories. Existing environment variables
   take precedence, and `--model` overrides the model from either source.
   Values are read as data, with no shell execution or variable interpolation.
   A missing `.env` is fine. The standalone MCP server and reusable provider do
   not load `.env` files, and the chat console does not forward the API key to
   its MCP subprocess.

   `.env` is already ignored by Git. Restrict access with `chmod 600 .env` on
   macOS/Linux. Never commit the key or put it in config.toml, a Flatpak manifest,
   application logs or shared command history.
3. Start with `python cli/pytrain-chat.py --demo --write --trace`. Demo needs the AI API
   but never contacts real trains. `--write` is necessary to simulate controls.

By default the console uses `gpt-6.1-terra`. Specify `--model MODEL` or set
`PYTRAIN_MCP_MODEL` to override it with a function-calling Responses API
model available to your API project. The adapter sends normal function tool
definitions, not a remotely hosted MCP endpoint. See the
[OpenAI function-calling guide](https://developers.openai.com/api/docs/guides/function-calling).
The adapter requests `store=False`; this is not a guarantee of zero provider
data retention. Check your API project's data controls and policies.

Before opening an MCP/layout connection (including demo startup), the console
checks the configured model with the OpenAI model-retrieval endpoint. This uses
your API key and sends the model ID, with no prompt, inference, or layout data.
A missing/inaccessible model, authentication failure, or network error stops
startup with a diagnostic and model-override instructions. The check uses
`--ai-timeout`, makes no automatic retries, and never switches models.
This confirms model visibility/access; it does not guarantee Responses API
compatibility, tool calling, billing quota, or continued availability afterward.
The standalone MCP server and reusable interpreter do not run this check.

Restart the console after editing `.env`; it is read once at startup.
If an AI request fails, the console reports a fixed diagnostic for authentication,
permissions, model/resource access, request rejection, or API limits when the
service supplies that status. Quota errors point to API billing/credits.
Raw provider error bodies and credentials are never printed. Use `--demo` to
check AI configuration without connecting to the layout.

Use `/quit`, `quit`, or `q` to exit the interactive console (case-insensitive).
These commands are handled locally and are never sent to the AI provider.

## Try the simulated layout

```text
PyTrain [no selection]> Which engines are on the layout?
PyTrain [no selection]> Set the Santa Fe's momentum to high.
PyTrain [no selection]> /engine 60
PyTrain [engine 60]> Blow this engine's whistle twice.
PyTrain [engine 60]> Bring this engine up to restricted speed.
PyTrain [engine 60]> What is this engine's reported speed?
PyTrain [engine 60]> /clear
PyTrain [no selection]> /quit
```

These are sample inputs, not a recording of a live AI response. Demo controls
record simulated events; not all demo actions update the reported component
state, and no physical operation is confirmed. The `--trace` flag reveals
MCP call arguments and actual structured results. Without trace, write receipts
are still shown. A one-shot invocation is useful for queries:

```bash
python cli/pytrain-chat.py --demo --command "Which switches are configured?" --trace
```

## Toggle PyTrain command echo while running

Use `/echo` or `/echo on` to enable native TMCC/PDI command echoing, and
`/echo off` to disable it. `/noecho` and `/echooff` also disable it. Plain phrases
work too, case-insensitively:

| Enable | Disable |
|---|---|
| `enable echo` | `disable echo` |
| `enable command echo` | `disable command echo` |
| `turn on command echo` | `turn off command echo` |
| `turn command echo on` | `turn command echo off` |
| `echo on` | `echo off` |

`echoing` can be used instead of `echo`; `PyTrain command echo` is also accepted.
Bare `/echo` enables rather than toggles, so repeating it is safe. These complete
commands are handled locally, without AI inference, layout commands, or live-write
approval. They do not alter your selected/remembered engine or conversation
history. They work with read-only layout access. A failed change is reported
without retrying or falling back to the language model.

This controls only the native PyTrain runtime owned by this console's MCP
subprocess, via PyTrain's public `echo` property and actual listener subscriptions.
It does not restart the runtime, reconnect to the Base, or change the upstream
server/other clients. Echoed native commands appear on stderr. `-echo` still
enables echo at startup; `-trace` separately displays MCP tool calls/results.
Echo is unavailable in demo mode. Restart an older MCP subprocess if it lacks
the new `set_command_echo` session tool. Attached runtimes leave diagnostics to
the host application and do not expose this tool by default.

## Conversational follow-ups

The console keeps up to **six successful query exchanges**, within **12,000
characters** of JSON-encoded history. For example:

```text
PyTrain [no selection]> What diesels do I own?
PyTrain [no selection]> Exclude switchers.
PyTrain [no selection]> Show road numbers and TMCC IDs separately.
```

Recent questions and answers supply background for the current request. Tools
are queried again for current roster/state facts. The oldest whole exchanges
are removed when either limit is exceeded; an oversized exchange is omitted.
Use `--history-turns N` (0–20) to change the number retained, or
`--history-turns 0` to disable history. `/clear` clears both history and selection;
`/engine ID` and `/train ID` also clear history. Restarting starts fresh.

History clears after control attempts, errors, ambiguous/blocked requests, and
cancellation. It never retains tool calls, tool receipts, reasoning, or approval
callbacks. Remembered text is untrusted background, not proof of current state
or authorization. Control targets come from the current request, explicit host
selection, or the separately verified last approved control target described below;
query history never selects a control target. Name/road-number resolution, schema checks, write permissions,
per-call approval, duplicate checks and uncertain-delivery handling still apply
on every request. No action is automatically retried or approved by history.

History is kept in this console's memory, never written to disk by the
application, and is sent to the AI provider with subsequent requests. It can
include roster data repeated in answers; use `/clear` or disable history when
you do not want that context sent. Existing provider data policies still apply.
One-shot commands start with empty history, and separate interpreter instances
do not share it.

Descriptive control targets such as "Amtrak switcher" can combine road-name
words with the roster's reported engine type/class. This does not infer equipment
types from model names: missing metadata or multiple distinct matching identities
requires clarification. Corroborated Bluetooth identity grouping and exact TMCC
ID precedence still apply. A resolved target still passes the local write-approval policy below.

## Follow-ups to approved controls

After a completed request with approved, submitted/simulated controls for one
engine or train, the console remembers that target separately from query history:

```text
PyTrain [no selection]> Start up my Amtrak switcher
Submit this command? [y/N] y
PyTrain [last engine 737]> Shut her down
Submit this command? [y/N] y
```

The remembered target supplies identity context for pronouns such as "her" or
"it", never a command or an approval. A named, approved control replaces the
previous conversational target, even if an older explicit selection was active.
A subsequent `/engine ID` or `/train ID` explicitly replaces that target.
The current request can explicitly name a different target. For a control using
pronouns (her/him/it) or "this/that engine/train", a proposed engine/train address
that differs from the verified reference target is blocked before approval.
The interpreter re-reads the exact target before using it in a subsequent
request and checks identity before and after approval, immediately before
submitting a control. Changed/missing identity evidence or train membership,
read failures, denial, errors, uncertainty, and cancellation clear the target.
Checks use the normal tool timeout and count toward the per-request tool limit.
These are snapshot checks, not a guarantee against a change after verification
or proof of physical execution.

Requests controlling multiple distinct targets or non-engine/train equipment do
not establish a remembered target. `/clear`, `/engine ID`, `/train ID`, and a
restart clear the pronoun reference. One current target is kept separately from
the session startup inventory described below.
`-history-turns 0` disables query history independently; use
`-no-control-context` to disable remembered control targets. Embedded
interpreters opt in with `remember_control_target=True`; call `clear_context()`
when changing runtime or when all contextual state should be forgotten.

## Engines started during this session

The console also keeps up to **64 startup submission identities**, independently
of the current/pronoun target and query history. Starting the Amtrak switcher,
then Biden, does not forget the Amtrak. If you later say "shut down the Amtrak",
the interpreter can narrow a fresh, ambiguous roster search to the one matching
identity started during this session. It records approved startup commands that
returned submitted/simulated in completed requests; it does not claim engines
are physically running. Shutdown submissions remove the matching session entry.

Only a single matching session identity can disambiguate a name. Two started
Amtrak engines still require clarification. Changed identities, Bluetooth
collisions, conflicting metadata and ambiguous addresses are never overridden.
The full roster candidates remain in trace receipts, with
`resolution_source="session_startup_submission"` marking local narrowing. The
selected engine is freshly checked before and after a new approval, and a model
proposal for an unrelated current engine is blocked.

`/engine` and `/train` change current focus without erasing startup receipts.
`/clear`, restarting, `clear_context()` and cancellation discard the session
inventory. Errors clear the pronoun reference; affected uncertain controls and
stale identities are removed while unrelated startup records can remain.
`-no-control-context` disables both target and startup-context memory. Entries
are scoped to one interpreter and kept only in RAM; the oldest is evicted when
the 64-entry bound is exceeded. Corroborated address aliases share one entry.
Compact identity/receipt data is sent to the AI provider as background for later
requests, never as authorization. Commands from other controllers are not
tracked, and speed zero is not interpreted as shutdown.

## Connect to the real layout

```bash
# Source requirements include PyTrain; to install/upgrade it separately:
python -m pip install --upgrade 'pytrain-ogr-nogpio>=2.20.2,<4'
python cli/pytrain-chat.py -client --trace
python cli/pytrain-chat.py -server YOUR_PYTRAIN_SERVER --trace
```

Replace the address and optionally supply a TCP port. Once queries work, use:

```bash
python cli/pytrain-chat.py -server YOUR_PYTRAIN_SERVER --write --engine 60 --trace
```

The console uses the usual PyTrain startup conventions:

| Arguments to `pytrain-chat` | Runtime behavior |
|---|---|
| None or `-client` | Discover a running PyTrain server; client mode. |
| `-server HOST[:PORT]` | Connect to a specific PyTrain server; client mode. |
| `-base [IP[:PORT]]` | Start a PyTrain server connected to Base 3; discover it automatically if no IP is given. |
| `-base [IP[:PORT]] -ser2` | Connect to Base 3 and LCS SER2 in server mode (PyTrain's default serial settings). |
| `-echo` | Echo received TMCC/PDI commands. |
| `-debug` | Enable native PyTrain debug logging. |
| `--demo` | Use fictional, simulated state; no native runtime. |

The original long options (`--discover`, `--server`, `--base`) remain
available; `--client`, `--ser2`, `--echo`, and `--debug` are also aliases.
Connection modes are mutually exclusive. SER2 requires Base mode, and
native diagnostics are not available in demo mode (use `--trace` instead).
The standalone native MCP server uses PyTrain's logging manager, with a single
console handler on stderr and the usual PyTrain file log. Native echo and
logging go to stderr; `--trace` separately shows AI/MCP
tool calls and results. Normal PyTrain defaults are retained for serial
settings. Never select direct Base mode while another server is managing
that Base. The dedicated stdio MCP subprocess owns the native runtime. This is not
a network-facing MCP server. Speed increases show the exact tool name/arguments
and require an affirmative interactive terminal response. Other available controls
use the local policy below and skip the prompt by default. Piped input cannot authorize live writes. The operator
should verify the target, exact arguments and physical layout before confirming.
Do not rely on the AI for emergency stopping. Normal PyTrain/PyCab controls
remain independent of the AI service.

## Faster simple controls

The consoles parse bounded exact command forms on an explicitly selected,
freshly remembered, or freshly resolved named engine/train locally. `Reset`, `Ring the bell once`,
`Shut her down silently`, `Stop` and `set her to slow speed` avoid interpretation
model requests and use a local receipt acknowledgment. They retain discovered
schema validation, identity reads, write permission and the console approval
policy. `Fire up Biden`, `start my Amtrak switcher` and `set Biden to slow speed`
use the existing roster resolver before proposing the control. Missing/ambiguous
names block and request clarification; names never default to the selected engine.
Unrecognized compound/conditional requests keep the full model path; no local prefix is executed. Use `-no-fast-controls` to disable this optimization.
See [voice latency and supported forms](voice.md#faster-selected-target-controls).

`Blow the horn`, `sound her whistle`, `blow Biden's horn`, `turn the cab lights on`
and `toggle my Amtrak switcher's cab lights` also use local planning. Repeated
basic blasts use one `blasts=N` MCP request with explicit burst and pause timing;
crossing and lighting retain their
protocol requirements. Only explicitly supported lighting nouns and catalog
variants are mapped. See [sound and lighting forms](voice.md#horn-whistle-and-lighting-fast-controls).

Absolute direction, native momentum presets/numeric levels and explicit train
brake levels also use local planning. Examples: `put her in reverse`, `set Biden's
momentum to high`, `set train brake to 3` and `release the brakes`. Direction sends
the native command without a speed-zero prerequisite or extra stop/speed command.
Momentum and brake range/protocol restrictions still apply. Generic target
labels such as the trailing `engine` in `my Biden engine` are normalized before
roster resolution. See [driving forms](voice.md#direction-momentum-and-train-brake-fast-controls).

Coupler release, protocol-specific smoke, RPM/labor/effects/overall-volume up/down,
explicit switch and route IDs, and up to three fully recognized compound clauses
also use local planning. `Louder` and `quieter` adjust overall volume. Compound
requests preflight all targets and schemas before the first write, then submit in
order without waiting for physical completion or dialog timing. Later failure
stops further controls and cannot undo earlier submissions. See
[compound requests](voice.md#compound-fast-requests) and
[additional controls](voice.md#couplers-smoke-relative-sound-controls-and-layout-commands).

`Shutdown all engines` is an explicit standalone fast command for immediate
Legacy and TMCC/CAB-1 engine broadcast shutdown. It runs without a confirmation
prompt under the default interactive `-write` policy (`-confirm-all` still prompts).
It requires no selected engine and cannot be inferred from a subset or individual
engine request. Broadcasts in compound requests are not enabled. Read-only and
backend checks remain; a queued receipt does not prove physical execution.
See [shutdown-all behavior](voice.md#compound-fast-requests).

`Stop all engines` is also a standalone no-prompt fast control in interactive
`-write` mode. It sends the existing Legacy/TMCC engine speed-zero broadcast and
preempts ramps without shutdown or HALT. It needs no selected engine, keeps
startup submissions, and retains authorization, explicit global intent and
uncertain-delivery checks. See [stop-all behavior](voice.md#stop-all-engines).

## Startup and shutdown dialogue

"Start up silently" and "shut her down silently" request the native immediate
sequence: `START_UP_IMMEDIATE` or `SHUT_DOWN_IMMEDIATE`. Here "silently" means
without startup/shutdown dialogue, not muting engine sounds. No extra sound-off
command is needed. "Silently", "without dialog", "without dialogue",
"without announcements", "immediate", and "immediately" all select this same
immediate sequence for either startup or shutdown.
Explicit requests for dialogue select the delayed sequence (`START_UP_DELAYED`
or `SHUT_DOWN_DELAYED`, Legacy only). Unqualified requests retain `auto`, which
chooses delayed for Legacy and immediate for TMCC/CAB-1. An explicit request to
mute sounds is a separate operation.

## Confirmation policy

Both consoles require `-write` and an interactive terminal for live controls.
Only requests that increase engine/train speed require confirmation by default.
Startup, shutdown, reset, stop, direction, sounds, switches, routes, accessories,
and other available controls run without a prompt after validation.

Numeric and named speed requests use a fresh native speed preview. Named speeds
use PyTrain's own protocol tables, also used when dispatching the command. The
requested steps are compared with reported current speed and any lower pending
target; cancelling a deceleration therefore still requires approval. Zero and
`stop_hold` need no prompt. If a positive speed change cannot be classified from
fresh state, it requires confirmation. Reported steps do not confirm physical
movement. These are snapshots, not an atomic guarantee against later changes.

The local policy cannot expand the tool allowlist. Native `reset_engine` is
available with writes enabled; factory/programming and broadcast reset tools
remain outside the interpreter's allowlist. Schema checks, target resolution,
reference binding, fresh identity checks, duplicate prevention and uncertain
receipt handling still apply. Commands are not automatically retried.

Use `-confirm-all` (or `--confirm-all`) to confirm every live write:

```bash
cli/pytrain-voice.py -write -confirm-all
cli/pytrain-chat.py -write -confirm-all
```

Demo controls remain simulated. Embedded hosts still supply their own approval
callback; this default policy belongs to the standalone consoles.

### Selecting by voice or text

Say or type `Select the Amtrak switcher`, `choose engine 737`, or `select train 1`.
The console resolves the target directly, without asking the language model, and
shows `[engine 737]` after a unique resolution. Subsequent requests such as
`Reset` receive that explicit selection. Missing or ambiguous selections clear
focus and request a more specific target. Merely discussing an engine does not
select it. `/engine`, `/train` and `/clear` continue to work as before.

## Use from a host application

The provider-neutral class is reusable by an application that already has
a connected MCP Client. To share an initialized PyTrain runtime, use the
embedded API (with the OpenAI SDK available; do not install another PyTrain distribution):

```python
from mcp import Client
from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.providers.openai import OpenAIProvider
from pytrain_mcp.server import create_attached_server


async def ask_layout(runtime, message, tmcc_id):
    provider = OpenAIProvider()
    try:
        async with Client(create_attached_server(runtime)) as client:
            processor = CommandInterpreter(client, provider)
            return await processor.execute(message, context=CommandContext("engine", tmcc_id))
    finally:
        await provider.aclose()
```

For writes the server and interpreter both need `write=True`, and the host
must provide an async `approve(invocation) -> bool` function that reviews the
actual proposed tool and arguments. The interpreter will not perform an
unapproved write. The host should run this work on its AI/MCP worker loop,
marshal GUI updates and approval requests through Qt signals, and snapshot
the current selection at the start of a request. Do not move the physical
throttle, brake, or HALT inside the AI path.

The `ModelProvider` protocol creates a new `ModelSession` for an utterance.
Its asynchronous `next(outputs)` method returns text or typed ToolCall
proposals; the interpreter returns structured tool outputs with their original
call IDs. This enables future providers and deterministic test providers without
an OpenAI dependency. Each request uses a fresh provider session. Reusable
interpreters are stateless by default; pass `history_turns=6` to enable bounded
query history (and optionally `history_chars=12000` to set its character budget).
Call `clear_history()` between query topics and `clear_context()` when changing
runtimes or explicitly reselecting a target, including the same address. Selection
changes also clear contextual state automatically. The standalone
[voice console](voice.md) reuses this pipeline; PyCab UI integration remains future work.

## Limits and privacy

* The interpreter only presents explicitly supported layout tools with the right
  read/write annotations, not future administration or arbitrary CLI execution.
* The consoles use at most eight rounds and sixteen tool calls per utterance
  (embedded interpreters default to twelve tool calls); malformed calls, ambiguous/missing resolver results, duplicate write
  invocations, denied approval and MCP errors stop that utterance.
* AI failure before a command stops execution; an interrupted or timed-out native
  write can have uncertain delivery. Do not automatically retry it. A submission
  is not physical confirmation. A later rejection cannot roll back earlier writes.
* The model can misunderstand an instruction. Model text and roster labels are
  untrusted. Confirm real write arguments before sending; output receipts are
  independent of the model's interpretation. No API key is passed to the tools.
* Commands, retained query history, selected ID/scope, schemas, and returned roster/state/catalog data can
  be transmitted to the AI provider; `--trace` also displays local results.
  The explicit demo mode avoids sending real layout state.
* All unit tests use scripted providers, in-memory MCP/demo or mocked HTTP
  transport. Running tests requires no real API key, network request or layout.

```bash
tox -p
PYTHONPATH=src python -m pytest tests/test_interpreter.py tests/test_openai_provider.py tests/test_chat.py tests/test_source_launchers.py
```

The optional SDK HTTP contract test requires the OpenAI extra; without it, that
test is skipped. CI installs the extra in its native compatibility job.
