"""The allowlist: every id a caller may name.

Roster ids come from the engine's own ``GameDataLoader``, so this package can
never drift into accepting something the engine does not know about. Validation
is exact-match against these sets — no fuzzy lookup, no pass-through.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from .bridge import ensure_importable


@dataclass(frozen=True)
class Entry:
    """One roster member."""

    id: str
    name: str
    faction: str
    rarity: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        d: dict[str, str | None] = {"id": self.id, "name": self.name, "faction": self.faction}
        if self.rarity is not None:
            d["rarity"] = self.rarity
        return d


@dataclass(frozen=True)
class Roster:
    """Everything a caller is allowed to name, loaded once from the engine."""

    bosses: tuple[Entry, ...]
    heroes: tuple[Entry, ...]
    machines_of_war: tuple[Entry, ...]

    @property
    def boss_ids(self) -> frozenset[str]:
        return frozenset(e.id for e in self.bosses)

    @property
    def unit_ids(self) -> frozenset[str]:
        """Heroes and machines of war — anything that can appear on a team."""
        return frozenset(e.id for e in self.heroes) | frozenset(
            e.id for e in self.machines_of_war
        )


def _enum_value(raw: object) -> str:
    """Engine models use enums for faction/rarity; take the value."""
    return str(getattr(raw, "value", raw))


@lru_cache(maxsize=1)
def load_roster() -> Roster:
    """Load the roster from the engine. Cached — game data is static per process.

    Data root comes from the engine's own ``GameDataRepository.from_env`` +
    ``select_repository``, the same resolver its CLI and FastAPI service use,
    so this cannot drift into reading a different corpus than the one that
    runs the simulation.
    """
    ensure_importable()
    from battle_simulator.data_repository import (  # noqa: PLC0415
        GameDataRepository,
        select_repository,
    )
    from battle_simulator.v2 import GameDataLoader  # noqa: PLC0415

    repository = GameDataRepository.from_env()
    repository.validate()
    loader = GameDataLoader(select_repository(repository))
    loader.load_all()

    bosses = tuple(
        sorted(
            (
                Entry(id=b.id, name=b.name, faction=_enum_value(b.faction))
                for b in loader.bosses.values()
            ),
            key=lambda e: e.name,
        )
    )
    heroes = tuple(
        sorted(
            (
                Entry(
                    id=h.id,
                    name=h.name,
                    faction=_enum_value(h.faction),
                    rarity=_enum_value(h.rarity),
                )
                for h in loader.heroes.values()
            ),
            key=lambda e: e.name,
        )
    )
    machines = tuple(
        sorted(
            (
                Entry(id=m.id, name=m.name, faction=_enum_value(m.faction))
                for m in loader.machines_of_war.values()
            ),
            key=lambda e: e.name,
        )
    )
    return Roster(bosses=bosses, heroes=heroes, machines_of_war=machines)
