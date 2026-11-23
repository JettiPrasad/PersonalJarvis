from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

from jarvis.core.protocols import ExecutionContext, SupervisorToolGateway, SupervisorToolRequest
from viki.integration.personaljarvis_gateway import VikiAuditEvent, VikiSupervisorGateway
from viki.integration.runtime import VikiToolAdapter
from viki.kernel.models import CapabilityName, DataClass, Identity, TaskContext, UserMode, Workspace
from viki.kernel.policy import PolicyEngine
from viki.kernel.registry import build_default_registry


def make_gateway(tmp_path):
    policy = PolicyEngine(build_default_registry())
    context = TaskContext(
        identity=Identity("viki-agent"),
        workspace=Workspace("ws-1", str(tmp_path)),
        input_data_class=DataClass.PRIVATE,
        mode=UserMode.EDIT_WORKSPACE,
    )
    events: list[VikiAuditEvent] = []
    gateway = VikiSupervisorGateway(
        policy=policy,
        registry=build_default_registry(),
        context_factory=lambda _: context,
        audit_sink=events.append,
    )
    return gateway, events


def request() -> SupervisorToolRequest:
    return SupervisorToolRequest(trace_id=uuid4(), origin="viki-test", user_utterance="test")


def test_gateway_implements_personaljarvis_contract(tmp_path):
    gateway, _ = make_gateway(tmp_path)
    assert isinstance(gateway, SupervisorToolGateway)
    assert {item.name for item in gateway.catalog()} == {
        "browser.open_url",
        "browser.search",
        "application.launch",
        "system.get_status",
        "system.get_storage",
        "filesystem.list_workspace",
        "filesystem.read_file",
        "filesystem.search",
        "filesystem.open_file",
        "filesystem.stat",
        "filesystem.write_file",
        "developer.git_status",
        "developer.run_tests",
    }


def test_safe_capability_crosses_gateway(tmp_path):
    gateway, events = make_gateway(tmp_path)
    result = asyncio.run(gateway.execute("system.get_status", {}, request()))
    assert result.success
    assert "workspace=ws-1" in result.output
    assert any(event.phase == "execution" for event in events)


def test_read_crosses_gateway_with_typed_binding(tmp_path):
    (tmp_path / "hello.txt").write_text("hello", encoding="utf-8")
    gateway, _ = make_gateway(tmp_path)
    result = asyncio.run(gateway.execute(
        "filesystem.read_file", {"path": "hello.txt"}, request()
    ))
    assert result.success
    assert result.output == "hello"


def test_write_stops_at_confirmation_boundary(tmp_path):
    req = request()
    gateway, _ = make_gateway(tmp_path)
    result = asyncio.run(gateway.execute(
        "filesystem.write_file",
        {"path": "hello.txt", "content": "hello"},
        req,
    ))
    assert not result.success
    assert result.error == "confirmation_required"
    assert not (tmp_path / "hello.txt").exists()
    assert UUID(result.output["trace_id"]) == req.trace_id


def test_explicit_confirmation_reenters_policy_and_executes(tmp_path):
    req = request()
    gateway, _ = make_gateway(tmp_path)
    pending = asyncio.run(gateway.execute(
        "filesystem.write_file",
        {"path": "hello.txt", "content": "hello"},
        req,
    ))
    assert pending.error == "confirmation_required"
    confirmed = asyncio.run(gateway.confirm(req.trace_id, "human-confirm-1"))
    assert confirmed.success
    assert (tmp_path / "hello.txt").read_text(encoding="utf-8") == "hello"


def test_expired_confirmation_cannot_execute(tmp_path):
    from viki.kernel.models import CapabilityName

    registry = build_default_registry()
    policy = PolicyEngine(registry)
    context = TaskContext(
        Identity("viki-agent"), Workspace("ws-1", str(tmp_path)),
        DataClass.PRIVATE, UserMode.EDIT_WORKSPACE,
    )
    gateway = VikiSupervisorGateway(
        policy=policy,
        registry=registry,
        context_factory=lambda _: context,
        pending_ttl_s=0,
    )
    req = request()
    pending = asyncio.run(gateway.execute(
        CapabilityName.FILESYSTEM_WRITE_FILE.value,
        {"path": "expired.txt", "content": "no"},
        req,
    ))
    assert pending.error == "confirmation_required"
    result = asyncio.run(gateway.confirm(req.trace_id, "late-human-confirm"))
    assert result.error == "confirmation_not_found"
    assert not (tmp_path / "expired.txt").exists()


def test_confirmation_rechecks_current_task_entitlement(tmp_path):
    registry = build_default_registry()
    policy = PolicyEngine(registry)
    current = TaskContext(
        Identity("viki-agent"), Workspace("ws-1", str(tmp_path)),
        DataClass.PRIVATE, UserMode.EDIT_WORKSPACE,
    )
    gateway = VikiSupervisorGateway(
        policy=policy,
        registry=registry,
        context_factory=lambda _: current,
    )
    req = request()
    pending = asyncio.run(gateway.execute(
        "filesystem.write_file",
        {"path": "mode-change.txt", "content": "no"},
        req,
    ))
    assert pending.error == "confirmation_required"

    current = TaskContext(
        Identity("viki-agent"), Workspace("ws-1", str(tmp_path)),
        DataClass.PRIVATE, UserMode.OBSERVE,
    )
    result = asyncio.run(gateway.confirm(req.trace_id, "human-confirm-after-mode-change"))
    assert result.error == "confirmation_rejected"
    assert not (tmp_path / "mode-change.txt").exists()


def test_legacy_execute_confirmed_refuses_without_confirmation_id(tmp_path):
    req = request()
    gateway, _ = make_gateway(tmp_path)
    pending = asyncio.run(gateway.execute(
        "filesystem.write_file",
        {"path": "blocked.txt", "content": "should-not-run"},
        req,
    ))
    assert pending.error == "confirmation_required"
    result = asyncio.run(gateway.execute_confirmed(req.trace_id, req))
    assert not result.success
    assert result.error == "unsafe_confirmation_contract"
    assert not (tmp_path / "blocked.txt").exists()


def test_unknown_tool_never_reaches_executor(tmp_path):
    gateway, events = make_gateway(tmp_path)
    result = asyncio.run(gateway.execute("run_shell", {"command": "echo pwned"}, request()))
    assert not result.success
    assert "unknown VIKI capability" in result.error
    assert events[-1].decision == "deny"


def test_viki_adapter_waits_for_chat_approval_before_writing(tmp_path):
    gateway, _ = make_gateway(tmp_path)
    descriptor = build_default_registry().get(CapabilityName.FILESYSTEM_WRITE_FILE)
    adapter = VikiToolAdapter(descriptor, gateway)
    asked = []

    async def approve(call_id, name, args, summary):
        asked.append((call_id, name, args, summary))
        assert "hello.txt" in summary
        assert not (tmp_path / "hello.txt").exists()
        return "allow"

    result = asyncio.run(adapter.execute(
        {"path": "hello.txt", "content": "hello"},
        ExecutionContext(
            trace_id=UUID(int=12),
            user_utterance="create a note",
            config={"viki_request_approval": approve},
            memory_read=None,
        ),
    ))
    assert result.success
    assert (tmp_path / "hello.txt").read_text(encoding="utf-8") == "hello"
    assert asked and asked[0][1] == "filesystem.write_file"


def test_overwrite_approval_is_marked_strong_and_describes_target(tmp_path):
    (tmp_path / "existing.txt").write_text("before", encoding="utf-8")
    gateway, _ = make_gateway(tmp_path)
    adapter = VikiToolAdapter(
        build_default_registry().get(CapabilityName.FILESYSTEM_WRITE_FILE), gateway
    )
    summaries = []

    async def approve(call_id, name, args, summary):
        summaries.append(summary)
        assert "STRONG" in summary
        assert "existing.txt" in summary
        assert (tmp_path / "existing.txt").read_text(encoding="utf-8") == "before"
        return "allow"

    result = asyncio.run(adapter.execute(
        {"path": "existing.txt", "content": "after"},
        ExecutionContext(
            trace_id=UUID(int=15),
            user_utterance="replace the note",
            config={"viki_request_approval": approve},
            memory_read=None,
        ),
    ))
    assert result.success
    assert "STRONG" in summaries[0]
    assert (tmp_path / "existing.txt").read_text(encoding="utf-8") == "after"


def test_viki_adapter_rejection_never_writes(tmp_path):
    gateway, _ = make_gateway(tmp_path)
    adapter = VikiToolAdapter(
        build_default_registry().get(CapabilityName.FILESYSTEM_WRITE_FILE), gateway
    )

    async def reject(*_args):
        return "deny"

    result = asyncio.run(adapter.execute(
        {"path": "blocked.txt", "content": "must not exist"},
        ExecutionContext(
            trace_id=UUID(int=13),
            user_utterance="create a note",
            config={"viki_request_approval": reject},
            memory_read=None,
        ),
    ))
    assert not result.success
    assert result.error == "confirmation_rejected"
    assert not (tmp_path / "blocked.txt").exists()


def test_viki_adapter_without_interactive_approval_fails_closed(tmp_path):
    gateway, _ = make_gateway(tmp_path)
    adapter = VikiToolAdapter(
        build_default_registry().get(CapabilityName.FILESYSTEM_WRITE_FILE), gateway
    )
    result = asyncio.run(adapter.execute(
        {"path": "unattended.txt", "content": "must not exist"},
        ExecutionContext(
            trace_id=UUID(int=14), user_utterance="write", config={}, memory_read=None,
        ),
    ))
    assert not result.success
    assert result.error == "confirmation_required"
    assert not (tmp_path / "unattended.txt").exists()
