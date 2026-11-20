"""VIKI tool-surface gate for PersonalJarvis BrainRequest objects.

The gate is provider-neutral: it operates on the generic
``BrainRequest.tools`` dictionaries used by PersonalJarvis. It never lets the
planner enlarge the VIKI capability set. The allowed set comes only from the
deterministic VIKI capability projection for the current task.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import replace
from typing import Any

from jarvis.core.protocols import Brain, BrainRequest
from viki.kernel.models import TaskContext
from viki.kernel.registry import CapabilityRegistry


def _tool_name(declaration: Mapping[str, Any]) -> str | None:
    """Extract a tool name from the common PersonalJarvis tool shapes."""
    direct = declaration.get("name")
    if isinstance(direct, str) and direct:
        return direct
    function = declaration.get("function")
    if isinstance(function, Mapping):
        nested = function.get("name")
        if isinstance(nested, str) and nested:
            return nested
    return None


def _task_families(user_utterance: str) -> frozenset[str] | None:
    """Narrow obvious requests by family; return None for broad/unclear work."""
    text = " ".join(user_utterance.lower().split())
    if not text or re.search(
        r"\b(analy[sz]e|debug|investigate|explain|compare|plan|refactor|why|root cause)\b",
        text,
    ):
        return None

    families: set[str] = set()
    if re.search(
        r"\b(youtube|https?://|www\.|website|web page|browser|search the web)\b",
        text,
    ):
        families.add("browser")
    if re.search(r"\b(chrome|vs code|visual studio code|notepad|vlc|application|app)\b", text):
        families.add("application")
    if re.search(r"\b(file|files|folder|folders|workspace|document|path)\b", text):
        families.add("filesystem")
    if re.search(r"\b(storage|disk|system status|system health)\b", text):
        families.add("system")
    if re.search(r"\b(git|repository|branch|tests?|test suite)\b", text):
        families.add("developer")
    if re.search(r"\b(open|visit|go to)\s+[a-z0-9][a-z0-9.-]*\.[a-z]{2,}\b", text):
        families.add("browser")
    return frozenset(families) or None


class VikiBrainToolGate:
    """Constrain a BrainRequest to the deterministic VIKI task projection."""

    def __init__(self, registry: CapabilityRegistry) -> None:
        self.registry = registry

    def allowed_names(self, context: TaskContext) -> frozenset[str]:
        return frozenset(item.name.value for item in self.registry.project(context))

    def authorize_call(
        self,
        context: TaskContext,
        name: str,
        arguments: Mapping[str, Any],
    ) -> tuple[bool, str]:
        """Deterministic VIKI entitlement + typed-argument pre-execution gate."""
        projected = self.registry.project(context)
        allowed = {item.name.value: item for item in projected}
        if name not in allowed:
            return False, "capability not entitled for task"
        if not isinstance(arguments, Mapping):
            return False, "invalid capability arguments"
        try:
            allowed[name].args_model.model_validate(arguments)
        except Exception:
            return False, "invalid capability arguments"
        return True, ""

    def filter_tools(
        self,
        context: TaskContext,
        tools: tuple[dict[str, Any], ...],
        *,
        user_utterance: str = "",
    ) -> tuple[dict[str, Any], ...]:
        """Return only well-formed, entitled tool declarations.

        Unknown and malformed declarations are dropped. Duplicate capability
        names are dropped after the first occurrence. Inputs are deep-copied so
        provider-side mutation cannot alter the caller's request.
        """
        projected = self.registry.project(context)
        allowed = {item.name.value for item in projected}
        families = _task_families(user_utterance)
        if families is not None:
            scoped = {
                item.name.value for item in projected if item.family in families
            }
            if scoped:
                allowed.intersection_update(scoped)
        seen: set[str] = set()
        filtered: list[dict[str, Any]] = []
        for raw in tools:
            if not isinstance(raw, Mapping):
                continue
            name = _tool_name(raw)
            if name is None or name not in allowed or name in seen:
                continue
            seen.add(name)
            filtered.append(deepcopy(dict(raw)))
        return tuple(filtered)

    def prepare(
        self,
        request: BrainRequest,
        context: TaskContext,
        *,
        user_utterance: str = "",
    ) -> BrainRequest:
        """Return a new immutable request carrying the VIKI-authorized surface."""
        return replace(
            request,
            tools=self.filter_tools(
                context, request.tools, user_utterance=user_utterance
            ),
        )


ContextFactory = Callable[[BrainRequest], TaskContext]


class VikiBrainProxy:
    """Brain protocol adapter that enforces the VIKI tool gate per request."""

    def __init__(
        self,
        brain: Brain,
        *,
        gate: VikiBrainToolGate,
        context_factory: ContextFactory,
    ) -> None:
        self._brain = brain
        self._gate = gate
        self._context_factory = context_factory

    @property
    def name(self) -> str:
        return f"{self._brain.name}+viki"

    @property
    def context_window(self) -> int:
        return self._brain.context_window

    @property
    def supports_tools(self) -> bool:
        return self._brain.supports_tools

    @property
    def supports_vision(self) -> bool:
        return self._brain.supports_vision

    async def complete(self, req: BrainRequest):
        prepared = self._gate.prepare(req, self._context_factory(req))
        async for delta in self._brain.complete(prepared):
            yield delta

    def estimate_cost(self, req: BrainRequest) -> float:
        prepared = self._gate.prepare(req, self._context_factory(req))
        return self._brain.estimate_cost(prepared)


__all__ = ["VikiBrainProxy", "VikiBrainToolGate"]
