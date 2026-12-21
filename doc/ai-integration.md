# Connect PyTrainMcp to an AI assistant

PyTrainMcp 0.1 supports a **local stdio MCP server** and same-process embedding.
The following host configurations use stdio. It exposes roster and state
queries by default. Add `--write` to enable the controls documented in
[the README](../README.md#enable-layout-controls). An MCP host launches the server as a
subprocess and communicates through standard input/output. No HTTP listener,
API key, language model or speech recognition is required by the standalone MCP server.
The optional [natural-language console](natural-language.md) is a separate MCP
client that uses the OpenAI API; these host settings do not require it.
Applications that already own a PyTrain runtime can instead use the
[embedded MCP API](../README.md#attach-to-an-existing-pytrain-runtime-python-api)
with an in-memory MCP client.

Start with simulated demo data. Then, on a computer that can already reach the
layout, try connecting as a client to the existing PyTrain server. Do not
replace your normal physical controls with an AI assistant.

## 1. Prepare a local installation

On macOS or Linux, in a terminal:

```bash
git clone https://github.com/cdswindell/PyTrainMcp.git
cd PyTrainMcp
# In an activated Python 3.11+ environment (existing virtualenv is fine):
python -m pip install -r requirements.txt
python cli/pytrain-mcp.py --version
command -v python
pwd
```

For a source checkout, use the absolute path to your Python interpreter as
the host's command and the absolute path to `cli/pytrain-mcp.py` as the first
argument, followed by the MCP mode and other options. For example:

```toml
[mcp_servers.pytrain]
command = "/Users/you/dev/PyTrainMcpEnv/bin/python"
args = ["/Users/you/dev/PyTrainMcpEnv/PyTrainMcp/cli/pytrain-mcp.py", "--demo"]
startup_timeout_sec = 90
tool_timeout_sec = 30
```

No editable installation is needed. The remaining examples show the equivalent
packaged console command `/Users/you/dev/PyTrainMcp/.venv/bin/pytrain-mcp`;
if running from source, replace that command with your Python interpreter and
prepend the absolute script path to the argument list. In the live examples,
retain that script path when changing the mode arguments.

Demo mode needs no PyTrain installation or layout connection. Before switching
to a real layout, install native support in the same environment:

```bash
# Install or upgrade native support when not using the source requirements:
python -m pip install --upgrade 'pytrain-ogr-nogpio>=2.20.2,<4'
```

Choose exactly one startup mode:

| Arguments | Purpose |
|---|---|
| `--demo` | Simulated layout; safe for offline integration tests. |
| `--server HOST[:PORT]` | Connect as a client to the existing PyTrain server (recommended live mode). Replace HOST with its actual local address. |
| `--discover` | Explicitly discover an existing PyTrain server on your local network. |
| `--base [IP[:PORT]]` | Run PyTrain in direct Base mode, automatically discovering Base 3 if no address is given. Only use when no other PyTrain server is managing that layout. |

The PyTrain-style aliases `-client`, `-server`, and `-base` are accepted.
Add `-ser2` to Base mode to also attach LCS SER2, or use `-echo` and
`-debug` for native diagnostics in stderr. With no connection arguments,
`pytrain-mcp`, `pytrain-chat`, and `pytrain-voice` all default to client mode with
automatic PyTrain server discovery. Direct Base/server mode remains explicit.

Add `--startup-timeout 60` if initial live synchronization needs more than the
default 30 seconds. This option is a PyTrain startup timeout; the AI host may
have its own independent MCP startup timeout. The `--server` address is the
upstream **PyTrain server**, not an MCP HTTP endpoint.

Opening a terminal and running the stdio server directly will normally wait
for an MCP client. That is expected. The host's stderr log, not stdout, is the
place to look for diagnostics.

## 2. ChatGPT desktop, Codex CLI and IDE extension (local)

[OpenAI's MCP configuration guide](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
describes local stdio support and shared MCP configuration for these three clients
when they use the same Codex host. The local computer must have the Python
environment installed and, for live mode, access to the layout's network.
A remote/cloud executor cannot use your Mac's local filesystem paths or LAN
automatically.

### ChatGPT desktop app

1. Open Settings and select **MCP servers**.
2. Add a server called `pytrain` with type **STDIO**.
3. Enter the absolute executable path and the argument `--demo`. If presented
   as separate argument fields, give each argument its own entry.
4. Save and restart as prompted. Use `/mcp` in the composer to inspect the
   connected servers and try the questions below.

These are local MCP settings, not the hosted ChatGPT web plugin connection
described in section 5.

### Codex CLI

Alternatively, configure the same local server using the CLI:

```bash
codex mcp add pytrain -- /Users/you/dev/PyTrainMcp/.venv/bin/pytrain-mcp --demo
codex mcp list
```

Start a new Codex session and use `/mcp` to check the connection. The IDE
extension offers equivalent MCP server settings.

Both methods populate the Codex MCP configuration, normally at
`~/.codex/config.toml`. You can edit the server's table directly instead:

```toml
[mcp_servers.pytrain]
command = "/Users/you/dev/PyTrainMcp/.venv/bin/pytrain-mcp"
args = ["--demo"]
startup_timeout_sec = 90
tool_timeout_sec = 30
```

Merge this table into the existing file; don't replace other server
configurations. To switch to a live layout, make PyTrain available as above and
change only the arguments, replacing the example hostname with your real
PyTrain server:

```toml
args = ["--server", "your-pytrain-server.local", "--startup-timeout", "60"]
```

Restart the host after changing its configuration. Use the existing-server
mode rather than starting a second direct Base controller.

## 3. Claude Desktop (local)

See the MCP project's
[local server configuration guide](https://modelcontextprotocol.io/docs/develop/connect-local-servers)
and Anthropic's
[local MCP help](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop).

Open Claude Desktop's developer settings and select Edit Config. The
configuration file on a Mac is
`~/Library/Application Support/Claude/claude_desktop_config.json`.
On Windows it is `%APPDATA%\Claude\claude_desktop_config.json`;
on Linux, `~/.config/Claude/claude_desktop_config.json`.

Merge this entry into `mcpServers` (preserving existing entries):

```json
{
  "mcpServers": {
    "pytrain": {
      "command": "/Users/you/dev/PyTrainMcp/.venv/bin/pytrain-mcp",
      "args": ["--demo"]
    }
  }
}
```

Fully quit and reopen the desktop application, then check its available tools
in the connector menu. For live mode, after making PyTrain available,
replace the demo argument with an argument array such as
`["--server", "your-pytrain-server.local", "--startup-timeout", "60"]`.

A local Claude Desktop configuration is separate from Claude's cloud-based
remote connectors. See the official help page for current UI details and
log locations if the server is not available.

## 4. Test the tools

In an MCP-enabled chat with demo mode selected, ask:

| Natural-language request | Expected tool |
|---|---|
| List all engines in the demo roster. | `list_engines()` |
| Find the Berkshire. | `find_engines(query="Berkshire")` |
| Show engine 737's reported state. | `get_engine_state(tmcc_id=737)` |
| Summarize the layout, including unknown speeds. | `get_layout_status()` |

Demo results include a simulated Berkshire (TMCC ID 737) with a reported
speed of 25 and target of 30; these are speed steps, not physical measurements.
The simulated Hudson has unknown speed. A successful empty roster is not the
same as a scope whose data could not be retrieved.

You can test the MCP protocol without any AI service or subscription. From
the checkout with your Python environment activated (for installed packages,
replace the script path in `args` with `["-m", "pytrain_mcp", "--demo"]`):

```bash
python - <<'PY'
import asyncio
import sys
from mcp import Client, StdioServerParameters

async def main():
    params = StdioServerParameters(
        command=sys.executable,
        args=["cli/pytrain-mcp.py", "--demo"],
    )
    async with Client(params, read_timeout_seconds=10) as client:
        print("Tools:", [tool.name for tool in (await client.list_tools()).tools])
        for name, args in (
            ("list_engines", {}),
            ("find_engines", {"query": "Berkshire"}),
            ("get_engine_state", {"tmcc_id": 737}),
            ("get_layout_status", {}),
        ):
            result = await client.call_tool(name, args)
            if result.is_error:
                raise RuntimeError(f"{name} failed: {result.content}")
            print(name, result.structured_content)

asyncio.run(main())
PY
```

In any live session, check the initial results against your existing PyTrain
controller. Unknown/null values must stay unknown. The reported speed is not
proof that an engine is physically stopped or moving.

## 5. ChatGPT web or a private cloud-connected plugin

ChatGPT web does not read a computer's local Codex MCP configuration. The
current [custom MCP server guide](https://developers.openai.com/api/docs/guides/custom-mcp-server)
describes connecting through a plugin using a remote URL or **Secure MCP
Tunnel**, subject to account and workspace permissions. This project does not
currently implement a remotely accessible HTTP MCP server or HTTP authentication.

For an eligible account, OpenAI's
[Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
is a promising way to connect the existing stdio server without making the
railroad publicly accessible or opening an inbound firewall port. This path
requires a tunnel-enabled Platform organization, an authorized runtime API key,
a tunnel associated with the intended ChatGPT workspace, and the relevant
Tunnel/ChatGPT permissions.

For a **demo-only** private evaluation:

1. Create a tunnel in Platform tunnel settings and authorize only the intended
   workspace. Download the official
   [tunnel client](https://github.com/openai/tunnel-client/releases/latest).
2. Provision the runtime key as `CONTROL_PLANE_API_KEY` securely in the local
   process environment, not in this repository, MCP requests or chat.
3. Run the tunnel client on the machine with the installed MCP server. Replace
   the tunnel identifier and executable path:

   ```bash
   tunnel-client init \
     --sample sample_mcp_stdio_local \
     --profile pytrain-demo \
     --tunnel-id YOUR_TUNNEL_ID \
     --mcp-command "/Users/you/dev/PyTrainMcp/.venv/bin/pytrain-mcp --demo"
   tunnel-client doctor --profile pytrain-demo --explain
   tunnel-client run --profile pytrain-demo
   ```

4. In ChatGPT web, go to Plugins, choose the add-custom-MCP-server option,
   select Tunnel and your authorized tunnel, and configure authentication.
   Follow the official risk review and installation steps.
5. Select the resulting plugin in a conversation and run the demo tests.
   Stop the tunnel client when the evaluation is finished.

This is an optional integration documented against the current OpenAI guide,
not tested by PyTrainMcp. Do not connect a real layout until tunnel access,
account authentication, permitted tools and data sharing have been reviewed.
A tunnel prevents direct internet exposure; it is not a substitute for
authorization. Do not share the tunnel or plugin with other users unless
intended.

A future standalone Streamable HTTP transport would require an explicit
security design: authenticated and authorized users, minimal/private network
exposure, TLS, origin protection, logging without secrets, and strict scope
of permitted tools. Never port-forward the existing PyTrain server or Base to
the public internet just to access MCP.

## 6. Steam Deck voice support and OpenAI Realtime (future client)

The first version of PyTrainMcp supplies tools rather than a microphone or
voice application. It can be the same tool provider for a future
Steam Deck or iPhone voice client. One design keeps a local client-side MCP
connection to PyTrainMcp:

```text
Push-to-talk / microphone
         | audio
         v
Voice application <----> OpenAI Realtime API
         | local function-tool handler
         v
PyTrainMcp (stdio) --> existing PyTrain server --> layout
```

The [Realtime function tools guide](https://developers.openai.com/api/docs/guides/realtime-mcp)
describes function tools, where the developer's application executes calls,
and remote MCP tools, where the API calls that server itself. For a private
layout, a **local function-tool bridge** is a good starting point:

1. Launch PyTrainMcp using the SDK client and discover its tools.
2. Select the tools allowed for the client profile and register their names,
   descriptions and input JSON schemas as Realtime function definitions.
3. Receive completed function-call arguments from the model, validate them and
   dispatch only to the corresponding local MCP tools. Never expose arbitrary
   CLI commands, raw packets or model-specified network destinations.
4. Return the structured MCP result (or an explicit, sanitized tool error) in
   a Realtime function-call output associated with the original call ID, then
   let the model respond. Keep reported speed and actual motion distinct.

The current tool catalog can also be used by a text-based function-calling
client. This application bridge does not require a public MCP endpoint or
tunnel. Cloud inference receives the shared audio, prompts and tool data, so
consider the user's privacy choices.

An OpenAI API client uses developer API credentials and has
[API usage billing separate from ChatGPT subscriptions](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform).
Do not embed a developer API key inside a distributable Steam Deck package or
iPhone app; use securely managed credentials or a trusted application backend
that issues appropriate short-lived client credentials.

The proposed voice client is not implemented yet. When developed, it should
process speech asynchronously, preserve manual input and emergency-stop
controls, and never interpret an AI response as proof of successful physical
movement. Motion-control functions require the explicit `--write` launch option.

---

Host configuration and OpenAI integration documentation checked on
2026-12-15. The standalone MCP tests are independent of any AI host; actual
third-party host connections, Secure MCP Tunnel and live layout operation
require their own system testing.

Capability discovery now includes `list_capabilities`, `describe_command`, and
`resolve_engine`, with explicit Bluetooth identity evidence and ambiguity.
See the README for focused momentum/brake/lifecycle/bell/horn controls and timing.


## Expanded operating families

Use compact/family-filtered `list_capabilities` and `describe_command` rather
than supplying arbitrary CLI text. Typed family tools now cover D–G controls;
GET_INFO/GET_STATUS use the separate read-only query_engine_information tool.
The README gives exact ID examples, timing/protocol rules, and ramp-dialogue
behavior. These additions do not implement LCS/PDI/configuration/admin families;
those remain explicit roadmap packages rather than blanket exclusions.

Semantic reset/emergency/broadcast tools are now available with `--write`.
Use `describe_command` for reset/native_stop/emergency_stop/broadcast_stop/
broadcast_shutdown/sound_sequence_control/refueling_sound. Broadcast shutdown is
immediate by default and does not require a roster99 entry. Train reads include
ordered consist members and unresolved identity evidence; never silently rewrite
assigned member addresses or infer fuel refill from a sound submission.
