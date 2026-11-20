#!/usr/bin/env python3
"""
Phase 6D-CLOSE / Step 7B
Refined PersonalJarvis execution-path audit v3.

Purpose
-------
Audit production Python sources for execution-capable paths without recursively
walking the entire repository. The default scope is `jarvis/`, which is the
production package. Tests can be included explicitly.

Run from the PersonalJarvis repository root:

    python phase6D-execution-path-audit-v3.py

Include tests when needed:

    python phase6D-execution-path-audit-v3.py --include-tests

Write to a different report:

    python phase6D-execution-path-audit-v3.py --out phase6D-execution-path-audit-v3.txt

Important
---------
This is an audit aid, not a security proof. The report identifies candidate
execution paths; classification A/B/C/D still requires source-level call-path
and runtime evidence.
"""

from __future__ import annotations

import argparse
import ast
import os
from dataclasses import dataclass
from pathlib import Path


SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules",
    ".tox", ".nox", "dist", "build", ".eggs",
}

EXEC_METHODS = {"execute", "execute_confirmed"}
EXECUTOR_NAMES = {
    "_executor", "executor", "tool_executor", "_tool_executor",
}
TOOL_NAMES = {"tool", "tool_obj"}
GATEWAY_WORDS = {"gateway", "scope"}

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


def safe_read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def iter_python_files(repo: Path, include_tests: bool):
    """
    Walk only production-relevant source trees and prune heavyweight/unrelated
    directories before descending into them.
    """
    roots = [repo / "jarvis"]
    if include_tests:
        roots.append(repo / "tests")

    for root in roots:
        if not root.is_dir():
            continue

        for current, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            base = Path(current)

            for name in files:
                if name.endswith(".py"):
                    yield base / name


def node_scope(tree: ast.AST, source: str, target_line: int):
    best_name = "<module>"
    best_span = None
    best_decorators: tuple[str, ...] = ()

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue

        start = getattr(node, "lineno", 0) or 0
        end = getattr(node, "end_lineno", start) or start
        if not (start <= target_line <= end):
            continue

        span = end - start
        if best_span is None or span < best_span:
            best_span = span
            best_name = node.name
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                best_decorators = tuple(
                    ast.get_source_segment(source, d).strip()
                    if ast.get_source_segment(source, d)
                    else ""
                    for d in node.decorator_list
                )
            else:
                best_decorators = ()

    return best_name, best_decorators


def receiver_text(attr: ast.Attribute) -> str:
    try:
        return ast.unparse(attr.value)
    except Exception:
        return "<unparseable>"


def heuristic_for_execute(receiver: str, method: str) -> str:
    leaf = receiver.rsplit(".", 1)[-1]
    low = receiver.lower()

    if leaf in EXECUTOR_NAMES or receiver in EXECUTOR_NAMES:
        return "HIGH-SIGNAL: ToolExecutor/ToolExecutor-like receiver"

    if leaf in TOOL_NAMES or receiver in TOOL_NAMES:
        return "HIGH-SIGNAL: direct Tool.execute path; inspect for ToolExecutor bypass"

    if any(word in low for word in GATEWAY_WORDS):
        return "HIGH-SIGNAL: gateway/scope execute path; inspect implementation and VIKI binding"

    if "tool" in low or "executor" in low or "gateway" in low:
        return "POSSIBLE TOOL PATH; inspect"

    if method == "execute_confirmed":
        return "HIGH-SIGNAL: confirmed action path; inspect confirmation/VIKI binding"

    return "UNCLASSIFIED .execute; likely false-positive unless receiver is execution-capable"


def is_tool_executor_constructor(call: ast.Call) -> bool:
    fn = call.func
    if isinstance(fn, ast.Name):
        return fn.id == "ToolExecutor"
    if isinstance(fn, ast.Attribute):
        return fn.attr == "ToolExecutor"
    return False


def nearby_viki(lines: list[str], line: int, radius: int = 35) -> bool:
    lo = max(0, line - 1 - radius)
    hi = min(len(lines), line - 1 + radius + 1)
    chunk = "\n".join(lines[lo:hi]).lower()
    return any(marker.lower() in chunk for marker in VIKI_MARKERS)


def audit_file(path: Path, repo: Path) -> list[Hit]:
    try:
        source = safe_read(path)
        tree = ast.parse(source, filename=str(path))
    except (OSError, SyntaxError):
        return []

    lines = source.splitlines()
    hits: list[Hit] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        if isinstance(node.func, ast.Attribute) and node.func.attr in EXEC_METHODS:
            receiver = receiver_text(node.func)
            scope, decorators = node_scope(
                tree, source, getattr(node, "lineno", 0) or 0
            )
            call_text = ast.get_source_segment(source, node) or ""
            hits.append(
                Hit(
                    file=path.relative_to(repo),
                    line=getattr(node, "lineno", 0) or 0,
                    kind=node.func.attr,
                    receiver=receiver,
                    call_text=" ".join(call_text.split())[:260],
                    scope=scope,
                    decorators=decorators,
                    nearby_viki=nearby_viki(
                        lines, getattr(node, "lineno", 0) or 0
                    ),
                    heuristic=heuristic_for_execute(
                        receiver, node.func.attr
                    ),
                )
            )

        if is_tool_executor_constructor(node):
            scope, decorators = node_scope(
                tree, source, getattr(node, "lineno", 0) or 0
            )
            call_text = ast.get_source_segment(source, node) or ""
            hits.append(
                Hit(
                    file=path.relative_to(repo),
                    line=getattr(node, "lineno", 0) or 0,
                    kind="ToolExecutor()",
                    receiver="ToolExecutor",
                    call_text=" ".join(call_text.split())[:260],
                    scope=scope,
                    decorators=decorators,
                    nearby_viki=nearby_viki(
                        lines, getattr(node, "lineno", 0) or 0
                    ),
                    heuristic=(
                        "HIGH-SIGNAL: creates ToolExecutor; determine whether "
                        "its reachable execution path is VIKI-covered"
                    ),
                )
            )

    return hits


def de_duplicate(hits: list[Hit]) -> list[Hit]:
    seen: dict[tuple[str, int, str, str], Hit] = {}
    for hit in hits:
        key = (str(hit.file), hit.line, hit.kind, hit.receiver)
        seen[key] = hit
    return sorted(
        seen.values(),
        key=lambda h: (str(h.file), h.line, h.kind, h.receiver),
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--repo",
        default=".",
        help="PersonalJarvis repository root (default: current directory)",
    )
    parser.add_argument(
        "--include-tests",
        action="store_true",
        help="Also scan tests/ after production scan",
    )
    parser.add_argument(
        "--out",
        default="phase6D-execution-path-audit-v3.txt",
        help="Output report path",
    )
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out = Path(args.out).resolve()

    if not (repo / "jarvis").is_dir():
        raise SystemExit(
            f"ERROR: {repo} does not look like PersonalJarvis "
            "(missing jarvis/)"
        )

    files = list(iter_python_files(repo, args.include_tests))
    hits: list[Hit] = []

    for index, path in enumerate(files, 1):
        hits.extend(audit_file(path, repo))
        if index % 250 == 0:
            print(f"Scanned {index}/{len(files)} Python files...", flush=True)

    hits = de_duplicate(hits)

    high_signal = [
        h for h in hits
        if h.heuristic.startswith("HIGH-SIGNAL")
        or h.heuristic.startswith("POSSIBLE TOOL PATH")
    ]

    production_hits = [h for h in hits if str(h.file).startswith("jarvis")]
    test_hits = [h for h in hits if str(h.file).startswith("tests")]

    report: list[str] = []
    report.append("PHASE 6D-CLOSE / STEP 7B — EXECUTION PATH AUDIT V3")
    report.append("=" * 80)
    report.append(f"Repository: {repo}")
    report.append(f"Python files scanned: {len(files)}")
    report.append(f"Execution-like hits: {len(hits)}")
    report.append(f"High-signal/possible tool hits: {len(high_signal)}")
    report.append(f"Production hits (jarvis/): {len(production_hits)}")
    report.append(f"Test hits (tests/): {len(test_hits)}")
    report.append("")
    report.append("CLASSIFICATION RUBRIC")
    report.append("A = VIKI-gated and proven on the actual reachable path")
    report.append("B = unreachable while VIKI is enabled, with source evidence")
    report.append("C = reachable bypass / remediation required")
    report.append("D = false positive / non-tool execution")
    report.append("UNRESOLVED = this report alone does not prove the classification")
    report.append("")
    report.append(
        "IMPORTANT: source inventory is not proof. Determine callers, "
        "object binding, reachability, and VIKI enforcement before PASS."
    )
    report.append("")

    report.append("HIGH-SIGNAL PRODUCTION PATHS")
    report.append("-" * 80)
    prod_high = [
        h for h in high_signal
        if str(h.file).startswith("jarvis")
    ]
    if not prod_high:
        report.append("(none found)")
    else:
        for idx, h in enumerate(prod_high, 1):
            report.append(f"[{idx}] {h.file}:{h.line}")
            report.append(f"    kind       : {h.kind}")
            report.append(f"    receiver   : {h.receiver}")
            report.append(f"    scope      : {h.scope}")
            report.append(
                f"    decorators : "
                f"{', '.join(h.decorators) if h.decorators else '(none)'}"
            )
            report.append(f"    VIKI-near  : {'YES' if h.nearby_viki else 'NO'}")
            report.append(f"    heuristic  : {h.heuristic}")
            report.append(f"    source     : {h.call_text}")
            report.append("")

    report.append("ToolExecutor CONSTRUCTION SITES")
    report.append("-" * 80)
    constructors = [
        h for h in high_signal
        if h.kind == "ToolExecutor()"
    ]
    if not constructors:
        report.append("(none found)")
    else:
        for h in constructors:
            report.append(
                f"{h.file}:{h.line} | scope={h.scope} | "
                f"VIKI-near={'YES' if h.nearby_viki else 'NO'} | "
                f"{h.call_text}"
            )
    report.append("")

    report.append("ALL PRODUCTION EXECUTION-LIKE HITS")
    report.append("-" * 80)
    for h in production_hits:
        report.append(
            f"{h.file}:{h.line} | {h.kind} | receiver={h.receiver} | "
            f"scope={h.scope} | VIKI-near={'YES' if h.nearby_viki else 'NO'} | "
            f"{h.heuristic}"
        )

    if args.include_tests:
        report.append("")
        report.append("ALL TEST EXECUTION-LIKE HITS")
        report.append("-" * 80)
        for h in test_hits:
            report.append(
                f"{h.file}:{h.line} | {h.kind} | receiver={h.receiver} | "
                f"scope={h.scope} | VIKI-near={'YES' if h.nearby_viki else 'NO'} | "
                f"{h.heuristic}"
            )

    out.write_text("\n".join(report) + "\n", encoding="utf-8")

    print("")
    print("Phase 6D Step 7B audit complete.")
    print(f"Python files scanned : {len(files)}")
    print(f"Execution-like hits  : {len(hits)}")
    print(f"High-signal hits     : {len(high_signal)}")
    print(f"Report               : {out}")
    print("")
    print("Next action: inspect the HIGH-SIGNAL PRODUCTION PATHS section.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
