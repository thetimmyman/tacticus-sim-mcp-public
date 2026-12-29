"""The boundary tests. These are the reason this package exists.

The engine's trace parser accepts flags that read arbitrary paths. Everything
here asserts that a caller cannot reach one.
"""

from __future__ import annotations

import os

import pytest

from sim_mcp import bridge, tools

# A missing engine must FAIL, not skip. A skipped security suite reports exit 0
# while asserting nothing, which is indistinguishable from a passing one in CI.
# Set SIM_MCP_ALLOW_SKIP=1 to opt into skipping on a machine without a checkout.
if not bridge.is_available() and os.getenv("SIM_MCP_TEST_ROSTER") != "synthetic":
    if os.environ.get("SIM_MCP_ALLOW_SKIP") == "1":
        pytestmark = pytest.mark.skip(
            reason=f"no engine checkout and SIM_MCP_ALLOW_SKIP=1 ({bridge.ENV_VAR})"
        )
    else:
        raise RuntimeError(
            f"No battle-simulator checkout found, so the boundary suite would assert "
            f"nothing. Set {bridge.ENV_VAR}, or SIM_MCP_ALLOW_SKIP=1 to skip on purpose."
        )


@pytest.fixture
def sample():
    """Select one boss and one unit from the test roster."""
    from sim_mcp.roster import load_roster

    roster = load_roster()
    assert roster.bosses, "engine roster has no bosses"
    assert roster.unit_ids, "engine roster has no units"
    return roster.bosses[0].id, sorted(roster.unit_ids)[0]


# ─── Roster allowlist ──────────────────────────────────────────────────────


def test_unknown_boss_rejected(sample):
    _, unit = sample
    with pytest.raises(tools.ValidationError, match="Unknown boss"):
        tools.validate_simulate(boss="no-such-boss", team=[unit])


def test_unknown_unit_rejected(sample):
    boss, _ = sample
    with pytest.raises(tools.ValidationError, match="Unknown unit"):
        tools.validate_simulate(boss=boss, team=["no-such-hero"])


def test_valid_request_accepted(sample):
    boss, unit = sample
    args = tools.validate_simulate(boss=boss, team=[unit])
    assert args.boss == boss
    assert args.team == (unit,)
    assert args.turns == tools.DEFAULT_TURNS


# ─── Bounds ────────────────────────────────────────────────────────────────


def test_team_size_capped(sample):
    boss, unit = sample
    oversized = [f"{unit}-{i}" for i in range(tools.MAX_TEAM_SIZE + 1)]
    with pytest.raises(tools.ValidationError, match="at most"):
        tools.validate_simulate(boss=boss, team=oversized)


def test_duplicate_units_rejected(sample):
    boss, unit = sample
    with pytest.raises(tools.ValidationError, match="duplicate"):
        tools.validate_simulate(boss=boss, team=[unit, unit])


def test_empty_team_rejected(sample):
    boss, _ = sample
    with pytest.raises(tools.ValidationError, match="non-empty"):
        tools.validate_simulate(boss=boss, team=[])


@pytest.mark.parametrize("turns", [0, -1, tools.MAX_TURNS + 1])
def test_turns_out_of_range_rejected(sample, turns):
    boss, unit = sample
    with pytest.raises(tools.ValidationError, match="turns"):
        tools.validate_simulate(boss=boss, team=[unit], turns=turns)


def test_bool_is_not_an_integer(sample):
    """bool subclasses int in Python; the guard must not let True through."""
    boss, unit = sample
    with pytest.raises(tools.ValidationError, match="turns"):
        tools.validate_simulate(boss=boss, team=[unit], turns=True)


def test_seed_out_of_range_rejected(sample):
    boss, unit = sample
    with pytest.raises(tools.ValidationError, match="seed"):
        tools.validate_simulate(boss=boss, team=[unit], seed=-1)


# ─── argv construction: the actual security boundary ───────────────────────

#: Flags that read or write paths, or inject engine internals. None may ever
#: appear in generated argv.
FORBIDDEN_FLAGS = {
    "--data-root",
    "--parity-input",
    "--parity-input-file",
    "--stat-overrides",
    "--hp-overrides",
    "--override",
    "--strategy-spec",
    "--strategy-spec-json",
    "--search-config",
    "--action-plan",
    "--output",
    "--profile",
    "--unit-configs",
    "--spawn-positions",
}


def test_generated_argv_carries_no_path_flags(sample):
    boss, unit = sample
    argv = tools.build_trace_argv(
        tools.validate_simulate(boss=boss, team=[unit], turns=3, seed=7)
    )
    assert FORBIDDEN_FLAGS.isdisjoint(argv), sorted(FORBIDDEN_FLAGS.intersection(argv))


def test_generated_argv_shape(sample):
    boss, unit = sample
    argv = tools.build_trace_argv(
        tools.validate_simulate(boss=boss, team=[unit], turns=3, seed=7)
    )
    assert argv[:3] == ["-m", "battle_simulator", "trace"]
    assert argv[argv.index("--boss") + 1] == boss
    assert argv[argv.index("--turns") + 1] == "3"
    assert argv[argv.index("--seed") + 1] == "7"


def test_seed_omitted_when_absent(sample):
    boss, unit = sample
    argv = tools.build_trace_argv(tools.validate_simulate(boss=boss, team=[unit]))
    assert "--seed" not in argv


def test_only_expected_flags_appear(sample):
    """An allowlist assertion, so a new flag cannot slip in unreviewed."""
    boss, unit = sample
    argv = tools.build_trace_argv(
        tools.validate_simulate(boss=boss, team=[unit], turns=3, seed=7)
    )
    flags = {a for a in argv if a.startswith("--")}
    assert flags == {"--boss", "--team", "--turns", "--seed"}


@pytest.mark.parametrize(
    "attack",
    [
        "../../etc/passwd",
        "boss --data-root /etc",
        "boss;cat /etc/passwd",
        "--data-root=/etc",
    ],
)
def test_injection_attempts_rejected_by_roster(sample, attack):
    """Roster matching is exact, so injection strings never become argv."""
    _, unit = sample
    with pytest.raises(tools.ValidationError):
        tools.validate_simulate(boss=attack, team=[unit])


# ─── --team joining, with a roster large enough to exercise it ─────────────


def test_team_join_uses_commas(monkeypatch, sample):
    """The bundled corpus has one hero, so the join needs a synthetic roster.

    Without this, changing ",".join to " ".join in build_trace_argv keeps every
    other test green while sending the engine one unknown unit.
    """
    from sim_mcp import roster as roster_mod

    boss, unit = sample
    real = roster_mod.load_roster()
    extra = roster_mod.Entry(id="second-unit", name="Second", faction="Test", rarity="Rare")
    fake = roster_mod.Roster(
        bosses=real.bosses,
        heroes=real.heroes + (extra,),
        machines_of_war=real.machines_of_war,
    )
    monkeypatch.setattr(tools, "load_roster", lambda: fake)

    argv = tools.build_trace_argv(
        tools.validate_simulate(boss=boss, team=[unit, "second-unit"])
    )
    assert argv[argv.index("--team") + 1] == f"{unit},second-unit"


def test_team_size_cap_uses_real_ids(monkeypatch, sample):
    """The cap must reject on SIZE, not on ids happening to be unknown."""
    from sim_mcp import roster as roster_mod

    boss, unit = sample
    real = roster_mod.load_roster()
    extras = tuple(
        roster_mod.Entry(id=f"filler-{i}", name=f"Filler {i}", faction="Test", rarity="Rare")
        for i in range(tools.MAX_TEAM_SIZE)
    )
    fake = roster_mod.Roster(
        bosses=real.bosses,
        heroes=real.heroes + extras,
        machines_of_war=real.machines_of_war,
    )
    monkeypatch.setattr(tools, "load_roster", lambda: fake)

    team = [unit] + [e.id for e in extras]  # all valid ids, one over the cap
    assert len(team) == tools.MAX_TEAM_SIZE + 1
    with pytest.raises(tools.ValidationError, match="at most"):
        tools.validate_simulate(boss=boss, team=team)


# ─── dispatch: the path callers actually reach ─────────────────────────────


class FakeClient:
    """Records what dispatch would have sent, without an engine service."""

    def __init__(self):
        self.calls = []

    def capabilities(self):
        return {"capabilities": {"engineVersion": "test"}}

    def simulate(self, argv, *, trace_cap, timeout_ms):
        self.calls.append({"argv": argv, "trace_cap": trace_cap, "timeout_ms": timeout_ms})
        return {"success": True, "argv_echo": argv}


def test_dispatch_rejects_unknown_tool():
    from sim_mcp.server import dispatch

    with pytest.raises(tools.ValidationError, match="Unknown tool"):
        dispatch("simulate_raw", {}, FakeClient())


def test_dispatch_rejects_unknown_argument(sample):
    """additionalProperties is advisory in the schema; dispatch must enforce it."""
    from sim_mcp.server import dispatch

    boss, unit = sample
    with pytest.raises(tools.ValidationError, match="does not accept"):
        dispatch("simulate_battle", {"boss": boss, "team": [unit], "trace_cap": 5000}, FakeClient())


def test_dispatch_rejects_args_on_no_arg_tools():
    from sim_mcp.server import dispatch

    with pytest.raises(tools.ValidationError, match="does not accept"):
        dispatch("list_bosses", {"limit": 5}, FakeClient())


def test_dispatch_simulate_sends_generated_argv(sample):
    from sim_mcp.server import dispatch

    boss, unit = sample
    client = FakeClient()
    dispatch("simulate_battle", {"boss": boss, "team": [unit], "turns": 4, "seed": 9}, client)

    assert len(client.calls) == 1
    sent = client.calls[0]
    assert sent["argv"][:3] == ["-m", "battle_simulator", "trace"]
    assert FORBIDDEN_FLAGS.isdisjoint(sent["argv"])
    assert {a for a in sent["argv"] if a.startswith("--")} == {
        "--boss",
        "--team",
        "--turns",
        "--seed",
    }
    assert sent["trace_cap"] == tools.DEFAULT_TRACE_CAP
    assert sent["timeout_ms"] == tools.DEFAULT_TIMEOUT_MS


def test_dispatch_list_tools_are_readonly(sample):
    from sim_mcp.server import dispatch

    client = FakeClient()
    for name in ("list_bosses", "list_heroes", "engine_capabilities"):
        assert dispatch(name, {}, client)
    assert client.calls == []


# ─── engine client error wrapping ──────────────────────────────────────────


def test_socket_timeout_becomes_engine_error():
    """TimeoutError is not a URLError; unwrapped it crashes the MCP handler."""
    import urllib.request

    from sim_mcp.engine_client import EngineClient, EngineError

    def boom(*_a, **_kw):
        raise TimeoutError("timed out")

    client = EngineClient(base_url="http://127.0.0.1:1", timeout_s=0.01)
    original = urllib.request.urlopen
    urllib.request.urlopen = boom
    try:
        with pytest.raises(EngineError, match="timed out"):
            client.simulate(["-m", "battle_simulator", "trace"], trace_cap=1, timeout_ms=1000)
    finally:
        urllib.request.urlopen = original


def test_socket_budget_exceeds_engine_budget():
    """A slow but healthy run must not surface as 'cannot reach the engine'."""
    from sim_mcp.engine_client import SOCKET_TIMEOUT_MARGIN_S, EngineClient

    seen = {}

    client = EngineClient(base_url="http://example.invalid", timeout_s=30.0)

    def capture(method, path, payload=None, timeout_s=None):
        seen["timeout_s"] = timeout_s
        return {}

    client_request = client._request
    object.__setattr__(client, "_request", capture)
    try:
        client.simulate(["x"], trace_cap=1, timeout_ms=tools.MAX_TIMEOUT_MS)
    finally:
        object.__setattr__(client, "_request", client_request)

    assert seen["timeout_s"] >= tools.MAX_TIMEOUT_MS / 1000 + SOCKET_TIMEOUT_MARGIN_S


# ─── the documented threat model must match the engine's allowlist ───


def test_threat_text_does_not_claim_the_service_allowlist_is_bypassable() -> None:
    """The engine rejects path-reading flags with 400 FORBIDDEN_PRODUCTION_OPTION.

    Docs that call this package's controls "advisory" or the engine allowlist
    "bypassable" overstate the risk, so pin the corrected wording.
    """
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    # Read the checkout, not the importable copy: an editable install can
    # resolve sim_mcp from a different tree than the README under test.
    tools_source = (root / "src" / "sim_mcp" / "tools.py").read_text(encoding="utf-8")
    tools_docstring = ast.get_docstring(ast.parse(tools_source)) or ""
    sources = {
        "tools.py docstring": tools_docstring,
        "README.md": (root / "README.md").read_text(encoding="utf-8"),
        "docs/TOOL-SURFACE.md": (
            root / "docs" / "TOOL-SURFACE.md"
        ).read_text(encoding="utf-8"),
    }

    for name, text in sources.items():
        lowered = text.lower()
        assert "allowlist is advisory" not in lowered, name
        assert "in this package is bypassable" not in lowered, name
        assert "reads from disk unconditionally" not in lowered, name

    # Each source must name the real refusal and the real residual risk.
    for name in ("README.md", "docs/TOOL-SURFACE.md"):
        assert "FORBIDDEN_PRODUCTION_OPTION" in sources[name], name
    assert "compute" in sources["README.md"].lower()
    assert "residual risk" in tools_docstring.lower()
