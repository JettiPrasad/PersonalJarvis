from __future__ import annotations
import os

import sys
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _clean_git_repo_env(monkeypatch):
    monkeypatch.delenv("JARVIS_VIKI_GIT_REPO", raising=False)

from viki.kernel.executor import ExecutionError, SecureExecutor
from viki.kernel.models import (
    ApplicationLaunchArgs,
    BrowserSearchArgs,
    CapabilityName,
    DataClass,
    GetStatusArgs,
    Identity,
    Invocation,
    OpenUrlArgs,
    ReadFileArgs,
    RunTestsArgs,
    SearchWorkspaceArgs,
    StatPathArgs,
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


def test_overwrite_requires_strong_confirmation(tmp_path: Path) -> None:
    path = tmp_path / "existing.txt"
    path.write_text("before", encoding="utf-8")
    ctx, _, executor = make_context(tmp_path)
    bound = executor.bind(
        invoke(
            ctx,
            CapabilityName.FILESYSTEM_WRITE_FILE,
            WriteFileArgs(path="existing.txt", content="after"),
        )
    )
    decision, token = executor.authorize(ctx=ctx, invocation=bound)
    assert decision.value == "strong_confirm"
    assert token is None
    assert path.read_text(encoding="utf-8") == "before"


def test_write_with_overwrite_false_blocks_existing_file(tmp_path: Path) -> None:
    path = tmp_path / "existing.txt"
    path.write_text("before", encoding="utf-8")
    ctx, _, executor = make_context(tmp_path)
    bound = executor.bind(
        invoke(
            ctx,
            CapabilityName.FILESYSTEM_WRITE_FILE,
            WriteFileArgs(path="existing.txt", content="after", overwrite=False),
        )
    )
    decision, token = executor.authorize(ctx=ctx, invocation=bound)
    assert decision.value == "block"
    assert token is None
    assert path.read_text(encoding="utf-8") == "before"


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


def test_browser_open_url_accepts_only_http_schemes(monkeypatch, tmp_path: Path) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        OpenUrlArgs(url="javascript:alert(1)")
    ctx, _, executor = make_context(tmp_path)
    invocation = invoke(
        ctx, CapabilityName.BROWSER_OPEN_URL, OpenUrlArgs(url="https://youtube.com")
    )
    _, token = executor.authorize(ctx=ctx, invocation=invocation)
    opened = []
    monkeypatch.setattr(
        "viki.kernel.executor.webbrowser.open",
        lambda url, new: opened.append((url, new)) or True,
    )
    result = executor.execute(invocation=invocation, token=token, ctx=ctx)
    assert result.success
    assert opened == [("https://youtube.com", 2)]


def test_browser_search_opens_encoded_search_query(monkeypatch, tmp_path: Path) -> None:
    ctx, _, executor = make_context(tmp_path)
    invocation = invoke(
        ctx, CapabilityName.BROWSER_SEARCH, BrowserSearchArgs(query="Python linked lists")
    )
    _, token = executor.authorize(ctx=ctx, invocation=invocation)
    opened = []
    monkeypatch.setattr(
        "viki.kernel.executor.webbrowser.open",
        lambda url, new: opened.append(url) or True,
    )
    result = executor.execute(invocation=invocation, token=token, ctx=ctx)
    assert result.success
    assert opened == ["https://www.google.com/search?q=Python+linked+lists"]


def test_application_launch_uses_allowlisted_identifier_without_shell(
    monkeypatch, tmp_path: Path
) -> None:
    ctx, _, executor = make_context(tmp_path)
    invocation = invoke(
        ctx, CapabilityName.APPLICATION_LAUNCH, ApplicationLaunchArgs(app_id="notepad")
    )
    _, token = executor.authorize(ctx=ctx, invocation=invocation)
    launches = []
    monkeypatch.setattr("pathlib.Path.is_file", lambda _path: str(_path).endswith("notepad.exe"))
    monkeypatch.setattr(
        "viki.kernel.executor.subprocess.Popen",
        lambda args, **kwargs: launches.append((args, kwargs)),
    )
    result = executor.execute(invocation=invocation, token=token, ctx=ctx)
    assert result.success
    exe = os.path.normcase(os.path.normpath(launches[0][0][0]))
    assert len(launches[0][0]) == 1
    assert exe.startswith(os.path.normcase(os.path.normpath(os.environ["SystemRoot"])))
    assert launches[0][1]["shell"] is False


def test_workspace_search_and_stat_are_bounded_read_operations(tmp_path: Path) -> None:
    (tmp_path / "notes").mkdir()
    note = tmp_path / "notes" / "python-notes.txt"
    note.write_text("private contents stay unread", encoding="utf-8")
    ctx, _, executor = make_context(tmp_path)
    search = invoke(
        ctx, CapabilityName.FILESYSTEM_SEARCH,
        SearchWorkspaceArgs(query="python", path=""),
    )
    _, search_token = executor.authorize(ctx=ctx, invocation=search)
    assert "notes/python-notes.txt" in executor.execute(
        invocation=search, token=search_token, ctx=ctx
    ).output

    stat = invoke(ctx, CapabilityName.FILESYSTEM_STAT, StatPathArgs(path="notes/python-notes.txt"))
    _, stat_token = executor.authorize(ctx=ctx, invocation=stat)
    result = executor.execute(invocation=stat, token=stat_token, ctx=ctx)
    assert "type=file" in result.output
    assert "private contents" not in result.output


def test_git_status_uses_fixed_shell_free_command(monkeypatch, tmp_path: Path) -> None:
    ctx, _, executor = make_context(tmp_path)
    invocation = invoke(ctx, CapabilityName.DEVELOPER_GIT_STATUS, GetStatusArgs())
    _, token = executor.authorize(ctx=ctx, invocation=invocation)
    observed = {}

    class Completed:
        returncode = 0
        stdout = "## main"
        stderr = ""

    def fake_run(command, **kwargs):
        observed["command"] = command
        observed.update(kwargs)
        return Completed()

    monkeypatch.setattr("viki.kernel.executor.subprocess.run", fake_run)
    result = executor.execute(invocation=invocation, token=token, ctx=ctx)
    assert result.success and result.output == "## main"
    assert observed["command"] == ["git", "status", "--short", "--branch"]
    assert observed["shell"] is False
