"""Allow explicit, offline testing without changing runtime roster loading."""

import os

import pytest

from sim_mcp import roster, server, tools


@pytest.fixture(autouse=True)
def synthetic_roster(monkeypatch):
    if os.environ.get("SIM_MCP_TEST_ROSTER") != "synthetic":
        return
    sample = roster.Roster(
        bosses=(roster.Entry("test-boss", "Test Boss", "Test"),),
        heroes=(roster.Entry("test-hero", "Test Hero", "Test"),),
        machines_of_war=(),
    )
    for module in (roster, server, tools):
        monkeypatch.setattr(module, "load_roster", lambda: sample)
