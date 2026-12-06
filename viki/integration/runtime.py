"""Production VIKI bridge for PersonalJarvis.

The runtime is explicit and opt-in. It exposes VIKI's typed capabilities through
PersonalJarvis' Tool protocol, while VIKI remains authoritative for entitlement
and secure execution.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from jarvis.core.paths import user_data_dir
from jarvis.core.protocols import ExecutionContext, SupervisorToolRequest, ToolResult
from viki.integration.brain_tool_gate import VikiBrainToolGate
from viki.integration.personaljarvis_gateway import VikiSupervisorGateway
from viki.kernel.audit import VikiAuditLedger
from viki.kernel.models import DataClass, Identity, TaskContext, UserMode, Workspace
from viki.kernel.policy import PolicyEngine
from viki.kernel.registry import build_default_registry

_TRUE = {"1", "true", "yes", "on"}


class VikiToolAdapter:
    """Structural adapter from a VIKI capability to PersonalJarvis Tool."""

    def __init__(self, descriptor: Any, gateway: VikiSupervisorGateway) -> None:
        self._gateway = gateway
        self.name = descriptor.name.value
        self.description = descriptor.description
        decision = str(descriptor.default_decision)
        self.schema = _with_properties(descriptor.args_model.model_json_schema())
        self.policy_category = descriptor.policy_category
        self.risk_tier = "block" if decision in {"block", "deny"} else (
            "ask" if decision in {"confirm", "strong_confirm"} else "safe"
        )

    async def execute(
        self,
        args: dict[str, Any],
        ctx: ExecutionContext,
    ) -> ToolResult:
        request = SupervisorToolRequest(
            trace_id=ctx.trace_id,
            origin="brain",
            user_utterance=ctx.user_utterance,
            rationale=str(ctx.config.get("rationale", "")),
            config_snapshot=dict(ctx.config),
        )
        result = await self._gateway.execute(self.name, args, request)
        if result.error != "confirmation_required":
            return result

        approval = ctx.config.get("viki_request_approval")
        trace_id = UUID(str(result.output.get("trace_id", ctx.trace_id)))
        if not callable(approval):
            await self._gateway.cancel_pending(trace_id)
            return result

        confirmation_id = f"viki-{uuid4().hex}"
        try:
            decision = await approval(
                confirmation_id,
                self.name,
                args,
                self._approval_summary(result.output),
            )
        except asyncio.CancelledError:
            await self._gateway.cancel_pending(trace_id)
            raise
        if decision not in {"allow", "allow_always"}:
            await self._gateway.reject_pending(trace_id)
            return ToolResult(
                success=False,
                output={"status": "rejected", "capability": self.name},
                error="confirmation_rejected",
            )
        return await self._gateway.confirm(trace_id, confirmation_id)

    def _approval_summary(self, output: Any) -> str:
        policy = str(output.get("policy_decision") or "confirm").replace("_", " ").upper()
        arguments = output.get("arguments") or {}
        detail = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
        if policy == "STRONG CONFIRM":
            if self.name == "filesystem.write_file":
                return (
                    f"STRONG CONFIRM: overwrite existing file {arguments.get('path', '')}. "
                    "Its current contents will be replaced. "
                    f"Proposed write: {detail}"
                )
            return f"VIKI requires strong confirmation for {self.name}. Target and scope: {detail}"
        return f"VIKI requests confirmation for {self.name}. Target and arguments: {detail}"


def _with_properties(schema: dict) -> dict:
    """Ollama's Qwen template parser rejects a tool schema without an object
    ``properties``; pydantic omits it for models with no fields."""
    schema = dict(schema)
    if not isinstance(schema.get("properties"), dict):
        schema["properties"] = {}
    schema.setdefault("type", "object")
    return schema


class VikiRuntime:
    """Process-level VIKI policy with a fresh immutable TaskContext per turn."""

    def __init__(
        self,
        *,
        identity: Identity,
        workspace: Workspace | None,
        input_data_class: DataClass,
        mode: UserMode,
    ) -> None:
        self.identity = identity
        self.workspace = workspace
        self.input_data_class = input_data_class
        self.mode = mode

        self.registry = build_default_registry()
        self.policy = PolicyEngine(self.registry)
        self.brain_gate = VikiBrainToolGate(self.registry)

        self.audit_path = user_data_dir() / "viki" / "audit.jsonl"
        self.audit_ledger = VikiAuditLedger(self.audit_path)
        self.audit_ledger.verify()

        self.gateway = VikiSupervisorGateway(
            policy=self.policy,
            registry=self.registry,
            context_factory=lambda _request: self.task_context(),
            audit_sink=self.audit_ledger.append,
        )

        self._tools = {
            name.value: VikiToolAdapter(self.registry.get(name), self.gateway)
            for name in self.registry.names()
        }

    @classmethod
    def from_environment(cls) -> VikiRuntime | None:
        enabled = os.environ.get("JARVIS_VIKI_ENABLED", "").strip().lower()
        if enabled not in _TRUE:
            return None

        mode_value = os.environ.get(
            "JARVIS_VIKI_MODE", UserMode.OBSERVE.value
        )
        try:
            mode = UserMode(mode_value)
        except ValueError as exc:
            raise RuntimeError(
                f"Invalid JARVIS_VIKI_MODE={mode_value!r}; "
                f"expected {', '.join(item.value for item in UserMode)}"
            ) from exc

        # Edit mode requires the Agent Chat approval callback; without it,
        # VikiToolAdapter cancels the pending invocation and fails closed.
        if mode not in {UserMode.OBSERVE, UserMode.EDIT_WORKSPACE}:
            raise RuntimeError(
                "VIKI communication mode is not implemented; "
                "expected observe or edit_workspace"
            )

        data_value = os.environ.get(
            "JARVIS_VIKI_DATA_CLASS", DataClass.PRIVATE.value
        )
        try:
            data_class = DataClass(data_value)
        except ValueError as exc:
            raise RuntimeError(
                f"Invalid JARVIS_VIKI_DATA_CLASS={data_value!r}"
            ) from exc

        identity_id = os.environ.get(
            "JARVIS_VIKI_IDENTITY", "viki-agent"
        ).strip()
        if not identity_id:
            raise RuntimeError("JARVIS_VIKI_IDENTITY cannot be empty")

        workspace: Workspace | None = None
        root_value = os.environ.get("JARVIS_VIKI_WORKSPACE", "").strip()
        if root_value:
            root = Path(root_value).expanduser().resolve(strict=True)
            if not root.is_dir():
                raise RuntimeError(
                    f"JARVIS_VIKI_WORKSPACE is not a directory: {root}"
                )
            workspace_id = hashlib.sha256(
                os.path.normcase(str(root)).encode("utf-8")
            ).hexdigest()[:24]
            workspace = Workspace(workspace_id, str(root))

        return cls(
            identity=Identity(identity_id),
            workspace=workspace,
            input_data_class=data_class,
            mode=mode,
        )

    def task_context(self) -> TaskContext:
        """Create a fresh immutable TaskContext for the current dispatch."""
        return TaskContext(
            identity=self.identity,
            workspace=self.workspace,
            input_data_class=self.input_data_class,
            mode=self.mode,
        )

    def tools(self) -> dict[str, VikiToolAdapter]:
        return dict(self._tools)


def attach_viki_runtime(manager: Any) -> VikiRuntime | None:
    """Attach VIKI to a BrainManager only when explicitly enabled."""
    runtime = VikiRuntime.from_environment()
    manager._viki_runtime = runtime  # noqa: SLF001
    return runtime


__all__ = ["VikiRuntime", "VikiToolAdapter", "attach_viki_runtime"]
