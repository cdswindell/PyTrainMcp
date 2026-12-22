# Standalone voice console (Phase 2, first milestone)

`pytrain-voice` records one utterance on demand, sends it to OpenAI transcription,
and routes the completed text through the same console and `CommandInterpreter`
as `pytrain-chat`. It shares roster resolution, bounded query history, session
startup identities, echo commands, identity revalidation and live approval.
No PyCab/Qt or Flatpak changes are part of this milestone.

## Install and start on your Mac

Use the existing Python environment and source checkout:

```bash
source /Users/davids/Documents/dev/PyTrainMcpEnv/bin/activate
cd /Users/davids/Documents/dev/PyTrainMcpEnv/PyTrainMcp
python -m pip install -r requirements-voice.txt
cli/pytrain-voice.py -help
cli/pytrain-voice.py -demo -voice-timings
```

No installation of PyTrainMcp itself is required. Package installations can use
`pip install 'pytrain-mcp[voice,native]'` and the `pytrain-voice` entry point.
`OPENAI_API_KEY` is loaded from the environment or the same `.env` file used by
the text console. Existing environment values take precedence. API usage is
billed separately from ChatGPT.

The initial console uses **Enter to start, Enter again to stop** a single
recording. This is an explicit record-on-demand workflow; hold-to-talk button
bindings and streaming are later work. At each prompt you can instead type a
normal command, including `/engine`, `/train`, `/clear`, `/echo`, or `q`.

1. Press Enter at the idle prompt to open the microphone.
2. Speak a short command or question.
3. Press Enter to stop and send that recording for transcription.
4. Read the displayed `Heard: ...` text. Queries proceed through the interpreter;
   speed increases show the exact command/target and require typed approval.
   Other available controls run without a prompt by default; use `-confirm-all` to confirm every live write.
5. Type `q` to exit while idle.

Typing any text and pressing Enter *during recording* cancels that utterance
without uploading it. Ctrl-C/EOF stop recording and close the microphone. The
recorder discards audio on timeout, overflow, invalid data or inaudible input;
it never submits a truncated command automatically. The default capture limit
is 20 seconds (`-capture-seconds 1` through `60`). Use short utterances.

The Mac may ask the terminal/hosting application for microphone permission.
Grant it only when you choose to use voice. `-input-device DEVICE` accepts a
PortAudio device index or name; list available devices with:

```bash
python -c 'import sounddevice; print(sounddevice.query_devices())'
```

The console's cancellable terminal input currently targets macOS/Linux terminals.
Microphone access and end-to-end live API behavior require operator testing;
offline tests do not establish real-world microphone accuracy or latency.

## Models, latency and data

The default transcription model is `gpt-transcribe`, following the current
[OpenAI file-transcription guide](https://developers.openai.com/api/docs/guides/speech-to-text).
Choose another compatible model with `-transcription-model MODEL` or
`PYTRAIN_MCP_TRANSCRIPTION_MODEL`. The natural-language model is configured
separately with `-model`/`PYTRAIN_MCP_MODEL`. Both model-access checks run before
opening the layout connection. A text-only `-command TEXT` skips speech setup.
Both single- and double-dash argument forms work.

The microphone is opened only for an explicit recording. Audio is bounded mono
16-bit PCM/WAV, held in RAM and not written to files by the application. At stop,
the captured utterance is sent to OpenAI; credentials, layouts and rosters are
not added to the transcription request. The resulting text and normal command
context go through the existing language-model API path. OpenAI data controls
and retention policies apply; this is not a claim of zero provider retention.
There is no continuous listening, background capture or automatic upload retry.

Speech can be misrecognized. The complete transcript is shown before processing;
the local command policy requires approval for speed increases and positive
speed changes that cannot be classified. All controls undergo identity and schema
checks. `-confirm-all` restores prompts for every live control. A transcription
failure, cancellation or unusable transcript never becomes an interpreter call.
Do not use voice as the emergency-stop path; normal physical controls remain
available independently.

Each provider keeps its API client open across utterances. `-voice-timings`
reports capture duration, transcription duration, and total interpretation/control
including approval. It also breaks that total into MCP discovery/state/control,
model requests, and approval (including speed preview). These phase durations
exclude some local parsing/validation work and need not sum exactly to the total.
The diagnostic shows `local path | model requests: 0` for supported local commands;
model fallback shows the actual number of model requests. Approval time includes
operator waiting. These measurements help separate network/model costs from
local control and time spent approving. This first milestone uploads a completed
recording; it makes no low-latency guarantee. Streaming transcription while
speaking, real Deck latency measurements, optional local recognition and spoken
responses remain follow-up work. Never execute partial transcripts for speed.

## Live client and future Steam Deck

After testing demo transcription, use a running PyTrain server:

```bash
cli/pytrain-voice.py -server YOUR_PYTRAIN_SERVER -voice-timings
cli/pytrain-voice.py -server YOUR_PYTRAIN_SERVER -write -voice-timings
```

All normal chat startup flags remain available. Keep the manual controller handy
and approve only the intended target and operation. Voice does not connect
directly to the Base unless you explicitly choose the normal `-base` mode.

The Deck will capture microphone audio locally and can use the same OpenAI
transcription provider. Local recognition can replace the `Transcriber` protocol
later. `Recorder`/`VoiceInput` keep capture and text interpretation separate.
Python sounddevice bundles PortAudio for pip installations on macOS/Windows;
Linux may need a system PortAudio library (often `libportaudio2`). See the
[sounddevice installation guide](https://python-sounddevice.readthedocs.io/en/latest/installation.html).
For a PyCab Mac source install, combine its base requirements with its
`requirements-voice.txt` add-on. Choose either standard PyTrain or the no-GPIO
base, not both. MCP's own source requirements and `native` extra select
`pytrain-ogr-nogpio>=2.20.2,<4`; Deck packaging uses that same distribution.
Actual Deck microphone routing, hold-to-talk controls and packaging still need
Deck testing. The [shared session controller](session-controller.md) and public
PyCab selection bridge are available. The optional voice UI and Flatpak changes
are the [next integration stage](steam-deck-integration.md); use only one
compatible PyTrain distribution per environment. On the Deck this optional
feature will require its designated `.env` key and provide no typed-command UI.

## Offline tests

The suite uses synthetic WAV bytes, injected audio streams, fake providers,
mocked SDK HTTP transports and inert MCP demo backends. It never opens a real
microphone or sends audio/commands to a real service/layout.

```bash
PYTHONPATH=src python -m pytest tests/test_voice.py tests/test_source_launchers.py
```

Say `Select the Amtrak switcher` to set console focus before `Reset` or other
follow-ups. A unique resolver result updates the displayed selection.

## Faster selected-target controls

Both voice and text consoles recognize a bounded set of complete commands, including up to three recognized clauses,
locally when an engine/train is selected, freshly remembered from a
successful control, or explicitly named in the command. Examples:

| Command | Operation |
|---|---|
| `Fire up Biden` / `start my Amtrak switcher` | Resolve name, then normal startup |
| `Shut my Amtrak switcher down silently` | Resolve name, then immediate shutdown |
| `Set Biden to slow speed` | Resolve name, then approved named speed |
| `Ring Biden's bell once` | Resolve name, then bell ding |
| `Reset` | Native reset |
| `Ring the bell once` | Bell ding |
| `Turn the bell on` / `bell off` | Bell state |
| `Start up silently` / `fire up immediately` | Immediate startup |
| `Shut her down without dialog` | Immediate shutdown |
| `Stop` | Selected-target immediate speed zero |
| `Set her to slow speed` / `set speed to 10 steps` | Named/numeric speed |

The immediate aliases include silently, without dialog/dialogue, without
announcements, immediate and immediately; delayed selects delayed. Unqualified
startup/shutdown retains auto. Normal case, spacing, trailing sentence punctuation
and a polite please are accepted. This is exact parsing, not fuzzy matching.

These commands make **zero interpretation-model requests** and acknowledge the
actual MCP receipt locally. Transcription still uses OpenAI, and the model-access
check still runs at startup. Commands still pass through the same discovered
schemas, write permission, fresh target identity reads before/after approval,
speed-increase approval, tool limits and uncertain-delivery handling. This works
with `-confirm-all` too. `-no-control-context` disables remembered-target use but
still allows local commands on an explicit selection, with fresh identity reads.

Named forms cover startup (`start`, `start up`, `startup`, `fire up`), shutdown,
reset, stop, named/numeric speed and possessive bell commands. They call the
existing `resolve_engine` tool with a literal name/description, then check the
resolved identity against fresh state before approval. Correlated aliases and
session-startup narrowing retain the same rules. Ambiguous/missing names request
clarification; they never fall back to the current selection or retry via the
model. No nickname/spelling guesses or roster cache are introduced.

Use `engine 88`, `locomotive TMCC ID 737` or `train 1` for explicit addresses;
a bare number is resolved as a roster query, never inferred to be a TMCC ID.
Names default to engine scope; prefix `train` for a named train. The newest
successful named control becomes the remembered target for `her`/`it` follow-ups.

A missing unnamed target, unrecognized compound/conditional request, contextual target such as
"the other locomotive", or wording outside this grammar goes to the existing
model path in full; no fragment is executed locally. Failed local execution is
never retried through the model. Selecting first remains optional for named
commands and useful for bare follow-ups.
`-no-fast-controls` (also `--no-fast-controls`) restores model interpretation for
all controls; embedded interpreters opt in with `fast_controls=True`.

Compare the same selected-target commands with and without `-no-fast-controls`
using `-voice-timings`. No real-layout latency target has been established yet.

## Remaining fast-path limits

| Request | Current handling |
|---|---|
| Roster/state questions and follow-up filtering | Model and read tools |
| Relative speed such as "a little faster" | Model; normal speed approval still applies |
| Quilling/alternate horn variants, custom sound duration, special lighting patterns | Model and existing control tools |
| Relative direction and momentum/brake adjustments; other effects | Model and existing control tools |
| Named switches/routes and accessories | Model and existing control tools |
| Unsupported compound wording, conditions or delayed execution | Model, subject to existing tool limits and availability |
| Unclear/ambiguous named target in a recognized local command | Clarify; no write or model retry |

The fast path does not add fuzzy names, general scheduling,
background automation or execution of partial transcripts. Explicit stop-all and shutdown-all
are exposed as broadcasts; other broadcast/programming tools remain outside the
interpreter's current control allowlist.
Relative driving adjustments and couplers are possible future local additions.
Streaming transcription and Deck input handling address separate parts of voice
latency.

## Horn, whistle and lighting fast controls

Horn and whistle use the existing `blow_engine_horn` tool; they are vocabulary
aliases, not different guessed native commands. Basic forms select native variant
`one`; crossing forms select the fixed `grade_crossing` sequence.

| Selected-target example | Named-target example |
|---|---|
| `Blow the horn` | `Blow Biden's horn` |
| `Sound her whistle` | `Sound my Amtrak switcher's whistle` |
| `Toot the whistle twice` | `Blow the horn on Biden 3 times` |
| `Sound the crossing horn` | `Sound the crossing whistle on Biden` |
| `Turn the cab lights on` | `Turn Biden's cab lights on` |
| `Turn off her cab light` | `Turn off the cab lights on Biden` |
| `Toggle the cab lights` | `Toggle my Amtrak switcher's cab lights` |
| `Set the work lights to automatic` | `Set work lights on Biden to automatic` |

`Blow`, `sound`, `honk` and `toot` are accepted, as are bare `horn`/`whistle` with
a selected target. `Once`, `twice` and numeric `1 times` through `20 times` select
one MCP request with `blasts=N`. The server schedules 0.3-second native horn
bursts with 0.7-second pauses (start offsets 0, 1, 2... seconds); no duplicate model
tool calls are sent. Packet `timing.repeat` is not an audible blast count: upstream
PyTrain queues those copies with the same delay. `blast_seconds` and
`pause_seconds` can be adjusted through the tool if the decoder needs different
spacing. An audible result still needs checking on the layout. Repeated crossing sequences and custom duration/delay/quilling variants
remain on the model path. Native timing/minimums still govern actual execution.

Lighting nouns are cab, car, ditch, doghouse, locomotive/loco marker, tender
marker, ground, hazard, Mars, Rule 17/Rule seventeen, strobe and work, followed by
`light` or `lights`. `Turn ... on/off`, `turn on/off ...`, `set ... to auto/automatic`
and `toggle ...` map only to corresponding entries already present in the native
catalog. Unsupported combinations such as ditch auto or work toggle defer in full
to the model. Generic lights, marker lights without loco/tender qualification,
and special flash/pulse patterns are not guessed by the fast parser.

Headlight on, off and toggle requests each send one `aux_aux2_option_one` command
(Aux 2). Both “turn on the headlight” and “turn off the headlight” toggle it;
these requests do not guarantee an absolute on/off state. Named engine/train
owners use the same target resolution as other lighting commands.

These forms work for engine or train targets through the same target binding,
resolution, identity, schema and approval pipeline. Basic horn/whistle support
Legacy and TMCC/CAB-1. Crossing sequences and catalog lighting require Legacy;
unsupported protocols are rejected without substituting a different command.
Default live policy skips prompts for these controls; `-confirm-all` still asks.
Transcription still uses OpenAI, but supported interpretation and acknowledgment
make zero model requests.

## Direction, momentum and train-brake fast controls

| Selected-target example | Named-target example | Native operation |
|---|---|---|
| `Set direction to reverse` / `put her in reverse` | `Reverse my Biden engine` | Set absolute direction |
| `Forward` | `Set Biden's direction to forward` | Set absolute direction |
| `Set momentum to high` | `Set Biden's momentum to high` | Native momentum preset |
| `Set momentum to six` | `Set momentum on Biden to 6` | Numeric momentum 0–7 |
| `Set momentum to off` | `Set my Amtrak switcher's momentum to off` | Numeric momentum zero |
| `Set train brake to 3` | `Set Biden's train brake to 3` | Train brake level 0–7 |
| `Release the brakes` | `Release my Amtrak switcher's brakes` | Train brake zero |
| `Apply full train brake` | `Set Biden's train brake to full` | Train brake seven |

`Backward`/`backwards` are aliases for absolute reverse. A direction request
sends one native direction command, relying on its stopping behavior. The console
does not require a reported speed of zero, add a stop, or set speed. The former
speed-zero restriction was removed from both the dispatcher and model guidance.
A queued direction receipt does not confirm physical execution or stopping.

Momentum low/medium/high use the protocol's native presets. Numeric 0–7 and
momentum off require Legacy. Train braking uses explicit levels 0–7 and requires
Legacy; `release`/`off` means zero, `full` means seven. Spoken zero through seven
are accepted. The fast path does not guess a level for `apply brakes`, perform
relative changes, or infer that `go forward` requests only a direction change.
Unsupported phrases defer in full to the model. Schema and protocol checks remain
in place; no alternate command is substituted on failure.

These commands use the same selected/named engine/train binding, fresh identity
checks, write permission and approval policy. They do not prompt by default;
`-confirm-all` still requires approval. Unrecognized compound/conditional commands never run a
local prefix.

Generic component labels at the start or end of a named target are normalized:
`Fire up my Biden engine` resolves `Biden` in engine scope, and `my Amtrak switcher
locomotive` resolves `Amtrak switcher`. Names are still checked against the fresh
roster; no fuzzy name or equipment-type guesses are added. Conflicting labels
such as `train Biden engine` defer for interpretation rather than guessing scope.

## Couplers, smoke, relative sound controls and layout commands

These forms support selected or named engine/train targets:

| Examples | Operation |
|---|---|
| `Open the front coupler`; `fire Biden's rear coupler` | Native front/rear coupler release |
| `Set smoke to high`; `turn Biden's smoke off` | Smoke command selected for reported protocol |
| `RPM up`; `lower Biden's RPM` | One native RPM increment/decrement, not throttle |
| `Labor up`; `effects down`; `turn her effects up` | One native labor/effects step |
| `Volume up`; `turn down the overall volume` | Native overall volume step |
| `Louder`; `quieter`; `make Biden louder` | Overall volume aliases |

Labor and effects are interchangeable specifically for these up/down requests;
this does not rename smoke/pantograph/other effect controls. Native labor sequences
require Legacy and a known labor value (0–31); PyTrain recalculates at send time
and clamps within its native range. RPM and overall-volume steps use native
protocol commands, without a guessed absolute value or a speed change.

Legacy smoke supports low/medium/high/off. `Smoke on` requires an explicit level
for Legacy rather than guessing a density. TMCC/CAB-1 supports native on/off.
Smoke selection and protocol checks happen before compound writes. Unsupported
protocols/unknown labor stop the request; the model is not used as a retry.

Switch/route fast commands currently require explicit IDs 1–99:
`set switch 1 out`, `throw turnout 1 to straight`, `switch 1 through`,
`activate route 2`, or `fire route 2`. Straight/through/thru mean native thru;
out/diverge/diverging mean native out. Open/closed/toggle and named switches/routes
remain on the model path. A route can affect multiple switches; the console does
not infer track clearance or physical completion. Switch/route identity is read
at preflight and again before/after approval.

## Compound fast requests

Join up to three recognized clauses using `and`, `then`, `and then`, or `;`:

- `Start Biden then ring the bell once`.
- `Open Biden's front coupler then make him quieter`.
- `Start Biden then ring the bell once and set smoke to high`.
- `Set switch 1 out then activate route 2`.

Every clause must parse before any tool execution. All targets are preflighted,
all write schemas/duplicates are validated, and the tool budget is checked before
the first write. Later unnamed engine clauses inherit the preceding engine
resolved within this request. A pronoun/implicit engine clause after a switch or
route is ambiguous and defers the whole request to the model.

Writes submit in order, with fresh identity and approval checks per control.
Only speed increases/unknown positive speed changes prompt by default;
`-confirm-all` still prompts for each write. A later denial or delivery error
stops the remaining clauses, but earlier queued commands cannot be rolled back.
There is no automatic retry. Duplicate write requests retain the existing block.

`Then` means submission order, not waiting for physical completion. It does not
wait for a horn pattern, startup/shutdown or dialog to finish. Dialog lengths are
not estimated; a decoder may ignore another dialog while speech is in progress.
Conditional requests, timed dependencies and partly recognized compounds use the
model path in full, with no locally executed prefix. Console limits are eight
rounds and sixteen tool calls; embedded interpreters retain twelve unless configured.

`Shutdown all engines` is now supported as an explicit standalone fast command.
It sends immediate engine-address 99 shutdown for Legacy and TMCC/CAB-1, without
an engine-99 roster lookup, per-engine fan-out, TRAIN99, HALT or layout power.
`Shut all engines down`, `shutdown every engine`, and silent/immediate aliases
are accepted too. It does not depend on a valid remembered/selected engine.

With `-write` in an interactive live console it runs without a confirmation
prompt under the default policy. `-confirm-all` remains an explicit strict override.
Read-only/noninteractive and backend connection/runtime checks still apply.
The model may use the tool only when the full current request explicitly asks for
a standalone layout-wide shutdown; subset/individual/question/conditional and
compound requests cannot select this broadcast. It cannot add other writes or
repeat the broadcast under the same request. Other global tools remain unexposed; stop-all is described below.

A submitted or uncertain broadcast invalidates remembered startup submissions and
last-control assumptions. Physical shutdown is not confirmed and failures never
retry automatically. For a broadcast inside a compound, ask separately instead.

A timing line showing `preflight path | model requests: 0` means interpretation
never started. Initialization diagnostics identify the stage and exception class
without exposing exception payloads.


## Stop all engines

Say `stop all engines`, `stop all the engines`, `stop all my locomotives now`,
or `stop every engine immediately`. This is an explicit standalone fast command
with zero interpretation-model requests and no default confirmation prompt in
interactive `-write` mode. `-confirm-all` remains an explicit strict override;
read-only, terminal and backend runtime checks still apply.

It uses the existing native engine-address 99 speed-zero broadcast for Legacy
and TMCC/CAB-1 and preempts active engine/train ramps. It does not send shutdown,
HALT, layout-power or a separate RPM command. A selected engine or roster record
for address 99 is not required. The receipt confirms submission, not physical
stopping; delivery failures are uncertain and never automatically retried.

Stop-all clears the individual last-control reference but preserves startup
submissions, since stopped engines have not necessarily shut down. Shutdown-all
continues to invalidate startup assumptions. The model cannot interchange stop
and shutdown, infer either broadcast from a subset/question, add unrelated
writes, or repeat the broadcast under the same request. Global broadcasts remain
standalone; compound requests containing them are not fast-path controls.

## Comparing speech recognizers

Use the separate [speech benchmark](speech-benchmark.md) to record reusable test
phrases and compare OpenAI, Vosk and CPU faster-whisper. It records/replays audio
without creating a layout-control session. Benchmark recordings persist on disk;
normal voice-console audio remains in memory.

### Smoke levels across protocols

The local planner maps `smoke on` to medium for Legacy engines; off, low, medium,
and high retain their levels. `Hi` is an alias for high. TMCC1/CAB-1 engines map
low/medium/high to on, and off to off. The reported protocol is required; unknown
protocols block the request. This normalization changes only the smoke command.
Native tool/backend validation still rejects unsupported exact protocol commands.

## Alexa command vocabulary

The shared local parser also recognizes the supplied PyTrain Alexa sample
utterances and slot synonyms. See [coverage and semantic differences](alexa-compatibility.md),
including operations that are recognized but need additional backend support.
This text grammar does not retrain the speech recognizer or change audio upload policy.

## Spoken address numbers

The local parser accepts complete cardinal numbers and individual digit words
for explicitly scoped engine/train IDs: “engine eighty-eight,” “engine eight
eight,” and “train one thousand and one.” Digit sequences contain at most four
digits, including leading zeros. The valid engine/train ID range is 1–9999;
switch, route and accessory commands retain their native address limits.

“Select engine eight eight” selects exact engine 88 after resolving its existing
state. “Shut down engine eighty-eight silently” requests immediate shutdown of
that exact engine. “Turn aux one on accessory three” and mixed spoken/numeric
auxiliary forms use the exact accessory ID. Bare numbers still use road-number
lookup semantics. Invalid explicitly numeric IDs are rejected without falling
back to another engine's road number. Letters such as “E” are never converted
into a guessed digit. Negations, conditions, write permissions and existing
control checks remain in force.

Exhaustive parser tests cover cardinal forms and digit-by-digit forms for every
ID from 1 through 9999. These tests verify interpretation of correctly transcribed
text; they do not establish acoustic recognition accuracy or retrain Whisper.

For horn/whistle requests, “at once” is also accepted as an immediate ordinary
single blast, such as “Blow the whistle at once.” It does not enable held horn
behavior or change the scheduling of repeated blasts.

## Incomplete lifecycle targets

An explicit bare type needs a target: “start engine” or “shut down engine
immediately silently” is blocked and asks for the engine/train name or TMCC ID.
Neither the fast path nor model interpretation may silently substitute the
selected engine for that missing slot. Compound requests are checked before any
prefix can submit a control. This is a clarification request, not an added live
control approval prompt.

Selected-target requests such as “start up,” “start her,” and “start the engine”
retain their existing behavior. Stop and HALT policies are unchanged. This guard
recognizes missing target text; it cannot detect a recognizer changing a valid
spoken ID 88 into another valid ID 8. Unvalidated constrained decoding remains
outside the production worker.

Explicit numeric ID slots also accept faithful written forms such as “engine
8-8,” “engine 8 eight,” and “engine 6,039.” Only one to four individual digit
tokens or a valid four-digit thousands grouping are accepted. Decimal 8.8,
letters E/EE, malformed comma groups and mixed multi-digit groups are not guessed
into an address. Bare road-number query behavior is unchanged.

The equivalent verb spelling “start-up” is accepted. A single leading speech
list marker may be followed immediately by a command, such as “-Start-up engine
9,999.” Numeric minus signs, double dashes and multi-line lists remain unchanged.


### Faithful speed wording and GP model names

The local control path accepts “Set engine eighty-eight to speed ten,” including
cardinal speed values and explicit engine/train targets. Speed remains a number
of steps, with the existing protocol limits, state checks, write permissions and
approval policy applied. The selected engine is never substituted for the explicit
ID. Negative, conditional and incomplete phrases are not treated as valid prefixes.

Roster name lookup treats “GP thirty-five,” “GP thirty five” and “GP 35” as
faithful forms of “GP35.” This only normalizes the literal GP model-name spelling;
it does not infer a TMCC ID from the model number, change stored names/road numbers,
repair E/EE into numeric targets, or select between multiple matching engines.
The canonical GP35 spelling is also passed to the host roster filter so its
search results match the resolved candidates. Other recognized search text stays
unchanged. For example, two Union Pacific GP35 rows still require a roster choice. These
changes interpret accurately recognized text; they do not retrain speech models.


### Counted bell requests

“Ring the bell three times,” “ring her bell 3 times,” and named requests such as
“ring Biden's bell twice” use the local path. Counts from 1 through 20 are supported
as digits or spoken cardinal numbers; negation, conditions, missing targets and
ambiguous names retain the existing checks. No additional confirmation is needed.

For Legacy engines/trains, each ring is a separate `BELL_ONE_SHOT_DING` command,
spaced 1.2 seconds apart by default. The tool accepts `rings=N` and an optional
`interval_seconds` between 1 and 5 seconds. The native ding value remains a
separate parameter; it is not the ring count. Low-level `timing.repeat` retransmits
packets together and must not be used to request distinct audible dings.

TMCC/CAB-1 has no single-ding or explicit bell-on/off command. As the approved
fallback, a ding request queues `RING_BELL` twice, three seconds apart, assuming
the bell starts off. This requests a three-second bell period rather than an exact
number of dings. If the bell is already ringing, it will instead pause and restart.
The result reports this assumption. Toggle scheduling permits delay only; packet
repeats, duration and interval timing are rejected. The fallback rejects custom
ding values/timing, and does not change the separate Legacy on/off controls.

Schedules are queued through PyTrain; physical sound is not confirmed. A partial
submission failure remains uncertain and is never retried automatically.


### Plural roster requests and fresh explicit targets

In a host with a roster interface, “show my GP35s” opens the engine roster with
`GP35` in its search box. “Select my GP35s” uses the same singular model query;
multiple matching engines still require the user to choose a row. Browsing does
not change the active target or send a control. Without a host roster interface,
the standalone console retains its normal provider query behavior.

For descriptive selections such as “Select my Pacifics,” the resolver first tries
the literal name. If it finds no match but removing the terminal `s` produces
roster matches, it offers `Pacific` as the host search filter. This is a search
suggestion only, even if just one engine matches; it cannot select an engine or
promote a remembered startup automatically. Existing literal names such as
“US Marines” and “Texas” retain their spelling and matches.

An unresolved selection continues to block bare controls such as “Start up” or
“shut her down.” A new complete control with an explicit name or ID, such as
“Shut down my Amtrak switcher,” can recover by resolving that fresh target and
confirming the displayed selection through the host before submitting a control.
Missing, ambiguous or rejected display targets leave the guard in place. This
local recovery never substitutes the previously selected engine or a model guess.


### Coupler clarification

“Open the coupler on engine 737” asks locally which coupler to open. The next
“Front,” “Rear,” or “Back” completes that specific request; Back means Rear.
The pending context contains only the explicitly supplied target and expires
after 60 seconds or the next utterance. No control is submitted while asking.
Completion re-resolves the target, uses the normal protocol/state/write checks,
and confirms the host display before control when the host follows targets.
The previously selected engine is not substituted.

Cancel, clear, selection changes, closing the session, or an unrelated utterance
forget the pending request. A side-only reply without a current request asks for
a complete coupler command locally; it never asks the model to reconstruct an old
action. Negated, conditional, compound and multiline incomplete requests cannot
create a pending action or submit an otherwise valid prefix.


Roster vocabulary truncation warnings appear once per unchanged vocabulary in each
voice worker. They return when the normalized roster vocabulary changes, including
changes to words beyond the hint limit. The 2 KB transport limit remains; the
fixed 64-word limit is replaced by token-aware packing during local voice startup.
Successful HTTPX request messages are hidden during normal logging and visible
when the host enables debug logging. Failed HTTP requests and warnings remain
visible. These logging settings do not change local transcription or cloud text
interpretation behavior.

The pinned whisper.cpp implementation budgets half of small.en's 448-token text
context for prompt history. Its previous-text marker leaves at most 223 hint
tokens; oversized hints retain the last tokens. Bytes and words are not token
counts. Raising the roster word/byte limits alone can therefore discard railway
vocabulary rather than make the entire roster available.

Short commands do not automatically free space for more hints. In the
[pinned native decoder](https://github.com/ggml-org/whisper.cpp/blob/96ec4d9823e9d0211944172da35f9f29134af990/src/whisper.cpp),
`max_prompt_ctx` is capped at half the model text context even if
`n_max_text_ctx`/`--max-context` is larger. The output `max_tokens` setting does
not change that cap. With `carry_initial_prompt=false`, our current mode, only
the last 223 hint tokens enter decoding. Enabling carry does not enlarge it.
OpenAI's [reference decoder](https://github.com/openai/whisper/blob/main/whisper/decoding.py)
also truncates previous-text prompts independently of `sample_len`.

Using a larger hint would require modifying and rebuilding the native decoder,
including its output budget and context-boundary handling. It is not a supported
runtime setting in the pinned build. A future experiment would need an isolated
native build and comparisons of command accuracy, silence/noise false positives,
and latency on both Metal and Vulkan before changing production defaults.
The current implementation keeps the verified 223-token limit and prioritizes
roster vocabulary within it; passing more text alone would silently lose earlier
hints. This research did not change the model, native binary, or decoder settings.

The worker reads the vocabulary from the already verified, cached GGML model once
at startup and counts with the pinned native tokenizer's byte-wise word splitting
and longest-token matching. It preserves the complete base railway hint, then
packs normalized unique roster words in deterministic order within both the
223-token budget and 2 KB transport limit. Words that do not fit are skipped so
later shorter words can still be included. There is no fixed word-count cap;
more than 64 words can be used when their token cost permits. Unchanged vocabulary
reuses the packed hint. An oversized base hint produces a clear startup error
rather than silently losing command vocabulary. No retraining, model download,
extra native process, or new package dependency is required for packing.

Packing includes vocabulary hints, not recognition guarantees. Some roster words
may still not fit; truncation warnings report the number included. Local counting
was checked against the pinned C++ tokenizer using 109 prompts including digits,
railway terms, punctuation, whitespace and Unicode. Recognition accuracy still
needs microphone testing on Mac and Deck.


Named roster browsing does not use a list of engine model types. With a GUI roster
host, shorthand such as "show my Amtrak E8", "show my Camelback", or "find my
Evening Express" is checked against live engine/train identities. A verified
match opens the filtered roster, including ambiguous matches for manual choice.
A roster-backed plural fallback can use the singular search term. Browsing does
not select a row, change the active control target, or clear a failed-selection
guard. Ordinary questions and unmatched shorthand retain the model path. Explicit
requests such as "show my Strasburg engines" can still show an empty roster if
the transcript contains a misspelling; no fuzzy control target is inferred.
The terminal retains its existing query behavior without a GUI roster host.


Engine/train identity lookup first tries existing literal name matches. If none
exist, it can match whole alphabetic name spans with equivalent spacing or
hyphens (for example, "snowplow" and "Snow Plow"). This uses live roster names,
not equipment aliases or fuzzy spelling. Digits and road numbers are not joined
by this fallback. Multiple distinct identities remain ambiguous; explicit IDs
still take priority. Plural fallback still offers roster choices without selecting
one. GUI browsing receives the actual matched name spelling for its search box.


Enable host debug logging (`-debug` in PyCab) to see additional roster words
available, included and omitted. These lists are logged only when a hint is built
for changed vocabulary; normal logging does not print the lists. The truncation
warning labels additional word counts separately from the complete hint's Whisper
token count. Diagnostics contain vocabulary text, not microphone recordings.


### Roster frequency and follow-ups

When available, `ComponentState.road_name_words_count()` supplies engine-name
word frequencies. Hint packing tries more frequent words first, with alphabetical
ties, while retaining the complete base hint and the token/byte budgets. Existing
PyTrain releases fall back to unique roster words. Frequency changes invalidate
the cached hint; unchanged input does not repeat diagnostics.

Clarification context lasts up to 120 seconds for one follow-up. Coupler requests
without an explicit owner capture the selected or last controlled engine/train.
Model clarification retains its unique resolved engine and bounded question
history. Cancel, clear, host selection changes, and expiry discard the pending
context; every completed control still receives normal target/schema checks and
fresh authorization. No previous approval or command is replayed.

“Switch focus,” “change active pane,” and “toggle panel” are local Deck navigation
requests. They never operate a turnout or send a train command. Switch, route,
and accessory controls use the host selection bridge so the operated element
stays displayed. On Deck, an exact engine/train/switch/route/accessory target
already displayed in either pane takes priority. Otherwise an open switch,
route, or accessory pane is reused; without a matching pane, the focused pane
receives the target. Focus follows the chosen pane without replacing the other
pane. Unsaved edits refuse the display change and prevent the control from
being sent. Automatic focus during that commit does not cancel its own command;
manual focus changes still cancel pending work. L4/R4 remain push-to-talk.
Voice feedback says “sent” and omits routine physical-execution disclaimers;
transport receipt and command-echo status retain their distinct meanings.

Roster browsing accepts “show me my …” as well as show/list/find requests.
Numeric model plurals such as `E8s`, `E8's`, and `E8’s` use generic live-roster
matching. When a plural needs normalization, the GUI receives the matched singular
filter. This is a browse operation: it neither selects a guessed engine nor sends
controls, and it does not maintain an engine-model whitelist.


New native installations require PyTrain/nogpio 2.20.2 or newer, which supplies
`road_name_words_count()`. Older manually supplied runtimes can still use the
unique-word fallback, but normal package/source requirements install the new API.


Route controls accept “align” alongside fire/activate/set/run. For example,
“align route 10” and “align the upper loop route” use the same route activation
and GUI selection flow. Names are resolved only against live route records and
require a unique match; no route-name list or guessed ID is used. Named targets
are rechecked before and after authorization, including their original name.
Numeric requests continue to require an existing exact-ID state record, regardless
of whether that record reports known operating state. Compound requests preflight
all targets and retain the existing duplicate-control and per-command limits.

Successful command feedback is normalized centrally after validated submission,
for every command family and for both local/model paths. Terminal and voice UIs
say “sent” instead of “queued,” and omit routine physical-execution disclaimers.
Read-only answers, transport receipt statuses, failures and command-echo status
retain their meanings; presentation wording does not establish physical completion.


### Roster browsing recovery

“Show my Delaware and Hudson equipment” uses the shared roster display flow.
Equipment is an engine category word, like engine/locomotive; explicit train
requests keep train scope. A conjunction inside a name must match a complete
live name span before the request is treated as browsing. The matching filter
retains the roster's literal `&` or `and` spelling. Compound commands and
negations retain their existing interpretation path.

When an engine/train display query has no literal match, the host may offer one
uniquely best spelling or bounded phonetic match from current roster names.
This also handles a recognizer splitting a name into multiple alphabetic words.
There is no railroad/model alias list. Numbers and model digits are never
repaired; literal names take priority and tied alternatives are not guessed.
Ordinary state questions keep their existing interpretation.

Suggested names open the roster for a manual choice, even for one engine.
They do not change the operating target or clear a failed-selection guard.
Target-free controls remain blocked until a real successful selection. The
physical-control resolver is unchanged and never uses spelling suggestions.

Voice-only recovery also recognizes bounded damaged/fused display prefixes,
such as “Joe Mike …,” only when the remaining words match the live roster.
It offers a roster choice and retains the original Heard transcript. Typed
chat is not rewritten. This is application recovery after transcription; it
does not retrain Whisper or increase its 223-token prompt allowance.


### Equipment-type roster browsing

With a GUI roster host, category requests such as “show my diesels,” “show my
diesel switchers,” “show my steam engines,” “show my steam locomotives,” “show my
electric engines,” “show my passenger cars,” “show my freight cars,” and “show my
crane cars” open the engine roster using its equipment-type search labels.
“List my diesel trains” uses the train roster. Singular and regular plural forms
are accepted. Categories come from the live roster's reported `engine_type`,
including multiword and custom labels; road names do not establish a category.
PyCab's displayed protocol-type aliases are respected (for example, Acela's
electric category and freight/passenger labels).

A category request opens the filtered roster even when only one entry matches.
It neither selects an operating target nor changes the last control reference.
Named “show” requests retain their existing one-match selection behavior. These
display-only category rules do not widen physical-control resolution or infer a
TMCC ID. Host filtering still follows the GUI's normal search behavior, and the
terminal retains its model-backed read-only queries without a GUI roster host.


### Active and moving rosters

Updated PyCab hosts support “show active engines,” “show my active engines,”
“list active engines,” “show moving engines,” “show at speed engines,” and
“show engines at speed.” Replace engines with trains or locomotives as applicable.
The complete request opens a live host filter rather than searching engine names.
Active means reported as started or moving. Moving/at speed requires reported
speed steps above zero; it is not a measurement of physical motion. Requested
or target speed alone does not qualify a stationary engine as moving.

These commands never select an engine, change the last control reference, or
send layout controls. Empty rosters show “No active engines” or “No moving
engines,” with corresponding train wording. Clearing the activity filter returns
to the ordinary roster. An older GUI without the optional activity interface
reports that the feature is unavailable, rather than searching for an engine
named Active or silently claiming to have changed the GUI.
