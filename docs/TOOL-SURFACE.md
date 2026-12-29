# Tool surface contract

Four tools run over stdio. Simulation requests use a separately provided engine.

## Why this package exists

The offline engine accepts file paths. The production service restricts its arguments and returns `400 FORBIDDEN_PRODUCTION_OPTION` for unsupported flags. This adapter also limits compute and validates roster IDs.

This package is the boundary. Callers pass named, validated arguments; only
`tools.build_trace_argv` writes a command line, and it emits exactly four flags.
`tests/test_tools.py` asserts that set exactly, so a new flag cannot appear
without a failing test.

## Tools

### `list_bosses`

No arguments. Returns every boss the engine knows, with `id`, `name`, `faction`.
Ids are the allowlist for `simulate_battle`.

### `list_heroes`

No arguments. Returns `heroes` and `machines_of_war`, each with `id`, `name`,
`faction`, and `rarity` for heroes.

### `engine_capabilities`

No arguments. Returns the engine version and feature flags from `/capabilities`.

Call this before asserting any behaviour is modelled. The engine's own README
says ability behaviours are under active calibration and not all boss abilities
are at parity.

### `simulate_battle`

| Argument | Type | Required | Bounds |
|---|---|---|---|
| `boss` | string | yes | exact match against `list_bosses` |
| `team` | string[] | yes | 1–5 ids, no duplicates, exact match against `list_heroes` |
| `turns` | integer | no | 1–50, default 20 |
| `seed` | integer | no | 0–2³¹−1, omitted means engine default |

Unknown arguments are **rejected**, not ignored. The schema's
`additionalProperties: false` is advisory — nothing validates it before dispatch
— so `server.ALLOWED_ARGS` enforces it at runtime. A caller who sends
`trace_cap` gets an error rather than silently having the limit dropped.

Returns the engine's structured result: `success`, `summary`, `report`, `trace`,
`traceVersion`.

## Limits, and why

Compute is the abuse surface here, not data. The simulator is deterministic and
read-only, so there is no user data to leak, but an unbounded request is a denial
of service against the hardware it runs on.

| Limit | Value |
|---|---|
| Team size | 5 |
| Turns | 50 |
| Trace events | 2,000 (fixed server-side) |
| Timeout | 30 s (fixed server-side) |

Trace cap and timeout are **not caller-settable**. `MAX_TRACE_CAP` and
`MAX_TIMEOUT_MS` bound what this package may ever choose, not what a caller may
ask for. The HTTP socket budget is derived as the engine budget plus
`SOCKET_TIMEOUT_MARGIN_S`, so a slow-but-healthy run never surfaces as
"cannot reach the engine service".

Roster matching is exact. There is deliberately no fuzzy lookup, because a
resolver that guesses is a resolver that can be steered. Rejections include a
substring-matched suggestion list so a wrong id is still actionable.

## What is deliberately absent

- **No user-supplied YAML, stat profiles, or board states.** The engine accepts
  all three. Exposing them hands a remote caller the parser.
- **No `/play-prefix`.** It replays a prefix and needs a richer input contract.
- **No job submission.** `/submit` and `/jobs` imply server-side state; every
  tool here is a single synchronous call.
- **No auth.** stdio needs none. Auth belongs with the HTTP transport.

## Known gaps

1. **Roster needs a local engine checkout.** `roster.py` imports
   `GameDataLoader` through the bridge, so this package cannot yet run fully
   detached from the engine source. Adding `/bosses` and `/heroes` routes to the
   engine service would decouple it. Simulation already goes over HTTP.
2. **Offline tests use a small roster.** The synthetic fixture provides `test-boss` and `test-hero`. Live simulation requires an engine and compatible data.
3. **No mechanics-explanation tool yet.** The engine has `ActionExplainV1` and
   `MechanicProbeV1` schemas carrying `legal`, `rejection_reasons`,
   `mechanic_evidence` and `trace_event_refs`. Those are the natural basis for
   the "why did this happen" tool that motivated this work, and they are not
   exposed over HTTP yet.
4. **The engine's serve docstring is stale.** It says
   `python -m battle_simulator --serve --port 8100`, but `__main__.py` has no
   such flag. The working command is `python -m battle_simulator.server`.
5. **The engine service is the real perimeter.** It authenticates nothing unless
   `SIM_SERVICE_API_KEY` is set (it defaults to `127.0.0.1:8100` and
   refuses a non-loopback bind without a key). A caller who reaches that port
   directly does *not* get the path-reading flags: the service's 13-option
   allowlist returns `400 FORBIDDEN_PRODUCTION_OPTION` for `--data-root`,
   `--parity-input-file`, `--stat-overrides` and `--strategy-spec-json`. What is
   bypassable is this package's *tighter bounds* — the engine enforces its own,
   looser limits on a direct call (up to 200,000 trace events, a 300s timeout;
   `--turns` is capped at 50 in both places), against this package's
   `MAX_TRACE_CAP` (5,000) and `MAX_TIMEOUT_MS` (60,000), so a direct caller gets
   higher-bounded, not unmetered, compute, plus the identifiers `/capabilities`
   returns when no key is set. The roster is not separately bypassable: this
   package's id allowlist is loaded from the same `GameDataRepository` the
   service mounts, not a narrower set. Setting a key remains a deployment
   prerequisite.
6. **The MCP SDK dependency is pinned `>=2,<3`.** `server.py` uses the 2.x
   constructor-kwarg handler API. The 1.x decorator API does not exist on
   `Server` in 2.x, and an unbounded range silently installs an SDK the code
   cannot use — the server then dies on every start.
