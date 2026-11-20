"""Tamper-evident, append-only audit ledger for VIKI invocations."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Iterable
from uuid import UUID


@dataclass(frozen=True, slots=True)
class VikiAuditEvent:
    """Secret-free immutable audit event for the VIKI security boundary."""

    trace_id: UUID
    capability: str
    phase: str
    decision: str | None = None
    reason: str | None = None
    args_digest: str | None = None
    target: str | None = None


class AuditIntegrityError(RuntimeError):
    """Raised when an audit ledger fails integrity verification."""


def _canonical(record: dict[str, object]) -> bytes:
    return json.dumps(
        record,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


class VikiAuditLedger:
    """Append-only JSONL ledger with a SHA-256 hash chain.

    The chain is tamper-evident, not magical immutability. An attacker who can
    rewrite both the ledger and the external trust anchor can replace history.
    ``verify`` should therefore run at startup/health checks and an external
    system should anchor the terminal hash for high-assurance deployments.
    """

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self._lock = RLock()

    def append(self, event: VikiAuditEvent) -> str:
        with self._lock:
            records = list(self._read_records())
            sequence = len(records) + 1
            previous_hash = records[-1]["event_hash"] if records else "0" * 64
            record: dict[str, object] = {
                "sequence": sequence,
                "previous_hash": previous_hash,
                "event": {
                    "trace_id": str(event.trace_id),
                    "capability": event.capability,
                    "phase": event.phase,
                    "decision": event.decision,
                    "reason": event.reason,
                    "args_digest": event.args_digest,
                    "target": event.target,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                },
            }
            record["event_hash"] = hashlib.sha256(_canonical(record)).hexdigest()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            return str(record["event_hash"])

    def verify(self) -> int:
        with self._lock:
            previous = "0" * 64
            expected_sequence = 1
            for record in self._read_records():
                if record.get("sequence") != expected_sequence:
                    raise AuditIntegrityError("audit sequence mismatch")
                if record.get("previous_hash") != previous:
                    raise AuditIntegrityError("audit chain link mismatch")
                stored_hash = record.get("event_hash")
                if not isinstance(stored_hash, str):
                    raise AuditIntegrityError("missing audit event hash")
                body = dict(record)
                body.pop("event_hash", None)
                actual_hash = hashlib.sha256(_canonical(body)).hexdigest()
                if stored_hash != actual_hash:
                    raise AuditIntegrityError("audit event hash mismatch")
                previous = stored_hash
                expected_sequence += 1
            return expected_sequence - 1

    def _read_records(self) -> Iterable[dict[str, object]]:
        if not self.path.exists():
            return ()
        records: list[dict[str, object]] = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line_no, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise AuditIntegrityError(f"invalid audit JSON at line {line_no}") from exc
                if not isinstance(value, dict):
                    raise AuditIntegrityError(f"invalid audit record at line {line_no}")
                records.append(value)
        return records


__all__ = ["AuditIntegrityError", "VikiAuditEvent", "VikiAuditLedger"]
