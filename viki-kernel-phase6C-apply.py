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
    p, old = read(rel)
    if old != new_text:
        changes.append((p, new_text))


# Phase 6C: make the VIKI TaskContext explicitly per dispatch.
p, text = read("jarvis/brain/dispatcher.py")

if "from typing import TYPE_CHECKING" not in text:
    future_marker = "from __future__ import annotations\n"
    if future_marker not in text:
        raise SystemExit(
            "ANCHOR NOT FOUND in jarvis/brain/dispatcher.py: future import"
        )
    block = (
        "from typing import TYPE_CHECKING\n\n"
        "if TYPE_CHECKING:\n"
        "    from viki.kernel.models import TaskContext\n\n"
    )
    text = text.replace(future_marker, future_marker + "\n" + block, 1)

if 'viki_task_context: "TaskContext | None"' not in text:
    sig = """        voice_confirm: bool = False,
    ) -> StreamingAggregate:
"""
    if text.count(sig) != 1:
        raise SystemExit(
            "ANCHOR NOT UNIQUE/FOUND in jarvis/brain/dispatcher.py: dispatch signature"
        )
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
        raise SystemExit(
            "ANCHOR NOT UNIQUE/FOUND in jarvis/brain/dispatcher.py: ToolUseLoop handoff"
        )
    replacement = """        if self._tools and self._executor is not None:
            effective_tool_context = dict(self._tool_context)
            viki_gate = effective_tool_context.get("_viki_brain_tool_gate")
            if viki_gate is not None:
                # Phase 6C: VIKI authorization context is per dispatch.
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
    static_context = "                tool_context=self._tool_context,\n"
    if text.count(static_context) != 1:
        raise SystemExit(
            "ANCHOR NOT UNIQUE/FOUND in jarvis/brain/dispatcher.py: tool_context handoff"
        )
    text = text.replace(
        static_context,
        "                tool_context=effective_tool_context,\n",
        1,
    )

stage("jarvis/brain/dispatcher.py", text)


# Focused regression tests, added as a new file so no existing test is replaced.
test_rel = "tests/viki/test_dispatcher_viki.py"
try:
    _, test_text = read(test_rel)
except SystemExit:
    test_text = ""

if "test_dispatcher_passes_per_turn_viki_context" not in test_text:
    test_text += '''
from __future__ import annotations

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
'''
    stage(test_rel, test_text)


# Write only after every expected anchor passed.
for p, new_text in changes:
    p.write_text(new_text, encoding="utf-8")

print(f"Phase 6C applied to {len(changes)} file(s).")
for p, _ in changes:
    print("  " + str(p.relative_to(ROOT)))
print("Next: pytest -q tests/viki")
