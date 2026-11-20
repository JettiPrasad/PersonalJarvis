from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest

from viki.kernel.audit import AuditIntegrityError, VikiAuditEvent, VikiAuditLedger
from viki.kernel.models import (
    CapabilityName,
    DataClass,
    Identity,
    Invocation,
    ReadFileArgs,
    TaskContext,
    UserMode,
    Workspace,
)
from viki.kernel.policy import PolicyEngine
from viki.kernel.registry import build_default_registry


def ctx(mode: UserMode) -> TaskContext:
    return TaskContext(
        identity=Identity("viki-agent"),
        workspace=Workspace("ws-1", r"C:\workspace"),
        input_data_class=DataClass.PRIVATE,
        mode=mode,
    )


def test_entitlement_revision_changes_with_task_mode() -> None:
    engine = PolicyEngine(build_default_registry())
    assert engine.entitlement_revision(ctx(UserMode.OBSERVE)) != engine.entitlement_revision(ctx(UserMode.EDIT_WORKSPACE))


def test_token_cannot_cross_entitlement_projection() -> None:
    engine = PolicyEngine(build_default_registry())
    read = Invocation(
        capability=CapabilityName.FILESYSTEM_READ_FILE,
        identity_id="viki-agent",
        workspace_id="ws-1",
        args=ReadFileArgs(path="a.txt"),
        input_data_class=DataClass.PRIVATE,
    )
    _, token = engine.authorize(ctx=ctx(UserMode.OBSERVE), invocation=read)
    assert token is not None
    with pytest.raises(PermissionError, match="entitlement revision"):
        engine.verify_token(ctx=ctx(UserMode.EDIT_WORKSPACE), invocation=read, token=token)


def test_audit_ledger_round_trips_and_detects_tampering(tmp_path: Path) -> None:
    ledger = VikiAuditLedger(tmp_path / "audit.jsonl")
    event = {
        "trace_id": uuid4(),
        "capability": "filesystem.read_file",
        "phase": "execution",
        "decision": "allow",
        "reason": None,
        "args_digest": "abc123",
    }
    ledger.append(VikiAuditEvent(**event))
    ledger.append(VikiAuditEvent(trace_id=uuid4(), capability="system.get_status", phase="execution", decision="allow"))
    assert ledger.verify() == 2

    lines = ledger.path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["event"]["capability"] = "filesystem.write_file"
    lines[0] = json.dumps(record, sort_keys=True, separators=(",", ":"))
    ledger.path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(AuditIntegrityError):
        ledger.verify()


def test_audit_record_has_timestamp_and_redacted_target(tmp_path: Path) -> None:
    ledger = VikiAuditLedger(tmp_path / "audit.jsonl")
    ledger.append(VikiAuditEvent(
        trace_id=uuid4(),
        capability="browser.open_url",
        phase="execution",
        decision="allow",
        target='{"url":"https://example.test/path"}',
    ))
    record = json.loads(ledger.path.read_text(encoding="utf-8").splitlines()[0])
    assert record["event"]["timestamp_utc"].endswith("+00:00")
    assert "example.test/path" in record["event"]["target"]
