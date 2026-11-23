# VIKI Progress Ledger

## Current state

- Branch / HEAD: `wip/stabilize-20261120` / `7d672671f28459f98f1075f10b1d284cd9ae413f`
- Current phase: Phase 1 (IN PROGRESS)
- Last gate passed: Gate 0 (PASSED — owner-verified in normal terminal; backup at `C:\Users\LOCAL_TEST\Backups\PersonalJarvis-20261120-103700`)

## Environment

- RAM / disk type / CPU: i7-13620H (10 cores), 16,824,262,656 bytes RAM (15.67 GiB), 512 GB NVMe SSD, CPU-only (no discrete GPU). Note: earlier 91% disk activity was paging on an NVMe SSD, not a slow disk defect.
- Python / venv: Python 3.14.10 on active `.venv` (`import jarvis` OK, `pip check` clean, `faster_whisper` and `ctranslate2` import OK). No additional venv created.
- Ollama models present: NONE — Ollama uninstalled by owner. All measurements and baselines proceed without it.

## Baselines

- pytest baseline (tests/viki): 97 passed, 2 failed, 1 skipped. Both failures analyzed as stale tests, not regressions:
  1. `tests/viki/test_brain_tool_gate.py::test_observe_projection_strips_write_and_non_viki_tools`: tool set is correct, only order differs (`viki/integration/brain_tool_gate.py:115` keeps incoming order); no write-capable or non-VIKI tools leak.
  2. `tests/viki/test_executor.py::test_application_launch_uses_allowlisted_identifier_without_shell`: production resolves `SYSTEMROOT\System32\notepad.exe` with `shell=False`; test expected path is stale.
  - Remaining pytest folders and DesktopApp startup verification run by owner in a normal terminal.
- Cold vs warm timing table: Not measured (Phase 2).

## Decisions (with date and who decided)

- 2026-11-20, owner: do not push; remote privacy has not been confirmed.
- 2026-11-20, owner: Phase 0 PASSED, verified with backup at `C:\Users\LOCAL_TEST\Backups\PersonalJarvis-20261120-103700`.
- 2026-11-20, owner: Python 3.14.10 on `.venv` accepted; do not create another venv.
- 2026-11-20, owner: Ollama uninstalled; run without local Ollama service.

## Open issues / blockers

- Stale tests in `tests/viki`: two pre-existing stale test expectations identified (`test_brain_tool_gate.py` tool order expectation and `test_executor.py` notepad path resolution); to be addressed during their respective phases.
- Phase 1 in progress: owner running remaining pytest folders and DesktopApp startup check in normal terminal.

## Findings: Tasks 1–3

### Task 1: Startup check and warmup for Ollama
- Autostart / Warmup:
  - `jarvis/ui/web/server.py:2811` calls `self._schedule_local_models_autostart()` (`jarvis/ui/web/server.py:2289-2304`). Runs off the boot path with delay `BOOT_DELAY_S = 5.0s` (`jarvis/local_models/autostart.py:58`).
  - Calls `run_once()` (`jarvis/local_models/autostart.py:199-236`). If Ollama is installed but stopped, it attempts `start_server()` (`jarvis/brain/ollama_runtime.py:362-410`) polling every `_START_POLL_S = 0.5s` up to `_START_WAIT_S = 15.0s`. Retries: 0.
  - If server is running/started, warms model via `warm()` (`jarvis/brain/ollama_profiles.py:210-243`) sending `POST /api/generate` with `_TIMEOUT = httpx.Timeout(connect=2.0, read=180.0, write=30.0, pool=30.0)`. Retries: 0.
  - Failure handling: catches `Exception` at `jarvis/brain/ollama_profiles.py:232` and `jarvis/local_models/autostart.py:272-273`, logs `log.warning("local-models autostart failed")`. It never raises and never blocks startup.
- Health Check:
  - `jarvis/ui/web/server.py:2798-2804` calls `self._schedule_local_models_health_monitor()`.
  - Runs in background off boot path (`jarvis/local_models/health_monitor.py:1-15, 48-52`). Initial delay: `FIRST_RUN_DELAY_S = 600.0s` (10 min). Interval: `[brain.providers.ollama].health_check_hours` (default 6.0h).
  - Probe timeout: `_PROBE_TIMEOUT_S = 3.0s`. Generation cap: `GENERATION_CAP_S = 30.0s`. Retries: 0. Writes results to `local_models_health.json`. Never blocks startup.
- Realtime Supervisor / Voice Warm:
  - `jarvis/realtime/local_server/supervisor.py:2420-2465` (`warm_brain`): sends `POST /api/generate` with `timeout: float = 5.0s`. Retries: 0. Catches errors, logs `log.debug(...)`, returns `False`. Called from `openai_realtime.py:2214` and `provider_routes.py:2832` inside best-effort try/except.
- Single-shot Ack Brain (Flash-Brain):
  - `jarvis/brain/ack_brain/providers/ollama.py:41-65`: `connect=2.0s`, `read=5.0s`. Retries: 0. Catches exceptions, logs warning, returns `None`.
- Verdict: A missing or stopped Ollama server NEVER blocks startup; it ONLY logs warnings/debug messages.

### Task 2: Default brain provider/model pinning and fall-through behavior
- Pinned locations to Ollama or Qwen3:
  1. `jarvis.toml:2, 11-13`: `primary = "ollama"`, `[brain.providers.ollama]` `model = "qwen3:8b"`, `deep_model = "qwen3:8b"`.
  2. `jarvis/brain/manager.py:11655-11678`: Under active VIKI runtime (`_viki_runtime is not None`), `_viki_active` is enforced to be `"ollama"` (`VIKI_PROVIDER_POLICY_VIOLATION` if not). The fallback chain is pinned strictly to `[("ollama", _viki_model)]`; all external fallback providers are explicitly removed.
  3. `jarvis/agent_chat/service.py:280-286`: When VIKI runtime is active, provider must be `"ollama"` or raises `RuntimeError("VIKI_PROVIDER_POLICY_VIOLATION: active provider must be 'ollama'")`.
  4. `jarvis/brain/ack_brain/config.py:117-118`: Default `OllamaAckProviderConfig(model="qwen3.5:4b")`.
  5. `jarvis/plugins/brain/ollama.py:59, 63`: Recommended default tags in guidance strings: `RECOMMENDED_PULL = "qwen3.5"`, `RECOMMENDED_VISION_PULL = "qwen3-vl"`.
  6. `jarvis/realtime/local_server/tiers.py:57, 67, 77, 87, 97`: `brain_model="qwen3.5:4b"` across all local tiers.
  7. `jarvis/realtime/local_server/install.py:374-378, 909` & `model_catalog.py:80-99, 347-350`: Default voice backend `--tts qwen3`, default model `"qwen3-tts-1.7b"`.
  8. `jarvis/dictation/polish_client.py:329`: `default_model="qwen3.5:4b"`.
- Turn fall-through behavior when Ollama is down:
  - Requests not matching `route_obvious_request` in `jarvis/agent_chat/runner_brain.py:514` fall through to `_generate` (`line 730`), calling `brain.generate()`.
  - In `BrainManager.generate()`, the VIKI provider lock (`jarvis/brain/manager.py:11655-11678`) restricts the fallback chain to `[("ollama", _viki_model)]`.
  - `OllamaBrain.complete` (`jarvis/plugins/brain/ollama.py:325-364`) connects via `CLIENT_TIMEOUT = httpx.Timeout(connect=2.0, read=120.0, write=30.0, pool=30.0)`.
  - Connection fails fast on `ConnectError` / `APIConnectionError` within ~2.0 seconds (or immediately on local port rejection).
  - No hang and no retry loop.
  - `BrainManager` catches the error (`line 12385`), logs `log.error("Alle 1 Provider-Versuche fehlgeschlagen...")`, and returns a localized apology phrase via `_provider_down_reply` (`jarvis/brain/manager.py:2569-2584, 4042-4061`):
    - German: `"Entschuldige — ich erreiche meinen Anbieter gerade nicht, vermutlich ein Netzwerk- oder Anbieterproblem. Versuch es gleich bitte noch einmal."`
    - English: `"Sorry — I can't reach my provider right now, likely a network or provider issue. Please try again in a moment."`
  - In agent chat runner, the turn completes with `status="error"`.

### Task 3: Secret check on the committed tree
- Tracked filenames check:
  `git ls-files | Select-String -Pattern '\.env|\.pem|\.key$|id_rsa|credential|secret|\.p12|\.pfx'`
  Returned 21 files:
  - 3 example env files: `.env.example`, `board-backend/.env.example`, `docs/plans/optimistic-execution-v2-real-ai/.env.example` (placeholders).
  - 1 public key file: `install/keys/pq-mldsa65.pub.pem` (public key, not private secret).
  - 1 documentation file: `docs/product/privacy-safety-and-support/credentials-and-secrets.md`.
  - 5 code files implementing credential/secret management logic (`jarvis/claude_credentials.py`, `jarvis/memory/wiki/secret_guard.py`, `jarvis/tasks/source_credentials.py`, `jarvis/ui/web/frontend/src/components/AltCredentialNote.tsx`, `AltCredentialNote.test.tsx`).
  - 11 unit tests in `tests/unit/`.
- Content pattern grep:
  `git grep -nIE "AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9]{20,}|(api[_-]?key|token|secret|password)\s*[=:]\s*['\"][^'\"]{16,}" wip/stabilize-20261120`
  Reported 8 hits:
  - `docs/superpowers/plans/2026-06-09-wiki-autonomous-curator-wave1.md:2821`: test fixture / documentation mock.
  - `docs/superpowers/plans/2026-06-09-wiki-autonomous-curator-wave1.md:2827`: test fixture / documentation mock.
  - `jarvis/ui/web/dist/assets/TelephonyView-CgAzHdYU.js:1`: compiled frontend JavaScript asset (false positive on minified code).
  - `tests/unit/core/test_redact.py:29`: test fixture.
  - `tests/unit/memory/wiki/test_secret_guard.py:18`: test fixture.
  - `tests/unit/memory/wiki/test_secret_guard.py:24`: test fixture.
  - `tests/unit/screen_context/test_redaction.py:155`: test fixture.
  - `tests/unit/screen_context/test_redaction.py:158`: test fixture.
- Classification: ZERO real credentials found. All matches are placeholders, fixtures, public keys, or minified code.

## Phase reports

### Phase 0

1. **Result:** PASSED — verified by owner in normal terminal; backup exists at `C:\Users\LOCAL_TEST\Backups\PersonalJarvis-20261120-103700`.
2. **What changed:** `8942cd82c` (`wip: snapshot of dirty tree before stabilization (no functional change)`); local-only `.git/info/exclude` entries for `.npm-cache/` and untracked browser-runtime directories.
3. **Evidence:** backup `C:\Users\LOCAL_TEST\Backups\PersonalJarvis-20261120-103700` contains `.git`, `jarvis\voice\fsm.py`, and `jarvis\agent_chat\viki_fast_router.py`; `git ls-files --error-unmatch` confirms both required files are tracked. Secret checks clean.
4. **Numbers:** snapshot: 287 files changed; 57,360 insertions; 736 deletions.
5. **Gate checklist:** backup verified; original `viki/policy-kernel` remains untouched at `b3efd177a60ea627b2bfb504886abe686e4c98fb`.
6. **Risks / discrepancies:** remote exists but was not pushed because privacy is unconfirmed.
7. **Next:** Phase 1 environment verification and baselining.

### Phase 1

1. **Result:** IN PROGRESS — Python 3.14.10 on `.venv` verified by owner (`import jarvis` OK, `pip check` clean, `faster_whisper` and `ctranslate2` import OK). Owner executing remaining test folders and DesktopApp startup verification in a normal terminal.
2. **What changed:** docs updates only (`docs/VIKI_PROGRESS.md`).
3. **Evidence:** `tests/viki` baseline 97 passed, 2 failed (stale test expectations: `test_brain_tool_gate.py` tool order and `test_executor.py` notepad path), 1 skipped. Tasks 1–3 findings recorded.
4. **Numbers:** tests/viki: 97 passed, 2 failed, 1 skipped out of 100 tests.
5. **Gate checklist:** Python/venv verified; secret audit clean; Ollama startup and fallback behaviors documented; remaining suite and desktop startup underway by owner.
6. **Risks / discrepancies:** Ollama uninstalled; app defaults will fail fast on local Ollama calls until Phase 2 address provider wiring.
7. **Next:** Owner completes Phase 1 test suite and DesktopApp ready indicator verification. Proceed to Phase 2 upon owner confirmation.

## 2026-11-21 Milestone 1 (voice) reached
- Voice fast route (jarvis/speech/viki_voice_route.py) + router sites/search/compound; launcher scripts/run_viki.ps1; STT faster-whisper small.en (en, int8); Ollama gemma4:e4b.
- Known gaps: no Piper voice downloaded (replies silent), free-form requests hit viki-legacy-execution-blocked by design.

## 2026-11-23 Files by voice
- filesystem.open_file (docs/media only, workspace-confined), 'open the first one' after a find, spoken search summary, Amy voice, Desktop shortcut. Baseline: 97 passed / 2 known stale failures in tests/viki.
