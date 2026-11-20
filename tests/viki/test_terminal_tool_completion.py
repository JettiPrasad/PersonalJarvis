from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from jarvis.brain.tool_use_loop import ToolUseLoop
from jarvis.core.protocols import BrainDelta, BrainRequest, ExecutionContext, ToolResult
from viki.integration.brain_tool_gate import VikiBrainToolGate
from viki.integration.personaljarvis_gateway import VikiSupervisorGateway
from viki.integration.runtime import VikiToolAdapter
from viki.kernel.models import (
    CapabilityName,
    DataClass,
    Identity,
    PolicyDecision,
    TaskContext,
    UserMode,
    Workspace,
)
from viki.kernel.policy import PolicyEngine
from viki.kernel.registry import CapabilityRegistry, build_default_registry


class _Brain:
    name = "ollama"
    _model = "qwen3:8b"
    context_window = 32_768
    supports_tools = True
    supports_vision = False

    def __init__(self, name: str, arguments: dict, final: str = "Completed.") -> None:
        self.name_for_call = name
        self.arguments = arguments
        self.final = final
        self.requests: list[BrainRequest] = []

    async def complete(self, request: BrainRequest) -> AsyncIterator[BrainDelta]:
        self.requests.append(request)
        if len(self.requests) == 1:
            yield BrainDelta(
                tool_call={
                    "id": "call-1",
                    "name": self.name_for_call,
                    "input": self.arguments,
                }
            )
            yield BrainDelta(finish_reason="tool_use")
            return
        yield BrainDelta(content=self.final)
        yield BrainDelta(finish_reason="stop")


class _Tool:
    description = "test capability"
    schema = {"type": "object"}

    def __init__(self, name: str, result: ToolResult) -> None:
        self.name = name
        self.result = result
        self.calls = 0

    async def execute(self, _args: dict, _context: ExecutionContext) -> ToolResult:
        self.calls += 1
        return self.result


class _NoLegacyExecutor:
    pass


def _context(root: str = ".") -> TaskContext:
    return TaskContext(
        identity=Identity("viki-test"),
        workspace=Workspace("workspace-test", root),
        input_data_class=DataClass.PRIVATE,
        mode=UserMode.EDIT_WORKSPACE,
    )


def _loop(
    brain: _Brain,
    tool: Any,
    task: TaskContext,
    *,
    thinking_enabled: bool | None = None,
    **context,
) -> ToolUseLoop:
    registry = build_default_registry()
    return ToolUseLoop(
        brain,
        {tool.name: tool},
        _NoLegacyExecutor(),  # type: ignore[arg-type]
        tool_context={
            "_viki_brain_tool_gate": VikiBrainToolGate(registry),
            "_viki_task_context": task,
            **context,
        },
        thinking_enabled=thinking_enabled,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("thinking_enabled", [False, True])
async def test_successful_terminal_browser_action_finishes_without_second_generation(
    thinking_enabled: bool,
) -> None:
    name = CapabilityName.BROWSER_OPEN_URL.value
    brain = _Brain(name, {"url": "https://www.youtube.com"})
    tool = _Tool(name, ToolResult(success=True, output="Opened https://www.youtube.com",))
    streamed: list[str] = []

    loop = _loop(brain, tool, _context(), thinking_enabled=thinking_enabled)
    result = await loop.run(
        [], user_utterance="Open YouTube", text_consumer=streamed.append
    )

    assert len(brain.requests) == 1
    assert brain.requests[0].thinking_enabled is thinking_enabled
    assert tool.calls == 1
    assert result.text == "Opened YouTube."
    assert result.finish_reason == "terminal_tool_success"
    assert result.executed_tool_names == {name}
    assert streamed == ["Opened YouTube."]


@pytest.mark.asyncio
async def test_failed_terminal_action_does_not_claim_success() -> None:
    name = CapabilityName.BROWSER_OPEN_URL.value
    brain = _Brain(name, {"url": "https://www.youtube.com"}, "The browser reported a failure.")
    tool = _Tool(name, ToolResult(success=False, output="", error="browser unavailable"))

    result = await _loop(brain, tool, _context()).run([], user_utterance="Open YouTube")

    assert len(brain.requests) == 2
    assert result.text == "The browser reported a failure."
    assert "browser unavailable" in str(brain.requests[1].messages)
    assert "Opened YouTube." not in result.text
    assert not result.executed_tool_names


@pytest.mark.asyncio
async def test_successful_application_launch_is_terminal() -> None:
    name = CapabilityName.APPLICATION_LAUNCH.value
    brain = _Brain(name, {"app_id": "vscode"})
    tool = _Tool(name, ToolResult(success=True, output="launched"))

    result = await _loop(brain, tool, _context()).run([], user_utterance="Open VS Code")

    assert len(brain.requests) == 1
    assert result.text == "Opened VS Code."


@pytest.mark.asyncio
async def test_storage_result_is_returned_without_model_reinterpretation() -> None:
    name = CapabilityName.SYSTEM_GET_STORAGE.value
    brain = _Brain(name, {})
    tool = _Tool(
        name,
        ToolResult(
            success=True,
            output="workspace_volume total_gib=512.00 used_gib=300.00 free_gib=212.00",
        ),
    )

    result = await _loop(brain, tool, _context()).run(
        [], user_utterance="Check my storage"
    )

    assert len(brain.requests) == 1
    assert result.text == "Storage: 300.00 GiB used of 512.00 GiB; 212.00 GiB free."


@pytest.mark.asyncio
@pytest.mark.parametrize("thinking_enabled", [False, True])
async def test_nonterminal_tool_keeps_model_continuation(thinking_enabled: bool) -> None:
    name = CapabilityName.DEVELOPER_GIT_STATUS.value
    brain = _Brain(name, {}, "The working tree is clean.")
    tool = _Tool(name, ToolResult(success=True, output="clean"))

    result = await _loop(brain, tool, _context(), thinking_enabled=thinking_enabled).run(
        [], user_utterance="Run the tests"
    )

    assert len(brain.requests) == 2
    assert [request.thinking_enabled for request in brain.requests] == [
        thinking_enabled,
        thinking_enabled,
    ]
    assert result.text == "The working tree is clean."
    assert not build_default_registry().get(
        CapabilityName.DEVELOPER_RUN_TESTS
    ).terminal_on_success


@pytest.mark.asyncio
@pytest.mark.parametrize("approval, expected_calls", [("allow", 1), ("deny", 0)])
@pytest.mark.parametrize("thinking_enabled", [False, True])
async def test_confirmation_gates_terminal_completion(
    tmp_path, monkeypatch, approval: str, expected_calls: int, thinking_enabled: bool
) -> None:
    registry = build_default_registry()
    name = CapabilityName.BROWSER_OPEN_URL
    confirmed_registry = CapabilityRegistry()
    for capability in registry.names():
        item = registry.get(capability)
        confirmed_registry.register(
            replace(item, default_decision=PolicyDecision.CONFIRM)
            if capability is name
            else item
        )
    registry = confirmed_registry
    task = _context(str(tmp_path))
    events = []
    gateway = VikiSupervisorGateway(
        policy=PolicyEngine(registry),
        registry=registry,
        context_factory=lambda _request: task,
        audit_sink=events.append,
    )
    executions: list[str] = []

    def open_browser(url: str, **_kwargs) -> bool:
        executions.append(url)
        return True

    monkeypatch.setattr("viki.kernel.executor.webbrowser.open", open_browser)

    async def request_approval(*_args) -> str:
        return approval

    adapter = VikiToolAdapter(confirmed_registry.get(name), gateway)
    brain = _Brain(name.value, {"url": "https://www.youtube.com"}, "Not approved.")
    result = await _loop(
        brain,
        adapter,
        task,
        thinking_enabled=thinking_enabled,
        viki_request_approval=request_approval,
    ).run([], user_utterance="Open YouTube")

    assert len(executions) == expected_calls
    assert all(req.thinking_enabled is thinking_enabled for req in brain.requests)
    if approval == "allow":
        assert len(brain.requests) == 1
        assert result.text == "Opened YouTube."
        assert any(event.phase == "confirmed_execution" for event in events)
    else:
        assert len(brain.requests) == 2
        assert result.text == "Not approved."
        assert "Opened YouTube." not in result.text
