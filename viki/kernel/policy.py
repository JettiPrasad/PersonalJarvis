"""Authoritative entitlement + authorization policy for the VIKI kernel."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

from .models import (
    Invocation,
    InvocationToken,
    PolicyDecision,
    TaskContext,
)
from .projection import CapabilityProjection
from .registry import CapabilityRegistry


@dataclass(frozen=True, slots=True)
class PolicySnapshot:
    revision: str
    secret: bytes

    @classmethod
    def create(cls, revision: str = "viki-kernel-1") -> "PolicySnapshot":
        return cls(revision=revision, secret=secrets.token_bytes(32))


class PolicyEngine:
    """Two-stage policy: entitlement projection, then exact invocation auth."""

    def __init__(
        self,
        registry: CapabilityRegistry,
        snapshot: PolicySnapshot | None = None,
    ) -> None:
        self.registry = registry
        self.snapshot = snapshot or PolicySnapshot.create()
        self.projection = CapabilityProjection(registry)

    def project(self, ctx: TaskContext):
        return self.registry.project(ctx)

    def entitlement_revision(self, ctx: TaskContext) -> str:
        return self.projection.revision(ctx)

    def authorize(
        self,
        *,
        ctx: TaskContext,
        invocation: Invocation,
        confirmation_id: str | None = None,
        ttl_s: float = 30.0,
    ) -> tuple[PolicyDecision, InvocationToken | None]:
        projected = {descriptor.name for descriptor in self.project(ctx)}
        entitlement_revision = self.entitlement_revision(ctx)
        if invocation.capability not in projected:
            return PolicyDecision.DENY, None

        descriptor = self.registry.get(invocation.capability)
        if invocation.identity_id != ctx.identity.identity_id:
            return PolicyDecision.DENY, None
        expected_workspace = ctx.workspace.workspace_id if ctx.workspace else None
        if invocation.workspace_id != expected_workspace:
            return PolicyDecision.DENY, None
        if invocation.input_data_class is not ctx.input_data_class:
            return PolicyDecision.DENY, None

        decision = (
            descriptor.decision_for_args(invocation)
            if descriptor.decision_for_args is not None
            else PolicyDecision(descriptor.default_decision)
        )
        if decision in {PolicyDecision.DENY, PolicyDecision.BLOCK}:
            return decision, None
        if decision in {
            PolicyDecision.CONFIRM,
            PolicyDecision.STRONG_CONFIRM,
        } and not confirmation_id:
            return decision, None

        expires_at = time.time() + ttl_s
        token = InvocationToken.issue(
            secret=self.snapshot.secret,
            invocation=invocation,
            policy_revision=self.snapshot.revision,
            entitlement_revision=entitlement_revision,
            expires_at=expires_at,
            confirmation_id=confirmation_id,
        )
        return decision, token

    def verify_token(
        self,
        *,
        ctx: TaskContext,
        invocation: Invocation,
        token: InvocationToken,
        confirmation_id: str | None = None,
        now: float | None = None,
    ) -> None:
        token.verify(
            secret=self.snapshot.secret,
            invocation=invocation,
            policy_revision=self.snapshot.revision,
            entitlement_revision=self.entitlement_revision(ctx),
            confirmation_id=confirmation_id,
            now=now,
        )
