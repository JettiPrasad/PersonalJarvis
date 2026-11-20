# VIKI / PersonalJarvis — Execution Prompt: Make It Work First, Then Enhance

**Audience:** a coding agent (Claude Code, Codex, or equivalent) running inside the repository.
**Owner:** Prashuu (single user, single Windows laptop).
**Mode:** IMPLEMENTATION IS AUTHORIZED, in small gated phases. This file supersedes the "audit and plan only" restriction in `VIKI_PersonalJarvis_Master_Brief_and_Claude_Roadmap_Prompt.md`. If that brief is present, treat it as background context only. Where the two conflict, this file wins.

---

## 0. How to start (read this first)

1. Read this entire file before running any command.
2. Work on **one phase at a time**, in order: Phase 0, 1, 2, ... Do not skip ahead.
3. Every phase ends at a **gate**. A gate is a list of checks. Do not start the next phase until every check passes and you have written the phase report (Section 12).
4. Some gates need the owner (microphone, listening, seeing a browser open). When a gate needs the owner, stop, print the exact instruction from the phase ("OWNER ACTION"), and wait.
5. Keep the progress ledger `docs/VIKI_PROGRESS.md` up to date after every phase.
6. If anything in this file conflicts with what the code actually does, **the code wins**. Record the discrepancy in the ledger and continue.

---

## 1. Mission and definition of "working"

### 1.1 Product goal

A voice-first desktop agent on the owner's laptop. The owner says a command, and the laptop does it. Examples:

- "Open YouTube."
- "Search Google for ..."
- "Find the file named ... on my PC."
- Later: multi-step autonomous tasks.

### 1.2 Why this file exists

About two months of work went into architecture (capability registry, policy kernel, confirmation flow, voice state machine, UI). **There is no verified instance of the core loop working reliably end to end.** Observed problems:

- Simple requests take 72-86 s in live tests (and the owner reports 3-5 minutes). Standalone model benchmarks show 1-10 s. So most of the delay is in the application's own orchestration, not the model.
- Voice transcription stalled about 29 s: Gemini STT returned 429, the fallback tried an incomplete `faster-whisper-large-v3` cache, then three local attempts timed out at about 8 s each. No transcript ever reached the brain.
- The Python runtime was unstable (venv pointed at Python 3.14, "Access is denied", pytest/esbuild blocked).
- Core files were **untracked** in Git, so the only copy of significant work is at risk.

### 1.3 The three milestones

| Milestone | Name | Definition of done |
|---|---|---|
| M1 | WORKS | Owner says "open YouTube" and "search Google for cats". The browser opens correctly, VIKI says/shows "Done". Measured over 20 consecutive runs: at least 19 succeed, P50 under 5 s, P95 under 10 s from end of speech to browser opening (warm). |
| M2 | USEFUL | Natural-language single-step commands (model picks the tool), file search and file open across approved user folders, working confirmation for destructive actions. |
| M3 | AUTONOMOUS | Bounded multi-step plans (for example find file, open it, report), cancellable, each step through the same authority path. Planner model choice is an **owner decision** (Phase 8). |

**Do not work on M2 or M3 items until M1 passes.** The numbers above are initial targets. Validate them against measurement and report honestly if hardware cannot meet them.

---

## 2. Operating rules for the agent

### 2.1 Repository safety (highest priority)

- Repo: `C:\Users\LOCAL_TEST\PersonalJarvis`. Branch at last snapshot: `viki/policy-kernel`, HEAD `b3efd177a` (2026-09-22). **Re-verify; this is old evidence.**
- The working tree is very large and dirty (modified backend and frontend, untracked VIKI source, tests, patches, reports, generated `dist/assets`, an `.npm-cache/` directory). Some untracked files may be the **only copy** of real work.
- **Forbidden commands:** `git clean` (any form), `git reset --hard`, `git checkout .`, `git checkout -- <path>`, `git restore` on paths with uncommitted work, `git stash drop`, `git rebase`, `git push --force`, deleting untracked files, `Remove-Item -Recurse` on anything inside the repo except files you created in this session.
- **Rollback = `git revert <commit>`** of your own commits on the working branch. Never rewrite history.
- Commit after every logical change with a clear message (`type(scope): what and why`). One purpose per commit so any single change can be reverted.

### 2.2 Scope control

- Do not add new frameworks, a second policy engine, a second speech pipeline, a second task store, or an unrestricted shell/PowerShell/eval tool. Reuse what exists.
- Do not refactor for style. Change only what a phase requires.
- Do not touch the frontend (`jarvis/ui/web`) or rebuild `dist/` unless a phase explicitly requires it. The backend loop must be provable without it.
- Never print, log, commit, or paste secrets (API keys, tokens). When a config contains a key, report the **name** of the key only.
- Never send user content (transcripts, file names, file contents) to any cloud provider as part of testing.

### 2.3 Security floor (keep what exists; do not weaken; do not gold-plate)

These already exist in the architecture. Keep them working. Do not add more policy machinery in this effort.

1. Model output is untrusted input. A model-proposed tool call is a request, not permission.
2. Only registered capabilities can execute. Unknown names, bad arguments, or invalid targets fail closed.
3. Every model-originated or router-originated action goes through the same registered VIKI adapter, gateway, and policy path. The deterministic fast router and the voice path get **no** privileged shortcut.
4. Destructive or consequential actions (delete, overwrite, bulk change, anything outside approved roots, external communication) require explicit confirmation bound to the exact pending action. A bare "yes" outside a confirmation state means nothing.
5. No `shell=True`. No arbitrary command execution as a capability.
6. Fail closed. If policy is unavailable or state is inconsistent, the result is refuse, never allow.

### 2.4 Evidence discipline

Label every non-trivial statement in your reports as one of:

- `VERIFIED` — you ran it or read the exact code (cite `path:line-range`).
- `INFERENCE` — reasoned but not proven.
- `PROPOSAL` — a change you suggest.
- `UNKNOWN` — could not determine.

Never claim a test passed without the exact command and result. Never claim the microphone path works without the owner's physical confirmation. Never claim a model is usable without loading it.

### 2.5 Output discipline

No source dumps in reports. Cite file and line ranges. Keep each phase report under about 400 words plus tables. No motivational text. No restating this file.

---

## 3. Known facts (verify each; do not trust blindly)

### 3.1 Environment

- OS: Windows. Shell: PowerShell. Laptop RAM is limited: keeping `qwen3:8b`, `qwen3:4b`, and `qwen3:1.7b` resident together reportedly hit about 87% RAM and about 91% disk activity. High disk activity suggests swapping and/or a slow (possibly HDD) drive. **Measure the hardware in Phase 1.**
- Local reasoning backend: Ollama.
- A `.venv` exists whose `pyvenv.cfg` pointed at a user-local Python 3.14 that returned "Access is denied" when executed. Cause was not identified.
- Frontend builds were blocked by esbuild "access denied". An in-repo `.npm-cache/` exists, suggesting a cache workaround.

### 3.2 Important files (existence confirmed at last snapshot)

- `jarvis/ui/desktop_app.py` — DesktopApp; constructs `SpeechPipeline`, starts `pipeline.run()`.
- `jarvis/speech/pipeline.py` — speech pipeline.
- `jarvis/brain/manager.py` — BrainManager.
- `jarvis/voice/fsm.py` — voice state machine (was untracked).
- `jarvis/agent_chat/service.py` — Agent Chat service.
- `jarvis/agent_chat/viki_fast_router.py` — deterministic router (was untracked).
- `viki/` and `jarvis/viki/` — VIKI kernel/integration (partly untracked).

### 3.3 Launch modes (this caused confusion before)

- `jarvis serve` starts a **headless** WebServer **without** the desktop-owned `SpeechPipeline`. No voice.
- `python -m jarvis.ui.desktop_app` starts **DesktopApp with SpeechPipeline**. Voice works only here.
- There is a shared single-instance lock. A running headless server blocks DesktopApp. **Stop a headless server gracefully (Ctrl+C in its own terminal). Never bypass the lock. Never kill unknown processes.**
- A previous run reached "VIKI VOICE READY", which proves startup only, not that voice works.

### 3.4 Capability registry (reported; verify what is registered and reachable)

`developer.run_tests`, `developer.git_status`, `filesystem.list_workspace`, `filesystem.read_file`, `filesystem.write_file`, `filesystem.search`, `filesystem.stat`, `system.get_status`, `system.get_storage`, `browser.open_url`, `browser.search`, `application.launch`.

Reported design: workspace-confined filesystem, credential-free http(s) URLs, application allowlist, `terminal_on_success` on browser open/search, application launch, and storage reads (a successful terminal action returns a fixed response without another model generation).

### 3.5 Provider isolation (do not regress)

Normal Agent Chat must use local Ollama. It previously leaked to Gemini through stale session/provider state and a Society review path. Keep the provider lock and the Ollama-only Society review. The STT lane and Gemini Live lane are separate and must stay separate.

### 3.6 STT finding

- Both TOML and an environment value selected `gemini-api` (user-selected).
- Cached locally: `Systran/faster-whisper-base` (present), `mobiuslabsgmbh/faster-whisper-large-v3-turbo` (present), `Systran/faster-whisper-large-v3` (**incomplete**, missing usable `model.bin`).
- The supported config writer functions were reported as `config_writer.set_stt_provider("faster-whisper")` and `config_writer.set_stt_model("base")`. **Verify the real names.**

### 3.7 Historical benchmarks (not current; re-measure)

| Model | Simple | Tool selection | Browser tool |
|---|---:|---:|---:|
| qwen3:8b | 1.07 s | 10.15 s | 4.68 s |
| qwen3:4b | 15.98 s | 13.28 s | 9.62 s (unreliable: hit token cap without tool calls) |
| qwen3:1.7b | 7.52 s cold | 2.63 s | 1.25 s (about 0.95 s warm, about 6 s cold load) |

Thinking OFF vs ON in a live website-open test: about 72 s vs about 86 s. Conclusion: thinking is not the main cause. Do not spend time on the thinking toggle.

---

## 4. Phase 0 — Preserve the work (mandatory, first)

**Objective:** make it impossible to lose the current work. **No functional changes in this phase.**

### Steps

1. **Read-only inventory.** Run and save outputs to `C:\Users\LOCAL_TEST\Backups\viki-inventory\` (create the folder outside the repo):
   ```powershell
   git rev-parse --show-toplevel
   git branch --show-current
   git rev-parse HEAD
   git log -5 --oneline
   git status --short --branch
   git stash list
   git remote -v
   ```
2. **Filesystem backup outside the repo** (copies, does not move anything):
   ```powershell
   $ts = Get-Date -Format yyyyMMdd-HHmmss
   $dest = "$env:USERPROFILE\Backups\PersonalJarvis-$ts"
   robocopy "C:\Users\LOCAL_TEST\PersonalJarvis" $dest /E /XD .venv node_modules .npm-cache __pycache__ .pytest_cache
   ```
   `robocopy` exit codes 0-7 mean success; 8 or higher means failure. Confirm the backup contains `.git`, `jarvis\voice\fsm.py`, and `jarvis\agent_chat\viki_fast_router.py`.
3. **Secret scan before any commit.** Search the working tree (excluding `.venv`, `node_modules`, `.npm-cache`, `.git`) for likely credentials: `.env` files, strings like `AIza`, `sk-`, `api_key =`, tokens inside TOML/JSON config. Report **file paths only, never values**. If a secret is in a file that would be committed, stop. Ask the owner whether to exclude the file (via `.git/info/exclude`) or move the secret to an environment variable. Do not rewrite or delete the file yourself.
4. **Large-file scan.** List files over 50 MB (excluding the same directories). Model weights and archives must not be committed. Exclude them via `.git/info/exclude` and report them.
5. **Local-only ignore for caches.** Append `.npm-cache/` to `.git/info/exclude` (this does not modify any tracked file).
6. **Create a working branch from the current state and commit everything else:**
   ```powershell
   git switch -c wip/stabilize-YYYYMMDD
   git add -A
   git status --short | Select-String -Pattern "secret|\.env|\.key|\.pem"
   git commit -m "wip: snapshot of dirty tree before stabilization (no functional change)"
   ```
   Run the `Select-String` check **before** committing. If it prints anything, stop and review. `dist/` changes are committed as-is (noise is acceptable here; it protects the files).
7. **Remote.** If a remote exists and the owner confirms it is **private**, push the branch. If there is no remote, do **not** create one. Tell the owner to copy the backup folder to a second drive or cloud storage. Do not push to any public remote.
8. Create `docs/VIKI_PROGRESS.md` (Section 11) and commit it.

### Gate 0

- [ ] Backup folder exists and contains the key files.
- [ ] Working branch `wip/stabilize-*` exists and `git status` is clean (apart from excluded caches).
- [ ] `fsm.py` and `viki_fast_router.py` are tracked on that branch (`git ls-files` shows them).
- [ ] No secrets or large model files are committed (reported).
- [ ] Original branch `viki/policy-kernel` is untouched (same HEAD as recorded).

**Rollback:** nothing functional changed. Remove only the branch you created if needed (`git branch -D wip/...` is allowed only for a branch you created and only after the owner agrees).

---

## 5. Phase 1 — Make the runtime run

**Objective:** a Python environment that can execute the app and the tests. Nothing else is trustworthy until this works.

### Steps

1. **Measure the machine** (read-only) and record in the ledger:
   ```powershell
   Get-CimInstance Win32_ComputerSystem | Select TotalPhysicalMemory
   Get-PhysicalDisk | Select FriendlyName, MediaType, Size
   Get-CimInstance Win32_Processor | Select Name, NumberOfCores
   ollama --version
   ollama list
   ```
   If `MediaType` is HDD, note it: model load and swap will be slow regardless of code.
2. **Inspect Python installs:** `py -0p` and `where.exe python`. Read the current `.venv\pyvenv.cfg`.
3. **Diagnose "Access is denied" without weakening security:** test `& "<python path>" --version`; check whether the file is in a path blocked by antivirus or Controlled Folder Access (read-only checks: file attributes, `Get-Acl`, Windows Security protection history). **Do not disable Defender or any security feature.** If the cause is an antivirus block, tell the owner exactly which path to allow-list.
4. **Choose Python 3.11 or 3.12** (INFERENCE: very new Python versions often lack wheels for speech/ML dependencies such as `ctranslate2` and `onnxruntime`; verify against the project's declared Python requirement in `pyproject.toml`). If neither is installed, **stop and ask the owner** to install it. Do not install system Python yourself without owner approval.
5. **Create a new venv beside the old one. Do not delete `.venv`:**
   ```powershell
   py -3.12 -m venv .venv312
   .\.venv312\Scripts\python.exe -m pip install --upgrade pip
   ```
   Find the dependency definition (`pyproject.toml`, `requirements*.txt`) and install from it. Report each install failure with its exact error. Installing declared project dependencies is authorized; adding new third-party dependencies is not.
6. **Smoke tests:**
   ```powershell
   .\.venv312\Scripts\python.exe -c "import jarvis; print('import ok')"
   .\.venv312\Scripts\python.exe -m pytest --collect-only -q
   .\.venv312\Scripts\python.exe -m pytest -x -q
   ```
   Record the **baseline**: total, passed, failed, errored, skipped. Classify each failure as (a) environment, (b) pre-existing logic bug, (c) test stale. **Do not fix failures in this phase** unless they block import or startup. Save the baseline in the ledger.
7. **Frontend:** do not rebuild. Confirm that the existing `dist/` is served by the app. If a rebuild is ever needed, say so in the report and wait.

### Gate 1

- [ ] New venv runs Python, `import jarvis` succeeds.
- [ ] pytest collects and runs; baseline numbers recorded.
- [ ] `python -m jarvis.ui.desktop_app` starts to the ready state. **OWNER ACTION:** make sure no headless server is running (Ctrl+C it), then confirm you see the VIKI ready indicator. Close it afterward.

**Rollback:** delete `.venv312` (a directory you created). The old `.venv` is untouched.

---

## 6. Phase 2 — Instrument every stage (measure before changing anything)

**Objective:** know where the 72 s goes. No performance fixes yet.

### Steps

1. Find existing timing/metrics code first (the FSM was described as emitting "content-free timing metadata"). **Reuse it.** Do not build a second system.
2. Add lightweight per-turn stage timers writing **one JSON line per turn** to `logs/turn_timings.jsonl`. Content-free: no transcript text, no file names, no URLs with queries. Fields:
   ```json
   {
     "turn_id": "uuid",
     "ts": "ISO-8601",
     "surface": "voice|text",
     "path": "fast_router|fast_model|deep_model|error",
     "generation_count": 0,
     "stages_ms": {},
     "outcome": "ok|denied|confirm|timeout|error|cancelled"
   }
   ```
3. Stages to time (use only those that exist in the code path; add the rest only where cheap):
   `capture_end`, `stt`, `route_decision`, `prompt_build`, `tool_schema_build`, `model_load`, `first_token`, `model_total`, `gate`, `gateway_validate`, `policy_decide`, `entitlement`, `confirm_wait`, `execute`, `continuation_generation`, `society_review` (if triggered), `tts`, `ui_done`.
4. Timers must add negligible overhead (well under 1 ms each) and must never raise into the request path (wrap in try/except, fail silent).
5. Add a small script `scripts/summarize_timings.py` that reads the JSONL and prints, per path, count, P50, P95, and the top 3 stages by total time.
6. Run **text-surface** turns first (no microphone) to isolate orchestration from voice: "open YouTube" through Agent Chat, 5 times cold (after restarting the app) and 5 times warm. Record results.
7. Rank the stages. The biggest bucket is the target of Phase 4. **State plainly whether it is model, policy/gateway, tool-schema, retries, Society review, model reload, or something else.** Label as VERIFIED only with log evidence.

### Gate 2

- [ ] One logged turn contains every applicable stage.
- [ ] A summary table of cold vs warm P50/P95 per stage exists in the ledger.
- [ ] The dominant bottleneck is identified with evidence, or marked UNKNOWN with the next measurement.
- [ ] No transcript content appears in `turn_timings.jsonl` (verify by grep).

**Rollback:** `git revert` the instrumentation commit(s).

---

## 7. Phase 3 — Local-first, bounded speech-to-text

**Objective:** voice transcription that is fast, predictable, and cannot stall for 30 s.

### Steps

1. **Check for overrides first.** Both TOML and an environment variable selected `gemini-api`. Find every place the STT provider is set (TOML, environment variables, UI settings store). Report each source and which wins. Changing an environment variable or registry entry is a system change: **tell the owner the exact command and wait.** Config-file changes through the supported writer are authorized.
2. **Verify the model cache without downloading.** For `Systran/faster-whisper-base` check the Hugging Face cache snapshot contains `model.bin`, `config.json`, tokenizer and vocabulary files, with non-trivial sizes. Then prove it loads **offline**:
   ```python
   from faster_whisper import WhisperModel
   m = WhisperModel("base", device="cpu", compute_type="int8", local_files_only=True)
   ```
   `local_files_only=True` guarantees no download. Never download any model during a live turn. Never auto-download `large-v3`.
3. **Persist the setting using the existing supported writer** (verify actual function names): provider `faster-whisper`, model `base`. Do not hand-edit config files if a writer exists.
4. **Bound failure behavior.** In the STT path:
   - One attempt with one fixed time budget (propose a value from measurement, starting point about 8 s for a short utterance on CPU).
   - **No automatic fallback to a cloud provider** unless config explicitly enables one (`fallback = ...`). Default: none.
   - No nested retries. Total STT worst case must not exceed the single budget plus a small constant.
   - On timeout or empty result: transition to the existing error/idle state, show a short UI message, and speak "I did not catch that" using the **existing** TTS owner. The microphone and FSM must return to idle cleanly.
5. **Test with a fixed audio fixture first.** Record or generate a short 16 kHz WAV ("open YouTube"). Transcribe it through the real STT code path. Record the time. This removes the microphone from the equation.
6. **Then physical test.** OWNER ACTION: launch DesktopApp, say the wake phrase or press the hotkey, say "open YouTube", and report whether the transcript text shown/logged is correct.
7. Add or update regression tests: provider selection, timeout path returns within budget (use a fake slow engine), no cloud call occurs by default (mock and assert).

### Gate 3

- [ ] Offline load of `base` verified with timing.
- [ ] Fixture transcription correct and its time recorded.
- [ ] Timeout test proves worst case is within budget.
- [ ] Owner confirms a spoken command is transcribed correctly in the real app.
- [ ] No STT-related network call occurs in the default path (test or log evidence).

**Rollback:** `git revert`; restore the previous provider value with the config writer.

---

## 8. Phase 4 — The golden loop (Milestone 1)

**Objective:** "open YouTube" and "search Google for X" work by voice, fast and repeatably.

### Steps

1. **Confirm the router is real.** Read `viki_fast_router.py` and trace how Agent Chat calls it. Verify (cite lines): it is invoked in the production path; it checks entitlement; it calls the same adapter and gateway; `generation_count` is 0 on a match; it falls through to the model on ambiguity. If it is unwired, wire it with the smallest possible change.
2. **Define the intent table** the router must handle exactly (extend only if already supported):

   | Utterance pattern | Capability | Expected result |
   |---|---|---|
   | "open youtube" / "open <known site>" | `browser.open_url` | default browser opens that site |
   | "search google for <q>" / "google <q>" | `browser.search` | browser opens results for q |
   | "search youtube for <q>" | `browser.search` (youtube) | YouTube results |
   | "open <allowlisted app>" | `application.launch` | app starts |
   | "git status" | `developer.git_status` | short status line |
   | "disk space" | `system.get_storage` | short storage summary |

   Matching must be deterministic and strict. Anything ambiguous, multi-step, or referring to earlier context falls through. Do not expand with fuzzy matching in this phase.
3. **Verify the security path is still in force** with tests: an unregistered capability is refused; a URL with embedded credentials is refused; a non-allowlisted application is refused; a router match does not bypass the gateway (assert the gateway was called).
4. **Text surface first**, then voice. Run 20 consecutive "open YouTube" and 20 "search Google for cats" through Agent Chat text. Record P50/P95 from `turn_timings.jsonl`. Target for the fast-router text path: P95 under 2 s.
5. **If a turn does not hit the router path (the 72 s problem), find out why.** Use the stage log. Procedure for every performance fix:
   1. Identify the single largest stage.
   2. Make **one** change aimed at that stage.
   3. Re-measure (at least 10 runs).
   4. Keep the change only if the improvement is clear and the security tests still pass; otherwise `git revert` it.
   5. Commit with the before/after numbers in the message.
   Typical suspects to check (do not assume): policy/registry rebuilt per call, full tool-schema sent to a model for a router-eligible turn, Society review triggered on simple turns, retries multiplying, model reload because of memory pressure, a second generation after a terminal tool.
6. **Voice surface.** OWNER ACTION: run the 20-iteration script. For each iteration: say "open YouTube", note whether the browser opened and whether the UI returned to idle. Report successes out of 20. Agent computes timing from logs.
7. Confirm barge-in/cancel basics: pressing the hangup/cancel key mid-turn returns to idle without a later stale action executing.

### Gate 4 (Milestone 1)

- [ ] Security tests above pass.
- [ ] Text path: 20/20 correct, P95 under 2 s (or documented reason and measured number).
- [ ] Voice path (owner-confirmed): at least 19/20 correct, P50 under 5 s, P95 under 10 s end of speech to browser opening, warm.
- [ ] No stale action runs after cancel.
- [ ] Ledger has before/after tables and the list of kept fixes.

**Rollback:** each fix is its own commit; revert individually.

---

## 9. Phases 5-9 — Enhance (only after Gate 4)

### Phase 5 — Natural-language single-step commands (model-assisted)

**Objective:** "could you pull up the cricket scores on google" works when exact matching does not apply.

1. **Control model residency.** Do not keep multiple models loaded. Ollama controls: environment variable `OLLAMA_MAX_LOADED_MODELS=1` and per-request `keep_alive`. Changing the Ollama service environment is a system change: tell the owner the command and wait. Check with `ollama ps`.
2. **Benchmark the two realistic candidates only: `qwen3:1.7b` and `qwen3:8b`.** Do not use `qwen3:4b` (documented tool-call failures). Use a fixed set of 20 prompts covering open/search/launch/storage/status plus 5 ambiguous ones that should **not** call a tool. Record per model: correct-tool rate, correct-argument rate, false-positive tool calls, warm latency, cold latency, peak RAM.
3. **Pick the default NL model by data.** Present the table in the report. If 1.7b reaches at least 18/20 correct on tool selection and arguments, use it as FAST. Otherwise use 8b and accept the latency. State the tradeoff.
4. **Tool-schema projection.** Send the model only the capabilities relevant to the turn (for example, browser and application tools for a browser-like request), not the whole registry. The gate and gateway still validate everything on the server side; projection only reduces prompt size. Test: a call to a capability that was not projected is still refused if registered but not entitled, and refused if unregistered.
5. **Compact tool results** returned to the model (bounded size, no audit history, no policy internals). Keep `terminal_on_success` for genuinely terminal operations only.
6. Thinking stays OFF for these turns.

**Gate 5:** benchmark table in ledger; NL turns hit the chosen model with measured latency; no cloud call; security tests pass; peak RAM stays below a threshold agreed with the owner (default: under 80% of total).

### Phase 6 — Find and open files on the PC

**Objective:** "find the file named ... " across user folders, and open it.

1. **Roots.** Add a configuration list `search_roots` defaulting to the owner's Desktop, Documents, Downloads (resolve via the OS, do not hardcode user names). Extra roots are added only by explicit config change. Searching is **read-only**.
2. **Search behavior** (extend `filesystem.search` via the existing registry; do not add a parallel path):
   - Case-insensitive name match, optional extension filter.
   - Skip: `AppData`, `.git`, `node_modules`, `.venv*`, `__pycache__`, system and hidden directories, and symlink/junction loops.
   - Limits: at most 20 results, at most 5 s wall-clock budget, bounded depth. When a limit is hit, say so in the result ("partial results").
   - Return compact results: name, folder, size, modified time, sorted by most recent.
3. **Open a file** with a new narrow capability, for example `filesystem.open_file` (verify naming conventions in the registry):
   - Path must resolve inside `search_roots` after resolving symlinks and `..` (path confinement).
   - Opens with the OS default application only. No arguments, no shell.
   - **Block by extension:** `.exe .bat .cmd .ps1 .vbs .js .jse .wsf .msi .scr .com .lnk .reg .dll .hta`. Everything else is allowed with policy `ALLOW` for documents/media; unknown extensions use `CONFIRM`.
4. **Ambiguity:** if several results match and the user says "open it", the agent must ask which one by number (UI list + short spoken summary) rather than guessing.
5. Tests: path traversal (`..\..\Windows`), junction escape, blocked extension, outside-root path, huge directory (time budget respected), no-match case.

**Gate 6:** the tests pass; owner confirms by voice "find <a real file name>" then "open the first one" works on real files.

### Phase 7 — Confirmation flow that actually works

**Objective:** destructive actions are safe and the confirm/yes/no loop is reliable by voice.

1. Verify capabilities that modify or delete data map to `CONFIRM` or `STRONG_CONFIRM` (in the production policy, not just in tests). If a delete/move capability does not exist, **do not create one now**.
2. Confirmation must bind to the exact pending action (capability, target, arguments). Test matrix:
   - "yes" with no pending confirmation does nothing and does not execute anything.
   - "yes" with a pending confirmation executes only that action and re-checks entitlement at execution time.
   - A new request while confirmation is pending cancels or replaces the pending item as the code defines; the old one cannot be confirmed later.
   - Confirmation expires (default 60 s) and cannot be reused.
   - A different target than the one confirmed is refused.
3. Voice: the confirmation prompt is spoken in short form ("Delete report.docx? Say yes or no."). Wrong transcriptions of "yes" and "no" fail closed (nothing executes).

**Gate 7:** all matrix tests pass; owner demonstrates one allowed confirmation and one denial by voice.

### Phase 8 — Bounded autonomy (multi-step) — OWNER DECISION REQUIRED

**Objective:** multi-step tasks such as "find my resume, open it, and tell me the last modified date."

1. **Stop and present the planner decision to the owner before writing code.** Provide: Phase 5 benchmark evidence, hardware limits, and the options:
   - **A. Local-only planner** (`qwen3:8b`). Private and free. Expect unreliable plans beyond about 3 steps (INFERENCE: 4B and below already failed tool calling; verify with a multi-step benchmark of 10 tasks).
   - **B. Optional cloud planner, explicit opt-in per session**, used only for planning, with the same gateway executing every step locally. This conflicts with the earlier "no Gemini in normal chat" rule, so it requires the owner's **written approval** and a visible indicator whenever data leaves the machine. Never send file contents or full file names without a visible per-session consent.
   - **C. Hybrid:** local planner by default, cloud only when the owner says so.
   Do not implement B or C without explicit written approval.
2. After the decision, implement a **bounded plan-act loop**:
   - Maximum steps (default 6), maximum total time (default 120 s), maximum one re-plan after a failure.
   - Every step is a separate proposed action through the same gateway and policy path. A plan approval is never blanket permission.
   - A cancel token checked between steps and inside long steps. Cancel stops pending steps.
   - Compact state carried between steps (previous results summarized, not full logs).
   - Visible progress per step in the UI and short spoken status.
3. Test with scripted tasks: success, step failure, denial mid-plan, cancel mid-plan, step cap reached, time cap reached.

**Gate 8:** tests pass; owner confirms two real multi-step tasks work and one cancel works.

### Phase 9 — Backlog (do last, only on owner request)

Wake-acknowledgment speech ("Yes, Detective.") with echo-safe capture, VIKI persona wording and original synthetic voice, additional FSM/orb polish, locale files, Gemini STT as an **explicit** alternative, barge-in refinement, autostart/tray, downloads and communication capabilities (each needs its own risk review), media/device control. **None of these may start while any earlier gate is failing.**

---

## 10. Per-phase template (use for every phase)

For each phase, before coding, write in the ledger: Objective; Files expected to change; Out of scope; Tests to add/run; Acceptance criteria; Rollback. After coding, write the Phase Report (Section 12). Keep a changelog entry per commit.

---

## 11. Progress ledger: `docs/VIKI_PROGRESS.md`

Create with this skeleton and keep it current:

```markdown
# VIKI Progress Ledger
## Current state
- Branch / HEAD:
- Current phase:
- Last gate passed:
## Environment
- RAM / disk type / CPU:
- Python / venv:
- Ollama models present:
## Baselines
- pytest baseline (total/pass/fail/error/skip):
- Cold vs warm timing table:
## Decisions (with date and who decided)
## Open issues / blockers
## Phase reports
### Phase 0 ... (append)
```

Do not put secrets or personal content in the ledger.

---

## 12. Phase report format (concise)

1. **Result:** PASS / FAIL / BLOCKED, one line.
2. **What changed:** commits (hash + subject), files touched.
3. **Evidence:** exact commands and outputs summarized; `path:line` citations for code claims.
4. **Numbers:** before/after table where relevant.
5. **Gate checklist:** each item checked or not, with reason.
6. **Risks / discrepancies:** anything that differs from this file or from the old brief.
7. **Next:** the next phase and any OWNER ACTION needed.

---

## 13. Stop conditions (stop and wait for the owner)

- A secret would be committed, or a large model file is in the tree.
- A command you want to run is on the forbidden list or would change system settings (environment variables, registry, Windows security, Ollama service config, installing system software).
- A gate requires physical confirmation.
- A change would weaken any security floor item.
- Two fix attempts on the same problem fail (report findings, do not keep thrashing).
- The measured result contradicts a target (report the number honestly; do not tune the test to pass).
- Phase 8 planner decision.

---

## 14. Things that are deliberately NOT in scope right now

- Rewriting the architecture, replacing VIKI, or adding a new policy engine.
- More policy tiers, more audit features, more diagnostics reports, more planning documents.
- UI redesign, orb states, localization, persona work.
- Cloud model usage for normal chat.
- Unrestricted shell, PowerShell, or code-execution tools.

---

## 15. Appendix A — Physical acceptance script for the owner

Run this after Gate 3 and again for Gate 4. Fill the table and send it back.

Preconditions: no headless `jarvis serve` running; DesktopApp started with `python -m jarvis.ui.desktop_app`; browser closed; quiet room.

| # | You say | Expected | Worked? (Y/N) | Seconds from end of speech to browser |
|---|---|---|---|---|
| 1-10 | "Open YouTube" | YouTube opens; UI says Done; returns to idle | | |
| 11-20 | "Search Google for cats" | Google results for cats open; Done; idle | | |
| 21 | Say a command, then press the hangup/cancel key before it finishes | Returns to idle; nothing runs later | | |
| 22 | Say nothing after the wake phrase | Short "did not catch that" message; returns to idle in a few seconds | | |

If anything fails, copy the last 30 lines of `logs/turn_timings.jsonl` (content-free) into your report.

## 16. Appendix B — Command cheat sheet (PowerShell)

```powershell
# Git (read-only first)
git status --short --branch
git log -5 --oneline
git diff --stat

# Backup
robocopy . "$env:USERPROFILE\Backups\PersonalJarvis-$(Get-Date -Format yyyyMMdd-HHmmss)" /E /XD .venv node_modules .npm-cache __pycache__ .pytest_cache

# Tests
.\.venv312\Scripts\python.exe -m pytest --collect-only -q
.\.venv312\Scripts\python.exe -m pytest -x -q
.\.venv312\Scripts\python.exe scripts\summarize_timings.py

# Run the desktop app (voice)
.\.venv312\Scripts\python.exe -m jarvis.ui.desktop_app

# Ollama
ollama list
ollama ps
```

Adjust interpreter paths to what Phase 1 actually produces.

## 17. Appendix C — Principle to keep in mind

Model proposes, deterministic code decides. Speed comes from **removing redundant work** (extra model calls, rebuilt policy, oversized prompts, nested retries, model swapping), never from removing the per-action authority check. Make the narrow loop reliable, then widen it one step at a time, measuring each step.
