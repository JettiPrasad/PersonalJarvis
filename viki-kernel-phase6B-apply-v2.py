from __future__ import annotations

from pathlib import Path

ROOT = Path.cwd()
planned: list[tuple[Path, str]] = []


def load(rel: str) -> tuple[Path, str]:
    p = ROOT / rel
    if not p.exists():
        raise SystemExit(f"FILE NOT FOUND: {rel}")
    return p, p.read_text(encoding="utf-8")


def stage(rel: str, text: str) -> None:
    p, old = load(rel)
    if text != old:
        planned.append((p, text))


# 1) VIKI deterministic invocation gate.
p, text = load("viki/integration/brain_tool_gate.py")
if "def authorize_call(" not in text:
    marker = "    def filter_tools(\n"
    if text.count(marker) != 1:
        raise SystemExit(
            "ANCHOR NOT UNIQUE/FOUND in viki/integration/brain_tool_gate.py: "
            "def filter_tools("
        )
    method = '''    def authorize_call(
        self,
        context: TaskContext,
        name: str,
        arguments: Mapping[str, Any],
    ) -> tuple[bool, str]:
        """Deterministic VIKI entitlement + typed-argument pre-execution gate."""
        projected = self.registry.project(context)
        allowed = {item.name.value: item for item in projected}
        if name not in allowed:
            return False, "capability not entitled for task"
        if not isinstance(arguments, Mapping):
            return False, "invalid capability arguments"
        try:
            allowed[name].args_model.model_validate(arguments)
        except Exception:
            return False, "invalid capability arguments"
        return True, ""

'''
    text = text.replace(marker, method + marker, 1)
    stage("viki/integration/brain_tool_gate.py", text)

# 2) Unit tests.
p, text = load("tests/viki/test_brain_tool_gate.py")
if "def test_authorize_call_requires_projected_capability(" not in text:
    tests = '''\n\ndef test_authorize_call_requires_projected_capability() -> None:\n    gate = VikiBrainToolGate(build_default_registry())\n    task = context(UserMode.EDIT_WORKSPACE)\n\n    allowed, reason = gate.authorize_call(\n        task, "filesystem.read_file", {"path": "a.txt"}\n    )\n    assert allowed is True\n    assert reason == ""\n\n    allowed, reason = gate.authorize_call(task, "run-shell", {})\n    assert allowed is False\n    assert reason == "capability not entitled for task"\n\n\ndef test_authorize_call_validates_typed_arguments() -> None:\n    gate = VikiBrainToolGate(build_default_registry())\n    task = context(UserMode.OBSERVE)\n\n    allowed, reason = gate.authorize_call(task, "filesystem.read_file", {})\n    assert allowed is False\n    assert reason == "invalid capability arguments"\n'''
    stage("tests/viki/test_brain_tool_gate.py", text + tests)

# 3) ToolUseLoop — opt-in VIKI seam.
p, text = load("jarvis/brain/tool_use_loop.py")

if "self._viki_brain_gate =" not in text:
    marker = '        self._tool_context = dict(tool_context or {})\n'
    if text.count(marker) != 1:
        raise SystemExit(
            "ANCHOR NOT UNIQUE/FOUND in jarvis/brain/tool_use_loop.py: _tool_context"
        )
    insertion = '''        # Optional VIKI Phase-6B seam. Normal PersonalJarvis turns are unchanged.\n        # Partial configuration fails closed.\n        self._viki_brain_gate = self._tool_context.get("_viki_brain_tool_gate")\n        self._viki_task_context = self._tool_context.get("_viki_task_context")\n        if (self._viki_brain_gate is None) != (self._viki_task_context is None):\n            raise ValueError(\n                "VIKI tool gate requires both _viki_brain_tool_gate and "\n                "_viki_task_context"\n            )\n'''
    text = text.replace(marker, marker + insertion, 1)

if "def _viki_filter_tool_schemas(" not in text:
    marker = "    def _resolve_tool(self, requested: str) -> tuple[Tool | None, str]:\n"
    if text.count(marker) != 1:
        raise SystemExit(
            "ANCHOR NOT UNIQUE/FOUND in jarvis/brain/tool_use_loop.py: _resolve_tool"
        )
    helpers = '''    def _viki_filter_tool_schemas(\n        self, tools_payload: list[dict[str, Any]]\n    ) -> list[dict[str, Any]]:\n        """Project provider-visible tools through VIKI when enabled."""\n        if self._viki_brain_gate is None:\n            return tools_payload\n        try:\n            return list(\n                self._viki_brain_gate.filter_tools(\n                    self._viki_task_context,\n                    tuple(tools_payload),\n                )\n            )\n        except Exception as exc:\n            log.exception("tool_use_loop: VIKI tool projection failed closed")\n            raise RuntimeError("VIKI tool projection failed closed") from exc\n\n    def _viki_authorize_tool_call(\n        self,\n        tool_name: str,\n        tool_args: dict[str, Any],\n    ) -> tuple[bool, str]:\n        """Run the VIKI pre-execution entitlement + typed-args gate."""\n        if self._viki_brain_gate is None:\n            return True, ""\n        try:\n            return self._viki_brain_gate.authorize_call(\n                self._viki_task_context,\n                tool_name,\n                tool_args,\n            )\n        except Exception as exc:\n            log.exception("tool_use_loop: VIKI invocation gate failed closed")\n            return False, f"VIKI invocation gate failure: {type(exc).__name__}"\n\n'''
    text = text.replace(marker, helpers + marker, 1)

old = "        tools_payload = self._tool_schemas()\n"
new = "        tools_payload = self._viki_filter_tool_schemas(self._tool_schemas())\n"
if old in text and new not in text:
    if text.count(old) != 1:
        raise SystemExit("ANCHOR NOT UNIQUE in jarvis/brain/tool_use_loop.py: tools_payload")
    text = text.replace(old, new, 1)

if "viki: {viki_reason}" not in text:
    anchor = '''                else:\n                    # Stamp the turn's resolved output language so deterministic\n                    # tool readbacks (computer_use "On it"/"Done") speak the\n'''
    if text.count(anchor) != 1:
        raise SystemExit(
            "ANCHOR NOT UNIQUE/FOUND in jarvis/brain/tool_use_loop.py: execution else"
        )
    replacement = '''                elif self._viki_brain_gate is not None:\n                    viki_allowed, viki_reason = self._viki_authorize_tool_call(\n                        tool_name, tool_args\n                    )\n                    if not viki_allowed:\n                        log.info(\n                            "tool_use_loop: VIKI gate blocked %s: %s",\n                            tool_name,\n                            viki_reason,\n                        )\n                        await self._publish_guard_denied(\n                            tool_name,\n                            f"viki: {viki_reason}",\n                            tid,\n                        )\n                        tool_result_payload = {\n                            "success": False,\n                            "blocked": True,\n                            "output": None,\n                            "error": "Tool invocation denied by the VIKI policy gate.",\n                        }\n                else:\n                    # Stamp the turn's resolved output language so deterministic\n                    # tool readbacks (computer_use "On it"/"Done") speak the\n'''
    text = text.replace(anchor, replacement, 1)

stage("jarvis/brain/tool_use_loop.py", text)

# 4) Write only after all anchors validate.
for p, new_text in planned:
    p.write_text(new_text, encoding="utf-8")

if planned:
    print("Phase 6B v2 applied:")
    for p, _ in planned:
        print(f"  {p.relative_to(ROOT)}")
else:
    print("Phase 6B v2 already present; nothing changed.")

print("Next: pytest -q tests/viki")
