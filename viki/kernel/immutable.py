"""Deep immutability helpers for security/audit boundaries."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any


def deep_freeze(value: Any) -> Any:
    """Recursively convert common mutable containers into immutable values."""

    if isinstance(value, Mapping):
        frozen = {deep_freeze(k): deep_freeze(v) for k, v in value.items()}
        return MappingProxyType(frozen)
    if isinstance(value, list):
        return tuple(deep_freeze(item) for item in value)
    if isinstance(value, tuple):
        return tuple(deep_freeze(item) for item in value)
    if isinstance(value, set):
        return frozenset(deep_freeze(item) for item in value)
    return value

