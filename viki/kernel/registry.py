"""Deterministic capability registration and task-scoped projection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Generic, TypeVar

from pydantic import BaseModel

from .models import (
    CapabilityName,
    DataClass,
    GetStatusArgs,
    Identity,
    ListWorkspaceArgs,
    ReadFileArgs,
    RunTestsArgs,
    TaskContext,
    UserMode,
    WriteFileArgs,
)


ArgsT = TypeVar("ArgsT", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class CapabilityDescriptor(Generic[ArgsT]):
    name: CapabilityName
    args_model: type[ArgsT]
    description: str
    available_when: Callable[[TaskContext], bool]
    default_decision: str
    verifier: object


class CapabilityRegistry:
    def __init__(self) -> None:
        self._items: dict[CapabilityName, CapabilityDescriptor[BaseModel]] = {}

    def register(self, descriptor: CapabilityDescriptor[BaseModel]) -> None:
        if descriptor.name in self._items:
            raise ValueError(f"duplicate capability: {descriptor.name.value}")
        self._items[descriptor.name] = descriptor

    def get(self, name: CapabilityName) -> CapabilityDescriptor[BaseModel]:
        try:
            return self._items[name]
        except KeyError as exc:
            raise KeyError(f"unknown capability: {name.value}") from exc

    def project(self, ctx: TaskContext) -> tuple[CapabilityDescriptor[BaseModel], ...]:
        """Return the deterministic capability set for this task context."""

        return tuple(
            descriptor
            for name, descriptor in sorted(self._items.items(), key=lambda item: item[0].value)
            if descriptor.available_when(ctx)
        )

    def names(self) -> tuple[CapabilityName, ...]:
        return tuple(sorted(self._items, key=lambda item: item.value))


class _Verifier:
    """Identity object bound to a capability descriptor; never string-looked-up."""


def _workspace_required(ctx: TaskContext) -> bool:
    return ctx.workspace is not None


def _workspace_edit(ctx: TaskContext) -> bool:
    return ctx.workspace is not None and ctx.mode is UserMode.EDIT_WORKSPACE


def _status_available(_: TaskContext) -> bool:
    return True


def build_default_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()

    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.SYSTEM_GET_STATUS,
            args_model=GetStatusArgs,
            description="Read bounded PersonalJarvis/VIKI runtime status.",
            available_when=_status_available,
            default_decision="allow",
            verifier=_Verifier(),
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.FILESYSTEM_LIST_WORKSPACE,
            args_model=ListWorkspaceArgs,
            description="List entries below the current authorized workspace.",
            available_when=_workspace_required,
            default_decision="allow",
            verifier=_Verifier(),
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.FILESYSTEM_READ_FILE,
            args_model=ReadFileArgs,
            description="Read a bounded file from the current authorized workspace.",
            available_when=_workspace_required,
            default_decision="allow",
            verifier=_Verifier(),
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.FILESYSTEM_WRITE_FILE,
            args_model=WriteFileArgs,
            description="Write one explicitly addressed file in the current workspace.",
            available_when=_workspace_edit,
            default_decision="confirm",
            verifier=_Verifier(),
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.DEVELOPER_RUN_TESTS,
            args_model=RunTestsArgs,
            description="Run a bounded predefined test suite without an arbitrary shell command.",
            available_when=_workspace_edit,
            default_decision="confirm",
            verifier=_Verifier(),
        )
    )
    return registry

