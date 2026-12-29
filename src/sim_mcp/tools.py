"""The tool surface: validated inputs in, engine argv out.

This module is the outer half of a defence in depth, not the only guard. The
engine's ``/simulate`` endpoint takes a raw argv list, but the
production service accepts only the 13 options in
``ALLOWED_PRODUCTION_TRACE_OPTIONS`` and rejects anything else deny-by-default
with ``400 FORBIDDEN_PRODUCTION_OPTION`` -- so the path-reading flags
(``--data-root``, ``--parity-input-file``, ``--stat-overrides``,
``--strategy-spec-json``) do not reach it. Those flags remain live on the
*offline* trace parser, which this package does not invoke.

So callers never supply argv. They supply a small set of named, validated
arguments, and ``build_trace_argv`` constructs the command line. Adding a flag
here is a deliberate act; nothing reaches the engine by default.

What this module enforces that the engine does not duplicate as tightly is the
*bounds*: team size, turn count, trace cap, timeout and seed range. Those are
the residual risk if a caller ever reached the engine service directly -- not
a file read, but higher-bounded compute: up to 200,000 trace events and a 300s
timeout server-side versus this module's ``MAX_TRACE_CAP`` (5,000) and
``MAX_TIMEOUT_MS`` (60,000); ``--turns`` is capped at 50 in both places, so
that one is not a residual risk at all. The roster id allowlist is not a
narrower set either -- it is loaded from the same ``GameDataRepository`` the
service mounts (see ``roster.py``), so a direct caller gains no roster a
sim_mcp caller could not already name.
"""

from __future__ import annotations

from dataclasses import dataclass

from .roster import load_roster

# ─── Bounds. Compute is the abuse surface, not data. ───────────────────────

MAX_TEAM_SIZE = 5
MIN_TURNS = 1
MAX_TURNS = 50
DEFAULT_TURNS = 20
MAX_TRACE_CAP = 5_000
DEFAULT_TRACE_CAP = 2_000
MAX_TIMEOUT_MS = 60_000
DEFAULT_TIMEOUT_MS = 30_000
MIN_SEED = 0
MAX_SEED = 2**31 - 1


class ValidationError(ValueError):
    """A caller argument was rejected before anything reached the engine."""


@dataclass(frozen=True)
class SimulateArgs:
    """A validated simulation request. Construct only via :func:`validate_simulate`."""

    boss: str
    team: tuple[str, ...]
    turns: int
    seed: int | None
    trace_cap: int
    timeout_ms: int


def _check_int(name: str, value: object, low: int, high: int, default: int | None) -> int:
    if value is None:
        if default is None:
            raise ValidationError(f"{name} is required")
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{name} must be an integer, got {type(value).__name__}")
    if not low <= value <= high:
        raise ValidationError(f"{name} must be between {low} and {high}, got {value}")
    return value


def _suggest(unknown: str, known: frozenset[str], limit: int = 5) -> str:
    """Cheap did-you-mean, so a rejection is actionable rather than a dead end."""
    lowered = unknown.lower()
    hits = sorted(k for k in known if lowered in k.lower())[:limit]
    return f" Closest ids: {', '.join(hits)}." if hits else ""


def validate_simulate(
    *,
    boss: object,
    team: object,
    turns: object = None,
    seed: object = None,
    trace_cap: object = None,
    timeout_ms: object = None,
) -> SimulateArgs:
    """Validate caller input against the engine roster and the bounds above."""
    roster = load_roster()

    if not isinstance(boss, str) or not boss:
        raise ValidationError("boss must be a non-empty string")
    if boss not in roster.boss_ids:
        raise ValidationError(f"Unknown boss id {boss!r}.{_suggest(boss, roster.boss_ids)}")

    if not isinstance(team, (list, tuple)) or not team:
        raise ValidationError("team must be a non-empty list of unit ids")
    if len(team) > MAX_TEAM_SIZE:
        raise ValidationError(f"team may have at most {MAX_TEAM_SIZE} units, got {len(team)}")
    if any(not isinstance(u, str) or not u for u in team):
        raise ValidationError("team entries must be non-empty strings")
    if len(set(team)) != len(team):
        raise ValidationError("team contains duplicate units")
    for unit in team:
        if unit not in roster.unit_ids:
            raise ValidationError(
                f"Unknown unit id {unit!r}.{_suggest(unit, roster.unit_ids)}"
            )

    return SimulateArgs(
        boss=boss,
        team=tuple(team),
        turns=_check_int("turns", turns, MIN_TURNS, MAX_TURNS, DEFAULT_TURNS),
        seed=(
            None
            if seed is None
            else _check_int("seed", seed, MIN_SEED, MAX_SEED, None)
        ),
        trace_cap=_check_int("trace_cap", trace_cap, 1, MAX_TRACE_CAP, DEFAULT_TRACE_CAP),
        timeout_ms=_check_int(
            "timeout_ms", timeout_ms, 1_000, MAX_TIMEOUT_MS, DEFAULT_TIMEOUT_MS
        ),
    )


def build_trace_argv(args: SimulateArgs) -> list[str]:
    """Render validated args as engine argv.

    The engine locates the ``trace`` token and parses everything after it, so
    the prefix is required. Every value here has already been range-checked or
    matched against the roster, so no caller string reaches a path-reading flag.
    """
    argv = [
        "-m",
        "battle_simulator",
        "trace",
        "--boss",
        args.boss,
        "--team",
        ",".join(args.team),
        "--turns",
        str(args.turns),
    ]
    if args.seed is not None:
        argv += ["--seed", str(args.seed)]
    return argv


# ─── MCP tool definitions ──────────────────────────────────────────────────

TOOL_DEFINITIONS = [
    {
        "name": "list_bosses",
        "description": (
            "List every boss the simulator can run, with id, display name and "
            "faction. Use the returned id verbatim when calling simulate_battle."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_heroes",
        "description": (
            "List every hero and machine of war that can appear on a team, with "
            "id, display name, faction and rarity. Use the returned id verbatim "
            "when calling simulate_battle."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "engine_capabilities",
        "description": (
            "Report the engine version and which simulation features this build "
            "supports. Call this before relying on any behaviour being modelled."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "simulate_battle",
        "description": (
            "Run a deterministic battle simulation of one team against one boss "
            "and return the structured event trace. Boss and unit ids must come "
            "from list_bosses and list_heroes. Results describe this engine "
            "build, which is still being calibrated against the live game — "
            "report unvalidated behaviour as unvalidated, never as fact."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "boss": {"type": "string", "description": "Boss id from list_bosses."},
                "team": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": MAX_TEAM_SIZE,
                    "description": "Unit ids from list_heroes. No duplicates.",
                },
                "turns": {
                    "type": "integer",
                    "minimum": MIN_TURNS,
                    "maximum": MAX_TURNS,
                    "description": f"Turns to simulate. Default {DEFAULT_TURNS}.",
                },
                "seed": {
                    "type": "integer",
                    "minimum": MIN_SEED,
                    "maximum": MAX_SEED,
                    "description": "Optional RNG seed for a reproducible run.",
                },
            },
            "required": ["boss", "team"],
            "additionalProperties": False,
        },
    },
]
