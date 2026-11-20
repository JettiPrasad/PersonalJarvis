from __future__ import annotations

from pathlib import Path

ROOT = Path.cwd()


def plan_edit(path: str, replacements: list[tuple[str, str, str]]) -> tuple[Path, bytes] | None:
    p = ROOT / path
    raw = p.read_bytes()
    text = raw.decode('utf-8')
    changed = False
    for name, old, new in replacements:
        if new in text:
            continue
        if old not in text:
            raise SystemExit(f"ANCHOR NOT FOUND in {path}: {name}")
        if text.count(old) != 1:
            raise SystemExit(f"AMBIGUOUS ANCHOR in {path}: {name} ({text.count(old)} matches)")
        text = text.replace(old, new, 1)
        changed = True
    if not changed:
        return None
    return p, text.encode('utf-8')

# 1) Deterministic VIKI invocation gate.
brain_gate_old = '''    def allowed_names(self, context: TaskContext) -> frozenset[str]:\n        return frozenset(item.name.value for item in self.registry.project(context))\n\n    def filter_tools(\n'''
brain_gate_new = '''    def allowed_names(self, context: TaskContext) -> frozenset[str]:\n        return frozenset(item.name.value for item in self.registry.project(context))\n\n    def authorize_call(\n        self,\n        context: TaskContext,\n        name: str,\n        arguments: Mapping[str, Any],\n    ) -> tuple[bool, str]:\n        """Apply the deterministic VIKI pre-execution gate.\n\n        This is intentionally narrower than final authorization. It checks the\n        task-scoped entitlement projection and validates the capability's typed\n        argument model before a PersonalJarvis executor is allowed to see the\n        call. Confirmation, object binding, and final execution verification\n        remain responsibilities of the VIKI execution gateway/kernel.\n        """\n        if name not in self.allowed_names(context):\n            return False, "capability not entitled for task"\n        if not isinstance(arguments, Mapping):\n            return False, "invalid capability arguments"\n        try:\n            descriptor = next(\n                item\n                for item in self.registry.project(context)\n                if item.name.value == name\n            )\n            descriptor.args_model.model_validate(arguments)\n        except Exception:\n            return False, "invalid capability arguments"\n        return True, ""\n\n    def filter_tools(\n'''

planned: list[tuple[Path, bytes]] = []
item = plan_edit('viki/integration/brain_tool_gate.py', [('authorize_call', brain_gate_old, brain_gate_new)])
if item is not None:
    planned.append(item)

# 2) Unit tests for the invocation gate.
tests_old = '''def test_edit_projection_keeps_only_entitled_viki_tools() -> None:\n    gate = VikiBrainToolGate(build_default_registry())\n    prepared = gate.prepare(\n        request(\n            viki("filesystem.read_file"),\n            viki("filesystem.write_file"),\n            viki("developer.run_tests"),\n            openai_style("spawn-worker"),\n        ),\n        context(UserMode.EDIT_WORKSPACE),\n    )\n    assert [tool["name"] for tool in prepared.tools] == [\n        "filesystem.read_file",\n        "filesystem.write_file",\n        "developer.run_tests",\n    ]\n\n\n'''
tests_new = tests_old + '''def test_authorize_call_requires_projected_capability() -> None:\n    gate = VikiBrainToolGate(build_default_registry())\n    task = context(UserMode.EDIT_WORKSPACE)\n\n    allowed, reason = gate.authorize_call(\n        task, "filesystem.read_file", {"path": "a.txt"}\n    )\n    assert allowed is True\n    assert reason == ""\n\n    allowed, reason = gate.authorize_call(task, "run-shell", {})\n    assert allowed is False\n    assert reason == "capability not entitled for task"\n\n\ndef test_authorize_call_validates_typed_arguments() -> None:\n    gate = VikiBrainToolGate(build_default_registry())\n    task = context(UserMode.OBSERVE)\n\n    allowed, reason = gate.authorize_call(task, "filesystem.read_file", {})\n    assert allowed is False\n    assert reason == "invalid capability arguments"\n\n\n'''
item = plan_edit('tests/viki/test_brain_tool_gate.py', [('authorize tests', tests_old, tests_new)])
if item is not None:
    planned.append(item)

# 3) ToolUseLoop opt-in VIKI seam.
loop_repls: list[tuple[str, str, str]] = []
loop_repls.append((
    'loop init seam',
    '''        self._tool_context = dict(tool_context or {})\n''',
    '''        self._tool_context = dict(tool_context or {})\n        # Optional VIKI Phase-6B seam. Normal PersonalJarvis turns are\n        # unchanged. When both private keys are supplied, the VIKI gate becomes\n        # authoritative for the model-visible tool surface and for the\n        # pre-execution capability check below. A partial configuration fails\n        # closed rather than silently running an incomplete VIKI boundary.\n        self._viki_brain_gate = self._tool_context.get("_viki_brain_tool_gate")\n        self._viki_task_context = self._tool_context.get("_viki_task_context")\n        if (self._viki_brain_gate is None) != (self._viki_task_context is None):\n            raise ValueError(\n                "VIKI tool gate requires both _viki_brain_tool_gate and "\n                "_viki_task_context"\n            )\n'''))
loop_repls.append((
    'loop helpers',
    '''        self._last_phase: tuple[str, str] | None = None\n\n    def _resolve_tool(self, requested: str) -> tuple[Tool | None, str]:\n''',
    '''        self._last_phase: tuple[str, str] | None = None\n\n    def _viki_filter_tool_schemas(\n        self, tools_payload: list[dict[str, Any]]\n    ) -> list[dict[str, Any]]:\n        """Project the provider-visible tool surface through VIKI when enabled."""\n        if self._viki_brain_gate is None:\n            return tools_payload\n        try:\n            return list(\n                self._viki_brain_gate.filter_tools(\n                    self._viki_task_context,\n                    tuple(tools_payload),\n                )\n            )\n        except Exception as exc:\n            log.exception("tool_use_loop: VIKI tool projection failed closed")\n            raise RuntimeError("VIKI tool projection failed closed") from exc\n\n    def _viki_authorize_tool_call(\n        self,\n        tool_name: str,\n        tool_args: dict[str, Any],\n    ) -> tuple[bool, str]:\n        """Run the VIKI pre-execution entitlement + typed-args gate."""\n        if self._viki_brain_gate is None:\n            return True, ""\n        try:\n            return self._viki_brain_gate.authorize_call(\n                self._viki_task_context,\n                tool_name,\n                tool_args,\n            )\n        except Exception as exc:\n            log.exception("tool_use_loop: VIKI invocation gate failed closed")\n            return False, f"VIKI invocation gate failure: {type(exc).__name__}"\n\n    def _resolve_tool(self, requested: str) -> tuple[Tool | None, str]:\n'''))
loop_repls.append((
    'tool request projection',
    '''        tools_payload = self._tool_schemas()\n''',
    '''        tools_payload = self._viki_filter_tool_schemas(self._tool_schemas())\n'''))
loop_repls.append((
    'execution gate branch',
    '''                    }\n                else:\n                    # Stamp the turn's resolved output language so deterministic\n                    # tool readbacks (computer_use "On it"/"Done") speak the\n''',
    '''                    }\n                elif (\n                    self._viki_brain_gate is not None\n                    and not (\n                        viki_decision := self._viki_authorize_tool_call(\n                            tool_name, tool_args\n                        )\n                    )[0]\n                ):\n                    viki_allowed, viki_reason = viki_decision\n                    if not viki_allowed:\n                        log.info(\n                            "tool_use_loop: VIKI gate blocked %s: %s",\n                            tool_name,\n                            viki_reason,\n                        )\n                        await self._publish_guard_denied(\n                            tool_name,\n                            f"viki: {viki_reason}",\n                            tid,\n                        )\n                        tool_result_payload = {\n                            "success": False,\n                            "blocked": True,\n                            "output": None,\n                            "error": "Tool invocation denied by the VIKI policy gate.",\n                        }\n                else:\n                    # Stamp the turn's resolved output language so deterministic\n                    # tool readbacks (computer_use "On it"/"Done") speak the\n'''))
item = plan_edit('jarvis/brain/tool_use_loop.py', loop_repls)
if item is not None:
    planned.append(item)

for path, data in planned:
    path.write_bytes(data)

if planned:
    print('Phase 6B changes applied atomically to:')
    for path, _ in planned:
        print(f'  {path.relative_to(ROOT)}')
else:
    print('Phase 6B changes already present; nothing changed.')
print('Next: pytest -q tests/viki')
