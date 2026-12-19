# Local voice worker for PyCab

The first opt-in Deck pilot uses one warm whisper.cpp Vulkan server, small.en,
beam 5, four CPU threads and the tested railway-vocabulary file. Microphone
capture belongs to PyCab/Qt; transcription, command interpretation and shared
session safety belong to PyTrainMcp. It borrows PyCab's existing PyTrain runtime.
It never launches the benchmark scripts or a second layout connection.

The final two studies recognized all 12 spoken phrases in quiet and layout noise
with the fixed hint, at 0.740/0.756 seconds median. No-speech clips produced
`[BLANK_AUDIO]` or `(keyboard clicking)`. The production adapter discards these
exact annotation-only responses, empty output, and ambiguous bracket/parenthesis
output before interpretation. It preserves spoken words and negations rather
than repairing them. These are pilot results for one speaker, not a general
false-activation guarantee.

## Explicit configuration

Use [the example configuration](examples/pycab-local-voice.json), adjusting its
paths. Relative paths resolve against the JSON file's directory. `enabled: true`
is required. The server binary's build manifest/hash and pinned model files must
verify locally; there is no automatic download or cloud-audio fallback. The
existing benchmark native binary is suitable for the source pilot on the tested
Deck. A Flatpak release must build/package its own pinned native runtime.

Install compatible PyCab-Qt and PyTrainMcp source builds, plus PyTrain/nogpio
2.20.1 for roster vocabulary. Do not install a second standard PyTrain package
alongside nogpio. Launch PyCab with:

```bash
pycab-qt -deck -voice-config /absolute/path/to/voice.json
```

In the Deck UI, hold L4 or R4 to record and release to send to the focused pane.
If both grips are held, release both to send. Touch hold-to-talk and keyboard F8
are also available. L5 retains engineer chatter and R5 retains tower chatter.
When voice is enabled, L4/R4 replace their volume bindings; the separate Steam
Deck volume-key integration is independent of this feature. Recording is bounded
to 20 seconds. Focus loss, target/pane changes, controller disconnect, Cancel,
emergency halt and shutdown invalidate pending input. Manual controls remain
outside the voice queue. Mac and Deck voice commands submit without confirmation
prompts, including speed increases. Write authorization, target identity, schema,
configured backend speed limits and stale-input checks still apply. The shared
factory retains its default speed-approval policy for other consumers.

Exact standalone phrases `halt`, `all stop`, `emergency`, `emergency shutdown`,
and `Houston, we have a problem` use the local path to submit native global HALT.
No engine selection, model request or confirmation is needed. Punctuation and case
are ignored for these phrases. Negations, questions, subsets and compound requests
do not authorize HALT. `stop all engines` retains its speed-zero broadcast;
`shutdown all engines` retains its immediate shutdown broadcast.

## Roster vocabulary and cloud interpretation

`roster_vocabulary` defaults to true and calls
`ComponentState.road_name_words()` with the default scope on each utterance.
This uses the unique words from all five supported road-name scopes, not a second
roster scanner or just selected/recent engines. It deduplicates case-insensitively,
keeps tokens with letters (including model names), and omits duplicates already
in the fixed hint. Added context is deterministically limited to 64 words and
2048 total UTF-8 bytes; shortening is logged by counts, without roster text. This
bounded pilot context avoids unbounded decoding prompts; it cannot include every
word of an arbitrarily large roster. Set `roster_vocabulary: false` to compare
with the tested fixed hint. Missing API support reports the 2.20.1 requirement.
No retraining or model reload is needed when roster words change.

`cloud_env_file` is optional. Omit it for local-only interpretation. If present,
the existing `read_voice_feature_config` helper requires a literal nonempty
`OPENAI_API_KEY` in that explicit `.env` file; inherited environment keys alone
do not enable fallback. `cloud_model` overrides that file's `PYTRAIN_MCP_MODEL`,
otherwise the existing provider default is used. Model access is checked before
fallback is enabled. Failure leaves local commands available.

Speech recognition and fast commands remain local. When necessary, the existing
OpenAI provider receives the transcript and its usual interpretation/tool context,
not the microphone recording. SDK automatic retries are disabled. Failed or
uncertain commands are not automatically reissued. Install the `openai` optional
dependencies of PyTrainMcp to enable this path; they are not required for pure
local interpretation. No alternate credential loader was introduced.

## Ownership and lifecycle

`LocalVoiceWorker` owns one daemon asyncio worker, one optional SDK client and
one borrowed MCP attachment. One capture/inference is accepted at a time; repeated
releases cannot duplicate a command. It snapshots selection revision at capture
start and checks it again before interpretation. The selection bridge suppresses
its own committed GUI notifications while cancelling external changes. Named
commands commit the display selection before controls, preserving existing checks.
If a selection fails, component controls stay blocked until a successful selection;
the old displayed engine is never used as a fallback. Global HALT remains available.

The worker publishes the final transcript before command interpretation, then
reports "Processing command…" separately from "Transcribing…". Completion state
includes optional `recognition_seconds`, `command_seconds`, `model_requests` and
`local_control` fields. These timings separate speech recognition from command
resolution, model calls and submission; they do not confirm physical execution.

A Qt-owned bounded PCM device retains audio only in memory. Worker callbacks
marshal through queued Qt signals and hold no long-lived strong reference to the
Qt controller. Shutdown invalidates work before asynchronous cleanup, interrupts
native startup, and keeps model/HTTP operations away from the GUI thread. No
recording or correction collection is enabled. Optional feedback remains a
separate roadmap feature requiring consent.

## Distribution boundary

PyCab's voice feature is absent by default and imports no MCP/audio service until
an explicit local configuration is supplied. Pi layouts and standalone cloud
voice behavior remain unchanged. The pilot's wheels/source are distinct from an
installable Flatpak: release packaging must pin both packages and nogpio 2.20.1,
provide Vulkan/Qt audio runtime libraries and microphone permissions, and validate
real grip input, microphone operation and suspend/resume in the sandbox.

## Private Deck pilot

The temporary `PyCabLocalVoicePilot.zip` bundle installs local MCP and PyCab
no-GPIO wheels into its own virtual environment. It reuses the verified native
Vulkan binary, small.en model, and vocabulary in `~/Downloads/PyTrainSpeechDeck`;
it does not replace the installed Flatpak or require publishing MCP to PyPI.

Extract the bundle in Downloads and run `bash run-pycab-voice-pilot.sh` inside
its folder. To enable optional cloud text interpretation, copy your existing
`.env` into that folder or pass its full path as the launcher's single argument.
Audio is transcribed locally. The first launch downloads Python dependencies.
Set `PYCAB_SPEECH_KIT` if your existing benchmark kit has a different location.

L4/R4 hold-to-talk controls and the touch/F8 alternatives use the focused pane.
L5/R5 retain engineer/tower chatter. Native volume buttons require the separate
one-time Deck permissions setup described in the bundled PyCab volume guide;
the voice launcher never installs host permissions automatically.

## Mac support

The [Mac pilot guide](mac-voice.md) covers the explicit `metal` backend, native
app microphone permissions, F8/touch controls, reusable model cache and private
launcher. Deck configurations and Vulkan verification retain their existing behavior.
