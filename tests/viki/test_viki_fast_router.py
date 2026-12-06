from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from jarvis.agent_chat.runner_brain import build_override, run_brain_turn
from jarvis.agent_chat.store import AgentChatSession
from jarvis.agent_chat.viki_fast_router import route_obvious_request
from jarvis.brain.manager import BrainManager
from jarvis.core.bus import EventBus
from jarvis.core.config import BrainProviderConfig, JarvisConfig
from jarvis.core.protocols import ToolResult
from viki.integration.brain_tool_gate import VikiBrainToolGate
from viki.kernel.models import (
    CapabilityName,
    DataClass,
    Identity,
    OpenUrlArgs,
    TaskContext,
    UserMode,
    Workspace,
)
from viki.kernel.registry import build_default_registry


@pytest.mark.parametrize(
    ("text", "capability", "arguments"),
    [
        ("Open YouTube", "browser.open_url", {"url": "https://youtube.com"}),
        ("Open YouTube.com", "browser.open_url", {"url": "https://youtube.com"}),
        (
            "Open https://example.com/CaseSensitive",
            "browser.open_url",
            {"url": "https://example.com/CaseSensitive"},
        ),
        ("Open Chrome", "application.launch", {"app_id": "chrome"}),
        ("Open VS Code", "application.launch", {"app_id": "vscode"}),
        ("Check my storage", "system.get_storage", {}),
        ("Show Git status", "developer.git_status", {}),
        ("List my workspace", "filesystem.list_workspace", {"path": ""}),
        ("Check system status", "system.get_status", {}),
    ],
)
def test_routes_only_supported_obvious_requests(text, capability, arguments) -> None:
    route = route_obvious_request(text)

    assert route is not None
    assert route.capability == capability
    assert route.arguments == arguments


@pytest.mark.parametrize(
    "text",
    [
        "Open Windows Settings",
        "List my tasks",
        "Open something useful",
        "Could you investigate why YouTube is slow?",
        "Delete this file",
        "",
    ],
)
def test_unsupported_or_ambiguous_requests_stay_on_model_path(text) -> None:
    assert route_obvious_request(text) is None


@pytest.mark.asyncio
async def test_deterministic_viki_route_uses_gate_and_adapter_without_generation(
    monkeypatch,
) -> None:
    calls = []
    events = []

    class Gate:
        def authorize_call(self, context, capability, arguments):
            calls.append(("authorize", capability, arguments))
            return True, ""

    class Tool:
        async def execute(self, arguments, context):
            calls.append(("execute", arguments, context.config["approval_surface"]))
            return ToolResult(success=True, output="opened")

    class Runtime:
        brain_gate = Gate()

        def task_context(self):
            return object()

        def tools(self):
            return {"browser.open_url": Tool()}

        class registry:
            @staticmethod
            def get(name):
                assert name is CapabilityName.BROWSER_OPEN_URL
                return SimpleNamespace(
                    args_model=OpenUrlArgs,
                    success_response=lambda args, output: "Opened YouTube."
                )

    class Brain:
        _viki_runtime = Runtime()

        async def generate(self, *_args, **_kwargs):
            raise AssertionError("deterministic route must not invoke the model")

    async def emit(event):
        events.append(event)

    handle = SimpleNamespace(
        turn_id="turn-test",
        trace_id=uuid4(),
        session=SimpleNamespace(
            session_id="session-test",
            provider="ollama",
            model="qwen3:8b",
            effort="medium",
            cwd=".",
            surface="jarvis",
        ),
        emit=emit,
        bus=None,
        stance="ask",
        history=[],
        cancel=asyncio.Event(),
        tools_disabled=False,
        gateway_only=False,
        goal_turn=False,
        request_approval=None,
    )
    monkeypatch.setattr("jarvis.agent_chat.runner_brain.brain_manager", lambda: Brain())

    await run_brain_turn(
        handle,
        "Open YouTube",
        bridge=None,
        always_allowed=set(),
        thinking_enabled=False,
    )

    assert calls[0] == (
        "authorize",
        "browser.open_url",
        {"url": "https://youtube.com"},
    )
    assert calls[1][0] == "execute"
    assistant_text = [
        (event["kind"], event["payload"].get("text"))
        for event in events
        if event["kind"] == "assistant_text"
    ]
    assert assistant_text == [
        ("assistant_text", "Opened YouTube.")
    ]
    finished = next(event["payload"] for event in events if event["kind"] == "turn_finished")
    assert finished["route"] == "deterministic"
    assert finished["generation_count"] == 0


def test_viki_brain_fast_and_deep_model_roles_are_separate() -> None:
    config = JarvisConfig()
    config.brain.providers["ollama"] = BrainProviderConfig(
        model="qwen3:8b",
        fast_model="qwen3:1.7b",
        deep_model="qwen3:8b",
    )
    manager = BrainManager(config=config, bus=EventBus(), tools={})

    assert manager._fast_model("ollama") == "qwen3:1.7b"
    assert manager._deep_model("ollama") == "qwen3:8b"


def test_thinking_choice_selects_fast_or_deep_viki_role() -> None:
    session = AgentChatSession(
        session_id="session-test",
        title="",
        provider="ollama",
        model="qwen3:8b",
        effort="medium",
        cwd=".",
        permission_mode="ask",
        vendor_session=None,
        created_ms=0,
        updated_ms=0,
        message_count=0,
        preview="",
        surface="jarvis",
    )
    brain = SimpleNamespace(
        _viki_runtime=object(),
        _fast_model=lambda provider: "qwen3:1.7b",
        _deep_model=lambda provider: "qwen3:8b",
    )

    fast = build_override(
        session,
        brain,
        stance="ask",
        cwd=Path("."),
        ref="approval-test",
        kit_tools={},
        thinking_enabled=False,
    )
    deep = build_override(
        session,
        brain,
        stance="ask",
        cwd=Path("."),
        ref="approval-test",
        kit_tools={},
        thinking_enabled=True,
    )

    assert fast.model == "qwen3:1.7b"
    assert deep.model == "qwen3:8b"


def test_viki_tool_projection_narrows_obvious_task_but_keeps_entitlement_gate() -> None:
    registry = build_default_registry()
    gate = VikiBrainToolGate(registry)
    context = TaskContext(
        identity=Identity("projection-test"),
        workspace=Workspace("workspace-test", "."),
        input_data_class=DataClass.PRIVATE,
        mode=UserMode.EDIT_WORKSPACE,
    )
    declarations = tuple({"name": name.value} for name in registry.names())

    browser_tools = gate.filter_tools(
        context, declarations, user_utterance="Open YouTube"
    )
    denied_context = TaskContext(
        identity=context.identity,
        workspace=None,
        input_data_class=context.input_data_class,
        mode=context.mode,
    )
    denied_browser_tools = gate.filter_tools(
        denied_context, declarations, user_utterance="Open YouTube"
    )
    complex_tools = gate.filter_tools(
        context, declarations, user_utterance="Analyze why browser navigation fails"
    )

    # Model-visible tools are static per context (prefix-cache stable): the
    # utterance must not change the list or its order.
    assert [t["name"] for t in browser_tools] == [t["name"] for t in complex_tools]
    assert len(browser_tools) == len(registry.project(context))
    # Entitlement still applies: no workspace means no workspace-scoped tools.
    assert len(denied_browser_tools) == len(registry.project(denied_context))
    assert len(denied_browser_tools) < len(browser_tools)
    assert len(complex_tools) == len(registry.project(context))
