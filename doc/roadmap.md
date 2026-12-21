# PyTrain MCP implementation roadmap

The goal is complete CLI coverage using PyTrain's parsers, enums, request classes,
and PDI definitions. Package identifiers are independently prioritizable work
areas, not an imposed order. Implemented means software-tested support; it does
not assert every locomotive or device has been physically tested.

| Package | Status |
|---|---|
| A — catalog/target identity/shared dispatch | Implemented foundation, versioned catalog, help, exact-ID/BT evidence and conservative 4D resolution |
| B — driving/lifecycle | Implemented speed/ramp/immediate, direction, stop, momentum, train brake, startup/shutdown, reset, native/emergency stop, engine-address stop/shutdown broadcasts; remaining boost/brake/relative/labor/stall work planned; sound RPM setting is available in E |
| C — bells/horns | Implemented supported variants, canonical tone/crossing sequences, timing |
| D — couplers/AUX/numeric | Implemented all native-supported CLI choices; AUX3 on/off/option2 explicitly unsupported because upstream enums provide no commands |
| E — sound/volume/dialogue | Implemented EngineCli sound/volume, dialogs.py, sounds.py, information/status queries, Legacy ramp-with-dialogue, sound sequence control and refuelling sound |
| F — lighting | Implemented all lighting.py actions and aliases |
| G — smoke/effects | Implemented all effects.py and EngineCli smoke actions, scenes and dynamic toggles |
| H/I — complete switch/route/accessory coverage | Existing switch positioning/route firing/accessory AUX subset; programming, editing and complete coverage planned |
| J — LCS/PDI | Planned typed module controls, queries/configuration and device-specific commands |
| K — programming, records and train configuration | Read-only ordered existing consist membership and identity evidence implemented; address/record programming, train creation/composition and persistent configuration adapters still planned |
| L — timing, sequences and cancellation | Native send timing and fixed sequences implemented; broader operation tracking/cancellation remains planned |
| M — queries and diagnostics | Current roster/state/catalog/identity and information/status query tools implemented; validation/export/cache/resync coverage remains planned |
| N — runtime administration and advanced operations | Planned explicit runtime/node maintenance, raw protocol and restart/update/shutdown adapters |
| O — deployment and UI | Future service/install/Raspberry Pi configuration and GUI-launcher coverage, distinct from train commands |

The catalog reports implemented, unsupported, and remaining planned families.
Full CLI parity is not complete. Parameter/protocol restrictions are derived
from actual native definitions and parser rules; a parser offering a spelling
does not prove the target protocol has an encoder. CLI BLEND_DIRECT 0–7 remains
narrower than native 0–15 deliberately.

Next priorities are selected by the user. No blanket exclusion removes PDI,
configuration, or administration from the eventual goal; those areas need
explicit adapters and scope-specific validation rather than arbitrary shell
or CLI text execution.

Keep existing upstream ramp ownership, momentum, retargeting, speed limits,
RPM/labor arbitration and immediate cancellation. Preserve exact requested
addresses and never merge engines solely by road name/number. Bluetooth IDs
provide corroborating evidence rather than guaranteed global identity.

Verification uses parser-to-manifest coverage, enum/request encoding across
protocols/scopes/2D/4D addresses, MCP schemas, simulation, transport mocks,
timeouts and lifecycle tests. Live layout commands require explicit user
instructions; automated tests send no physical commands. Submitted requests
remain distinct from observed or physically confirmed effects.

Phase 1 natural-language interpretation and a standalone text console are
implemented, using a provider-neutral MCP client and optional OpenAI adapter.
The first Phase 2 standalone voice milestone is implemented below. Streaming,
Deck-specific input, Phase 3 PyCab voice integration and authenticated remote
transport remain future work that reuse this layer.


## Standalone voice milestone

Implemented the first Phase 2 standalone console, `pytrain-voice`, with explicit
Enter-to-start/stop capture, OpenAI file transcription, reusable recorder/provider
interfaces, shared chat/interpreter controls, model preflight, bounded in-memory
audio, cancellation/failure handling and phase timing output. Source and package
entry points are supported. Offline tests use fake microphones and mocked HTTP.
See [voice setup](voice.md). Real microphone/API and Steam Deck testing remain
operator tasks; hold-to-talk button bindings, streaming, spoken replies and PyCab
integration remain future work.

## Shared session / PyCab foundation

The terminal consoles now share a UI-independent session controller with
selection, cancellation/generation tracking, events and the existing approval
policy. An adapter uses PyCab's public selection monitor for GUI updates and
committed engine/train display requests. An explicit `.env` helper gates the
future Deck voice/MCP feature without affecting manual PyCab or standalone MCP.
See [session API](session-controller.md) and [Deck integration](steam-deck-integration.md).

Next: wire an optional push-to-talk PyCab UI to this controller on a worker loop,
then pin/package it into the existing nogpio Flatpak and validate real Deck audio,
focus, approvals and suspend/resume. No PyCab/Flatpak UI changes or local speech
recognizer are included in the controller extraction.

## Deferred: roster-derived speech vocabulary

After the fixed railway-hint and fresh-recording studies, add runtime vocabulary
hints using **unique words across all roster road names**, rather than appending
every full road name or limiting the source to selected/recent engines. Deduplicate
words case-insensitively across the complete roster, omit unknown/empty fields,
and combine the result with the fixed railway vocabulary. Refresh when roster
metadata changes and respect the recognizer's context budget. This is inference
context, not model retraining or a replacement for live roster target resolution.

User preference recorded: defer implementation for now; validate any later
roster-derived hints on fresh engine-name recordings before production adoption.

## Deferred: opt-in voice feedback

Add an optional feedback flow for users to review the original transcript, supply
a corrected transcript, and describe their intended command and target. Keep
what was spoken distinct from what the user wanted the application to do. Where
available, associate recognition settings, model/vocabulary version, and acoustic
conditions with each example to help diagnose recurring failures.

Feedback collection is off by default. Retaining a recording requires explicit
user permission; users can submit text corrections without audio. Explain what
is retained, provide review/deletion controls, and require explicit permission
before uploading or sharing recordings or feedback. Do not silently retain the
normal in-memory voice recordings, upload feedback, or use it for training.

Use consented examples to evaluate vocabulary hints, new command wording and,
if warranted, speech-model fine-tuning. Keep held-out speakers/recordings for
regression checks, including noise, negations and increase/decrease distinctions.
Submitting feedback must never execute or retry a layout command or bypass the
shared session controller's target resolution and control checks. Implementation
is deferred; this roadmap entry enables no collection or recording retention.

## Local voice pilot update

The runtime roster-vocabulary option is now included in the warm-worker pilot,
using `ComponentState.road_name_words()` and engine-word frequencies from
`ComponentState.road_name_words_count()` in PyTrain/pytrain-ogr-nogpio 2.20.2.
This supersedes the earlier deferral of that implementation. All five scopes
are queried and words deduplicated; bounded context and the fixed-only comparison
option are documented in [local voice worker](local-voice-worker.md). Opt-in
correction/audio feedback collection remains deferred and is not enabled.


## Distribution target: normal PyCab entry points

Production voice support must launch through `cli/pycab-qt.py` and the installed
`pycab-qt` command. The private Mac pilot script is temporary test packaging.
Normal PyCab setup should manage its optional shared MCP dependency, native
transcription runtime, persistent model cache and saved voice preferences.
On macOS, microphone app identity/permissions must be handled behind the regular
launch flow. Voice capture remains explicitly push-to-talk, with the existing
selection, cancellation and control checks. Finish live Mac validation before
integrating and testing the Steam Deck Flatpak; Android remains deferred.

## Number recognition coverage

The target is 30/30 correctly understood quiet validation commands, accurate
railway vocabulary, and reliable spoken numbers. Exhaustive text-parser coverage
now checks cardinal and digit-by-digit forms for every ID from 1 through 9999.
Acoustic recognition remains a separate validation requirement.

Build a dedicated speech evaluation set for TMCC IDs from 1 through 9999 and
individual digits 0 through 9. Cover whole-number and digit-by-digit forms,
including “eighty-eight” and “eight eight,” hundreds and thousands, and road
numbers with leading zeros. Keep spoken road numbers distinct from TMCC IDs;
apply each scope's valid address range after recognition.

Prioritize number errors observed in real use, then expand coverage across the
range using multiple speakers and held-out recordings. Evaluate transcription,
resolved scope/ID, incorrect-target submissions, rejection rate, and latency
separately. Use these measurements to compare decoding guidance, candidate models,
and eventual fine-tuning; adding vocabulary hints does not retrain model weights.
Do not convert uncertain letter transcriptions into guessed numeric targets.
Collect recordings or use them for training only with explicit user permission.
