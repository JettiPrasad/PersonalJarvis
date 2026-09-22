"""Handle-bound VIKI capability executor.

Phase 3 turns Phase 1 authorization and Phase 2 workspace resolution into
concrete, bounded execution. No generic shell interface is exposed.
"""

from __future__ import annotations

import hashlib
import os
import platform
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .models import (
    CapabilityName,
    DataClass,
    Invocation,
    InvocationToken,
    ObjectBinding,
    PolicyDecision,
    TaskContext,
)
from .policy import PolicyEngine
from .workspace import WorkspacePathError, WorkspaceResolver


class ExecutionError(RuntimeError):
    """Raised when an authorized capability cannot be safely executed."""


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    capability: CapabilityName
    success: bool
    output: str = ""
    exit_code: int | None = None
    relative_path: str | None = None
    bytes_written: int = 0
    verified: bool = False


class SecureExecutor:
    """Execute only explicitly registered VIKI capabilities.

    Filesystem operations must first be bound to the concrete object observed
    during authorization. The resulting immutable Invocation carries that
    binding into the authorization token. Execution opens the path and checks
    the handle against the bound identity/content before doing any mutation.
    """

    MAX_READ_BYTES = 10 * 1024 * 1024
    MAX_WRITE_BYTES = 1 * 1024 * 1024
    MAX_BIND_HASH_BYTES = 10 * 1024 * 1024
    MAX_LIST_ENTRIES = 500
    MAX_PROCESS_OUTPUT = 64 * 1024

    _TEST_ROOTS: Mapping[str, str] = {
        "unit": "tests/unit",
        "integration": "tests/integration",
        "contract": "tests/contract",
        "missions": "tests/missions",
    }

    def __init__(
        self,
        *,
        policy: PolicyEngine,
        resolver: WorkspaceResolver,
        status_provider: Callable[[], str] | None = None,
    ) -> None:
        self.policy = policy
        self.resolver = resolver
        self.status_provider = status_provider

    def bind(self, invocation: Invocation) -> Invocation:
        """Bind the exact workspace object relevant to an invocation.

        The returned Invocation is the object that MUST be passed to both
        authorize() and execute(). A token issued for one object binding
        cannot authorize another object at the same path.
        """
        capability = invocation.capability
        if capability in {
            CapabilityName.FILESYSTEM_READ_FILE,
            CapabilityName.FILESYSTEM_WRITE_FILE,
            CapabilityName.FILESYSTEM_LIST_WORKSPACE,
        }:
            path = self._invocation_path(invocation)
            resolved = self.resolver.resolve(
                path,
                require_exists=(capability is not CapabilityName.FILESYSTEM_WRITE_FILE),
            )
            if capability is CapabilityName.FILESYSTEM_WRITE_FILE and not resolved.absolute_path.exists():
                return replace(invocation, object_binding=None)
            binding = self._binding_from_resolved(
                resolved,
                require_directory=capability is CapabilityName.FILESYSTEM_LIST_WORKSPACE,
            )
            return replace(invocation, object_binding=binding)
        return invocation

    def authorize(
        self,
        *,
        ctx: TaskContext,
        invocation: Invocation,
        confirmation_id: str | None = None,
        ttl_s: float = 30.0,
    ) -> tuple[PolicyDecision, InvocationToken | None]:
        """Create an invocation-bound token using the authoritative policy."""
        return self.policy.authorize(
            ctx=ctx,
            invocation=invocation,
            confirmation_id=confirmation_id,
            ttl_s=ttl_s,
        )

    def execute(
        self,
        *,
        invocation: Invocation,
        token: InvocationToken,
        confirmation_id: str | None = None,
        ctx: TaskContext,
    ) -> ExecutionResult:
        """Verify the exact invocation token, then execute the capability."""
        self.policy.verify_token(
            ctx=ctx,
            invocation=invocation,
            token=token,
            confirmation_id=confirmation_id,
        )

        if invocation.capability is CapabilityName.SYSTEM_GET_STATUS:
            return self._get_status(invocation)
        if invocation.capability is CapabilityName.FILESYSTEM_LIST_WORKSPACE:
            return self._list_workspace(invocation)
        if invocation.capability is CapabilityName.FILESYSTEM_READ_FILE:
            return self._read_file(invocation)
        if invocation.capability is CapabilityName.FILESYSTEM_WRITE_FILE:
            return self._write_file(invocation)
        if invocation.capability is CapabilityName.DEVELOPER_RUN_TESTS:
            return self._run_tests(invocation)
        raise ExecutionError(f"unsupported VIKI capability: {invocation.capability.value}")

    @staticmethod
    def _invocation_path(invocation: Invocation) -> str:
        return str(invocation.args.path)

    @staticmethod
    def _binding_from_resolved(resolved, *, require_directory: bool) -> ObjectBinding:
        path = resolved.absolute_path
        stat = path.stat()
        if require_directory:
            if not path.is_dir():
                raise ExecutionError("workspace listing target is not a directory")
            return ObjectBinding(
                kind="directory",
                st_dev=int(stat.st_dev),
                st_ino=int(stat.st_ino),
                size=int(stat.st_size),
                sha256=None,
            )
        if resolved.fingerprint is None:
            raise ExecutionError("authorized path is not a regular file")
        return ObjectBinding(
            kind="file",
            st_dev=resolved.fingerprint.st_dev,
            st_ino=resolved.fingerprint.st_ino,
            size=resolved.fingerprint.size,
            sha256=resolved.fingerprint.sha256,
        )

    @staticmethod
    def _get_status(invocation: Invocation) -> ExecutionResult:
        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            output=(
                f"python={platform.python_version()} platform={platform.system()} "
                f"workspace={invocation.workspace_id or 'none'}"
            ),
            verified=True,
        )

    def _list_workspace(self, invocation: Invocation) -> ExecutionResult:
        resolved = self.resolver.resolve(invocation.args.path, require_exists=True)
        if not invocation.object_binding or invocation.object_binding.kind != "directory":
            raise ExecutionError("directory binding is required")
        self._verify_path_binding(resolved.absolute_path, invocation.object_binding)

        entries = sorted(entry.name for entry in resolved.absolute_path.iterdir())
        truncated = len(entries) > self.MAX_LIST_ENTRIES
        entries = entries[: self.MAX_LIST_ENTRIES]
        suffix = "\n[truncated]" if truncated else ""
        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            output="\n".join(entries) + suffix,
            relative_path=resolved.relative_path,
            verified=True,
        )

    def _read_file(self, invocation: Invocation) -> ExecutionResult:
        args = invocation.args
        if not invocation.object_binding or invocation.object_binding.kind != "file":
            raise ExecutionError("file binding is required")
        if args.max_bytes > self.MAX_READ_BYTES:
            raise ExecutionError("requested read exceeds executor limit")

        resolved = self.resolver.resolve(args.path, require_exists=True)
        fd: int | None = None
        try:
            fd = os.open(str(resolved.absolute_path), os.O_RDONLY)
            self._verify_fd_identity(fd, invocation.object_binding)
            stat = os.fstat(fd)
            if stat.st_size > args.max_bytes:
                raise ExecutionError("file exceeds requested read bound")

            digest = hashlib.sha256()
            chunks: list[bytes] = []
            total = 0
            while total < args.max_bytes:
                chunk = os.read(fd, min(1024 * 1024, args.max_bytes - total))
                if not chunk:
                    break
                digest.update(chunk)
                chunks.append(chunk)
                total += len(chunk)

            if total != invocation.object_binding.size or digest.hexdigest() != invocation.object_binding.sha256:
                raise ExecutionError("file content changed during read")

            return ExecutionResult(
                capability=invocation.capability,
                success=True,
                output=b"".join(chunks).decode("utf-8", errors="replace"),
                relative_path=args.path,
                verified=True,
            )
        except OSError as exc:
            raise ExecutionError(f"unable to read authorized file: {exc}") from exc
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def _write_file(self, invocation: Invocation) -> ExecutionResult:
        args = invocation.args
        content = args.content.encode("utf-8")
        if len(content) > self.MAX_WRITE_BYTES:
            raise ExecutionError("write exceeds executor size limit")

        # Resolve only to validate the canonical path and its parent. The
        # object binding, not this fresh path observation, determines whether
        # an existing destination is still the authorized object.
        resolved = self.resolver.resolve(args.path, require_exists=False)
        parent_raw = str(Path(resolved.relative_path).parent).replace("\\", "/")
        if parent_raw == ".":
            parent_raw = ""
        parent = self.resolver.resolve(parent_raw, require_exists=True)
        if not parent.absolute_path.is_dir():
            raise ExecutionError("write parent is not a directory")

        fd: int | None = None
        try:
            if invocation.object_binding is None:
                fd = os.open(
                    str(resolved.absolute_path),
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o600,
                )
            else:
                if invocation.object_binding.kind != "file":
                    raise ExecutionError("file binding is required for overwrite")
                if invocation.object_binding.size > self.MAX_BIND_HASH_BYTES:
                    raise ExecutionError("authorized overwrite target exceeds binding limit")
                fd = os.open(str(resolved.absolute_path), os.O_RDWR)
                self._verify_fd_identity(fd, invocation.object_binding)
                self._verify_fd_content(fd, invocation.object_binding)
                os.ftruncate(fd, 0)

            total = 0
            view = memoryview(content)
            while total < len(content):
                written = os.write(fd, view[total:])
                if written <= 0:
                    raise ExecutionError("write made no progress")
                total += written
            os.fsync(fd)
        except FileExistsError as exc:
            raise ExecutionError("destination appeared after authorization") from exc
        except OSError as exc:
            raise ExecutionError(f"unable to write authorized file: {exc}") from exc
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

        final = self.resolver.resolve(args.path, require_exists=True)
        if final.fingerprint is None:
            raise ExecutionError("written destination is not a regular file")
        expected_hash = hashlib.sha256(content).hexdigest()
        if final.fingerprint.size != len(content) or final.fingerprint.sha256 != expected_hash:
            raise ExecutionError("post-write verification failed")

        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            relative_path=final.relative_path,
            bytes_written=total,
            verified=True,
        )

    def _run_tests(self, invocation: Invocation) -> ExecutionResult:
        args = invocation.args
        target = self._TEST_ROOTS[args.suite]
        if args.path:
            target = self.resolver.resolve(args.path, require_exists=True).relative_path

        command: Sequence[str] = (sys.executable, "-m", "pytest", "-q", target)
        completed = subprocess.run(
            list(command),
            cwd=str(self.resolver.root),
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=self._process_environment(),
            timeout=args.timeout_s,
            check=False,
        )
        output = ((completed.stdout or "") + (completed.stderr or ""))[: self.MAX_PROCESS_OUTPUT]
        return ExecutionResult(
            capability=invocation.capability,
            success=completed.returncode == 0,
            output=output,
            exit_code=completed.returncode,
            relative_path=target,
            verified=completed.returncode == 0,
        )

    @staticmethod
    def _verify_fd_identity(fd: int, expected: ObjectBinding) -> None:
        stat = os.fstat(fd)
        if (int(stat.st_dev), int(stat.st_ino), int(stat.st_size)) != (
            expected.st_dev,
            expected.st_ino,
            expected.size,
        ):
            raise ExecutionError("authorized object changed before execution")

    @staticmethod
    def _verify_fd_content(fd: int, expected: ObjectBinding) -> None:
        if expected.sha256 is None:
            raise ExecutionError("file content binding is missing")
        os.lseek(fd, 0, os.SEEK_SET)
        digest = hashlib.sha256()
        total = 0
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
            if total > expected.size:
                raise ExecutionError("authorized object grew during verification")
        os.lseek(fd, 0, os.SEEK_SET)
        if total != expected.size or digest.hexdigest() != expected.sha256:
            raise ExecutionError("authorized file content changed before execution")

    @staticmethod
    def _verify_path_binding(path: Path, expected: ObjectBinding) -> None:
        stat = path.stat()
        if expected.kind != "directory" or not path.is_dir():
            raise ExecutionError("authorized directory is no longer a directory")
        if (int(stat.st_dev), int(stat.st_ino), int(stat.st_size)) != (
            expected.st_dev,
            expected.st_ino,
            expected.size,
        ):
            raise ExecutionError("authorized directory changed before execution")

    @staticmethod
    def _process_environment() -> dict[str, str]:
        allowed = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOME"}
        return {key: value for key, value in os.environ.items() if key.upper() in allowed}


__all__ = ["ExecutionError", "ExecutionResult", "SecureExecutor"]
