from __future__ import annotations

from pathlib import Path
import ast

ROOT = Path.cwd()

RUNTIME = '"""Production VIKI bridge for PersonalJarvis Phase 6D.\n\nThe runtime is explicit and opt-in. It exposes VIKI\'s typed capabilities through\nPersonalJarvis\' Tool protocol, while VIKI remains authoritative for entitlement\nand secure execution.\n"""\n\nfrom __future__ import annotations\n\nimport hashlib\nimport os\nfrom pathlib import Path\nfrom typing import Any\n\nfrom jarvis.core.protocols import ExecutionContext, SupervisorToolRequest, ToolResult\n\nfrom viki.integration.brain_tool_gate import VikiBrainToolGate\nfrom viki.integration.personaljarvis_gateway import VikiSupervisorGateway\nfrom viki.kernel.models import DataClass, Identity, TaskContext, UserMode, Workspace\nfrom viki.kernel.policy import PolicyEngine\nfrom viki.kernel.registry import build_default_registry\n\n\n_TRUE = {"1", "true", "yes", "on"}\n\n\nclass VikiToolAdapter:\n    """Structural adapter from a VIKI capability to PersonalJarvis Tool."""\n\n    def __init__(self, descriptor: Any, gateway: VikiSupervisorGateway) -> None:\n        self._gateway = gateway\n        self.name = descriptor.name.value\n        self.description = descriptor.description\n        self.schema = {\n            "name": self.name,\n            "description": self.description,\n            "parameters": descriptor.args_model.model_json_schema(),\n        }\n        self.risk_tier = (\n            "ask" if descriptor.default_decision == "confirm" else "safe"\n        )\n\n    async def execute(\n        self,\n        args: dict[str, Any],\n        ctx: ExecutionContext,\n    ) -> ToolResult:\n        request = SupervisorToolRequest(\n            trace_id=ctx.trace_id,\n            origin="brain",\n            user_utterance=ctx.user_utterance,\n            rationale=str(ctx.config.get("rationale", "")),\n            config_snapshot=dict(ctx.config),\n        )\n        return await self._gateway.execute(self.name, args, request)\n\n\nclass VikiRuntime:\n    """Process-level VIKI policy with a fresh immutable TaskContext per turn."""\n\n    def __init__(\n        self,\n        *,\n        identity: Identity,\n        workspace: Workspace | None,\n        input_data_class: DataClass,\n        mode: UserMode,\n    ) -> None:\n        self.identity = identity\n        self.workspace = workspace\n        self.input_data_class = input_data_class\n        self.mode = mode\n\n        self.registry = build_default_registry()\n        self.policy = PolicyEngine(self.registry)\n        self.brain_gate = VikiBrainToolGate(self.registry)\n        self.gateway = VikiSupervisorGateway(\n            policy=self.policy,\n            registry=self.registry,\n            context_factory=lambda _request: self.task_context(),\n        )\n\n        self._tools = {\n            name.value: VikiToolAdapter(self.registry.get(name), self.gateway)\n            for name in self.registry.names()\n        }\n\n    @classmethod\n    def from_environment(cls) -> VikiRuntime | None:\n        enabled = os.environ.get("JARVIS_VIKI_ENABLED", "").strip().lower()\n        if enabled not in _TRUE:\n            return None\n\n        mode_value = os.environ.get(\n            "JARVIS_VIKI_MODE", UserMode.OBSERVE.value\n        )\n        try:\n            mode = UserMode(mode_value)\n        except ValueError as exc:\n            raise RuntimeError(\n                f"Invalid JARVIS_VIKI_MODE={mode_value!r}; "\n                f"expected {\', \'.join(item.value for item in UserMode)}"\n            ) from exc\n\n        # Phase 6D intentionally enables observe mode only. The current\n        # PersonalJarvis SupervisorToolGateway contract does not carry the\n        # VIKI confirmation_id, so edit/communicate are not activated here.\n        if mode is not UserMode.OBSERVE:\n            raise RuntimeError(\n                "VIKI Phase 6D only enables observe mode; "\n                "edit/communicate require the confirmation bridge."\n            )\n\n        data_value = os.environ.get(\n            "JARVIS_VIKI_DATA_CLASS", DataClass.PRIVATE.value\n        )\n        try:\n            data_class = DataClass(data_value)\n        except ValueError as exc:\n            raise RuntimeError(\n                f"Invalid JARVIS_VIKI_DATA_CLASS={data_value!r}"\n            ) from exc\n\n        identity_id = os.environ.get(\n            "JARVIS_VIKI_IDENTITY", "viki-agent"\n        ).strip()\n        if not identity_id:\n            raise RuntimeError("JARVIS_VIKI_IDENTITY cannot be empty")\n\n        workspace: Workspace | None = None\n        root_value = os.environ.get("JARVIS_VIKI_WORKSPACE", "").strip()\n        if root_value:\n            root = Path(root_value).expanduser().resolve(strict=True)\n            if not root.is_dir():\n                raise RuntimeError(\n                    f"JARVIS_VIKI_WORKSPACE is not a directory: {root}"\n                )\n            workspace_id = hashlib.sha256(\n                os.path.normcase(str(root)).encode("utf-8")\n            ).hexdigest()[:24]\n            workspace = Workspace(workspace_id, str(root))\n\n        return cls(\n            identity=Identity(identity_id),\n            workspace=workspace,\n            input_data_class=data_class,\n            mode=mode,\n        )\n\n    def task_context(self) -> TaskContext:\n        """Create a fresh immutable TaskContext for the current dispatch."""\n        return TaskContext(\n            identity=self.identity,\n            workspace=self.workspace,\n            input_data_class=self.input_data_class,\n            mode=self.mode,\n        )\n\n    def tools(self) -> dict[str, VikiToolAdapter]:\n        return dict(self._tools)\n\n\ndef attach_viki_runtime(manager: Any) -> VikiRuntime | None:\n    """Attach VIKI to a BrainManager only when explicitly enabled."""\n    runtime = VikiRuntime.from_environment()\n    manager._viki_runtime = runtime  # noqa: SLF001\n    return runtime\n\n\n__all__ = ["VikiRuntime", "VikiToolAdapter", "attach_viki_runtime"]\n'
TESTS = 'from __future__ import annotations\n\nfrom pathlib import Path\n\nimport pytest\n\nfrom viki.integration.runtime import VikiRuntime, VikiToolAdapter\nfrom viki.kernel.models import DataClass, UserMode\n\n\ndef test_viki_runtime_disabled_by_default(monkeypatch) -> None:\n    monkeypatch.delenv("JARVIS_VIKI_ENABLED", raising=False)\n    assert VikiRuntime.from_environment() is None\n\n\ndef test_viki_runtime_builds_observe_context_and_protocol_tools(\n    monkeypatch, tmp_path\n) -> None:\n    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")\n    monkeypatch.setenv("JARVIS_VIKI_MODE", UserMode.OBSERVE.value)\n    monkeypatch.setenv("JARVIS_VIKI_DATA_CLASS", DataClass.PRIVATE.value)\n    monkeypatch.setenv("JARVIS_VIKI_WORKSPACE", str(tmp_path))\n\n    runtime = VikiRuntime.from_environment()\n    assert runtime is not None\n\n    ctx1 = runtime.task_context()\n    ctx2 = runtime.task_context()\n    assert ctx1 == ctx2\n    assert ctx1.mode is UserMode.OBSERVE\n    assert ctx1.workspace is not None\n\n    names = runtime.brain_gate.allowed_names(ctx1)\n    assert names == frozenset(\n        {\n            "system.get_status",\n            "filesystem.list_workspace",\n            "filesystem.read_file",\n            "developer.run_tests",\n        }\n    )\n\n    tools = runtime.tools()\n    assert all(isinstance(tool, VikiToolAdapter) for tool in tools.values())\n\n\ndef test_viki_runtime_without_workspace_exposes_status_only(\n    monkeypatch,\n) -> None:\n    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")\n    monkeypatch.setenv("JARVIS_VIKI_MODE", UserMode.OBSERVE.value)\n    monkeypatch.delenv("JARVIS_VIKI_WORKSPACE", raising=False)\n\n    runtime = VikiRuntime.from_environment()\n    assert runtime is not None\n    assert runtime.brain_gate.allowed_names(runtime.task_context()) == frozenset(\n        {"system.get_status"}\n    )\n\n\ndef test_viki_runtime_rejects_edit_until_confirmation_bridge(\n    monkeypatch,\n) -> None:\n    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")\n    monkeypatch.setenv("JARVIS_VIKI_MODE", UserMode.EDIT_WORKSPACE.value)\n\n    with pytest.raises(RuntimeError, match="confirmation bridge"):\n        VikiRuntime.from_environment()\n\n\ndef test_manager_has_phase6d_runtime_and_turn_context_wiring() -> None:\n    source = Path("jarvis/brain/manager.py").read_text(encoding="utf-8")\n    assert "attach_viki_runtime(self)" in source\n    assert \'viki_runtime = getattr(self, "_viki_runtime", None)\' in source\n    assert "viki_task_context=(" in source\n'


def read(rel: str) -> str:
    path = ROOT / rel
    if not path.exists():
        raise SystemExit(f"FILE NOT FOUND: {rel}")
    # Accept an existing UTF-8 BOM in repository source, but never propagate it
    # into generated Python. ast.parse() treats U+FEFF at column 0 as an invalid
    # non-printable character rather than as an encoding marker.
    return path.read_text(encoding="utf-8-sig")


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"ANCHOR NOT UNIQUE/FOUND: {label} (count={count})")
    return text.replace(old, new, 1)


def validate_python(source: str, label: str) -> None:
    if source.startswith("\ufeff"):
        raise SystemExit(f"GENERATED PYTHON INVALID: {label}: leading UTF-8 BOM leaked into source")
    try:
        ast.parse(source, filename=label)
    except SyntaxError as exc:
        raise SystemExit(f"GENERATED PYTHON INVALID: {label}: {exc}") from exc


# Hard prerequisite: 6B + 6C already exist.
dispatcher = read("jarvis/brain/dispatcher.py")
loop = read("jarvis/brain/tool_use_loop.py")
if 'viki_task_context: "TaskContext | None"' not in dispatcher:
    raise SystemExit("PREREQUISITE MISSING: Phase 6C dispatcher contract")
if "_viki_brain_gate" not in loop:
    raise SystemExit("PREREQUISITE MISSING: Phase 6B tool-loop gate")

manager = read("jarvis/brain/manager.py")

# Initialize VIKI lazily and only when explicitly enabled.
if "attach_viki_runtime(self)" not in manager:
    manager = replace_once(
        manager,
        "        self._tool_executor = tool_executor\n",
        (
            "        self._tool_executor = tool_executor\n"
            "\n"
            "        # Phase 6D: opt-in production VIKI runtime. Keep the VIKI import\n"
            "        # off the normal boot path and fail closed when explicitly enabled.\n"
            "        self._viki_runtime = None\n"
            "        from os import environ as _viki_environ\n"
            "        if _viki_environ.get(\"JARVIS_VIKI_ENABLED\", \"\").strip().lower() in {\n"
            "            \"1\", \"true\", \"yes\", \"on\"\n"
            "        }:\n"
            "            from viki.integration.runtime import attach_viki_runtime\n"
            "            attach_viki_runtime(self)\n"
        ),
        "BrainManager VIKI lazy initialization",
    )

# Only the dispatcher surface changes; BrainManager's internal self._tools remains intact.
if 'viki_runtime = getattr(self, "_viki_runtime", None)' not in manager:
    manager = replace_once(
        manager,
        (
            "        tools = tools_override if tools_override is not None else self._tools\n"
            "        system_prompt = self._build_system_prompt()\n"
        ),
        (
            "        tools = tools_override if tools_override is not None else self._tools\n"
            "\n"
            "        # Phase 6D: VIKI mode gets a dedicated typed capability surface.\n"
            "        # The normal BrainManager registry remains intact for internal\n"
            "        # deterministic helpers; only LLM-visible dispatch tools change.\n"
            "        viki_runtime = getattr(self, \"_viki_runtime\", None)\n"
            "        if viki_runtime is not None:\n"
            "            tools = viki_runtime.tools()\n"
            "            tool_context = dict(tool_context or {})\n"
            "            tool_context[\"_viki_brain_tool_gate\"] = viki_runtime.brain_gate\n"
            "\n"
            "        system_prompt = self._build_system_prompt()\n"
        ),
        "BrainManager VIKI dispatcher surface",
    )

# Main conversational turn: unique full dispatch anchor, not the absent voice_confirm line.
if "viki_task_context=(" not in manager:
    main_anchor = (
        "                agg = await disp.dispatch(\n"
        "                    user_text,\n"
        "                    images=images,\n"
        "                    history=history,\n"
        "                    trace_id=trace_id,\n"
        "                    intent_level=decision.level,\n"
        "                    evidence_required_tool=self._evidence_required_tool,\n"
        "                    text_consumer=_attempt_consumer,\n"
        "                    ack_emitter=_tool_ack_emitter,\n"
        "                    on_progress=on_progress,\n"
    )
    if manager.count(main_anchor) != 1:
        raise SystemExit(
            "ANCHOR NOT UNIQUE/FOUND: main generate_stream dispatch "
            f"(count={manager.count(main_anchor)})"
        )

    manager = manager.replace(
        main_anchor,
        main_anchor
        + (
            "                    viki_task_context=(\n"
            "                        self._viki_runtime.task_context()\n"
            "                        if getattr(self, \"_viki_runtime\", None) is not None\n"
            "                        else None\n"
            "                    ),\n"
        ),
        1,
    )

    scheduled_anchor = (
        "                    prompt, history=[], intent_level=intent, trace_id=trace_id,\n"
        "                    turn_context=_scheduled_turn_context(turn_context, tools),\n"
    )
    if manager.count(scheduled_anchor) != 1:
        raise SystemExit(
            "ANCHOR NOT UNIQUE/FOUND: scheduled dispatch "
            f"(count={manager.count(scheduled_anchor)})"
        )

    manager = manager.replace(
        scheduled_anchor,
        scheduled_anchor
        + (
            "                    viki_task_context=(\n"
            "                        self._viki_runtime.task_context()\n"
            "                        if getattr(self, \"_viki_runtime\", None) is not None\n"
            "                        else None\n"
            "                    ),\n"
        ),
        1,
    )

validate_python(RUNTIME, "viki/integration/runtime.py")
validate_python(TESTS, "tests/viki/test_phase6d_runtime.py")
validate_python(manager, "jarvis/brain/manager.py")

writes = [
    (
        ROOT / "viki" / "integration" / "runtime.py",
        RUNTIME,
    ),
    (
        ROOT / "jarvis" / "brain" / "manager.py",
        manager,
    ),
    (
        ROOT / "tests" / "viki" / "test_phase6d_runtime.py",
        TESTS,
    ),
]

# All validation is complete before any repository file is replaced.
for path, content in writes:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".viki6d.tmp")
    temp.write_text(content, encoding="utf-8")
    temp.replace(path)

print("Phase 6D v2 applied successfully.")
for path, _ in writes:
    print("  " + str(path.relative_to(ROOT)))
print("Run: pytest -q tests/viki")
print("Optional activation:")
print('$env:JARVIS_VIKI_ENABLED="1"')
print('$env:JARVIS_VIKI_MODE="observe"')
print('$env:JARVIS_VIKI_DATA_CLASS="private"')
print('$env:JARVIS_VIKI_IDENTITY="viki-agent"')
print('$env:JARVIS_VIKI_WORKSPACE="C:\\Users\\LOCAL_TEST\\PersonalJarvis"')
