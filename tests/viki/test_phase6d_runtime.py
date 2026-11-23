from __future__ import annotations

from pathlib import Path

from viki.integration.runtime import VikiRuntime, VikiToolAdapter
from viki.kernel.models import DataClass, UserMode


def test_viki_runtime_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("JARVIS_VIKI_ENABLED", raising=False)
    assert VikiRuntime.from_environment() is None


def test_viki_runtime_builds_observe_context_and_protocol_tools(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")
    monkeypatch.setenv("JARVIS_VIKI_MODE", UserMode.OBSERVE.value)
    monkeypatch.setenv("JARVIS_VIKI_DATA_CLASS", DataClass.PRIVATE.value)
    monkeypatch.setenv("JARVIS_VIKI_WORKSPACE", str(tmp_path))

    runtime = VikiRuntime.from_environment()
    assert runtime is not None

    ctx1 = runtime.task_context()
    ctx2 = runtime.task_context()
    assert ctx1 == ctx2
    assert ctx1.mode is UserMode.OBSERVE
    assert ctx1.workspace is not None

    names = runtime.brain_gate.allowed_names(ctx1)
    assert names == frozenset(
        {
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
            "developer.git_status",
        }
    )

    tools = runtime.tools()
    assert all(isinstance(tool, VikiToolAdapter) for tool in tools.values())


def test_viki_runtime_without_workspace_exposes_status_only(
    monkeypatch,
) -> None:
    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")
    monkeypatch.setenv("JARVIS_VIKI_MODE", UserMode.OBSERVE.value)
    monkeypatch.delenv("JARVIS_VIKI_WORKSPACE", raising=False)

    runtime = VikiRuntime.from_environment()
    assert runtime is not None
    assert runtime.brain_gate.allowed_names(runtime.task_context()) == frozenset(
        {
            "browser.open_url",
            "browser.search",
            "application.launch",
            "system.get_status",
            "system.get_storage",
        }
    )


def test_edit_mode_exposes_mutations_only_with_workspace(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")
    monkeypatch.setenv("JARVIS_VIKI_MODE", UserMode.EDIT_WORKSPACE.value)
    monkeypatch.setenv("JARVIS_VIKI_WORKSPACE", str(tmp_path))

    runtime = VikiRuntime.from_environment()
    assert runtime is not None
    names = runtime.brain_gate.allowed_names(runtime.task_context())
    assert "filesystem.write_file" in names
    assert "developer.run_tests" in names


def test_manager_has_phase6d_runtime_and_turn_context_wiring() -> None:
    source = Path("jarvis/brain/manager.py").read_text(encoding="utf-8")
    assert "attach_viki_runtime(self)" in source
    assert 'viki_runtime = getattr(self, "_viki_runtime", None)' in source
    assert "viki_task_context=(" in source
