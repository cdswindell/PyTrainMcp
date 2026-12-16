# Natural-language command processing (Phase 1)

The CLI and reusable interpreter use **existing MCP tool schemas** as the
contract. A language model selects tools and supplies arguments; PyTrainMcp
validates and executes them locally using the existing backend. Neither the
AI provider nor the text console implements Lionel protocols or opens another
Base connection inside PyCab.

## Set up on macOS or Linux

In your PyTrainMcp checkout and activated virtual environment:

```bash
python -m pip install -r requirements.txt
python cli/pytrain-chat.py --help
```

The source launcher imports the checked-out code and starts the sibling
`cli/pytrain-mcp.py` in the same Python environment for native operation.
No editable install of PyTrainMcp is required. If using an installed package,
substitute the `pytrain-chat` command for `python cli/pytrain-chat.py` in
all examples. Both entry points accept the same arguments.

1. Create an API project and API key at [OpenAI API keys](https://platform.openai.com/api-keys).
   Enable API billing if needed; API usage is billed independently of ChatGPT.
2. Put your key into the process environment as `OPENAI_API_KEY` (prefer your
   OS or shell secret manager). For a temporary Bash/zsh terminal session,
   enter it without printing or saving it to shell history:

   ```bash
   read -s OPENAI_API_KEY
   export OPENAI_API_KEY
   ```

   Paste the key when prompted. Do not put it in the repository, config.toml,
   Flatpak manifest, application logs or a shared command history.
3. Start with `python cli/pytrain-chat.py --demo --write --trace`. Demo needs the AI API
   but never contacts real trains. `--write` is necessary to simulate controls.

By default the console uses `gpt-5-mini`. Specify `--model MODEL` or set
`PYTRAIN_MCP_MODEL` to override it with a function-calling Responses API
model available to your API project. The adapter sends normal function tool
definitions, not a remotely hosted MCP endpoint. See the
[OpenAI function-calling guide](https://developers.openai.com/api/docs/guides/function-calling).
The adapter requests `store=False`; this is not a guarantee of zero provider
data retention. Check your API project's data controls and policies.

## Try the simulated layout

```text
PyTrain [no selection]> Which engines are on the layout?
PyTrain [no selection]> Set the Santa Fe's momentum to high.
PyTrain [no selection]> /engine 60
PyTrain [engine 60]> Blow this engine's whistle twice.
PyTrain [engine 60]> Bring this engine up to restricted speed.
PyTrain [engine 60]> What is this engine's reported speed?
PyTrain [engine 60]> /clear
PyTrain [no selection]> /quit
```

These are sample inputs, not a recording of a live AI response. Demo controls
record simulated events; not all demo actions update the reported component
state, and no physical operation is confirmed. The `--trace` flag reveals
MCP call arguments and actual structured results. Without trace, write receipts
are still shown. A one-shot invocation is useful for queries:

```bash
python cli/pytrain-chat.py --demo --command "Which switches are configured?" --trace
```

## Connect to the real layout

```bash
# Only if PyTrain is not already available in your environment:
python -m pip install 'pytrain-ogr>=2.17.12,<3'
python cli/pytrain-chat.py -client --trace
python cli/pytrain-chat.py -server YOUR_PYTRAIN_SERVER --trace
```

Replace the address and optionally supply a TCP port. Once queries work, use:

```bash
python cli/pytrain-chat.py -server YOUR_PYTRAIN_SERVER --write --engine 60 --trace
```

The console uses the usual PyTrain startup conventions:

| Arguments to `pytrain-chat` | Runtime behavior |
|---|---|
| None or `-client` | Discover a running PyTrain server; client mode. |
| `-server HOST[:PORT]` | Connect to a specific PyTrain server; client mode. |
| `-base [IP[:PORT]]` | Start a PyTrain server connected to Base 3; discover it automatically if no IP is given. |
| `-base [IP[:PORT]] -ser2` | Connect to Base 3 and LCS SER2 in server mode (PyTrain's default serial settings). |
| `-echo` | Echo received TMCC/PDI commands. |
| `-debug` | Enable native PyTrain debug logging. |
| `--demo` | Use fictional, simulated state; no native runtime. |

The original long options (`--discover`, `--server`, `--base`) remain
available; `--client`, `--ser2`, `--echo`, and `--debug` are also aliases.
Connection modes are mutually exclusive. SER2 requires Base mode, and
native diagnostics are not available in demo mode (use `--trace` instead).
Native echo and logging go to stderr; `--trace` separately shows AI/MCP
tool calls and results. Normal PyTrain defaults are retained for serial
settings. Never select direct Base mode while another server is managing
that Base. The dedicated stdio MCP subprocess owns the native runtime. This is not
a network-facing MCP server. Each live write shows the exact tool name and
arguments (including default scope), and requires an affirmative interactive
terminal response. Piped input cannot approve a live write. The operator
should verify the target, exact arguments and physical layout before confirming.
Do not rely on the AI for emergency stopping. Normal PyTrain/PyCab controls
remain independent of the AI service.

## Use from a host application

The provider-neutral class is reusable by an application that already has
a connected MCP Client. To share an initialized PyTrain runtime, use the
embedded API (with the OpenAI SDK available; do not install another PyTrain distribution):

```python
from mcp import Client
from pytrain_mcp.ai import CommandContext, CommandInterpreter
from pytrain_mcp.ai.providers.openai import OpenAIProvider
from pytrain_mcp.server import create_attached_server


async def ask_layout(runtime, message, tmcc_id):
    provider = OpenAIProvider()
    try:
        async with Client(create_attached_server(runtime)) as client:
            processor = CommandInterpreter(client, provider)
            return await processor.execute(message, context=CommandContext("engine", tmcc_id))
    finally:
        await provider.aclose()
```

For writes the server and interpreter both need `write=True`, and the host
must provide an async `approve(invocation) -> bool` function that reviews the
actual proposed tool and arguments. The interpreter will not perform an
unapproved write. The host should run this work on its AI/MCP worker loop,
marshal GUI updates and approval requests through Qt signals, and snapshot
the current selection at the start of a request. Do not move the physical
throttle, brake, or HALT inside the AI path.

The `ModelProvider` protocol creates a new `ModelSession` for an utterance.
Its asynchronous `next(outputs)` method returns text or typed ToolCall
proposals; the interpreter returns structured tool outputs with their original
call IDs. This enables future providers and deterministic test providers without
an OpenAI dependency. Each user message is independent except for explicit
host selection; conversational memory across messages, audio, and PyCab UI
integration are not part of this phase.

## Limits and privacy

* The interpreter only presents explicitly supported layout tools with the right
  read/write annotations, not future administration or arbitrary CLI execution.
* The current MVP uses a maximum of eight model rounds and twelve tool calls per
  utterance; malformed calls, ambiguous/missing resolver results, duplicate write
  invocations, denied approval and MCP errors stop that utterance.
* AI failure before a command stops execution; an interrupted or timed-out native
  write can have uncertain delivery. Do not automatically retry it. A submission
  is not physical confirmation. A later rejection cannot roll back earlier writes.
* The model can misunderstand an instruction. Model text and roster labels are
  untrusted. Confirm real write arguments before sending; output receipts are
  independent of the model's interpretation. No API key is passed to the tools.
* Commands, selected ID/scope, schemas, and returned roster/state/catalog data can
  be transmitted to the AI provider; `--trace` also displays local results.
  The explicit demo mode avoids sending real layout state.
* All unit tests use scripted providers, in-memory MCP/demo or mocked HTTP
  transport. Running tests requires no real API key, network request or layout.

```bash
tox -p
PYTHONPATH=src python -m pytest tests/test_interpreter.py tests/test_openai_provider.py tests/test_chat.py tests/test_source_launchers.py
```

The optional SDK HTTP contract test requires the OpenAI extra; without it, that
test is skipped. CI installs the extra in its native compatibility job.
