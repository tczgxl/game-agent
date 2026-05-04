# STS2 RL External Handoff

## Goal
This handoff exposes only the Slay the Spire 2 reinforcement-learning pipeline so another AI can work independently without touching launcher/UI code.

## Scope Boundary
- In scope:
  - RL system orchestration (`rl/run_system.py`)
  - Dataset export / refresh / training / evaluation scripts
  - Combat policy runtime bridge (`skills/combat_runtime_bridge.py`)
- Out of scope:
  - `launcher_app.py`
  - `ow_companion_llm.py`
  - non-STS2 adapters

## Main Entry Points
- Orchestration:
  - `adapters/slay_the_spire2/rl/run_system.py`
  - `adapters/slay_the_spire2/rl/profiles.json`
- Pipeline:
  - `adapters/slay_the_spire2/scripts/refresh_combat_rl_pipeline.py`
  - `adapters/slay_the_spire2/scripts/export_combat_rl_samples.py`
  - `adapters/slay_the_spire2/scripts/train_combat_mlp_ranker.py`
  - `adapters/slay_the_spire2/scripts/train_combat_linear_ranker.py`
  - `adapters/slay_the_spire2/scripts/evaluate_combat_rl_policy.py`
- Runtime bridge:
  - `adapters/slay_the_spire2/skills/combat_runtime_bridge.py`
  - `adapters/slay_the_spire2/skills/combat_rl.py`

## Exposed Programmatic Surface
Use `adapters/slay_the_spire2/rl/exposed_surface.py`:
- `list_profile_descriptions()`
- `build_system_command(...)`
- `build_refresh_command(...)`
- `build_export_command(...)`
- `build_train_command(...)`
- `build_eval_command(...)`
- `build_external_handoff_payload()`

This allows external AI to generate safe command templates without editing orchestration internals first.

## Recommended Workflow For External AI
1. Run dry-run orchestration command and confirm planned steps.
2. Run refresh pipeline with explicit dataset/policy kind.
3. Run policy evaluation and produce JSON report.
4. Propose changes in one of these areas:
   - sample weighting logic
   - encounter focus and gating thresholds
   - promotion criteria
   - trainer hyperparameters
5. Re-run export/train/eval and compare metrics before/after.

## Minimal Acceptance Checks
- Script exits cleanly with non-zero only on real failure.
- Exported dataset remains parseable JSONL.
- Trained policy JSON is loadable by evaluator.
- Evaluation report JSON is generated and contains accuracy summary.

## Guardrails
- Do not rename CLI arguments in existing scripts.
- Do not change runtime policy file format schema unless versioned.
- Do not modify UI contract or launcher-to-main argument mapping.
