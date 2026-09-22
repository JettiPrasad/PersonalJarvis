from __future__ import annotations

from pathlib import Path
import sys

import pytest

from viki.kernel.executor import ExecutionError, SecureExecutor
from viki.kernel.models import (
    CapabilityName,
    DataClass,
    GetStatusArgs,
    Identity,
    Invocation,
    ReadFileArgs,
    RunTestsArgs,
    TaskContext,
    UserMode,
    Workspace,
    WriteFileArgs,
)
from viki.kernel.policy import PolicyEngine
from viki.kernel.registry import build_default_registry
from viki.kernel.workspace import WorkspaceResolver


def make_context(root: Path) -> tuple[TaskContext, WorkspaceResolver, SecureExecutor]:
    identity = Identity("viki-agent")
    workspace = Workspace("ws-test", str(root))
    ctx = TaskContext(identity, workspace, DataClass.PRIVATE, UserMode.EDIT_WORKSPACE)
    resolver = WorkspaceResolver(workspace)
    executor = SecureExecutor(policy=PolicyEngine(build_default_registry()), resolver=resolver)
    return ctx, resolver, executor


def invoke(ctx: TaskContext, capability: CapabilityName, args):
    return Invocation(
        capability,
        ctx.identity.identity_id,
        ctx.workspace.workspace_id if ctx.workspace else None,
        args,
        ctx.input_data_class,
    )


def test_read_is_bound_to_authorized_object(tmp_path: Path) -> None:
    path = tmp_path / "note.txt"
    path.write_text("first", encoding="utf-8")
    ctx, _, executor = make_context(tmp_path)
    raw = invoke(ctx, CapabilityName.FILESYSTEM_READ_FILE, ReadFileArgs(path="note.txt"))
    bound = executor.bind(raw)
    _, token = executor.authorize(ctx=ctx, invocation=bound)
    assert token is not None
    path.write_text("second", encoding="utf-8")
    with pytest.raises(ExecutionError):
        executor.execute(invocation=bound, token=token, ctx=ctx)


def test_read_returns_verified_content(tmp_path: Path) -> None:
    path = tmp_path / "note.txt"
    path.write_text("hello", encoding="utf-8")
    ctx, _, executor = make_context(tmp_path)
    bound = executor.bind(invoke(ctx, CapabilityName.FILESYSTEM_READ_FILE, ReadFileArgs(path="note.txt")))
    _, token = executor.authorize(ctx=ctx, invocation=bound)
    assert token is not None
    result = executor.execute(invocation=bound, token=token, ctx=ctx)
    assert result.success is True
    assert result.verified is True
    assert result.output == "hello"


def test_write_requires_confirmation(tmp_path: Path) -> None:
    ctx, _, executor = make_context(tmp_path)
    bound = executor.bind(invoke(ctx, CapabilityName.FILESYSTEM_WRITE_FILE, WriteFileArgs(path="new.txt", content="hello")))
    decision, token = executor.authorize(ctx=ctx, invocation=bound)
    assert decision.value == "confirm"
    assert token is None


def test_confirmed_write_is_verified(tmp_path: Path) -> None:
    ctx, _, executor = make_context(tmp_path)
    bound = executor.bind(invoke(ctx, CapabilityName.FILESYSTEM_WRITE_FILE, WriteFileArgs(path="new.txt", content="hello")))
    decision, token = executor.authorize(ctx=ctx, invocation=bound, confirmation_id="c1")
    assert decision.value == "confirm"
    assert token is not None
    result = executor.execute(invocation=bound, token=token, confirmation_id="c1", ctx=ctx)
    assert result.success is True
    assert result.verified is True
    assert (tmp_path / "new.txt").read_text(encoding="utf-8") == "hello"


def test_token_cannot_be_reused_for_modified_arguments(tmp_path: Path) -> None:
    ctx, _, executor = make_context(tmp_path)
    first = executor.bind(invoke(ctx, CapabilityName.FILESYSTEM_WRITE_FILE, WriteFileArgs(path="a.txt", content="A")))
    second = executor.bind(invoke(ctx, CapabilityName.FILESYSTEM_WRITE_FILE, WriteFileArgs(path="b.txt", content="B")))
    _, token = executor.authorize(ctx=ctx, invocation=first, confirmation_id="c1")
    assert token is not None
    with pytest.raises(PermissionError):
        executor.execute(invocation=second, token=token, confirmation_id="c1", ctx=ctx)


def test_existing_write_detects_replacement_before_mutation(tmp_path: Path) -> None:
    path = tmp_path / "note.txt"
    path.write_text("first", encoding="utf-8")
    ctx, _, executor = make_context(tmp_path)
    bound = executor.bind(invoke(ctx, CapabilityName.FILESYSTEM_WRITE_FILE, WriteFileArgs(path="note.txt", content="second")))
    _, token = executor.authorize(ctx=ctx, invocation=bound, confirmation_id="c1")
    assert token is not None
    path.write_text("replaced", encoding="utf-8")
    with pytest.raises(ExecutionError):
        executor.execute(invocation=bound, token=token, confirmation_id="c1", ctx=ctx)
    assert path.read_text(encoding="utf-8") == "replaced"


def test_existing_write_detects_same_size_content_change(tmp_path: Path) -> None:
    path = tmp_path / "note.txt"
    path.write_text("first", encoding="utf-8")
    ctx, _, executor = make_context(tmp_path)
    bound = executor.bind(invoke(ctx, CapabilityName.FILESYSTEM_WRITE_FILE, WriteFileArgs(path="note.txt", content="second")))
    _, token = executor.authorize(ctx=ctx, invocation=bound, confirmation_id="c1")
    assert token is not None
    path.write_text("xyzzy", encoding="utf-8")
    with pytest.raises(ExecutionError):
        executor.execute(invocation=bound, token=token, confirmation_id="c1", ctx=ctx)
    assert path.read_text(encoding="utf-8") == "xyzzy"


def test_run_tests_has_no_shell_escape_surface(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, _, executor = make_context(tmp_path)
    invocation = invoke(ctx, CapabilityName.DEVELOPER_RUN_TESTS, RunTestsArgs(suite="unit", timeout_s=5))
    _, token = executor.authorize(ctx=ctx, invocation=invocation, confirmation_id="c1")
    assert token is not None
    observed: dict[str, object] = {}

    class Completed:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(command, **kwargs):
        observed["command"] = command
        observed.update(kwargs)
        return Completed()

    monkeypatch.setattr("viki.kernel.executor.subprocess.run", fake_run)
    result = executor.execute(invocation=invocation, token=token, confirmation_id="c1", ctx=ctx)
    assert result.success is True
    assert observed["shell"] is False
    assert observed["command"] == [sys.executable, "-m", "pytest", "-q", "tests/unit"]


def test_status_needs_no_workspace(tmp_path: Path) -> None:
    identity = Identity("viki-agent")
    ctx = TaskContext(identity, None, DataClass.PUBLIC, UserMode.OBSERVE)
    resolver = WorkspaceResolver(Workspace("ws-status", str(tmp_path)))
    executor = SecureExecutor(policy=PolicyEngine(build_default_registry()), resolver=resolver)
    invocation = Invocation(
        CapabilityName.SYSTEM_GET_STATUS,
        identity.identity_id,
        None,
        GetStatusArgs(),
        DataClass.PUBLIC,
    )
    _, token = executor.authorize(ctx=ctx, invocation=invocation)
    assert token is not None
    result = executor.execute(invocation=invocation, token=token, ctx=ctx)
    assert result.success is True
    assert "python=" in result.output
