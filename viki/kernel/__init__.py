"""Authoritative VIKI policy-kernel primitives.

Phase 1 is intentionally standalone: no changes to PersonalJarvis execution
paths are made yet. The kernel is tested before it is inserted between the
planner and existing executors.
"""

from .immutable import deep_freeze
from .models import (
    CapabilityName,
    DataClass,
    Identity,
    Invocation,
    InvocationToken,
    PolicyDecision,
    TaskContext,
    UserMode,
    Workspace,
)
from .policy import PolicyEngine, PolicySnapshot
from .registry import CapabilityDescriptor, CapabilityRegistry, build_default_registry

__all__ = [
    "CapabilityDescriptor",
    "CapabilityName",
    "CapabilityRegistry",
    "DataClass",
    "Identity",
    "Invocation",
    "InvocationToken",
    "PolicyDecision",
    "PolicyEngine",
    "PolicySnapshot",
    "TaskContext",
    "UserMode",
    "Workspace",
    "build_default_registry",
    "deep_freeze",
]

