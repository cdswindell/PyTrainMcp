# Speech recognition benchmark: Mac, then Steam Deck

The standalone benchmark saves reusable recordings, then replays the exact same
WAV bytes through OpenAI, Vosk or faster-whisper. It never creates a PyTrain
runtime, MCP client or command interpreter. Phrases such as “stop all engines”
are recorded/transcribed only; they cannot operate the layout.

The earlier console logs showed approximately 0.5–1.3 seconds for OpenAI
transcription. Those were different utterances, not a controlled baseline.
Replaying this corpus through OpenAI gives a directly comparable baseline.
Mac results can screen accuracy and latency, but cannot predict Deck latency:
Apple Silicon and the Deck's AMD CPU differ. Copy this same corpus to the Deck
later and rerun with the same models/settings. CPU/int8 mode is intentional;
Mac GPU acceleration would measure a different implementation.

## Setup

From the PyTrainMcp checkout root, use a separate virtual environment so optional
recognizers do not change the app's dependencies:

```bash
python3 -m venv ../PyTrainSpeechBenchmarkEnv
../PyTrainSpeechBenchmarkEnv/bin/python -m pip install -r requirements-benchmark.txt
```

This installs the editable package with voice dependencies, faster-whisper and
Vosk. PyAV is capped below 19 because the released faster-whisper 1.2.1
audio decoder uses an API removed in PyAV 19. This is documented in the
[upstream issue](https://github.com/SYSTRAN/faster-whisper/issues/1589).
The benchmark environment does not install the standard PyTrain native extra. The benchmark uses
existing microphone capture and OpenAI transcription adapters but never calls
their chat/layout startup path. The available macOS Vosk wheel may be older than
the Linux wheel; reports record installed versions. Compare like versions when
possible and identify differences when interpreting results.

## Record once

```bash
../PyTrainSpeechBenchmarkEnv/bin/python cli/benchmark-speech.py record \
  -corpus "$HOME/PyTrainSpeechSamples/quiet"
```

Read the displayed phrase exactly. Enter starts recording; Enter stops it. Type
`q` before the next recording to finish early. Twenty phrases cover roster names,
pronouns, actions, numbers, RPM, effects, volume and compound requests. There is
no need for an API key to record. If macOS asks for microphone permission, grant
it to the terminal you are running. Capture runs only in that interactive command.

Choose a new corpus directory each time: existing directories are refused.
Recordings and their `manifest.json` are saved after each successful capture, so
interruption retains earlier samples. Files have mode 0600 and the corpus folder
0700. Unlike normal voice-console operation, these recordings persist on disk.
Keep them outside Git; delete the corpus when finished. To test layout noise,
record another set into a different directory under representative conditions.

Before benchmarking, check `manifest.json`: each `expected` string must match
what you actually said, including saying numbers as words or digits. You can edit
that reference, but do not feed expected text as a recognizer prompt. Inputs must
be mono, 16 kHz, signed 16-bit PCM WAV, within the normal voice size limit.
Manifest sample paths must remain inside the corpus, including symlink targets.

## Replay

All options support both one and two leading dashes. Each command runs one
backend in its own process and refuses to overwrite an existing report.

```bash
../PyTrainSpeechBenchmarkEnv/bin/python cli/benchmark-speech.py run \
  -corpus "$HOME/PyTrainSpeechSamples/quiet" -backend openai \
  -output "$HOME/PyTrainSpeechSamples/openai-mac.json"

../PyTrainSpeechBenchmarkEnv/bin/python cli/benchmark-speech.py run \
  -corpus "$HOME/PyTrainSpeechSamples/quiet" -backend faster-whisper \
  -whisper-model base.en -threads 4 \
  -output "$HOME/PyTrainSpeechSamples/whisper-base-mac.json"
```

The OpenAI command explicitly sends the saved recordings to OpenAI and incurs
normal API charges. It uses the voice console's default transcription model;
`-openai-model` overrides it. The explicitly selected `-env-file` (default `.env`
in the current directory) is loaded only for an OpenAI run, preserving inherited
environment variables. Local runs do not load credentials or call OpenAI.

faster-whisper downloads model weights on first use. A model name such as
`base.en` or `tiny.en` uses its normal cache; an existing local model directory
also works. Download time may be included in initialization, and is not a measure
of inference. Compare a second run using the same cached model for startup timing.
No GPU is used: CPU int8, English, beam size 1, temperature 0, no VAD, and no
previous-utterance context. Results reflect these settings, not the highest
possible accuracy of every recognizer configuration.

For Vosk, download and extract the small English model from the official
[Vosk model list](https://alphacephei.com/vosk/models), for example
`vosk-model-small-en-us-0.15`. Pass the extracted folder explicitly; the benchmark
does not automatically download a Vosk model or constrain its vocabulary:

```bash
../PyTrainSpeechBenchmarkEnv/bin/python cli/benchmark-speech.py run \
  -corpus "$HOME/PyTrainSpeechSamples/quiet" -backend vosk \
  -vosk-model "$HOME/Models/vosk-model-small-en-us-0.15" \
  -output "$HOME/PyTrainSpeechSamples/vosk-mac.json"
```

## Interpreting results

Each run makes one warm-up transcription, then three timed repeats per clip.
Use `-repeats N` to change that. Twenty samples mean 61 requests for an OpenAI
run, including warm-up. Timed trial order is shuffled with a fixed seed. The
report includes model/package versions, host architecture, WAV hashes, reference
text, actual transcripts, per-trial latency and these aggregates:

- Median and p95 final-transcript latency, excluding file reads, initialization
  and the separately reported first warm-up request. Local inference timing
  includes consuming faster-whisper's lazy segment iterator. OpenAI timing
  includes request/upload/network/provider/response handling.
- Case/punctuation-normalized exact transcript match rate.
- Word error rate (insertions, deletions and substitutions / reference words).
  It can exceed 100%. Word/digit equivalence is deliberately not inferred:
  “ten” versus “10” counts as a difference, though the command parser may accept
  both. Inspect target/action/number errors manually before choosing a recognizer.

These are completed-file, post-recording measurements. They exclude speaking,
button handling and command interpretation/control. They do not benchmark
streaming recognition while you speak; Vosk could benefit from streaming in a
future integration. With only a few samples, p95 is descriptive rather than a
reliable production tail-latency estimate. Model downloads, cold OS caches,
per-backend memory, energy and full Qt/Flatpak behavior need separate checks.

The JSON reports retain audio hashes so we can verify that the Mac, OpenAI and
Deck comparisons used the same recordings. Expected text and transcripts remain
private data in the report; credentials and raw audio bytes are not included.
A failed run returns a nonzero exit status and does not write a success report.

## Offline verification

`tests/test_speech_benchmark.py` uses synthetic WAV bytes and fake recognizers.
It covers private recording persistence, interruption, path confinement, input
validation before provider creation, accuracy metrics, latency accounting, lazy
Whisper inference, Vosk segment handling, provider cleanup and launcher behavior.
Tests never open a microphone, download models, call OpenAI or control hardware.

## Horn/brake accuracy and fresh Deck microphone recordings

The initial beam-1 Deck run misheard the horn phrase and wrote “break” for
“brake.” A limited Mac comparison tested beam 3 and vocabulary hints. Beam 3
without hints matched all 20 original phrases after the documented number and
shutdown-format normalization. Vocabulary hints still misheard the horn, so they
are not part of this change. These original recordings are tuning data, not an
independent validation set. The Deck still needs its own beam-3 run.

`-whisper-beam-size 1|3|5` selects how many decoding alternatives are considered.
The default remains 1 for reproducible comparison with earlier reports. Beam 3
uses more computation; reports record the actual setting. No transcript words
are automatically rewritten, and reference text is never passed to recognition.
The live voice console and all command safety checks are unchanged.

The updated Deck kit includes two helpers, copied from `cli/deck-speech/` into
its root. With the kit already set up, compare the original corpus first:

```bash
cd "$HOME/Downloads/PyTrainSpeechDeck"
bash run-accuracy.sh
```

This replays the same original corpus using beam 1 and beam 3, three times per
recording, with separate JSON reports. The original model and speech-library
versions stay fixed. The model may decode differently across CPU architectures;
Mac success is not a guarantee that the Deck errors are fixed.

Then select the Deck's built-in microphone as the default input in Desktop
Audio settings. Record two new sets at the same normal holding distance:

```bash
bash record-validation.sh quiet
bash record-validation.sh layout-noise
```

The second session should include representative layout noise while you speak
normally. Keep microphone routing, holding distance and speaking volume similar.
Each uses 24 prompts with multiple horn/brake requests, roster names, other
controls, questions and negated requests. Enter starts/stops each recording;
`q` finishes early. These sessions record only: no commands are interpreted or
sent to a layout. New timestamped folders under `corpora/` retain the WAVs and
condition/input metadata, while the original Mac corpus remains available.

The recorder uses PipeWire's `pw-record` when available, so it does not need
PortAudio installed into SteamOS. It captures bounded raw mono 16 kHz PCM and
wraps it in the standard benchmark WAV format. It waits for initial captured
frames before displaying the stop prompt. Cancellation, EOF, timeout and input
process failure discard the current clip, stop the process and remove temporary
audio. Previous successful clips are retained. There is no automatic retry or
switch to another microphone during a recording.

If `pw-record` is unavailable, auto mode selects the existing sounddevice
recorder, which requires a working PortAudio installation. An explicit
`-recorder pipewire|sounddevice` overrides selection. `-input-device` takes a
PipeWire node name/ID or a sounddevice device name/index. The default is the
system's selected input. PipeWire's supported options are documented in
[the pw-cat manual](https://docs.pipewire.org/page_man_pw-cat_1.html).

After each session, the helper prints an exact replay command for its new folder:

```bash
bash run-accuracy.sh corpora/deck-layout-noise-TIMESTAMP
```

Run that command for both fresh sets. It creates an `accuracy-study-*.tar.gz`
archive under `results/`, containing the selected recordings and both reports.
Copy those archives back to the Mac for comparison. They contain private audio;
there is no OpenAI request or API-key requirement. Inspect target/action/number
errors and preserved negations/questions, not just aggregate word-error rate.
The fresh quiet/noisy sets are the held-out test of the tuning decision.

## Larger local model: base.en versus small.en on the Deck

With the reduced-gain quiet/noisy recordings already saved, use
`run-model-comparison.sh` from `cli/deck-speech/` in the existing kit's root.
Give it the two relative corpus paths. It compares `base.en` with `small.en`
using CPU int8, four threads, beam 1 and three timed repeats on identical files.
There is no microphone capture or cloud transcription. Keep the Deck plugged
in and close other CPU-intensive applications during the run.

The script downloads the official
[small.en CTranslate2 model](https://huggingface.co/Systran/faster-whisper-small.en)
once (approximately 465 MiB), using pinned revision
`d1d751a5f8271d482d14ca55d9e2deeebbae577f`. It records the downloaded weights'
SHA-256 and source revision in a separate JSON file. No authentication token is
used. Download time is outside the inference benchmark. Each model's first
transcription is separately reported as warm-up and excluded from median/p95.
Initialization is also separate; no claim about a cold OS cache is made.

For the reduced-gain sets collected in this study:

```bash
cd "$HOME/Downloads/PyTrainSpeechDeck"
bash run-model-comparison.sh \
  corpora/deck-quiet-20261218T184757Z \
  corpora/deck-layout-noise-20261218T185821Z
```

Each corpus produces a new base report and a new small report, rather than
comparing against base timing from a different day. At completion, the script
prints a `results/model-study-*.tar.gz` path. This archive contains the input
corpora, all four JSON reports and the model provenance file, but not the model
weights. Copy it to the Mac for accuracy/speed analysis. It contains private
audio. No new recordings, package upgrades or changes to the PyCab Flatpak are
needed. The larger model's benefit and latency must be measured on the Deck;
its name alone does not establish better command recognition.

## Tuning small.en speed without changing decoding

The speed study keeps the verified `small.en` weights, CPU int8, beam 1,
language, preprocessing and decoding options fixed. It compares four-thread
reference runs before/after candidates with 2, 3 and 8 CPU threads. Each setting
runs the same quiet/noisy corpora with two timed repeats per clip, plus a separate
warm-up. The shorter repeat count keeps this discovery run practical; confirm a
promising setting with a longer study before choosing an application default.

The study wraps the existing Python encoder call only to measure elapsed time;
its arguments, native encoder and returned features are unchanged. Per-trial
`encoder_seconds` is the audio encoder time. `other_seconds` includes file-audio
decoding, feature extraction, text decoding, postprocessing and async scheduling;
it is not a standalone text-decoder measurement. Model setup, file validation,
cache verification and warm-up are excluded from the median/p95 inference time.

CTranslate2 recommends int8 and cautions about CPU oversubscription in its
[performance guide](https://opennmt.net/CTranslate2/performance.html). Eight
threads are an experimental comparison against the current four-thread setup,
not a presumption that more threads will be faster. No TDP/governor, CPU affinity,
ISA override, backend, package-version or model changes are made by this test.
Selected inherited runtime variables and CTranslate2 diagnostic logs are recorded.

Copy the small speed update into the existing Deck kit, then run:

```bash
cd "$HOME/Downloads/PyTrainSpeechDeck"
bash run-small-speed.sh \
  corpora/deck-quiet-20261218T184757Z \
  corpora/deck-layout-noise-20261218T185821Z
```

This performs 240 timed transcriptions across the two 12-clip sets, plus ten
warm-ups, in sequential fresh processes. Allow several minutes and keep the Deck
awake/on AC with other CPU-heavy applications closed. It works over SSH. There
is no microphone capture, cloud transcription or layout connection.

The final summary flags every recording whose transcript tokens differ from the
starting reference, ignoring case/punctuation only. This is deliberately stricter
than a semantic score: numeric formatting and harmless wording differences are
flagged too. An unstable reference is identified. The ending reference provides
a measured timing-drift check; changes may reflect heat or background activity.
A quicker configuration is not automatically applied to PyCab or its controller.
Review target/action/number changes and preserved negations along with latency.

The `results/speed-study-*.tar.gz` archive contains the input recordings, all ten
JSON reports, logs, model provenance and comparison summary. Copy it back to the
Mac for analysis. No further recordings or model download should be necessary
when the existing cache is intact.

### Verified model cache

`pytrain_mcp.speech_models` records the pinned revision and SHA-256 of all four
required small.en files. Preparation verifies these local files first. A complete
matching cache returns without importing the Hub client or contacting the network.
Missing/corrupt files are fetched individually from the pinned revision and
verified again; a missing tokenizer does not trigger a weights download. Timed
speed runs reject an invalid cache and never initiate a download.

The current kit uses `models/small.en`. Keep that directory across runs. A future
PyCab integration can pass a persistent per-application model directory to the
same helper, independently of the runtime/session lifecycle. Model revision
changes are explicit so upstream updates cannot silently alter a benchmark's
recognition behavior. If the selected file hashes change, only those files are
refreshed. Deleting the cache naturally requires fetching the removed files again.
The earlier model-comparison helper still lets the Hub check its local cache;
the new speed-study preparation adds this fully local verification path.

## Steam Deck whisper.cpp Vulkan comparison

`run-vulkan-study.sh` compares a fresh faster-whisper CPU baseline with
whisper.cpp CPU and Vulkan, using the same two corpus directories. Run from the
existing Deck kit after unpacking the Vulkan update there:

```bash
bash run-vulkan-study.sh \
  corpora/deck-quiet-20261218T184757Z \
  corpora/deck-layout-noise-20261218T185821Z
```

SSH is fine. Keep the Deck awake, plugged in, and free of games or other GPU work.
No microphone or layout connection is used. Recordings remain on the Deck;
transcription uses a loopback server with HTTP proxies disabled. The result
`results/vulkan-study-TIMESTAMP.tar.gz` contains recordings, transcripts, timings,
model/build provenance and native logs, but no model weights or API keys.

The pinned whisper.cpp v1.9.6 Linux x86_64 binary is built by the manually invoked
`Whisper Vulkan benchmark binary` GitHub workflow. It uses the Deck's existing
Vulkan loader/driver; no SteamOS package installation or read-only filesystem
changes are required. The Ubuntu 24.04 build needs compatible glibc (2.39 or newer);
loader errors are a failed prerequisite, never a performance result. The binary's
SHA-256 is checked before launch. A small logging patch records the selected GPU
description; Vulkan results require an explicitly selected Vulkan backend and an
AMD/RADV device, and reject software adapters. Native logs are retained on failure.

The GGML small.en file is a separate, pinned ~465 MiB download because the existing
CTranslate2 `model.bin` has an incompatible format. Valid cached files require no
Hub request; only missing or corrupt files are fetched. Upstream model changes do
not silently replace the pin.

Each native mode loads once, then runs both corpora with one warm-up per corpus
and three shuffled measured repeats. Loading (including initial GPU setup) and
warm-up are separate from steady transcription latency. Both native modes use
four CPU threads, English, greedy decoding/best-of 1, temperature zero without
fallback, no preceding transcript context, no VAD, and no flash attention.
CPU mode explicitly disables GPU use. Faster-whisper remains CPU int8/beam 1;
whisper.cpp uses GGML weights, so precision and implementation differ. Compare
CPU versus Vulkan within whisper.cpp to isolate the GPU effect, and compare both
against faster-whisper to decide whether switching runtime helps the application.

Review every mismatch, especially brake/horn wording, negations and speed changes.
Raw exact-match/WER metrics ignore case and punctuation, but do not silently
correct recognition errors. Preserve transcripts for number-word normalization
and semantic review alongside median/p95 latency. A faster configuration is not
accepted automatically. The benchmark does not change the production transcriber
or shared session-controller safety checks.

The benchmark kit and test recordings are development tools, not application
requirements. If the Deck comparison favors Vulkan, the Flatpak would package
its own whisper.cpp runtime and GPU integration, with a cached model and a warm
transcription worker. End users would not need this kit, GitHub workflows or a
compiler. The Ubuntu benchmark binary is not the final Flatpak packaging design.
The separate manual native smoke workflow checks repeated inference using
synthetic silence on Linux; it does not claim Deck GPU performance.

### Vulkan beam-size follow-up

After the initial Vulkan study, use `run-vulkan-beams.sh` in the same kit:

```bash
bash run-vulkan-beams.sh \
  corpora/deck-quiet-20261218T184757Z \
  corpora/deck-layout-noise-20261218T185821Z
```

The update reuses the existing verified native binary and cached GGML model.
It measures Vulkan only: beam 1 reference, beam 3, beam 5, then beam 1 reference
again. Each setting starts one persistent server, processes both corpora, and
performs one warm-up and three shuffled timed repeats per corpus. Model loading
and warm-up remain separate from steady inference latency. Threads stay at four,
best-of at one, temperature zero with no fallback, English, no context, no VAD,
and no flash attention. Beam 1 uses greedy decoding; beam 3/5 select native beam
search. The binary, weights and recordings do not change.

The final `comparison.json` includes raw accuracy/WER, number-normalized accuracy,
changed transcript files, and start/end beam-1 timing drift. Normalization allows
number words zero through ten versus digits; it does not repair brake/break,
verbs, plurals, negations, or increase/decrease. Comparison rejects changed
recordings, model/build/hardware/settings, missing candidates, or unequal repeat
counts. Original CPU/Vulkan/faster-whisper JSON reports supplied in
`vulkan-beam-reference/` are included as historical comparisons, after checking
that recording hashes and expected text match. Performance drift is reported,
not automatically corrected or used to select a configuration.

Return `results/vulkan-beam-study-TIMESTAMP.tar.gz`. This includes the original
reference reports and recordings, new per-beam logs/transcripts/timings, and the
comparison. It excludes weights and credentials. No CPU baseline rerun, binary
rebuild, production voice changes, cloud audio upload or layout command occurs.
Keep the Deck awake, plugged in, and free of other GPU work for the comparison.

### Beam-5 vocabulary-hint study and fresh validation

Vocabulary hints are inference-time text context, not model training or a
restricted command grammar. Edit the UTF-8 `railway-vocabulary.txt` file to extend
railway terms or names without retraining/re-downloading weights. The initial
study uses exactly:

> Railway vocabulary: locomotive, train, horn, whistle, bell, train brake, coupler, headlight, throttle, momentum.

Keep this text fixed through the same-recording study and fresh validation before
trying extensions. It is a vocabulary list, not a list of expected answers or
commands to execute. Short focused lists are preferable: upstream context has a
finite token budget, and larger hints can increase latency or bias recognition.
Hints do not guarantee spelling or repair recognition mistakes. Engine names,
Amtrak, SW1, TMCC, Legacy, RPM and maintenance of way can be tested as later
extensions; their benefit must be measured, not assumed.

From the existing Deck kit, after unpacking the hints update:

```bash
bash run-vulkan-hints.sh \
  corpora/deck-quiet-20261218T184757Z \
  corpora/deck-layout-noise-20261218T185821Z
```

This snapshots the hint file, then measures unprompted beam 5, hinted beam 5,
and unprompted beam 5 again on identical WAVs. Only the initial prompt changes;
model, binary, four threads, decoding settings, seeded shuffle and three repeats
remain fixed. The exact text is stored in each report's settings and in the
archive. Each HTTP request explicitly supplies its prompt (including empty for
references), disables prompt carry, and uses no prior-utterance context. Hints
are bounded to 2048 UTF-8 bytes and treated as data, never sourced/executed.
The comparison checks unchanged model, hardware, recording hashes and settings,
and reports accuracy, every changed transcript, and reference latency drift.

After the same-recording run, record fresh samples locally at the Deck (SSH can
replay files, but microphone capture needs the correct active audio session):

```bash
bash record-vulkan-validation.sh layout-noise
```

Keep the reduced microphone gain, usual distance, natural speech and normal
layout noise. Press Enter to start and stop each of 20 utterances, speaking after
Recording appears. Twelve phrases repeat the horn/brake/negation checks with new
audio; eight add held-out wording, names, negations and ordinary non-command
speech. No layout controls are sent, regardless of phrase content. After all 20
are saved, the script automatically runs the same no-hint/hint/no-hint comparison
on those fresh files. Partial corpora are retained but do not automatically replay.
An optional quiet fresh run uses `bash record-vulkan-validation.sh quiet`.

Return both `results/vulkan-hint-study-TIMESTAMP.tar.gz` archives. They contain
recordings, exact vocabulary, per-condition native logs, transcripts and timing
reports. They exclude weights and credentials. There is no cloud transcription,
production voice configuration change, or automatic selection of the hint.
Fresh tests check generalization beyond the original clips; they are not a full
silence/false-activation or live-control safety evaluation.

### Final horn/whistle and no-speech check

After extracting the final-test update into the existing kit, use the Deck's
Desktop terminal:

```bash
bash record-final-speech.sh quiet
bash record-final-speech.sh layout-noise
```

Keep the reduced microphone gain and normal holding distance. In each run, read
12 horn/whistle/negation/ordinary-speech phrases, then explicitly record four
no-speech captures at approximately 3 or 6 seconds. Do not read the no-speech
instructions aloud. For quiet, stop layout sounds; for layout-noise, leave normal
layout sounds running. Every capture starts and stops only on Enter.

Each complete 16-clip corpus automatically runs the same beam-5 no-hint/hint/
no-hint comparison. It reuses the fixed railway vocabulary, native binary and
cached model. It sends no transcript to command interpretation or layout control.
The explicit `final-horn-v1` manifest distinguishes speech, silence and noise;
no-speech markers are converted to empty expected transcripts only by this
study's loader. Generic corpora retain their nonempty-transcript requirement.

`comparison.json` reports speech accuracy separately from the number of
no-speech trials producing any nonempty text, retaining every such output for
review. This measures transcription hallucinations, not actual false control
submissions. Even non-command text or punctuation from silence is retained as a
nonempty output. No VAD, silence gate or transcript repair is added to improve
these test scores. Return both `results/vulkan-hint-study-TIMESTAMP.tar.gz`
archives, including the raw recordings and logs. Partial corpora remain saved
without automatic replay. Real Deck recording and result review are required
before selecting the production no-speech behavior for the warm-worker pilot.

No-speech capture correction: recorder audibility checks normally reject very
quiet audio, which initially interrupted final-validation silence/noise samples.
The recorder now exposes an explicit `allow_silence=False` option; final
validation enables it only during the four labeled no-speech captures and restores
the prior setting afterward. Speech captures and normal application recording
retain the audibility check. Empty/incomplete/overflowed/overlong captures remain
errors. Controlled capture errors now show their actual diagnostic text.

The repair update installs verified recorder files and updates only their two
entries in the kit hash manifest; all other asset checks remain enabled. It
refuses unexpected local source edits. Re-run `record-final-speech.sh layout-noise`
for a new corpus. Optional recovery of a partial corpus uses
`bash record-final-speech.sh layout-noise corpora/deck-final-layout-noise-TIMESTAMP`;
resume validates the saved WAVs, condition and phrase sequence and appends only
remaining captures without overwriting completed recordings.
