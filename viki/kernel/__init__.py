"""Authoritative VIKI policy-kernel primitives."""

from .executor import ExecutionError, ExecutionResult, SecureExecutor
from .immutable import deep_freeze
from .models import (
    CapabilityName,
    DataClass,
    Identity,
    Invocation,
    InvocationToken,
    ObjectBinding,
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
    "ExecutionError",
    "ExecutionResult",
    "Identity",
    "Invocation",
    "InvocationToken",
    "ObjectBinding",
    "PolicyDecision",
    "PolicyEngine",
    "PolicySnapshot",
    "SecureExecutor",
    "TaskContext",
    "UserMode",
    "Workspace",
    "build_default_registry",
    "deep_freeze",
]

from .audit import AuditIntegrityError, VikiAuditLedger
from .projection import CapabilityProjection

__all__ += ["AuditIntegrityError", "VikiAuditLedger", "CapabilityProjection"]
