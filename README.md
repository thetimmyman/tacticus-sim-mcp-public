# tacticus-sim-mcp

A bounded MCP adapter for a separately supplied Tacticus battle simulator. The engine and game data are excluded.

Lets an AI client list the roster and run simulations without handing it the
engine's command line. Four tools, stdio transport, no network exposure.

The contract lives in [`docs/TOOL-SURFACE.md`](docs/TOOL-SURFACE.md). Read that
before adding a tool.

## Why not point clients at the engine service directly

The engine's FastAPI service takes a raw `argv` list. It is **not** a free-form
parser: the production service allows exactly the 13 trace options
in `ALLOWED_PRODUCTION_TRACE_OPTIONS` (`battle_simulator/server.py`) and rejects
everything else deny-by-default with `400 FORBIDDEN_PRODUCTION_OPTION`. So
`--data-root`, `--parity-input-file`, `--stat-overrides` and
`--strategy-spec-json` do not reach it. The *offline* trace parser still accepts
those path-reading flags; the service allowlist is deliberately narrower.

Handing callers a raw argv surface is still the wrong shape. It couples every
client to the engine's CLI contract, and it puts that one allowlist on the
critical path for every flag added from here on.

This package never forwards caller argv. It validates named arguments against
the engine's own roster and emits exactly four flags. `tests/test_tools.py`
asserts that set exactly.

## Quick start

```bash
# 1. Start the engine service (in the simulator checkout), bound to loopback
#    and with a key set. See the warning below before changing either.
export SIM_SERVICE_API_KEY="$(openssl rand -hex 32)"
python -c 'from battle_simulator.server import run_server; run_server(host="127.0.0.1")'

# 2. Install this package
pip install -e '.[server,dev]'

# 3. Run the MCP server over stdio
SIM_SERVICE_API_KEY="$SIM_SERVICE_API_KEY" python -m sim_mcp
```

> **Set a key before exposing the engine service.** The engine's `_require_auth`
> returns immediately when `SIM_SERVICE_API_KEY` is unset, so an unauthenticated
> service accepts any caller that can reach it. The engine defaults
> `--host` to `127.0.0.1` and refuses to start on a non-loopback address with no
> key, so this is a misconfiguration to avoid rather than the default.
>
> The residual risk is *not* arbitrary file reads. Reaching `/simulate` directly
> does not bypass the 13-option allowlist — `--data-root`, `--parity-input-file`,
> `--stat-overrides` and `--strategy-spec-json` all return
> `400 FORBIDDEN_PRODUCTION_OPTION` whatever the caller. The engine also enforces
> its own bounds on a direct call, so this is not unmetered compute — but they are
> looser than this package's: up to 200,000 trace events and a 300s timeout
> server-side versus this package's `MAX_TRACE_CAP` (5,000) and `MAX_TIMEOUT_MS`
> (60,000); `--turns` is capped at 50 both places. A direct caller also reaches
> the engine, game-data and snapshot identifiers that `/capabilities` discloses
> when no key is set. The roster is not a separate exposure: this package's
> allowlist is loaded from the same `GameDataRepository`/`GameDataLoader` the
> service mounts, so there is no narrower "package roster" to bypass today.
> Higher-bounded compute and version disclosure are the real exposure; arbitrary
> path reads and roster disclosure are not.

Register it with a client, for example in `claude mcp`:

```bash
claude mcp add tacticus-sim -- python -m sim_mcp
```

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `TACTICUS_ENGINE_PATH` | Engine checkout, for roster loading | resolved from the workspace layout |
| `SIM_SERVICE_URL` | Engine service base URL | `http://127.0.0.1:8100` |
| `SIM_SERVICE_API_KEY` | Bearer token for the engine service | unset (the engine then authenticates nothing, and refuses any non-loopback bind) |

The engine is **never vendored**. `bridge.py` resolves a checkout the same way
`tacticus-replay-fp` does, because a copy drifts silently.

## Test with a synthetic roster

Install the development dependencies with `pip install -e '.[dev]'`.
Run `SIM_MCP_TEST_ROSTER=synthetic python -m pytest` to exercise validation,
request construction, dispatch and error handling without a simulator.
The fixture supplies a boss and a hero only during tests. For integration
testing, set `TACTICUS_ENGINE_PATH` and run `python -m pytest` without
the fixture flag. A missing engine then fails the suite.
