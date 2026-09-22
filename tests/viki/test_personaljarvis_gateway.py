from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

from jarvis.core.protocols import SupervisorToolGateway, SupervisorToolRequest

from viki.integration.personaljarvis_gateway import VikiAuditEvent, VikiSupervisorGateway
from viki.kernel.models import DataClass, Identity, TaskContext, UserMode, Workspace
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
        "system.get_status",
        "filesystem.list_workspace",
        "filesystem.read_file",
        "filesystem.write_file",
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
