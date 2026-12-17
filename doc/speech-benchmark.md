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
