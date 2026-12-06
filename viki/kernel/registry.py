"""Deterministic capability registration and task-scoped projection."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar
from urllib.parse import urlsplit

from pydantic import BaseModel

from .models import (
    ApplicationLaunchArgs,
    BrowserSearchArgs,
    CapabilityName,
    GetStatusArgs,
    Invocation,
    ListWorkspaceArgs,
    OpenFileArgs,
    OpenUrlArgs,
    PolicyDecision,
    ReadFileArgs,
    RunTestsArgs,
    SearchWorkspaceArgs,
    StatPathArgs,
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
    default_decision: PolicyDecision
    verifier: object
    family: str = ""
    policy_category: str = ""
    executor: str = ""
    audit_fields: tuple[str, ...] = ()
    decision_for_args: Callable[[Invocation], PolicyDecision] | None = None
    terminal_on_success: bool = False
    success_response: Callable[[ArgsT, str], str] | None = None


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


def _workspace_observe(ctx: TaskContext) -> bool:
    return ctx.workspace is not None


def _status_available(_: TaskContext) -> bool:
    return True


def _available_in_observe(_: TaskContext) -> bool:
    return True


def _write_file_decision(invocation: Invocation) -> PolicyDecision:
    if not invocation.args.overwrite and invocation.object_binding is not None:
        return PolicyDecision.BLOCK
    if invocation.args.overwrite and invocation.object_binding is not None:
        return PolicyDecision.STRONG_CONFIRM
    return PolicyDecision.CONFIRM


def _open_url_success(args: OpenUrlArgs, _output: str) -> str:
    host = (urlsplit(args.url).hostname or "page").lower().removeprefix("www.")
    if host == "youtube.com" or host.endswith(".youtube.com") or host == "youtu.be":
        host = "YouTube"
    return f"Opened {host}."


def _launch_application_success(args: ApplicationLaunchArgs, _output: str) -> str:
    labels = {
        "chrome": "Chrome",
        "vscode": "VS Code",
        "notepad": "Notepad",
        "vlc": "VLC",
    }
    return f"Opened {labels[args.app_id]}."


def _browser_search_success(_args: BrowserSearchArgs, _output: str) -> str:
    return "Opened web search results."


def _storage_success(_args: GetStatusArgs, output: str) -> str:
    metrics = dict(
        field.split("=", 1)
        for field in output.split()
        if "=" in field
    )
    if not all(key in metrics for key in ("total_gib", "used_gib", "free_gib")):
        return f"Storage check completed: {output}"
    return (
        f"Storage: {metrics['used_gib']} GiB used of {metrics['total_gib']} GiB; "
        f"{metrics['free_gib']} GiB free."
    )


def _git_status_success(args, output: str) -> str:
    branch, sync, counts = "", "", {}
    for line in output.splitlines():
        if not line.strip():
            continue
        if line.startswith("## "):
            head = line[3:]
            if head.startswith("No commits yet on "):
                branch = head[len("No commits yet on "):]
            else:
                branch = head.split("...")[0].split(" [")[0]
            if "[" in head and "]" in head:
                sync = head[head.index("[") + 1:head.index("]")]
            continue
        code = line[:2]
        if code == "??":
            kind = "untracked"
        elif "U" in code or code in ("AA", "DD"):
            kind = "conflicted"
        elif "R" in code:
            kind = "renamed"
        elif "D" in code:
            kind = "deleted"
        elif "A" in code:
            kind = "added"
        elif "M" in code:
            kind = "modified"
        else:
            kind = "changed"
        counts[kind] = counts.get(kind, 0) + 1
    text = f"On {branch}" if branch else "Git status"
    if sync:
        text += f", {sync}"
    if counts:
        text += ": " + ", ".join(f"{n} {k}" for k, n in counts.items())
    else:
        text += ", working tree clean"
    return text + "."


def _workspace_success(args, output: str) -> str:
    lines = [n for n in output.splitlines() if n.strip()]
    truncated = bool(lines) and lines[-1] == "[truncated]"
    if truncated:
        lines = lines[:-1]
    if not lines:
        return "The workspace is empty."
    visible = [n for n in lines if not n.startswith(".")]
    shown = visible[:6]
    text = f"{len(lines)}{'+' if truncated else ''} entries"
    if shown:
        text += ": " + ", ".join(shown)
        if len(visible) > len(shown):
            text += ", and more"
    return text + "."


def build_default_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()

    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.BROWSER_OPEN_URL,
            args_model=OpenUrlArgs,
            description="Open a validated http(s) URL in the system browser.",
            available_when=_available_in_observe,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="browser",
            policy_category="web_navigation",
            executor="browser.open_url",
            audit_fields=("url",),
            terminal_on_success=True,
            success_response=_open_url_success,
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.BROWSER_SEARCH,
            args_model=BrowserSearchArgs,
            description="Search the web using the configured system browser.",
            available_when=_available_in_observe,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="browser",
            policy_category="web_search",
            executor="browser.search",
            audit_fields=("query",),
            terminal_on_success=True,
            success_response=_browser_search_success,
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.APPLICATION_LAUNCH,
            args_model=ApplicationLaunchArgs,
            description="Launch one of the approved local applications by identifier.",
            available_when=_available_in_observe,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="application",
            policy_category="application_launch",
            executor="application.launch",
            audit_fields=("app_id",),
            terminal_on_success=True,
            success_response=_launch_application_success,
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.SYSTEM_GET_STATUS,
            args_model=GetStatusArgs,
            description="Read bounded PersonalJarvis/VIKI runtime status.",
            available_when=_status_available,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="system",
            policy_category="read_only",
            executor="system.get_status",
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.SYSTEM_GET_STORAGE,
            args_model=GetStatusArgs,
            description="Read storage capacity for the authorized workspace volume.",
            available_when=_status_available,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="system",
            policy_category="read_only",
            executor="system.get_storage",
            terminal_on_success=True,
            success_response=_storage_success,
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.FILESYSTEM_LIST_WORKSPACE,
            args_model=ListWorkspaceArgs,
            description="List entries below the current authorized workspace.",
            available_when=_workspace_required,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="filesystem",
            policy_category="read_only",
            executor="filesystem.list_workspace",
            success_response=_workspace_success,
            terminal_on_success=True,
            audit_fields=("path",),
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.FILESYSTEM_READ_FILE,
            args_model=ReadFileArgs,
            description="Read a bounded file from the current authorized workspace.",
            available_when=_workspace_required,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="filesystem",
            policy_category="read_only",
            executor="filesystem.read_file",
            audit_fields=("path",),
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.FILESYSTEM_SEARCH,
            args_model=SearchWorkspaceArgs,
            description="Search workspace file and directory names for a bounded query.",
            available_when=_workspace_required,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="filesystem",
            policy_category="read_only",
            executor="filesystem.search",
            audit_fields=("query", "path"),
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.FILESYSTEM_OPEN_FILE,
            args_model=OpenFileArgs,
            description="Open one document or media file from the workspace with its default application.",
            available_when=_workspace_required,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="filesystem",
            policy_category="read_only",
            executor="filesystem.open_file",
            audit_fields=("path",),
            terminal_on_success=True,
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.FILESYSTEM_STAT,
            args_model=StatPathArgs,
            description="Read metadata for one path inside the current workspace.",
            available_when=_workspace_required,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="filesystem",
            policy_category="read_only",
            executor="filesystem.stat",
            audit_fields=("path",),
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.FILESYSTEM_WRITE_FILE,
            args_model=WriteFileArgs,
            description="Write one explicitly addressed file in the current workspace.",
            available_when=_workspace_edit,
            default_decision=PolicyDecision.CONFIRM,
            verifier=_Verifier(),
            family="filesystem",
            policy_category="modify",
            executor="filesystem.write_file",
            audit_fields=("path",),
            decision_for_args=_write_file_decision,
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.DEVELOPER_GIT_STATUS,
            args_model=GetStatusArgs,
            description="Read bounded git status for the authorized workspace.",
            available_when=_workspace_observe,
            default_decision=PolicyDecision.ALLOW,
            verifier=_Verifier(),
            family="developer",
            policy_category="read_only",
            executor="developer.git_status",
            success_response=_git_status_success,
            terminal_on_success=True,
        )
    )
    registry.register(
        CapabilityDescriptor(
            name=CapabilityName.DEVELOPER_RUN_TESTS,
            args_model=RunTestsArgs,
            description="Run a bounded predefined test suite without an arbitrary shell command.",
            available_when=_workspace_edit,
            default_decision=PolicyDecision.CONFIRM,
            verifier=_Verifier(),
            family="developer",
            policy_category="approved_tests",
            executor="developer.run_tests",
            audit_fields=("suite", "path"),
        )
    )
    return registry

