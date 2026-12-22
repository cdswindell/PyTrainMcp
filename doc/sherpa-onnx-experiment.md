# Sherpa-ONNX experiment: Steam Deck and Android

This branch is an isolated benchmark experiment. It does not modify the production
voice worker, PyCab, command interpreter, Flatpak, Mac Metal pilot, or current
Whisper settings. No cloud transcription, microphone capture, or live commands
are performed. Apple-native speech is a separate future investigation.

## Why this model

Sherpa-ONNX's streaming transducer can decode audio during push-to-talk rather
than waiting until release. We start with a CPU-only INT8 English Zipformer
(2023-06-26, chunk 16/left 64), version 1.12.39 of the runtime, and a pinned
model revision and file hashes in `speech_sherpa.py`. All five model assets total
72,899,121 bytes (69.52 MiB), compared with roughly 466 MiB of Whisper small.en
weights. This is model disk size, not actual process memory. There is no assumed
GPU or NPU acceleration. The recognizer is warm for the whole study, with a new
stream and no previous-input context for each utterance.

Upstream reference: [streaming English models](https://github.com/k2-fsa/sherpa/blob/master/docs/source/onnx/pretrained_models/online-transducer/zipformer-transducer-models.rst),
[model repository](https://huggingface.co/csukuangfj/sherpa-onnx-streaming-zipformer-en-2023-06-26),
[hotwords](https://k2-fsa.github.io/sherpa/onnx/hotwords/),
[Android examples](https://github.com/k2-fsa/sherpa-onnx/blob/master/android/README.md).
Runtime and model redistribution/license terms must be checked before packaging.

## Deck setup

Use a separate checkout and Python environment, not the existing PyCab pilot or
Flatpak. In Desktop mode or SSH, from this repository:

```bash
python3 -m venv ../PyTrainSherpaBenchmarkEnv
source ../PyTrainSherpaBenchmarkEnv/bin/activate
python -m pip install -r requirements-sherpa-benchmark.txt
python -m pytrain_mcp.speech_sherpa_benchmark prepare \
  --model-dir "$HOME/.cache/pytrain-speech/sherpa-zipformer-int8"
```

Only preparation can download model weights. Replays verify the five downloaded
assets and fail on missing/corrupt files. No credentials or layout are required.
The original benchmark corpus format and final validation manifest are supported.
Use an actual existing corpus directory in the commands below, for example one
of the saved quiet/noisy directories under the Deck speech kit. Add
`--final-validation` for the explicit `final-horn-v1` silence/noise corpora.

```bash
MODEL="$HOME/.cache/pytrain-speech/sherpa-zipformer-int8"
CORPUS="$HOME/Downloads/PyTrainSpeechDeck/corpora/REPLACE_WITH_ACTUAL_DIRECTORY"
python -m pytrain_mcp.speech_sherpa_benchmark run \
  --model-dir "$MODEL" --corpus "$CORPUS" \
  --mode unpaced --threads 2 --repeats 3 --output /tmp/sherpa-unpaced-2.json

python -m pytrain_mcp.speech_sherpa_benchmark run \
  --model-dir "$MODEL" --corpus "$CORPUS" \
  --mode paced --threads 2 --repeats 3 --output /tmp/sherpa-paced-2.json
```

Repeat for 1 and 4 threads with distinct report paths, test quieter/louder layout
conditions, and compare the same sample hashes with the existing Vulkan reports.
Keep the existing recordings outside Git. Reports include private transcripts,
so do not commit them or upload without approval. No automatic retry or overwrite.
Use AC power for controlled runs, then repeat finalist settings on battery and
with PyCab Qt running (no layout commands from the benchmark).

Unpaced measures complete-file decoding throughput. Paced uses the original
sample-time schedule (40 ms chunks by default), and measures final availability
relative to the simulated release time at the end of the WAV. If processing
falls behind, this delay is included rather than shifting the release clock;
maximum frame delivery lag is reported separately. The 300 ms synthetic zero
tail is processed immediately on release, not played or slept through. This is
not a live microphone/GUI latency test. The model is warm; initialization and
first warmup are separate. Linux peak process RSS is reported, not model-only
memory. Sample counts matter: p95 on small samples is descriptive.

Hotword mode is optional and separate. Supply a frozen UTF-8 file of short phrases,
one per line, using the same spelling/case as the English model. Use
`--decoding-method modified_beam_search --hotwords-file PATH --hotwords-score 1.5`.
Compare greedy, beam without hints, and beam with hints; avoid tuning on held-out
samples. The binary SentencePiece model is converted to the text vocabulary
format required by the pinned Sherpa engine; only hashes of the frozen input
file are reported. The native decoder remains isolated from the control worker.
Hotwords are bias, not a whitelist or authorization. Do not guess an ID or
correct a negation. There is no dynamic roster integration yet.

## Initial execution evidence (2026-12-22)

Real model and Python runtime were provisioned and all model SHA256 values
verified. On a Linux x86_64 cloud AMD EPYC 9V74, two CPU threads, default
greedy search, 40 ms frames and 300 ms tail:

- Two upstream English speech fixtures (6.625 s and 16.715 s) matched their
  references in all six unpaced trials (three repeats each); median whole
  decode 1.038 s, p95 1.740 s. Other tests were running on this host, so the
  measurements are illustrative.
- A real-time-paced trial of the 6.625 s speech fixture matched its reference;
  final text was available 31.7 ms after simulated release, maximum frame
  delivery lag 8.8 ms. A 3 s synthetic silence clip yielded empty text,
  38.6 ms release-to-final. Only one replay of each condition was measured.
- Initialization including local asset verification was about 3.4–3.5 s.
- Modified beam search recognized the public speech fixture correctly, but
  emitted "AND" on the same synthetic silence clip without hints and "I AM"
  with a short Amtrak/locomotive/train-brake hint. This is a concrete regression
  versus greedy in this tiny test; beam/hotwords are not approved for integration.
  It is a nonspeech transcript, not an executed command. Evaluate independent
  silence/noise cases before accepting any biasing configuration.
- The hinted two-trial report had a peak process RSS of about 213 MiB; this
  includes Python and the runtime and is not directly comparable to model size.
- A small unit suite exercises sample validation, normalization and timing,
  final flush, isolated streams, missing assets, report provenance, silence
  scoring and no report overwrite. Five experimental tests pass. No tests
  need native models or real hardware. Full suite in the scratch environment
  initially had 2872 passes, 78 optional-dependency skips and 5 failures in
  existing isolated subprocess launchers (dependencies were on PYTHONPATH).
  The failed launcher tests and the new tests passed in a separate venv with
  dependencies on its own site-packages (14 focused passes). The full suite was
  not rerun there; this is not a full multi-version tox pass.

These are compatibility/smoke results, not PyTrain semantic accuracy, not
short-command performance, not a Deck GPU-vs-CPU comparison, and not Android
measurements. The upstream fixtures are literary speech, not railroad commands.
No WAVs, model weights or private reports are checked in. The next evidence must
come from the existing saved Deck command corpora and fresh quiet/noisy held-out
microphone recordings.

## Android

Evaluate the same pinned English model family on the Anbernic Android device
via the upstream Kotlin/Java/JNI native streaming API, not by porting the Python
HTTP server. Confirm exact hardware, ABI, Android API level, RAM, microphone
and controller mapping first. The initial comparison should use CPU INT8, 1/2/4
threads, explicit 16 kHz PCM capture, and the same chunk/tail and hotword settings
as Deck. Investigate the platform's native runtime build from the matching tag;
the Python runtime is not an Android package. Confirm distribution licenses and
actual AAR/native ABI support independently. No Android application changes
are part of this branch.

A future Android or Qt host owns microphone and push-to-talk. Capture/decoder
queues must be bounded, and all frames tagged to the utterance and selection
generation. On release, finish the decoder and emit only the final result.
Partial results must never dispatch. Disconnection, focus/target change,
cancel, timeout and app pause discard stale results. Do not bypass the existing
command interpreter, target/argument validation, authorization, manual halt or
command receipt semantics.

## Next decision

Use the same simulated command scorer for Whisper and Sherpa transcripts; count
wrong scope/ID/action/argument, rejected or ambiguous input, negation mistakes
and false positives separately from WER. Do not promote the recognizer or
change existing defaults until held-out command recognition and latency are
acceptable. Target median post-release recognition under 250 ms and p95 under
500 ms, but accuracy and avoiding wrong commands take precedence. A live
push-to-talk experiment in PyCab would be a separate feature after the
standalone comparison; leave Mac and existing Deck deployment unchanged.

## Focused paired recognition study (2026-12-22)

Dave reported four specific Whisper problems: "show my" heard as "Joe Mike",
ten heard as "n", and Acela and Strasburg. The original private WAV files
and reports were not available in the cloud workspace. Do not interpret the
following synthetic smoke test as a result on Dave's voice or the Deck.

The new comparator accepts the existing Vulkan reports and Sherpa reports
with the exact same file names, SHA256 audio hashes, references, sample kinds
and repeat IDs. It rejects mismatched inputs and writes a new private JSON:

```sh
python -m pytrain_mcp.speech_sherpa_compare \
  --whisper /private/path/whisper.json \
  --sherpa /private/path/sherpa.json \
  --output /private/path/paired.json
```

It records every raw transcript and normalized match (case, punctuation,
and zero through ten only), specific phrase-presence counts, paired wins
and pure parser output (local control, roster search/activity and selection).
It compares typed proposed arguments, preserving numeric slots and named
queries (case-insensitive). It never invokes an interpreter, LLM, backend or
layout. Unscorable references, e.g. bare "show my engines", are explicitly
excluded from the parser-match denominator. Nonspeech hallucinations and
control proposals are separately counted; these are not executed commands.
A phrase can be present in the wrong slot and still fail parser scoring.

### Synthetic diagnostic results

16 single-pass clips, two FFmpeg Flite voices (slt, rms), eight phrases:

- Show my Acela engines
- Show my Strasburg engines
- Show my engines
- Set engine sixty to speed ten
- Set engine sixty to speed one
- Select engine ten
- Select my Acela
- Select my Strasburg

Generate each clip with, for example:

```sh
ffmpeg -f lavfi -i 'flite=text=Show my Acela engines:voice=slt' \
  -ar 16000 -ac 1 -c:a pcm_s16le slt-01.wav
```

Use version-1 benchmark manifest, with each phrase exactly as written above.
Both recognizers ran on identical audio on a cloud Linux CPU. Whisper used
whisper.cpp commit 96ec4d9823e9d0211944172da35f9f29134af990,
unquantized small.en (SHA256
c6138d6d58ecc8322097e0f987c32f1be8bb0a18532a3f88f734d1bbf9c41e5d),
four threads, beam 5, best-of 1, no fallback, no prompt, no GPU, no flash
attention, CLI (not the Deck server). Sherpa used the pinned INT8 model,
two threads, 40 ms frames, 300 ms tail unless otherwise specified.

| Recognizer | Show my (6) | Ten (4) | Acela (4) | Strasburg (4) | normalized exact (16) | parser match (14) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Whisper CPU small.en | 6 | 4 | 0 | 1 | 5 | 6 |
| Sherpa greedy | 3 | 2 | 0 | 0 | 1 | 0 |
| Sherpa modified beam, no hints | 3 | 2 | 0 | 0 | 1 | 0 |
| Sherpa beam, uppercase hints, score 1.5 | 3 | 2 | 0 | 1 | 2 | 1 |
| Sherpa beam, uppercase hints, score 3, 600 ms tail | 4 | 2 | 0 | 3 | 4 | 3 |

The hotwords were ACELA, STRASBURG and SHOW MY (one phrase per line).
The model's BPE vocabulary is uppercase; an initial mixed/lowercase file
did not improve the four phrase counts. For this model use uppercase
hotwords. Both score and tail changed in the last row; the benefit cannot
be attributed to either alone. Neither backend recognized Acela correctly.
Whisper produced "acyla", "ASLU" and "MyAcelo"; Sherpa produced
"A SALUTE", "SOLE", and (with hints) "ACEOLA". One RMS Strasburg clip
was "stressberg" in Whisper and "STRASBURG" in Sherpa with uppercase
hints at score 1.5. Sherpa often misheard "set" as "said" and dropped
the number in "select engine ten". These results are a warning that
streaming speed is not sufficient. Do not select this candidate for deployment.
The 0–10 normalization also does not equate "sixty" to "60", so the
normalized exact-score column is deliberately stricter than intent matching.

Next run matched 300/600 ms tails and vocabulary scores independently,
using no-hints controls and held-out silence/noise, and compare stronger
streaming English models. Freeze the selected settings before evaluating
Dave's recordings; no per-utterance hints or post-hoc corrections. Reuse
the existing quiet and layout-noise WAV archives and matching Whisper JSON
reports, not fresh re-recordings, to establish historical comparability.
Run the paired benchmark on Deck, then replay the same corpus in the
Android native integration. No changes to working Apple or production
recognition paths. No private WAVs or reports are committed.
