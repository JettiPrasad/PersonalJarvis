"""Handle-bound VIKI capability executor.

Phase 3 turns Phase 1 authorization and Phase 2 workspace resolution into
concrete, bounded execution. No generic shell interface is exposed.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import urllib.parse
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from .models import (
    CapabilityName,
    Invocation,
    InvocationToken,
    ObjectBinding,
    PolicyDecision,
    TaskContext,
)
from .policy import PolicyEngine
from .workspace import WorkspaceResolver


_SEARCH_SKIP = frozenset({"appdata", ".cache", ".git", ".venv", "node_modules", "__pycache__", ".npm", ".nuget", ".gradle", ".ollama", ".conda", ".docker", ".cargo", ".rustup", "application data", "local settings"})
_SEARCH_FIRST = ("desktop", "documents", "downloads")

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

        if invocation.capability is CapabilityName.BROWSER_OPEN_URL:
            return self._open_url(invocation)
        if invocation.capability is CapabilityName.BROWSER_SEARCH:
            return self._search_web(invocation)
        if invocation.capability is CapabilityName.APPLICATION_LAUNCH:
            return self._launch_application(invocation)
        if invocation.capability is CapabilityName.SYSTEM_GET_STATUS:
            return self._get_status(invocation)
        if invocation.capability is CapabilityName.SYSTEM_GET_STORAGE:
            return self._get_storage(invocation)
        if invocation.capability is CapabilityName.FILESYSTEM_LIST_WORKSPACE:
            return self._list_workspace(invocation)
        if invocation.capability is CapabilityName.FILESYSTEM_READ_FILE:
            return self._read_file(invocation)
        if invocation.capability is CapabilityName.FILESYSTEM_SEARCH:
            return self._search_workspace(invocation)
        if invocation.capability is CapabilityName.FILESYSTEM_STAT:
            return self._stat_path(invocation)
        if invocation.capability is CapabilityName.FILESYSTEM_OPEN_FILE:
            return self._open_file(invocation)
        if invocation.capability is CapabilityName.FILESYSTEM_WRITE_FILE:
            return self._write_file(invocation)
        if invocation.capability is CapabilityName.DEVELOPER_GIT_STATUS:
            return self._git_status(invocation)
        if invocation.capability is CapabilityName.DEVELOPER_RUN_TESTS:
            return self._run_tests(invocation)
        raise ExecutionError(f"unsupported VIKI capability: {invocation.capability.value}")

    @staticmethod
    def _open_url(invocation: Invocation) -> ExecutionResult:
        url = invocation.args.url
        if not webbrowser.open(url, new=2):
            raise ExecutionError("no system browser accepted the URL")
        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            output=f"Opened {url}",
            verified=True,
        )

    @staticmethod
    def _search_web(invocation: Invocation) -> ExecutionResult:
        query = invocation.args.query.strip()
        if not query:
            raise ExecutionError("search query cannot be empty")
        url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": query})
        if not webbrowser.open(url, new=2):
            raise ExecutionError("no system browser accepted the search")
        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            output="Opened web search results",
            verified=True,
        )

    @staticmethod
    def _launch_application(invocation: Invocation) -> ExecutionResult:
        app_id = invocation.args.app_id
        if os.name == "nt":
            local_app_data = os.environ.get("LOCALAPPDATA")
            fixed_candidates = {
                "chrome": (
                    Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
                    / "Google/Chrome/Application/chrome.exe",
                    Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
                    / "Google/Chrome/Application/chrome.exe",
                    *(
                        (Path(local_app_data) / "Google/Chrome/Application/chrome.exe",)
                        if local_app_data
                        else ()
                    ),
                ),
                "vscode": (
                    (Path(local_app_data) / "Programs/Microsoft VS Code/Code.exe",)
                    if local_app_data
                    else ()
                ),
                "notepad": (
                    Path(os.environ.get("SYSTEMROOT", "C:/Windows"))
                    / "System32/notepad.exe",
                ),
                "vlc": (
                    Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
                    / "VideoLAN/VLC/vlc.exe",
                ),
            }
        else:
            fixed_candidates = {
                "chrome": (Path("/usr/bin/google-chrome"), Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")),
                "vscode": (Path("/usr/bin/code"), Path("/Applications/Visual Studio Code.app/Contents/MacOS/Electron")),
                "notepad": (),
                "vlc": (Path("/usr/bin/vlc"), Path("/Applications/VLC.app/Contents/MacOS/VLC")),
            }
        executable_path = next(
            (path for path in fixed_candidates[app_id] if path.is_file()), None
        )
        executable = str(executable_path) if executable_path is not None else None
        if executable is None:
            raise ExecutionError(f"approved application is not installed: {app_id}")
        try:
            subprocess.Popen(
                [executable],
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
        except OSError as exc:
            raise ExecutionError(f"unable to launch {app_id}: {exc}") from exc
        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            output=f"Launched {app_id}",
            verified=True,
        )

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

    def _get_storage(self, invocation: Invocation) -> ExecutionResult:
        usage = shutil.disk_usage(self.resolver.root)
        gib = 1024**3
        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            output=(
                f"workspace_volume total_gib={usage.total / gib:.2f} "
                f"used_gib={usage.used / gib:.2f} free_gib={usage.free / gib:.2f}"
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

    def _search_workspace(self, invocation: Invocation) -> ExecutionResult:
        args = invocation.args
        start = self.resolver.resolve(args.path, require_exists=True).absolute_path
        if not start.is_dir():
            raise ExecutionError("search root is not a directory")
        needle = args.query.casefold()
        matches: list[str] = []
        visited = 0
        truncated = False
        for current, dirs, files in os.walk(start, followlinks=False):
            dirs[:] = sorted(
                (
                    name for name in dirs
                    if name.casefold() not in _SEARCH_SKIP
                    and not (Path(current) / name).is_symlink()
                ),
                key=lambda n: (0 if n.casefold() in _SEARCH_FIRST else 1, n.casefold()),
            )
            visited += len(dirs) + len(files)
            if visited > 10_000:
                truncated = True
                break
            for name in (*dirs, *files):
                if needle in name.casefold():
                    path = (Path(current) / name).relative_to(self.resolver.root)
                    matches.append(path.as_posix())
                    if len(matches) >= 100:
                        truncated = True
                        break
            if truncated:
                break
        output = "\n".join(matches)
        if truncated:
            output += "\n[truncated]" if output else "[truncated]"
        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            output=output,
            relative_path=args.path,
            verified=True,
        )

    def _open_file(self, invocation: Invocation) -> ExecutionResult:
        allowed = frozenset({'.pdf', '.doc', '.docx', '.txt', '.md', '.rtf', '.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp',
                             '.xls', '.xlsx', '.csv', '.ppt', '.pptx', '.odt', '.mp3', '.wav', '.mp4', '.mkv', '.avi', '.mov'})
        resolved = self.resolver.resolve(invocation.args.path, require_exists=True)
        target = resolved.absolute_path
        if not target.is_file():
            raise ExecutionError("not a file")
        if target.suffix.casefold() not in allowed:
            raise ExecutionError("this file type is not allowed to be opened")
        if os.name != "nt":
            raise ExecutionError("opening files is only supported on Windows")
        os.startfile(str(target))
        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            output=f"Opened {target.name}",
            relative_path=resolved.relative_path,
            verified=True,
        )

    def _stat_path(self, invocation: Invocation) -> ExecutionResult:
        resolved = self.resolver.resolve(invocation.args.path, require_exists=True)
        stat = resolved.absolute_path.stat()
        kind = "directory" if resolved.absolute_path.is_dir() else "file"
        return ExecutionResult(
            capability=invocation.capability,
            success=True,
            output=f"type={kind} size={stat.st_size} modified_ns={stat.st_mtime_ns}",
            relative_path=resolved.relative_path,
            verified=True,
        )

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

    def _git_repo_root(self):
        configured = os.environ.get("JARVIS_VIKI_GIT_REPO")
        if not configured:
            return self.resolver.root
        from viki.kernel.workspace import WorkspacePathError
        try:
            rel = os.path.relpath(configured, str(self.resolver.root)).replace("\\", "/")
            return self.resolver.resolve(rel, require_exists=True).absolute_path
        except (ValueError, WorkspacePathError) as exc:
            raise ExecutionError(f"git repo path rejected: {exc}") from exc

    def _git_status(self, invocation: Invocation) -> ExecutionResult:
        try:
            completed = subprocess.run(
                ["git", "status", "--short", "--branch"],
                cwd=str(self._git_repo_root()),
                shell=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self._process_environment(),
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ExecutionError(f"unable to read git status: {exc}") from exc
        output = ((completed.stdout or "") + (completed.stderr or ""))[: self.MAX_PROCESS_OUTPUT]
        return ExecutionResult(
            capability=invocation.capability,
            success=completed.returncode == 0,
            output=output,
            exit_code=completed.returncode,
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
