# VIKI Progress Ledger

## Current state

- Branch / HEAD: `wip/stabilize-20261120` / `8942cd82c81acba1f408bd3c6296ea8230d87c65`
- Current phase: Phase 0
- Last gate passed: None

## Environment

- RAM / disk type / CPU: Not measured (Phase 1).
- Python / venv: Not inspected (Phase 1).
- Ollama models present: Not inspected (Phase 1).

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
