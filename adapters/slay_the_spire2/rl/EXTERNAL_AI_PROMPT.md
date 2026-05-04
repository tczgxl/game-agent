# Prompt For External AI (STS2 RL Only)

You are working on the **Slay the Spire 2 RL pipeline only**.

## Mission
Improve the RL training and evaluation pipeline while keeping compatibility with existing runtime contracts.

## Editable Scope
- `adapters/slay_the_spire2/rl/run_system.py`
- `adapters/slay_the_spire2/rl/profiles.json`
- `adapters/slay_the_spire2/scripts/refresh_combat_rl_pipeline.py`
- `adapters/slay_the_spire2/scripts/export_combat_rl_samples.py`
- `adapters/slay_the_spire2/scripts/train_combat_mlp_ranker.py`
- `adapters/slay_the_spire2/scripts/train_combat_linear_ranker.py`
- `adapters/slay_the_spire2/scripts/evaluate_combat_rl_policy.py`
- `adapters/slay_the_spire2/skills/combat_runtime_bridge.py`
- `adapters/slay_the_spire2/skills/combat_rl.py`

## Hard Constraints
- Keep CLI argument names backward compatible.
- Keep policy JSON loadable by current evaluator and runtime bridge.
- Do not edit launcher/UI modules.
- Keep changes deterministic, reproducible, and reversible.

## Required Output
1. A short diagnosis of bottlenecks in export/train/eval/promotion flow.
2. Concrete code changes with rationale.
3. Verification section:
   - commands run
   - key metric deltas
   - rollback and risk notes

## Suggested First Checks
- Compare `incremental` and `teacher_focus` profile behavior.
- Audit class and sample-weight balance in exported dataset.
- Verify promotion thresholds are neither too loose nor too strict.
- Inspect frequent evaluator mistakes and map them to missing training signals.

Use concise patches and preserve the current directory structure.
