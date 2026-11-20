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
