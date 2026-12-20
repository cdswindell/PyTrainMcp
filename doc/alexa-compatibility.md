# PyTrain Alexa utterance compatibility

The imported vocabulary comes from PyAlexa's
`skill-package/interactionModels/custom/en-US.json`: **30 intents, 296 sample
utterance templates**, their slot definitions, canonical values and synonyms.
The bundled snapshot is `src/pytrain_mcp/ai/alexa_utterances.json`. It contains
command data, not executable instructions. The original source SHA-256 is
`0c48e1a3fac9ad839f3dc078e4eca0f59e08309bd17270ce9ba72fcb800f8d6b`.

This is a deterministic text-intent grammar shared by the Mac, Steam Deck and
terminal adapters. It does not retrain Whisper, Alexa or OpenAI, replace the
microphone/transcriber, or guarantee that spoken audio yields the intended text.
The existing validated local path still handles named targets and commands beyond
this Alexa vocabulary. Unrecognized full text can still use normal model fallback.

## Coverage

| Alexa intent | Handling in this app |
|---|---|
| HaltIntent | Global HALT, including `Alexa halt`, `emergency stop`, `stop everything`, `stop my layout`, `whoa` |
| StartUpShutDownIntent | Startup/shutdown; immediate/no dialog/silent maps to immediate, with dialog/delayed maps to delayed |
| StopImmediateIntent | Existing engine/train stop operation |
| ResetIntent | Existing engine/train reset operation |
| SpeedIntent | Numeric and named railroad speeds; explicit dialog and immediate modifiers preserved |
| SetDirectionIntent | Forward/reverse and their synonyms; toggle is recognized but unavailable |
| MomentumIntent | Original numeric 0–7 mappings, including medium low=2, medium high=5, low plus=1; protocol restrictions remain |
| RingBellIntent | Ding, toggle, on/off; timed ding only, subject to protocol support |
| SoundHornIntent | Horn/steam whistle/grade crossing; timed ordinary horn, fixed crossing sequence |
| OpenCouplerIntent | Front/rear coupler, including connector/back synonyms |
| SmokeLevelIntent | Original level synonyms; current protocol-aware smoke rules apply |
| ChangeVolumeIntent | Overall volume increase/decrease, including raise/lower |
| SequenceControlIntent | Native Legacy sound sequence control on/off; not an unattended driving sequence |
| ThrowSwitchIntent | Full ID+position; main/main line/thru/through and spur/siding/divergent/diverge/out |
| FireRouteIntent | Activate/fire/trigger route, including `fire 2` |
| GetStatusIntent | Local read-only state query for engine/train/switch/route/accessory |
| FindTmccIdIntent | Local roster resolution query; does not change GUI selection |
| AccessoryIntent | Recognized ASC2 on/off request; unsupported, sends no AUX substitute |
| PowerDistrictIntent | Recognized BPC2 district/track request; unsupported, sends no accessory or layout-power substitute |
| BoostSpeedIntent / BrakeSpeedIntent | Recognized held boost/brake request; unsupported, sends no guessed speed or train-brake level |
| RefuelIntent | Recognized held-reset refueling request; unsupported, sends no reset or sound-only substitute |
| SetPyTrainServerIntent / ProtocolIntent / ResetApiServerIntent | Recognized Alexa HTTP API configuration; use this host's connection settings instead |
| AMAZON.HelpIntent | Local help |
| AMAZON.CancelIntent | Finish the request without sending a layout command; does not undo an earlier submission |
| AMAZON.StopIntent | Exit the terminal session; in the embedded GUI, finish the voice request and keep the controller open |
| AMAZON.FallbackIntent / AMAZON.NavigateHomeIntent | No custom sample utterances in the supplied file; no Alexa platform event emulation |

Examples:

- `Throw switch twelve to main line`
- `Throw twelve to siding`
- `Trigger route two`
- `Open rear connector on engine sixty`
- `Set smoke level engine sixty dense`
- `Change momentum engine sixty to medium high`
- `Tell engine sixty to go backwards`
- `Start up engine sixty with no dialog`
- `Sound steam whistle on engine sixty for two seconds`
- `Get the status of switch twelve`

These samples are syntax examples, not instructions to operate a real layout.
Use real roster IDs and the correct engine/train scope when testing.

## Identity, ambiguity and safety

An explicit `engine 60` or `train 3` is a TMCC address. A bare `60` in a target
slot remains a roster/road-number query, matching this app's existing resolution
rules; it is not silently promoted to a TMCC address. Spoken cardinal numbers
are supported through 9999. Multiple matching roster entries still require a
choice, including the existing GUI roster-filter interaction.

Several Alexa short forms overlap. For example, `off engine 12` could mean
shutdown or smoke off. The grammar asks for an explicit action rather than
choosing one. Missing switch ID/position also produces clarification; bare
numeric follow-up answers are not implemented by this compatibility layer.

Only whole utterances match. Negations, conditions and unknown clauses do not
execute a recognized prefix. Compounds still preflight every target before any
submission. `stop and hold` is a named speed, not two compound actions.
Read-only mode, host write authorization, fresh identities, backend protocol and
speed limits, selection synchronization and cancellation remain in force. The
change adds no confirmation prompts. A submitted receipt does not confirm
physical execution.

Duration is never silently dropped. Positive whole-number seconds/minutes/hours
can reach existing timed ding/horn operations. A bell-on timer, held refueling,
or custom timing for a fixed grade-crossing sequence returns an unsupported
message instead of performing an untimed or different action.

The supplied file specifies ASC2 accessory and BPC2 power-district semantics in
its Alexa handlers. The current MCP `control_accessory` AUX1/AUX2 tool is a
different operation. Adding exact ASC2/BPC2 controls, held boost/brake/refueling,
and native direction toggle remains follow-up backend work with native contract
tests. Their utterances are already recognized for future implementation.

## Validation

`tests/test_alexa_utterances.py` exercises every supplied sample template and
slot value/synonym, then verifies representative utterances against real MCP
schemas and an inert demo backend. It also checks read-only queries, HALT aliases,
unsupported operations, timing, ambiguity, negatives, compounds and authorization.
The model-free grammar is packaged as wheel data; no Alexa service or SDK is
required at runtime. Recognition accuracy still needs fresh audio tests on the
Mac and Deck; no recordings are uploaded by this compatibility feature.

## Whisper vocabulary experiment

The Alexa terms can also help bias local speech recognition before interpretation.
See [the measured candidate hint and validation plan](alexa-whisper-hints.md).
The experimental hint is not enabled by default.
