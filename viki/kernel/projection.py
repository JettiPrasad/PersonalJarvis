"""Deterministic task-scoped capability projection.

Entitlement is computed before model/tool execution from the task context.
The resulting capability set receives a deterministic revision so an
authorization token can be invalidated when entitlement changes.
"""

from __future__ import annotations

import hashlib

from .models import TaskContext, canonical_json
from .registry import CapabilityRegistry


class CapabilityProjection:
    """Build and fingerprint the capability set available to one task."""

    def __init__(self, registry: CapabilityRegistry) -> None:
        self.registry = registry

    def names(self, ctx: TaskContext) -> tuple[str, ...]:
        return tuple(item.name.value for item in self.registry.project(ctx))

    def revision(self, ctx: TaskContext) -> str:
        projected = self.registry.project(ctx)
        payload = {
            "identity_id": ctx.identity.identity_id,
            "identity_kind": ctx.identity.kind,
            "workspace_id": ctx.workspace.workspace_id if ctx.workspace else None,
            "data_class": ctx.input_data_class.value,
            "mode": ctx.mode.value,
            "capabilities": [
                {
                    "name": item.name.value,
                    "default_decision": item.default_decision,
                    "schema": item.args_model.model_json_schema(),
                }
                for item in projected
            ],
        }
        return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


__all__ = ["CapabilityProjection"]
