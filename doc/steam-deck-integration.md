# PyCab / Steam Deck integration

The shared session controller and selection adapter are implemented in this
repository. PyCab's voice panel/button bindings and the Flatpak manifest have not
been changed by this milestone. The next stage is an optional push-to-talk UI in
PyCab using these APIs, followed by packaging and hardware validation.

## Optional feature and ownership

Normal manual PyCab needs no OpenAI key and starts no voice MCP session. On the
Deck, enable the optional voice/MCP feature only when a designated `.env` file
contains a nonempty literal `OPENAI_API_KEY`. There will be no typed-command UI.
Completed speech transcripts are internal text inputs to the shared controller.

Use a fixed per-application path such as `$XDG_CONFIG_HOME/pycab/.env`. In the
current Flatpak app this normally maps on the host to
`~/.var/app/io.github.cdswindell.PyCab/config/pycab/.env`. Do not search arbitrary
working directories or parent directories. Never put keys into wheels, manifests,
release inputs or logs. Use restrictive file permissions.

```python
from pytrain_mcp.feature_config import read_voice_feature_config

config = read_voice_feature_config(explicit_env_path)
if config.configured:
    # Only now initialize optional OpenAI/audio/MCP services.
    start_voice_feature(config.api_key)
```

`start_voice_feature` above denotes the future host integration. The helper
requires a key in that file even if an API key is inherited in the environment;
it does not change `os.environ`, expand variables, import audio/OpenAI, or check
credentials online. Inject `config.api_key` into a host-owned `AsyncOpenAI`
client, then pass that client to `OpenAIProvider` and the transcription provider.
The host closes the shared SDK client once. Keep keys and config objects out of
serialized event/log payloads. Normal provider/model preflight is still needed:
a nonempty value does not prove authentication, quota or model access. Missing
configuration or provider failure must leave manual PyCab operational.

This gate applies to the optional Deck feature. Standalone chat/voice `.env`
loading and the independent MCP server remain unchanged. The MCP protocol itself
does not require OpenAI; the first Deck voice feature uses OpenAI transcription
and model fallback, while recognized commands use the local parser.

Use `Client(create_attached_server(existing_runtime, write=True))` on a worker
asyncio loop. Borrow PyCab's one existing PyTrain runtime, state store and command
buffer; do not invoke CLI startup or start a second client/subprocess. Keep the
GUI event loop responsive, and keep manual throttle/stop controls outside the
AI request queue. The host owns runtime startup/shutdown, optional feature state,
recording, push-to-talk bindings and provider cleanup. Close the controller,
selection bridge and MCP attachment before shutting down its runtime.

## Synchronizing the displayed engine

The current PyCab checkout exposes `from pytrain_ui import cab_selection`:

- `cab_selection.current` returns an immutable scope/TMCC ID/revision snapshot.
- `request_selection("ENGINE" | "TRAIN", tmcc_id)` returns a concurrent Future
  completed after Qt commits the display change. A refused panel change fails
  the Future. Never wait synchronously on the GUI thread.
- `subscribe(callback)` delivers committed changes on the GUI thread and returns
  an unsubscribe callback. On the Deck, selection follows the focused pane.

`PyCabSelectionBridge` adapts these actual APIs without importing Qt or PyCab:

```python
from pytrain_ui import cab_selection
from pytrain_mcp.ai import CommandInterpreter
from pytrain_mcp.ai.approval import ControlApprovalPolicy
from pytrain_mcp.pycab_selection import PyCabSelectionBridge
from pytrain_mcp.services import MCPServices
from pytrain_mcp.session import SessionController


async def attach_voice_session(client, provider, ask_operator, publish):
    # Host has already explicitly enabled live controls for this feature.
    services = MCPServices(client)
    policy = ControlApprovalPolicy(
        preview_speed=services.preview_speed,
        request_approval=ask_operator,
    )
    interpreter = CommandInterpreter(
        client,
        provider,
        write=True,
        approve=policy,
        fast_controls=True,
        remember_control_target=True,
        history_turns=6,
    )
    bridge = PyCabSelectionBridge(cab_selection)
    session = SessionController(
        interpreter,
        request_selection=bridge.request_selection,
        follow_control_target=True,
        on_event=publish,
    )
    try:
        await bridge.attach(session)
    except BaseException:
        await session.close()
        await bridge.close()
        raise
    return session, bridge  # Host must close both on teardown.
```

`ask_operator` must await a GUI approval decision through queued signals; it must
not read terminal input or block Qt. `publish` also marshals to Qt. GUI changes
cancel pending voice work and adopt the new focus. Explicit voice selections and
named control targets wait for the GUI selection commit before proceeding;
rejected changes send no control. Own selection notifications are suppressed to
avoid a feedback loop. Other component scopes clear implicit engine/train focus.
Capture the session generation at push-to-talk start and submit only the final
transcript with that generation, so an old recording cannot target a new engine.

## Bundling into the existing Flatpak

The inspected distribution is `PyCab-Flatpak/io.github.cdswindell.PyCab.yml`, with
app ID `io.github.cdswindell.PyCab`, a Freedesktop 26.08 runtime and bundled
CPython 3.14.8. Its current lock pins PyCab/PyTrain nogpio 2.17.11. Packaging must
first select compatible releases containing PyCab's public selection APIs and
PyTrain features required by this repository (currently PyTrain 2.17.14 minimum).

1. Build/pin `pytrain-mcp[voice]` and its complete dependency closure in the same
   application image. Resolve wheel/hash entries in `requirements-lock.txt` and
   release inputs; this build installs with `--no-deps`. Preserve `pip check`
   and existing Qt/QML smoke checks.
2. Retain one `pytrain-ogr-nogpio` distribution. Do not install the `native`
   extra or source `requirements-voice.txt`: those request standard `pytrain-ogr`,
   which overlaps the host's native package.
3. Bundle PortAudio and the Linux/Python-compatible audio dependencies. Add
   `--socket=pulseaudio` for microphone access; the inspected manifest already
   grants network access. See Flatpak's
   [sandbox permissions](https://docs.flatpak.org/en/latest/sandbox-permissions.html).
4. Keep credentials in user configuration outside the immutable image. With no
   configured `.env`, do not construct the optional MCP/OpenAI/audio session.
5. On real hardware verify microphone choice, push-to-talk mapping, GUI focus
   changes during recording/approval, speed-increase approvals, network loss,
   cancellation, suspend/resume and feature teardown. Measure capture,
   transcription, local/model interpretation and submission latency separately.

No local recognizer is bundled yet. The `Transcriber` interface permits later
comparison of OpenAI transcription with local recognition on actual Deck hardware
without changing command safety checks. An offline recognizer would need an
explicit revision of the current API-key feature gate and a decision about
unsupported commands that presently fall back to the model.
