# Project Classification (2026-04-16)

## 1) Source Boundaries

- Product source code:
  - Root launch/orchestration files, `workspace_platform/`, `scripts/`, `tests/`, `adapters/*/skills`, `adapters/shared`.
- Runtime and generated state:
  - `adapters/*/runtime`, `runtime_data/`, `adapters/slay_the_spire2/runtime/promoted_policy`, benchmark outputs, session JSON files.
- Temporary and non-core:
  - `tmp_test_workspace/`, `tmpt59583rt/`.

## 2) Root Code Classification

- App entry and orchestration:
  - `launcher.pyw`, `launcher_app.py`, `ow_companion_llm.py`, `ow_companion_llm_gui.pyw`.
- Theme and app config:
  - `ui_theme.py`, `project_config.py`.
- Runtime maintenance:
  - `runtime_cleanup.py`.
- Dependency and ignore surface:
  - `requirements.txt`, `.gitignore`.

## 3) Platform Layer Classification

- `workspace_platform/`:
  - Path/process/runtime plumbing: `paths.py`, `process.py`, `cleanup.py`.
  - App/runtime configuration: `constants.py`, `settings.py`, `manifests.py`.
  - Diagnostics/tool interface: `diagnostics.py`, `tools.py`, `ui_contract.py`, `utils.py`.
- Root `scripts/`:
  - Adapter scaffold/validation and dashboard utilities.
- Root `tests/`:
  - Shared runtime and workspace platform contract tests.

## 4) Adapter Classification

- `adapters/shared/`:
  - Cross-adapter contracts and retrieval/observability (`adapter_contract.py`, `runtime_contract.py`, `retrieval_pipeline.py`, `runtime_observability.py`).
- `adapters/slay_the_spire2/`:
  - Public skill API and formatting: `skills.py`, `api_layer.py`, `layer0_api.py`, `tools_schema.py`, `fast_response_format.py`.
  - Scene/runtime modeling: `runtime_models.py`, `scene_objects.py`, `scene_context.py`, `runtime_scope.py`, `runtime_exports.py`.
  - Combat runtime and decisions: `combat_runtime.py`, `combat_decision.py`, `decision_layer.py`, `execution_layer.py`, `selection_event_decision.py`, `map_decision.py`, `map_support.py`.
  - RL and teacher pipeline core: `combat_rl.py`, `true_rl_combat_bridge.py`, `combat_teacher_solver.py`, `combat_runtime_bridge.py`, `combat_encounter_profile.py`, `combat_public_state_hash.py`, `combat_pile_memory.py`, `case_memory_store.py`.
  - Domain knowledge subsystem: `skills/knowledge/*` (card/relic/monster/route/threat scoring and strategy).
  - Backend/game integration: `game_backend.py`, `sts2_client.py`, `godot_upstream_compat.py`, `system_support.py`, `backend/run_backend_system.py`.
  - Data and training operations:
    - Build/audit scripts: `scripts/build_*`, `scripts/audit_*`.
    - Verify/smoke scripts: `scripts/verify_*`, `scripts/validate_*`, `scripts/smoke_*`.
    - Train/evaluate/export scripts: `scripts/train_*`, `scripts/evaluate_*`, `scripts/export_*`, `scripts/render_*`, `scripts/run_*`.
- `adapters/outer_wilds/`:
  - Runtime scene/progression logic: `scene_state.py`, `progress_state.py`, `soul_profile.py`, `case_log.py`.
  - Retrieval and wiki support: `wiki_retrieval.py`, `wiki_gap.py`, `wiki_stub.py`.
  - Quality and ops scripts: `runtime_case_regression_check.py`, smoke/benchmark scripts, reset/export/collect scripts.
- `adapters/personal_knowledge/`:
  - Library and guide management: `library_tools.py`, `guide_library.py`, `knowledge_store.py`.
  - Content ingestion and tooling: `video_reader.py`, `webpage_reader.py`, `chromium_devtools.py`.
  - Skill entrypoint: `skills.py`.
- `adapters/enterprise_onboarding/`:
  - Minimal adapter runtime shell and skill endpoint (`skills/skills.py`).
- `adapters/_template/`:
  - New adapter skeleton.

## 5) Cleanup Executed

- Cleared disposable docs:
  - Removed `docs/GEMINI_UI_PROMPT.md`.
  - Removed `docs/UI_HANDOFF.md`.
  - Removed `adapters/slay_the_spire2/runtime/eval_report/legacy/case_learning.md`.
- Cleared cache artifacts:
  - Removed all discovered `__pycache__/` directories under stable source trees.
- Confirmed personal knowledge library data files:
  - `adapters/personal_knowledge/library/` currently has `0` files.
- Current markdown footprint:
  - Only this classification file remains.

## 6) Acceptance Snapshot

- Combat runtime verification:
  - `python adapters/slay_the_spire2/scripts/verify_combat_runtime_snapshot.py` -> `8/8` passed.
- Fast decision smoke:
  - `python adapters/slay_the_spire2/scripts/smoke_fast_decisions.py` -> `48/48` passed.

## 7) Recommended Parallel Development Split

- Recommended active agents: **6**
  - Agent 1: Platform shell (`workspace_platform`, root launchers, root scripts/tests).
  - Agent 2: Shared contracts (`adapters/shared`, adapter template contract shape).
  - Agent 3: STS2 combat runtime (`runtime_models`, `scene_objects`, `combat_runtime`, decision stack).
  - Agent 4: STS2 RL/training data pipeline (`combat_rl`, teacher pipeline, training/eval/export scripts, `rl/`).
  - Agent 5: Outer Wilds + Personal Knowledge adapters (retrieval, ingestion, runtime state behavior).
  - Agent 6: QA and operations (verification harnesses, smoke suites, cleanup, dashboard/report tooling).

## 8) Reorganization Constraints

- Avoid large physical file moves without coordinated import/path rewrites.
- Keep `runtime/`, `runtime_data/`, and generated policies as state/output layers, not source ownership targets.
- Keep cleanup conservative: cache, clearly disposable docs, and explicit user-approved content only.
