#!/usr/bin/env python3
"""
Phase 6D-CLOSE / Step 7B
Refined PersonalJarvis execution-path audit for VIKI enforcement.

Run from the PersonalJarvis repository root:

    python phase6D-execution-path-audit-v2.py

Optional:

    python phase6D-execution-path-audit-v2.py --repo .
    python phase6D-execution-path-audit-v2.py --out phase6D-execution-path-audit-v2.txt

This is an audit aid, not proof of security. Every HIGH-SIGNAL path still
requires source-level classification against the live VIKI execution path.
"""

from __future__ import annotations

import argparse
import ast
import re
from dataclasses import dataclass
from pathlib import Path


SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules",
}

FALSE_POSITIVE_RECEIVER_WORDS = {
    "conn", "connection", "cursor", "db", "database", "sqlite",
    "client", "sessionmaker", "response", "request", "stream",
    "queue", "lock", "event", "future", "task", "file", "path",
    "parser", "serializer", "writer", "reader",
}

HIGH_SIGNAL_NAMES = {
    "_executor", "executor", "tool_executor", "tool_obj", "tool",
    "gateway", "scope",
}

VIKI_MARKERS = (
    "viki",
    "viki_task_context",
    "VikiBrainToolGate",
    "VikiToolAdapter",
    "JARVIS_VIKI_ENABLED",
)


@dataclass
class Hit:
    file: Path
    line: int
    kind: str
    receiver: str
    call_text: str
    scope: str
    decorators: tuple[str, ...]
    nearby_viki: bool
    heuristic: str


def line_no(source: str, node: ast.AST) -> int:
    return getattr(node, "lineno", 0) or 0


def source_segment(source: str, node: ast.AST) -> str:
    try:
        return ast.get_source_segment(source, node) or ""
    except Exception:
        return ""


def receiver_name(call: ast.Call, attr: ast.Attribute) -> str:
    value = attr.value
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute):
        return ast.unparse(value)
    return ast.unparse(value)


def classify_receiver(receiver: str, call_text: str) -> str:
    low = receiver.lower()

    if receiver in {"_executor", "executor", "tool_executor"}:
        return "HIGH-SIGNAL: executor/gateway path; inspect entry point and VIKI context"

    if receiver in {"tool_obj", "tool"}:
        return "HIGH-SIGNAL: direct Tool.execute path; inspect for ToolExecutor bypass"

    if receiver == "scope":
        return "HIGH-SIGNAL: scoped gateway/tool path; inspect implementation"

    if any(word in low for word in FALSE_POSITIVE_RECEIVER_WORDS):
        return "LIKELY NON-TOOL .execute FALSE POSITIVE"

    if "execute_confirmed" in call_text:
        return "HIGH-SIGNAL: confirmation/action path; inspect VIKI binding"

    if "tool" in low or "exec" in low or "gateway" in low:
        return "POSSIBLE TOOL PATH; inspect"

    return "UNCLASSIFIED .execute; inspect"


def collect_scope(tree: ast.AST, target_line: int) -> tuple[str, tuple[str, ...]]:
    best = "<module>"
    best_start = -1
    decorators: tuple[str, ...] = ()

    class Visitor(ast.NodeVisitor):
        def __init__(self):
            self.stack: list[tuple[str, int, tuple[str, ...]]] = []

        def visit_FunctionDef(self, node):
            decs = tuple(source_segment(CURRENT_SOURCE, d).strip() for d in node.decorator_list)
            start = line_no(CURRENT_SOURCE, node)
            end = getattr(node, "end_lineno", start) or start
            if start <= target_line <= end:
                self.stack.append((node.name, start, decs))
            self.generic_visit(node)
            if self.stack and self.stack[-1][0] == node.name:
                self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

    CURRENT_SOURCE = globals().get("_CURRENT_SOURCE", "")
    visitor = Visitor()
    # Simpler and deterministic: walk all defs and choose smallest containing span.
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = line_no(CURRENT_SOURCE, node)
            end = getattr(node, "end_lineno", start) or start
            if start <= target_line <= end:
                span = end - start
                if best_start == -1 or span < best_start:
                    best = node.name
                    best_start = span
                    decorators = tuple(
                        source_segment(CURRENT_SOURCE, d).strip()
                        for d in node.decorator_list
                    )

    return best, decorators


def nearby_viki(source_lines: list[str], line: int, radius: int = 30) -> bool:
    lo = max(0, line - 1 - radius)
    hi = min(len(source_lines), line - 1 + radius + 1)
    chunk = "\n".join(source_lines[lo:hi]).lower()
    return any(marker.lower() in chunk for marker in VIKI_MARKERS)


def module_paths(repo: Path):
    for p in repo.rglob("*.py"):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        yield p


def audit_file(path: Path, repo: Path) -> list[Hit]:
    try:
        source = path.read_text(encoding="utf-8-sig", errors="replace")
    except Exception:
        return []

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return []

    global _CURRENT_SOURCE
    _CURRENT_SOURCE = source

    lines = source.splitlines()
    hits: list[Hit] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute):
            continue

        attr = node.func
        if attr.attr not in {"execute", "execute_confirmed"}:
            continue

        recv = receiver_name(node, attr)
        call = source_segment(source, node).replace("\n", " ").strip()
        scope, decs = collect_scope(tree, line_no("", node))
        # collect_scope needs current source.
        scope, decs = collect_scope(tree, getattr(node, "lineno", 0) or 0)

        heuristic = classify_receiver(recv, call)
        hits.append(
            Hit(
                file=path.relative_to(repo),
                line=getattr(node, "lineno", 0) or 0,
                kind=attr.attr,
                receiver=recv,
                call_text=call[:240],
                scope=scope,
                decorators=decs,
                nearby_viki=nearby_viki(lines, getattr(node, "lineno", 0) or 0),
                heuristic=heuristic,
            )
        )

    # Constructor sites matter because an independently-created ToolExecutor
    # may establish a second execution path.
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if isinstance(fn, ast.Name) and fn.id == "ToolExecutor":
            scope, decs = collect_scope(tree, getattr(node, "lineno", 0) or 0)
            hits.append(
                Hit(
                    file=path.relative_to(repo),
                    line=getattr(node, "lineno", 0) or 0,
                    kind="ToolExecutor()",
                    receiver="ToolExecutor",
                    call_text=source_segment(source, node).replace("\n", " ").strip()[:240],
                    scope=scope,
                    decorators=decs,
                    nearby_viki=nearby_viki(lines, getattr(node, "lineno", 0) or 0),
                    heuristic="HIGH-SIGNAL: creates ToolExecutor; determine whether all calls are VIKI-covered",
                )
            )

    return hits


def direct_tool_execute_regex(repo: Path) -> list[Hit]:
    """
    Catch direct `tool_obj.execute(...)` / `tool.execute(...)` forms even where
    AST parsing is unavailable because a file is partially generated.
    """
    rx = re.compile(r"\b(tool_obj|tool)\.execute(?:_confirmed)?\s*\(")
    out: list[Hit] = []

    for p in module_paths(repo):
        try:
            lines = p.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except Exception:
            continue
        for i, line in enumerate(lines, 1):
            if not rx.search(line):
                continue
            out.append(
                Hit(
                    file=p.relative_to(repo),
                    line=i,
                    kind="direct Tool.execute* regex",
                    receiver=rx.search(line).group(1),
                    call_text=line.strip()[:240],
                    scope="<regex-only>",
                    decorators=(),
                    nearby_viki=nearby_viki(lines, i),
                    heuristic="HIGH-SIGNAL: direct Tool.execute path; inspect for ToolExecutor bypass",
                )
            )
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".", help="PersonalJarvis repository root")
    ap.add_argument("--out", default="phase6D-execution-path-audit-v2.txt")
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    out = Path(args.out).resolve()

    if not (repo / "jarvis").is_dir():
        raise SystemExit(f"ERROR: {repo} does not look like the PersonalJarvis repository (missing jarvis/)")

    hits: list[Hit] = []
    for p in module_paths(repo):
        hits.extend(audit_file(p, repo))
    hits.extend(direct_tool_execute_regex(repo))

    # De-duplicate exact file/line/kind entries.
    dedup = {}
    for h in hits:
        key = (str(h.file), h.line, h.kind, h.receiver)
        dedup[key] = h
    hits = sorted(dedup.values(), key=lambda h: (str(h.file), h.line, h.kind))

    high = [
        h for h in hits
        if "HIGH-SIGNAL" in h.heuristic or "POSSIBLE TOOL PATH" in h.heuristic
    ]
    viki_near = [h for h in hits if h.nearby_viki]

    lines: list[str] = []
    lines.append("PHASE 6D-CLOSE / STEP 7B — EXECUTION PATH AUDIT V2")
    lines.append("=" * 78)
    lines.append(f"Repository: {repo}")
    lines.append(f"Total execution-like hits: {len(hits)}")
    lines.append(f"High-signal / possible tool hits: {len(high)}")
    lines.append(f"Hits with VIKI markers nearby: {len(viki_near)}")
    lines.append("")
    lines.append("CLASSIFICATION")
    lines.append("A = VIKI-gated and proven on the actual reachable path")
    lines.append("B = unreachable while VIKI is enabled, with source evidence")
    lines.append("C = reachable bypass / remediation required")
    lines.append("D = false positive / non-tool execution")
    lines.append("UNRESOLVED = this audit does not prove the classification")
    lines.append("")
    lines.append("IMPORTANT: Do not mark A/B/C/D from this file alone. Use source-level")
    lines.append("callers, object binding, and runtime entry-point evidence.")
    lines.append("")

    lines.append("HIGH-SIGNAL PATHS")
    lines.append("-" * 78)
    if not high:
        lines.append("(none found)")
    else:
        for idx, h in enumerate(high, 1):
            lines.append(f"[{idx}] {h.file}:{h.line}")
            lines.append(f"    kind      : {h.kind}")
            lines.append(f"    receiver  : {h.receiver}")
            lines.append(f"    scope     : {h.scope}")
            lines.append(f"    decorators: {', '.join(h.decorators) if h.decorators else '(none)'}")
            lines.append(f"    VIKI near : {'YES' if h.nearby_viki else 'NO'}")
            lines.append(f"    heuristic : {h.heuristic}")
            lines.append(f"    source    : {h.call_text}")
            lines.append("")

    lines.append("ToolExecutor CONSTRUCTION SITES")
    lines.append("-" * 78)
    constructors = [h for h in hits if h.kind == "ToolExecutor()"]
    if not constructors:
        lines.append("(none found)")
    for h in constructors:
        lines.append(
            f"{h.file}:{h.line} | scope={h.scope} | VIKI-near={'YES' if h.nearby_viki else 'NO'} | {h.call_text}"
        )
    lines.append("")

    lines.append("DIRECT Tool.execute* CANDIDATES")
    lines.append("-" * 78)
    directs = [h for h in hits if "direct Tool.execute" in h.kind]
    if not directs:
        lines.append("(none found)")
    for h in directs:
        lines.append(
            f"{h.file}:{h.line} | receiver={h.receiver} | VIKI-near={'YES' if h.nearby_viki else 'NO'} | {h.call_text}"
        )
    lines.append("")

    lines.append("ALL NON-DB EXECUTION-LIKE HITS")
    lines.append("-" * 78)
    for h in hits:
        lines.append(
            f"{h.file}:{h.line} | {h.kind} | receiver={h.receiver} | "
            f"scope={h.scope} | VIKI-near={'YES' if h.nearby_viki else 'NO'} | {h.heuristic}"
        )

    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Created: {out}")
    print(f"Total hits: {len(hits)}")
    print(f"High-signal / possible tool hits: {len(high)}")
    print(f"Report: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
