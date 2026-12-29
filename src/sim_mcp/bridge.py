"""Locate the battle-simulator checkout without vendoring it.

Same shape as ``tacticus-replay-fp``'s bridge: a copy of engine code drifts
silently, so this package resolves a checkout and imports from it instead.

Resolution order:

1. ``$TACTICUS_ENGINE_PATH``
2. the first hit in ``DEFAULT_ENGINE_PATHS``
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

ENV_VAR = "TACTICUS_ENGINE_PATH"

_REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_ENGINE_PATHS = (
    _REPO_ROOT.parent / "tacticus-battle-simulator",
)


class EngineNotFound(RuntimeError):
    """The battle-simulator checkout could not be located."""


def _is_engine(candidate: Path) -> bool:
    return (candidate / "battle_simulator").is_dir()


def engine_path() -> Path:
    """Return the engine checkout root, honouring the env override."""
    override = os.environ.get(ENV_VAR)
    if override:
        candidate = Path(override).expanduser()
        if not _is_engine(candidate):
            raise EngineNotFound(
                f"No battle simulator at {candidate} (from {ENV_VAR}). "
                f"Point {ENV_VAR} at the checkout containing 'battle_simulator/'."
            )
        return candidate

    for candidate in DEFAULT_ENGINE_PATHS:
        if _is_engine(candidate):
            return candidate

    searched = ", ".join(str(p) for p in DEFAULT_ENGINE_PATHS)
    raise EngineNotFound(
        f"No battle simulator found. Searched: {searched}. "
        f"Set {ENV_VAR} to the checkout containing 'battle_simulator/'."
    )


@lru_cache(maxsize=1)
def ensure_importable() -> Path:
    """Put the engine on ``sys.path`` exactly once. Returns the engine root."""
    root = engine_path()
    entry = str(root)
    if entry not in sys.path:
        sys.path.insert(0, entry)
    return root


def is_available() -> bool:
    """True when the engine can be located — for skip-not-fail test guards."""
    try:
        engine_path()
    except EngineNotFound:
        return False
    return True
