from pathlib import Path

import pytest

from viki.kernel.models import Workspace
from viki.kernel.workspace import WorkspacePathError, WorkspaceResolver, canonical_relative_path


def make_resolver(tmp_path: Path) -> WorkspaceResolver:
    return WorkspaceResolver(Workspace(workspace_id="ws-test", root=str(tmp_path)))


@pytest.mark.parametrize(
    "raw",
    [
        "../secret.txt",
        "a/../../secret.txt",
        "/absolute/path.txt",
        "C:/absolute/path.txt",
        "\\\\server\\share\\secret.txt",
        "a\x00b",
        "dir/file:stream",
    ],
)
def test_rejects_ambiguous_or_escaping_paths(raw: str) -> None:
    with pytest.raises(WorkspacePathError):
        canonical_relative_path(raw)


def test_nfc_normalization_is_deterministic() -> None:
    assert canonical_relative_path("cafe\u0301.txt") == canonical_relative_path("caf\u00e9.txt")


def test_resolve_binds_existing_object_and_detects_replacement(tmp_path: Path) -> None:
    target = tmp_path / "note.txt"
    target.write_text("first", encoding="utf-8")
    resolver = make_resolver(tmp_path)

    bound = resolver.resolve("note.txt")
    assert bound.fingerprint is not None
    assert resolver.unchanged(bound)

    target.write_text("second", encoding="utf-8")
    assert not resolver.unchanged(bound)


def test_symlink_escape_is_refused_when_supported(tmp_path: Path) -> None:
    outside = tmp_path.parent / "viki-outside.txt"
    outside.write_text("outside", encoding="utf-8")
    link = tmp_path / "escape.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable on this Windows configuration")

    resolver = make_resolver(tmp_path)
    with pytest.raises(WorkspacePathError):
        resolver.resolve("escape.txt")
