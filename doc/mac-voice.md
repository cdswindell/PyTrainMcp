# Mac local voice pilot

Mac voice uses the same warm small.en worker, roster hints, command session,
selection checks and direct command submission as the Steam Deck. The native
backend is explicitly `metal`; Deck configurations continue to default to Vulkan.
No microphone audio is uploaded. Optional OpenAI fallback interprets text only,
using a literal key in the configured `.env` file and the existing availability check.

## Private build

Extract `PyCabMacVoicePilot-0.9.2.zip` in Downloads. Keep any older pilot folder
until this one is tested; its `.env` and configuration are not copied into the ZIP. From Terminal:

```bash
cd ~/Downloads/PyCabMacVoicePilot-0.9.2
bash run-pycab-voice-pilot.sh
```

Python 3.11 or newer is required. Set `PYCAB_PYTHON` to the intended interpreter
if `python3` points elsewhere. The launcher creates its own `.venv`, installs the
supplied PyCab/no-GPIO wheels and published `pytrain-mcp[openai,local-voice]==0.9.2`
from PyPI. It verifies the installed MCP version before preparation and launch.
An old bundled MCP wheel is never installed. It does not replace an existing
PyCab installation. Close other
PyCab windows before testing. It discovers your existing PyTrain server as a client.
The pilot ZIP built on Apple Silicon contains ARM64 native binaries; Intel Macs
need native binaries built on Intel using the scripts below.

The Python library contains no speech model or native GPU runtime. The pilot
contains the separate Metal runtime. The first launch provisions the pinned
GGML small.en model (about 488 MB) into
`~/.cache/pytrain-voice/ggml-small.en`. Complete verified caches cause no model
network request on subsequent launches or pilot updates. Set `PYCAB_VOICE_CACHE`
to reuse a different cache. Configuration is written to `voice.json` in the pilot
folder; existing configuration is preserved. Native/model mismatches stop voice
startup instead of silently falling back to CPU or cloud audio.

Copy your existing `.env` into the pilot folder, or pass its absolute path as the
launcher's single argument, to enable optional text interpretation. No key is
required for local recognition and supported local commands.

Voice is already enabled by the pilot launcher; there is no separate on/off
switch. At the bottom of PyCab, hold **Hold to talk / F8** to record and release
to send. Use **fn + F8** if your Mac keyboard assigns media controls to F8. Recording is bounded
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

To install and verify the pilot without starting the GUI or connecting to a
layout, use `PYCAB_VOICE_PREPARE_ONLY=1 bash run-pycab-voice-pilot.sh`.

## First live test

Close other PyCab windows, then run the launcher. If using cloud text fallback,
pass the absolute path to your existing `.env` as the single argument; keep the key
out of the command itself. Without that file, supported local commands still work.
Expect `Using published pytrain-mcp 0.9.2` and `Using verified cached model.` if
the model was already prepared. Allow the model preparation on a first install.

1. Hold F8 or the on-screen microphone button and say "Select my Amtrak switcher."
   Release to submit, then verify the displayed engine is 737 before continuing.
2. Say "Ring the bell once", then "Start up silently" and "Shut her down silently".
   Each uses the local command path without an approval prompt.
3. Select a different engine in the GUI and ring its bell to verify synchronization.
4. When ready to test movement, request a low speed, reduce it, and stop. Speed
   increases submit directly; the configured backend limits still apply.
5. Say "All stop" to test global HALT. The other exact aliases are "Emergency",
   "Emergency shutdown", and "Houston, we have a problem".
6. Close the window, relaunch, and verify the model is reused from the cache.

The voice bar retains a separate "Heard:" transcript and reports speech and
command processing times. A failed voice selection blocks later component
controls until a successful voice or GUI selection; global HALT stays available.
These safeguards require MCP 0.9.1 or newer. The original 0.9.0 pilot does not
contain them. Updating an existing pilot in place can retain its original folder
name; the launcher verifies the installed package version.

Record the transcript and displayed target for any unexpected behavior. Mac
microphone recognition and physical outcomes require this manual live test;
automated checks use fake audio or saved clips and simulated command delivery.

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

### Live microphone diagnostic follow-up

One approved four-second Mac diagnostic had no clipped samples, but the existing
hint decoded "Amtrak" as "new track". A short fixed hint containing "Amtrak" and
"switcher" recognized that recording correctly in two local replays; it also
passed 24 saved speech and eight nonspeech replays. This is a limited diagnostic,
not evidence of general accuracy. Longer roster prompts sometimes inserted words
or produced text on noise, so they should be compared with
`roster_vocabulary: false` when diagnosing recognition. Do not repair misheard
names into executable targets. The diagnostic recording is temporary local data,
not a training or feedback corpus, and is not included in the package.
