from __future__ import annotations

from dataclasses import dataclass

import pytest

from jarvis.core.protocols import BrainDelta, BrainMessage, BrainRequest
from viki.integration.brain_tool_gate import VikiBrainProxy, VikiBrainToolGate
from viki.kernel.models import DataClass, Identity, TaskContext, UserMode, Workspace
from viki.kernel.registry import build_default_registry


def context(mode: UserMode) -> TaskContext:
    return TaskContext(
        identity=Identity("viki-agent"),
        workspace=Workspace("ws-1", r"C:\workspace"),
        input_data_class=DataClass.PRIVATE,
        mode=mode,
    )


def request(*tools: dict) -> BrainRequest:
    return BrainRequest(
        messages=(BrainMessage(role="user", content="test"),),
        tools=tuple(tools),
    )


def viki(name: str) -> dict:
    return {
        "name": name,
        "description": f"{name} test",
        "input_schema": {"type": "object"},
    }


def openai_style(name: str) -> dict:
    return {
        "type": "function",
        "function": {"name": name, "parameters": {"type": "object"}},
    }


def test_observe_projection_strips_write_and_non_viki_tools() -> None:
    gate = VikiBrainToolGate(build_default_registry())
    prepared = gate.prepare(
        request(
            viki("browser.open_url"),
            viki("browser.search"),
            viki("application.launch"),
            viki("system.get_status"),
            viki("system.get_storage"),
            viki("filesystem.list_workspace"),
            viki("filesystem.read_file"),
            viki("filesystem.search"),
            viki("filesystem.stat"),
            viki("filesystem.write_file"),
            viki("developer.run_tests"),
            viki("run_shell"),
        ),
        context(UserMode.OBSERVE),
    )
    names = [tool["name"] for tool in prepared.tools]
    assert set(names) == {
        "application.launch", "browser.open_url", "browser.search",
        "system.get_status", "system.get_storage",
        "filesystem.list_workspace", "filesystem.read_file",
        "filesystem.search", "filesystem.stat",
    }
    assert not {"filesystem.write_file", "developer.run_tests", "run_shell"} & set(names)


def test_edit_projection_keeps_only_entitled_viki_tools() -> None:
    gate = VikiBrainToolGate(build_default_registry())
    prepared = gate.prepare(
        request(
            viki("filesystem.read_file"),
            viki("filesystem.write_file"),
            viki("developer.run_tests"),
            openai_style("spawn-worker"),
        ),
        context(UserMode.EDIT_WORKSPACE),
    )
    assert [tool["name"] for tool in prepared.tools] == [
        "filesystem.read_file",
        "filesystem.write_file",
        "developer.run_tests",
    ]


def test_malformed_and_duplicate_tools_fail_closed() -> None:
    gate = VikiBrainToolGate(build_default_registry())
    prepared = gate.prepare(
        request(
            {"description": "no name"},
            {"name": "filesystem.read_file"},
            {"name": "filesystem.read_file"},
            openai_style("run_shell"),
        ),
        context(UserMode.OBSERVE),
    )
    assert len(prepared.tools) == 1
    assert prepared.tools[0]["name"] == "filesystem.read_file"


def test_original_request_is_not_mutated() -> None:
    gate = VikiBrainToolGate(build_default_registry())
    original = request(viki("filesystem.read_file"), viki("run_shell"))
    prepared = gate.prepare(original, context(UserMode.OBSERVE))
    assert len(original.tools) == 2
    assert len(prepared.tools) == 1
    prepared.tools[0]["description"] = "mutated"
    assert original.tools[0]["description"] == "filesystem.read_file test"


@dataclass
class FakeBrain:
    name: str = "fake"
    context_window: int = 100_000
    supports_tools: bool = True
    supports_vision: bool = False

    def __post_init__(self) -> None:
        self.seen_requests: list[BrainRequest] = []

    async def complete(self, req: BrainRequest):
        self.seen_requests.append(req)
        yield BrainDelta(content="ok", finish_reason="stop")

    def estimate_cost(self, req: BrainRequest) -> float:
        self.seen_requests.append(req)
        return float(len(req.tools))


@pytest.mark.asyncio
async def test_brain_proxy_enforces_gate_before_provider_call() -> None:
    brain = FakeBrain()
    proxy = VikiBrainProxy(
        brain,
        gate=VikiBrainToolGate(build_default_registry()),
        context_factory=lambda _: context(UserMode.OBSERVE),
    )
    req = request(viki("system.get_status"), viki("run_shell"))
    deltas = [delta async for delta in proxy.complete(req)]
    assert [delta.content for delta in deltas] == ["ok"]
    assert [tool["name"] for tool in brain.seen_requests[0].tools] == ["system.get_status"]


def test_brain_proxy_estimate_cost_uses_filtered_request() -> None:
    brain = FakeBrain()
    proxy = VikiBrainProxy(
        brain,
        gate=VikiBrainToolGate(build_default_registry()),
        context_factory=lambda _: context(UserMode.EDIT_WORKSPACE),
    )
    req = request(
        viki("filesystem.read_file"),
        viki("developer.run_tests"),
        viki("run_shell"),
    )
    assert proxy.estimate_cost(req) == 2.0
    assert [tool["name"] for tool in brain.seen_requests[0].tools] == [
        "filesystem.read_file",
        "developer.run_tests",
    ]


def test_authorize_call_requires_projected_capability() -> None:
    gate = VikiBrainToolGate(build_default_registry())
    task = context(UserMode.EDIT_WORKSPACE)

    allowed, reason = gate.authorize_call(
        task, "filesystem.read_file", {"path": "a.txt"}
    )
    assert allowed is True
    assert reason == ""

    allowed, reason = gate.authorize_call(task, "run-shell", {})
    assert allowed is False
    assert reason == "capability not entitled for task"


def test_authorize_call_validates_typed_arguments() -> None:
    gate = VikiBrainToolGate(build_default_registry())
    task = context(UserMode.OBSERVE)

    allowed, reason = gate.authorize_call(task, "filesystem.read_file", {})
    assert allowed is False
    assert reason == "invalid capability arguments"
