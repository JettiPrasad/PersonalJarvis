from __future__ import annotations

import os
from uuid import uuid4

import pytest

from jarvis.realtime.tools import RealtimeToolBridge
from jarvis.safety.tool_executor import ToolExecutor
from jarvis.viki.integration.legacy_guard import (
    VIKI_LEGACY_EXECUTION_BLOCKED,
)


class _Bus:
    def __init__(self):
        self.events = []

    async def publish(self, event):
        self.events.append(event)


class _Tool:
    name = "viki-regression-tool"

    async def execute(self, args, ctx):
        raise AssertionError("underlying Tool.execute() was reached")


@pytest.mark.asyncio
async def test_tool_executor_execute_is_fail_closed(monkeypatch):
    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")

    executor = ToolExecutor.__new__(ToolExecutor)
    executor._bus = _Bus()

    result = await executor.execute(_Tool(), {})

    assert result.success is False
    assert result.error == VIKI_LEGACY_EXECUTION_BLOCKED
    assert len(executor._bus.events) == 1


@pytest.mark.asyncio
async def test_tool_executor_confirmed_is_fail_closed(monkeypatch):
    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")

    trace_id = uuid4()
    executor = ToolExecutor.__new__(ToolExecutor)
    executor._bus = _Bus()
    executor._pending_voice = {trace_id: (_Tool(), {})}

    result = await executor.execute_confirmed(trace_id)

    assert result.success is False
    assert result.error == VIKI_LEGACY_EXECUTION_BLOCKED
    assert trace_id in executor._pending_voice


@pytest.mark.asyncio
async def test_realtime_legacy_fallback_is_fail_closed(monkeypatch):
    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")

    class _Executor:
        async def execute(self, *args, **kwargs):
            raise AssertionError("legacy realtime executor was reached")

    bridge = RealtimeToolBridge(
        tools={"x": object()},
        executor=_Executor(),
        gateway=None,
        language="en",
    )

    with pytest.raises(RuntimeError, match=VIKI_LEGACY_EXECUTION_BLOCKED):
        await bridge._execute_tool("x", {}, uuid4())
