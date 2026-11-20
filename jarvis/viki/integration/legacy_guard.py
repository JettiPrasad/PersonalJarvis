"""Fail-closed guard for legacy execution paths while VIKI is enabled."""

from __future__ import annotations

import os

VIKI_LEGACY_EXECUTION_BLOCKED = "viki-legacy-execution-blocked"

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def viki_enabled() -> bool:
    return os.environ.get("JARVIS_VIKI_ENABLED", "").strip().casefold() in _TRUTHY
