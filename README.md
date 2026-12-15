# PyTrainMcp

An independent [Model Context Protocol](https://modelcontextprotocol.io/) (MCP)
server for [PyTrain](https://github.com/cdswindell/PyLegacy), the Lionel
Legacy/TMCC model railroad control system.

PyTrainMcp connects **directly to PyTrain**. It can run as a PyTrain client
connected to an existing server, or explicitly start PyTrain in direct Base mode.
It does not require PyTrainApi, Alexa, or PyCab. The MCP tools sit above a
separate native backend, intended to be reusable by future applications.

## Status: initial read-only proof of concept

Version 0.1.0 exposes roster and state queries, not control commands. No AI tool
can change speed, direction, switches, routes, accessories, the roster, or
server administration. There is an explicitly simulated mode for development
without a model railroad, and a native mode intended for live layout testing.

Reported speeds are PyTrain speed steps, not actual movement measurements.
Unknown data remains unknown. Roster synchronization is required before native
queries succeed. A synchronized snapshot does not prove every physical device
is reachable, and multiple scope queries are not atomic.

## Get started

Python 3.11–3.14 is the supported range. The project uses the official MCP
Python SDK v2. No AI SDK or credentials are needed for the server itself.

### Try the demo without any hardware

On macOS or Linux:

```bash
git clone https://github.com/cdswindell/PyTrainMcp.git
cd PyTrainMcp
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
pytrain-mcp --help
```

A demo server can be launched by an MCP host using:

```bash
pytrain-mcp --demo
```

This is an MCP stdio subprocess, not an interactive terminal application. It
waits for protocol messages; use an MCP client to discover and call its tools.
It has no network connection to PyTrain, and all roster data is simulated.

### Connect to a real layout

Install the optional native dependency (standard PyTrain distribution):

```bash
python -m pip install -e '.[native,dev]'
```

Select exactly one connection mode. For an existing running PyTrain server, use
its address, adding a custom TCP port only if needed:

```bash
pytrain-mcp --server 192.168.1.100
```

The address above is an example; replace it with your server's address.

Alternatively, explicitly request PyTrain server discovery on a trusted LAN:

```bash
pytrain-mcp --discover
```

Or start PyTrain directly against a Base 3:

```bash
pytrain-mcp --base 192.168.1.101
```

**Direct Base mode starts its own PyTrain server.** Do not select this mode if a
PyTrain server is already controlling that Base. For the initial test, use the
existing server in client mode instead. Upstream startup can register a PyTrain
client or initialize a Base connection; read-only describes the exposed MCP
tools, not complete absence of network traffic.

Use `--startup-timeout 60` if initial synchronization takes longer than the
default 30 seconds. Use one MCP subprocess per native PyTrain instance; do not
try to reconnect repeatedly in the same process.

On a Steam Deck, do not install both `pytrain-ogr` and `pytrain-ogr-deck` into
the same environment: they provide the same Python package. The Deck-specific
distribution and its Flatpak integration will be validated separately before
voice integration. **No changes to PyCab are needed or made by this project.**

## Tools

| Tool | Arguments | Description |
|---|---|---|
| `list_engines` | None | Engine roster and state |
| `find_engines` | `query` | Case-insensitive road name/number search |
| `get_engine_state` | `tmcc_id` | Exact engine TMCC ID |
| `list_trains` | None | Train roster and state |
| `get_train_state` | `tmcc_id` | Exact train TMCC ID |
| `list_switches` | None | Switch roster and state |
| `list_routes` | None | Route roster and state |
| `list_accessories` | None | Accessory roster and state |
| `list_blocks` | None | Block list and state |
| `get_component_state` | `scope`, `tmcc_id` | Exact ID by component scope (block ID for blocks) |
| `get_layout_status` | None | Per-scope counts and engine/train reported speed summary |

All tools return structured output and advertise their read-only behavior.
Engine IDs and road numbers are distinct: search by name/road number first, and
use the returned TMCC identifier to retrieve precise state.

Example natural-language requests in a compatible AI host:

* “List the engines on my layout.”
* “Find my Santa Fe locomotives.”
* “What state does PyTrain report for engine 60?”
* “How many engines have nonzero reported speed? Which speeds are unknown?”

## AI integration

See [AI integration](docs/ai-integration.md) for connecting a local MCP host,
testing tools directly, and the path to a voice-enabled client. Start with
`--demo` before changing its configuration to a live native connection.

This first version supports local stdio only. It does not start an MCP HTTP
listener and does not require public port forwarding. PyTrain's own network
services are subject to its existing security model; use a trusted LAN.

## Development

```bash
python -m pip install -e '.[dev]'
python -m pytest
ruff check .
ruff format --check .
tox -p
python -m build
```

The default test suite uses simulated or fake PyTrain runtimes, never sends
commands to physical equipment, and exercises the real MCP protocol. GitHub
Actions tests Python 3.11, 3.12, 3.13, and 3.14.

* [Architecture](docs/architecture.md)
* [Roadmap](docs/roadmap.md)

License: LGPL-3.0-only, consistent with PyTrain. See [LICENSE](LICENSE) and
[COPYING](COPYING).
