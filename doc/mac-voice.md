# Mac local voice pilot

Mac voice uses the same warm small.en worker, roster hints, command session,
selection checks and direct command submission as the Steam Deck. The native
backend is explicitly `metal`; Deck configurations continue to default to Vulkan.
No microphone audio is uploaded. Optional OpenAI fallback interprets text only,
using a literal key in the configured `.env` file and the existing availability check.

## Private build

Extract `PyCabMacVoicePilot.zip` in Downloads. From Terminal:

```bash
cd ~/Downloads/PyCabMacVoicePilot
bash run-pycab-voice-pilot.sh
```

Python 3.11 or newer is required. Set `PYCAB_PYTHON` to the intended interpreter
if `python3` points elsewhere. The launcher creates its own `.venv`, installs the
supplied wheels, and does not replace an existing PyCab installation. Close other
PyCab windows before testing. It discovers your existing PyTrain server as a client.
The pilot ZIP built on Apple Silicon contains ARM64 native binaries; Intel Macs
need native binaries built on Intel using the scripts below.

The first launch provisions the pinned GGML small.en model into
`~/.cache/pytrain-voice/ggml-small.en`. Complete verified caches cause no model
network request on subsequent launches or pilot updates. Set `PYCAB_VOICE_CACHE`
to reuse a different cache. Configuration is written to `voice.json` in the pilot
folder; existing configuration is preserved. Native/model mismatches stop voice
startup instead of silently falling back to CPU or cloud audio.

Copy your existing `.env` into the pilot folder, or pass its absolute path as the
launcher's single argument, to enable optional text interpretation. No key is
required for local recognition and supported local commands.

Hold F8 or the on-screen button to record; release to send. Recording is bounded
to 20 seconds and held in memory. First use may request macOS microphone access.
After allowing access, hold the button again: granting permission never starts a
recording automatically. Denied access reports an instruction to use macOS System
Settings. Start by selecting an engine by name and verifying the displayed target,
then try a bell command. Voice controls, including speed increases, submit without
a confirmation prompt. Identity, schema, configured speed limits and stale-input
checks still apply.

The launcher starts Python inside `PyCabVoice.app`, which declares a microphone
purpose and app identity, while loading the selected virtual environment. Run the
shell launcher rather than double-clicking that internal app. A future signed Mac
release must retain the microphone purpose and appropriate signing/entitlements.
The normal Mac cab and `-deck` preview can both use `-voice-config`; Pi cab/layout
interfaces retain their existing behavior and have no voice UI by default.

## Native source builds

With Apple Command Line Tools and CMake available, check out whisper.cpp commit
`96ec4d9823e9d0211944172da35f9f29134af990`, then run from PyTrainMcp:

```bash
bash tools/build-whisper-metal.sh /path/to/whisper.cpp /path/to/pilot/whisper-metal
bash tools/build-mac-voice-launcher.sh /path/to/pilot/PyCabVoice.app
```

The Metal shader library is embedded. The build receipt records the revision,
architecture and binary checksum. Runtime logs must confirm the selected Metal
GPU; Vulkan verification remains specific to the Deck AMD adapter. The `local-voice`
package extra supplies the model downloader, which is used only during explicit
preparation. Production warm-worker startup never downloads weights.

## Validation

On the development M2 Ultra Mac, the production warm worker recognized all 12
saved final quiet speech samples exactly, including four negations, and discarded
all four nonspeech clips. Warm transcription took 0.105–0.165 seconds for these
samples. This small recorded corpus does not replace live Mac microphone testing
or establish general recognition accuracy. No layout commands were submitted.
Native Qt tests cover Mac F8 capture, input ownership, approval UI and emergency
access, alongside unchanged Deck voice and cab scaling scenarios. Unit tests cover
permission grant/denial, native backend isolation, cache/config preservation and
framework/shared Python library discovery.
