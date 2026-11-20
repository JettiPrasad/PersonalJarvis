# VIKI Progress Ledger

## Current state

- Branch / HEAD: `wip/stabilize-20261120` / `8942cd82c81acba1f408bd3c6296ea8230d87c65`
- Current phase: Phase 1 (BLOCKED)
- Last gate passed: Gate 0 (owner-verified in a normal terminal)

## Environment

- RAM / disk type / CPU: UNKNOWN — `Get-CimInstance` access was unavailable to this runtime.
- Python / venv: Python 3.14.7 is installed at `C:\\Users\\LOCAL_TEST\\AppData\\Local\\Programs\\Python\\Python314\\python.exe`; neither Python 3.11 nor 3.12 was found; `py` launcher is unavailable. Existing `.venv` targets Python 3.14.7.
- Ollama models present: UNKNOWN — `ollama` is not on this runtime's PATH.

## Baselines

- pytest baseline (total/pass/fail/error/skip): Not run (Phase 1).
- Cold vs warm timing table: Not measured (Phase 2).

## Decisions (with date and who decided)

- 2026-11-20, owner: do not push; remote privacy has not been confirmed.

## Open issues / blockers

- `git status --short --branch` and `git diff --quiet` fail with `fatal: this operation must be run in a work tree`, although `git rev-parse --is-inside-work-tree` returns `true`. Gate 0 clean-status evidence is therefore unavailable. Diagnosis on 2026-11-20: `GIT_PAGER=cat` was the only session `GIT_*` variable; removing it for one process did not change the failure. `core.bare=false` is sourced from `.git/config`, `core.worktree` is unset, and the current config exactly matches the Phase 0 backup. Explicit `--git-dir` and `--work-tree` status also fails. No configuration was changed because no permitted cause was proven.

## Phase reports

### Phase 0

1. **Result:** BLOCKED — the required clean-status check cannot run; its cause remains UNKNOWN.
2. **What changed:** `8942cd82c` (`wip: snapshot of dirty tree before stabilization (no functional change)`); local-only `.git/info/exclude` entries for `.npm-cache/` and untracked browser-runtime directories.
3. **Evidence:** backup `C:\\Users\\LOCAL_TEST\\Backups\\PersonalJarvis-20261120-103700` contains `.git`, `jarvis\\voice\\fsm.py`, and `jarvis\\agent_chat\\viki_fast_router.py`; `git ls-files --error-unmatch` confirms both required files are tracked. Key-shaped TOML/JSON/.env scan found no matches. Large-file scan found untracked browser-runtime binaries: `node.exe` (88.3 MiB), `cv2.pyd` (82.3 MiB), and `chrome.dll` (284.2 MiB); none is in HEAD or staged.
4. **Numbers:** snapshot: 287 files changed; 57,360 insertions; 736 deletions.
5. **Gate checklist:** backup and required tracked files verified; original `viki/policy-kernel` remains `b3efd177a60ea627b2bfb504886abe686e4c98fb`; clean working-tree status BLOCKED by the Git error.
6. **Risks / discrepancies:** remote exists but was not pushed because privacy is unconfirmed. `git rev-parse` reports a non-bare work tree, but both plain and explicit work-tree status fail; this differs from the supplied expected behavior.
7. **Next:** owner direction is required for any investigation beyond the permitted environment/config checks; do not start Phase 1.

### Phase 1

1. **Result:** BLOCKED — neither Python 3.11 nor Python 3.12 is installed or discoverable.
2. **What changed:** no runtime or application changes. Local-only exclusions `.venv312/` and `logs/` were added to `.git/info/exclude` before any venv creation.
3. **Evidence:** `where.exe python` found Python 3.14.7 and the WindowsApps alias only; `py -0p` failed because `py` is unavailable. `pyproject.toml:14` declares `>=3.11,<3.15`, but Phase 1 requires selecting 3.11 or 3.12. Hardware CIM queries were denied to this runtime; `ollama --version` and `ollama list` failed because the executable is not on PATH.
4. **Numbers:** pytest baseline not run; `.venv312` not created.
5. **Gate checklist:** new venv/import/pytest/DesktopApp checks not attempted, per the stop condition.
6. **Risks / discrepancies:** this runtime cannot access CIM and cannot find Ollama or the Python launcher; these findings do not establish their availability in the owner's normal terminal.
7. **Next:** owner must install Python 3.11 or 3.12, or provide a verified executable path; then resume Phase 1 without deleting `.venv`.
