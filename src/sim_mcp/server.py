"""MCP stdio server exposing the bounded simulator tool surface.

Run with::

    python -m sim_mcp

Transport is stdio. See docs/TOOL-SURFACE.md for the protocol.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from .engine_client import EngineClient, EngineError
from .roster import load_roster
from .tools import (
    TOOL_DEFINITIONS,
    ValidationError,
    build_trace_argv,
    validate_simulate,
)


def _ok(payload: Any) -> str:
    return json.dumps(payload, indent=2, default=str)


#: Runtime enforcement of each tool's ``additionalProperties: false``. The
#: schema is advisory — nothing validates it before dispatch runs — so an
#: unrecognised key would otherwise be dropped in silence and the caller would
#: believe a limit they set was applied.
ALLOWED_ARGS = {
    "list_bosses": frozenset(),
    "list_heroes": frozenset(),
    "engine_capabilities": frozenset(),
    "simulate_battle": frozenset({"boss", "team", "turns", "seed"}),
}


def _reject_unknown_args(name: str, args: dict) -> None:
    allowed = ALLOWED_ARGS[name]
    extra = sorted(set(args) - allowed)
    if extra:
        permitted = ", ".join(sorted(allowed)) or "none"
        raise ValidationError(
            f"{name} does not accept {', '.join(extra)}. Accepted arguments: {permitted}."
        )


def dispatch(name: str, arguments: dict | None, client: EngineClient) -> str:
    """Route one tool call. Returns the text payload, or raises for the caller."""
    args = arguments or {}
    if name not in ALLOWED_ARGS:
        raise ValidationError(f"Unknown tool {name!r}")
    _reject_unknown_args(name, args)

    if name == "list_bosses":
        roster = load_roster()
        return _ok(
            {"count": len(roster.bosses), "bosses": [e.as_dict() for e in roster.bosses]}
        )

    if name == "list_heroes":
        roster = load_roster()
        return _ok(
            {
                "heroes": [e.as_dict() for e in roster.heroes],
                "machines_of_war": [e.as_dict() for e in roster.machines_of_war],
            }
        )

    if name == "engine_capabilities":
        return _ok(client.capabilities())

    if name == "simulate_battle":
        validated = validate_simulate(
            boss=args.get("boss"),
            team=args.get("team"),
            turns=args.get("turns"),
            seed=args.get("seed"),
        )
        result = client.simulate(
            build_trace_argv(validated),
            trace_cap=validated.trace_cap,
            timeout_ms=validated.timeout_ms,
        )
        return _ok(result)

    raise ValidationError(f"Unknown tool {name!r}")  # pragma: no cover - guarded above


def build_server():
    """Construct the MCP server. Imports the SDK lazily so tests need no deps.

    Written against the mcp 2.x API, where handlers are constructor kwargs
    (``on_list_tools`` / ``on_call_tool``) taking a request context and typed
    params. The 1.x decorator API (``@server.list_tools()``) does not exist on
    ``Server`` in 2.x, so pyproject pins ``mcp>=2,<3``: an unbounded range
    silently installs an SDK this file cannot use.
    """
    try:
        from mcp.server.lowlevel import Server
        from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool
    except ImportError:  # pragma: no cover - depends on optional extra
        print(
            "The MCP SDK is not installed. Run: pip install 'tacticus-sim-mcp[server]'",
            file=sys.stderr,
        )
        raise

    client = EngineClient.from_env()

    tools = [
        Tool(
            name=d["name"],
            description=d["description"],
            inputSchema=d["inputSchema"],
        )
        for d in TOOL_DEFINITIONS
    ]

    async def on_list_tools(_ctx, _params=None) -> ListToolsResult:
        return ListToolsResult(tools=tools)

    async def on_call_tool(_ctx, params) -> CallToolResult:
        try:
            text = dispatch(params.name, params.arguments, client)
        except ValidationError as exc:
            return CallToolResult(
                content=[TextContent(type="text", text=_ok({"error": "validation", "message": str(exc)}))],
                isError=True,
            )
        except EngineError as exc:
            return CallToolResult(
                content=[
                    TextContent(
                        type="text",
                        text=_ok({"error": "engine_unavailable", "message": str(exc)}),
                    )
                ],
                isError=True,
            )
        return CallToolResult(content=[TextContent(type="text", text=text)])

    return Server(
        "tacticus-battle-simulator",
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


def main() -> int:  # pragma: no cover - process entry point
    import asyncio

    from mcp.server.stdio import stdio_server

    server = build_server()

    async def _run() -> None:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    asyncio.run(_run())
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
