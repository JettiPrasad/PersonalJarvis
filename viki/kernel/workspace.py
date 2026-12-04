"""Conservative workspace path canonicalization and object binding.

Phase 2 adds deterministic path validation plus pre/post object binding.
It intentionally does not claim that pathname resolution alone eliminates
all TOCTOU races; the next executor phase must perform handle-based or
open-and-verify execution.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .models import Workspace


class WorkspacePathError(ValueError):
    """Raised when a workspace path is unsafe or ambiguous."""


_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _reject_windows_component(component: str) -> None:
    if ":" in component:
        raise WorkspacePathError("Windows alternate data streams are not permitted")
    if component.endswith((" ", ".")):
        raise WorkspacePathError("trailing spaces or dots are not permitted")
    stem = component.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED:
        raise WorkspacePathError(f"reserved Windows device name: {component!r}")


def _reject_windows_short_name(path: Path) -> None:
    """Reject a supplied path that Win32 resolves through an 8.3 short name."""
    if sys.platform != "win32":
        return

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_long_path = kernel32.GetLongPathNameW
    get_long_path.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
    get_long_path.restype = ctypes.c_uint32

    source = str(path)
    size = 512
    while size <= 32768:
        buffer = ctypes.create_unicode_buffer(size)
        result = get_long_path(source, buffer, size)
        if result == 0:
            return
        if result < size:
            expanded = Path(buffer.value)
            if os.path.normcase(str(expanded)) != os.path.normcase(source):
                raise WorkspacePathError("Windows 8.3 short-name paths are not permitted")
            return
        size = result + 1

    raise WorkspacePathError("unable to canonicalize Windows path spelling")


def canonical_relative_path(raw: str) -> str:
    """Canonicalize a workspace-relative path without silently fixing ambiguity."""
    if not isinstance(raw, str):
        raise WorkspacePathError("workspace path must be text")
    if "\x00" in raw:
        raise WorkspacePathError("NUL byte is not permitted")

    text = unicodedata.normalize("NFC", raw).replace("\\", "/")
    if not text or text.strip() == "":
        return ""

    if text.startswith("/") or text.startswith("//"):
        raise WorkspacePathError("absolute or UNC paths are not permitted")
    if re.match(r"^[A-Za-z]:", text):
        raise WorkspacePathError("drive-qualified paths are not permitted")

    parts: list[str] = []
    for component in text.split("/"):
        if component in ("", "."):
            continue
        if component == "..":
            raise WorkspacePathError("parent traversal is not permitted")
        # A colon has no useful meaning in a workspace-relative portable path.
        # Rejecting it everywhere also blocks Windows ADS syntax.
        if ":" in component:
            raise WorkspacePathError("colon/alternate-data-stream syntax is not permitted")
        parts.append(component)

    if sys.platform == "win32":
        for component in parts:
            _reject_windows_component(component)

    return "/".join(parts)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class ObjectFingerprint:
    """Facts bound to an observed regular file."""

    st_dev: int
    st_ino: int
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class ResolvedPath:
    workspace_id: str
    relative_path: str
    absolute_path: Path
    fingerprint: ObjectFingerprint | None


def fingerprint(path: Path) -> ObjectFingerprint:
    """Capture device/inode, size and content hash for a regular file."""
    st = path.stat()
    if not path.is_file():
        raise WorkspacePathError("workspace object is not a regular file")
    return ObjectFingerprint(
        st_dev=int(st.st_dev),
        st_ino=int(st.st_ino),
        size=int(st.st_size),
        sha256=_sha256(path),
    )


class WorkspaceResolver:
    """Resolve and bind objects below a single canonical workspace root."""

    def __init__(self, workspace: Workspace) -> None:
        root = Path(workspace.root).expanduser()
        try:
            canonical_root = root.resolve(strict=True)
        except OSError as exc:
            raise WorkspacePathError("workspace root cannot be resolved") from exc
        if not canonical_root.is_dir():
            raise WorkspacePathError("workspace root is not a directory")
        self.workspace = workspace
        self.root = canonical_root
        _reject_windows_short_name(canonical_root)

    def resolve(self, raw: str, *, require_exists: bool = True) -> ResolvedPath:
        relative = canonical_relative_path(raw)
        lexical = self.root.joinpath(*relative.split("/"))
        self._reject_link_components(lexical)
        candidate = lexical.resolve(strict=False)
        _reject_windows_short_name(candidate)

        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise WorkspacePathError("resolved path escapes the workspace") from exc

        self._reject_link_components(candidate)

        if require_exists and not candidate.exists():
            raise WorkspacePathError("workspace path does not exist")

        observed = fingerprint(candidate) if candidate.exists() and candidate.is_file() else None
        return ResolvedPath(
            workspace_id=self.workspace.workspace_id,
            relative_path=relative,
            absolute_path=candidate,
            fingerprint=observed,
        )

    def _reject_link_components(self, candidate: Path) -> None:
        relative = candidate.relative_to(self.root)
        current = self.root
        for component in relative.parts:
            current /= component
            if current.is_symlink():
                raise WorkspacePathError("symlink traversal is not permitted")

            if sys.platform == "win32":
                try:
                    get_attrs = ctypes.windll.kernel32.GetFileAttributesW
                    get_attrs.argtypes = [ctypes.c_wchar_p]
                    get_attrs.restype = ctypes.c_uint32
                    attrs = get_attrs(str(current))
                    if attrs != 0xFFFFFFFF and attrs & 0x0400:
                        raise WorkspacePathError(
                            "Windows reparse-point traversal is not permitted"
                        )
                except WorkspacePathError:
                    raise
                except OSError:
                    pass

    @staticmethod
    def unchanged(observed: ResolvedPath) -> bool:
        """Re-stat/re-hash the bound object to detect replacement after authorization."""
        if observed.fingerprint is None:
            return not observed.absolute_path.exists()
        try:
            return fingerprint(observed.absolute_path) == observed.fingerprint
        except (OSError, WorkspacePathError):
            return False


__all__ = [
    "ObjectFingerprint",
    "ResolvedPath",
    "WorkspacePathError",
    "WorkspaceResolver",
    "canonical_relative_path",
    "fingerprint",
]
