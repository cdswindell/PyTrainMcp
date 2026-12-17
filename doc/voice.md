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
The source `requirements-voice.txt` intentionally installs standard `pytrain-ogr`
for this Mac setup. Deck packaging must choose one appropriate PyTrain build;
do not layer the standard distribution onto an existing nogpio/Deck environment.
Actual Deck microphone routing, hold-to-talk controls and packaging still need
Deck testing. PyCab embedding/Flatpak microphone permissions are a separate
stage; use only one compatible PyTrain distribution per environment.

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

Both voice and text consoles recognize a bounded set of complete, single-intent
commands locally when an engine/train is selected, freshly remembered from a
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

A missing unnamed target, compound/conditional request, contextual target such as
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
| Relative direction, momentum/brake adjustments and couplers/effects | Model and existing control tools |
| Switches, routes and accessories | Model and existing control tools |
| Multiple actions, conditions or delayed execution | Model, subject to existing tool limits and availability |
| Unclear/ambiguous named target in a recognized local command | Clarify; no write or model retry |

The fast path does not add tool capabilities, aliases, fuzzy names, scheduling,
background automation or execution of partial transcripts. Broadcast/programming
tools remain outside the interpreter's current control allowlist.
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
headlights and special flash/pulse patterns are not guessed by the fast parser.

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
`-confirm-all` still requires approval. Compound/conditional commands never run a
local prefix.

Generic component labels at the start or end of a named target are normalized:
`Fire up my Biden engine` resolves `Biden` in engine scope, and `my Amtrak switcher
locomotive` resolves `Amtrak switcher`. Names are still checked against the fresh
roster; no fuzzy name or equipment-type guesses are added. Conflicting labels
such as `train Biden engine` defer for interpretation rather than guessing scope.
