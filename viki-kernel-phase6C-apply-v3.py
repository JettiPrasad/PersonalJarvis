from __future__ import annotations

from pathlib import Path

ROOT = Path.cwd()
changes: list[tuple[Path, str]] = []


def read(rel: str) -> tuple[Path, str]:
    p = ROOT / rel
    if not p.exists():
        raise SystemExit(f"FILE NOT FOUND: {rel}")
    return p, p.read_text(encoding="utf-8")


def stage(rel: str, new_text: str) -> None:
    p = ROOT / rel
    old = p.read_text(encoding="utf-8") if p.exists() else None
    if old != new_text:
        changes.append((p, new_text))


# --- dispatcher.py ---------------------------------------------------------
_, text = read("jarvis/brain/dispatcher.py")

if "from typing import TYPE_CHECKING" not in text:
    future = "from __future__ import annotations\n"
    if text.count(future) != 1:
        raise SystemExit("ANCHOR NOT UNIQUE in jarvis/brain/dispatcher.py: future import")
    block = """from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from viki.kernel.models import TaskContext

"""
    text = text.replace(future, future + "\n" + block, 1)

if 'viki_task_context: "TaskContext | None"' not in text:
    sig = """        voice_confirm: bool = False,
    ) -> StreamingAggregate:
"""
    if text.count(sig) != 1:
        raise SystemExit("ANCHOR NOT UNIQUE in jarvis/brain/dispatcher.py: dispatch signature")
    text = text.replace(
        sig,
        """        voice_confirm: bool = False,
        viki_task_context: "TaskContext | None" = None,
    ) -> StreamingAggregate:
""",
        1,
    )

if "effective_tool_context = dict(self._tool_context)" not in text:
    handoff = """        if self._tools and self._executor is not None:
            loop = ToolUseLoop(
"""
    if text.count(handoff) != 1:
        raise SystemExit("ANCHOR NOT UNIQUE in jarvis/brain/dispatcher.py: ToolUseLoop handoff")
    replacement = """        if self._tools and self._executor is not None:
            effective_tool_context = dict(self._tool_context)
            viki_gate = effective_tool_context.get("_viki_brain_tool_gate")
            if viki_gate is not None:
                if viki_task_context is None:
                    raise ValueError(
                        "VIKI tool gate requires a TaskContext for every dispatch"
                    )
                effective_tool_context["_viki_task_context"] = viki_task_context
            elif viki_task_context is not None:
                raise ValueError(
                    "viki_task_context supplied without a VIKI brain tool gate"
                )

            loop = ToolUseLoop(
"""
    text = text.replace(handoff, replacement, 1)

if "tool_context=effective_tool_context" not in text:
    old = "                tool_context=self._tool_context,\n"
    if text.count(old) != 1:
        raise SystemExit("ANCHOR NOT UNIQUE in jarvis/brain/dispatcher.py: tool_context")
    text = text.replace(old, "                tool_context=effective_tool_context,\n", 1)

stage("jarvis/brain/dispatcher.py", text)


# --- focused regression tests ----------------------------------------------
test_rel = ROOT / "tests" / "viki" / "test_dispatcher_viki.py"
tests = """from __future__ import annotations

import asyncio

import pytest

from jarvis.brain.dispatcher import BrainDispatcher


class _FakeBrain:
    name = "fake"
    context_window = 1000
    supports_tools = True
    supports_vision = False


class _FakeExecutor:
    pass


class _CapturedLoop:
    captured_tool_context = None

    def __init__(self, *args, **kwargs):
        type(self).captured_tool_context = kwargs["tool_context"]

    async def run(self, *args, **kwargs):
        return "ok"


def test_dispatcher_passes_per_turn_viki_context(monkeypatch) -> None:
    import jarvis.brain.dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module, "ToolUseLoop", _CapturedLoop)

    dispatcher = BrainDispatcher(
        _FakeBrain(),
        tools={"filesystem.read_file": object()},
        executor=_FakeExecutor(),
        tool_context={"_viki_brain_tool_gate": object()},
    )

    asyncio.run(
        dispatcher.dispatch(
            "read file",
            viki_task_context="TURN-CONTEXT-1",
        )
    )

    assert (
        _CapturedLoop.captured_tool_context["_viki_task_context"]
        == "TURN-CONTEXT-1"
    )


def test_dispatcher_rejects_missing_viki_context(monkeypatch) -> None:
    import jarvis.brain.dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module, "ToolUseLoop", _CapturedLoop)

    dispatcher = BrainDispatcher(
        _FakeBrain(),
        tools={"filesystem.read_file": object()},
        executor=_FakeExecutor(),
        tool_context={"_viki_brain_tool_gate": object()},
    )

    with pytest.raises(ValueError, match="requires a TaskContext"):
        asyncio.run(dispatcher.dispatch("read file"))


def test_dispatcher_rejects_orphan_viki_context(monkeypatch) -> None:
    import jarvis.brain.dispatcher as dispatcher_module

    monkeypatch.setattr(dispatcher_module, "ToolUseLoop", _CapturedLoop)

    dispatcher = BrainDispatcher(
        _FakeBrain(),
        tools={"filesystem.read_file": object()},
        executor=_FakeExecutor(),
    )

    with pytest.raises(
        ValueError, match="without a VIKI brain tool gate"
    ):
        asyncio.run(
            dispatcher.dispatch(
                "read file",
                viki_task_context="TURN-CONTEXT-1",
            )
        )
"""

if test_rel.exists():
    old_tests = test_rel.read_text(encoding="utf-8")
    if "test_dispatcher_passes_per_turn_viki_context" not in old_tests:
        stage(str(test_rel.relative_to(ROOT)), old_tests + "\n" + tests)
else:
    stage(str(test_rel.relative_to(ROOT)), tests)


# Atomic application: nothing is written until all anchors have passed.
for p, new_text in changes:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(new_text, encoding="utf-8")

print(f"Phase 6C v3 applied: {len(changes)} file(s)")
for p, _ in changes:
    print(f"  {p.relative_to(ROOT)}")
print("Next: pytest -q tests/viki")
