from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
PROJECT_ROOT = ADAPTER_DIR.parent.parent

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import project_config  # noqa: E402
from runtime_layout import PARITY_CASE_DIR, PARITY_REPORT_DIR

from hash_public_combat_state import hash_public_combat_state  # noqa: E402

TRUE_RL_HINT_KEY = "_ow_true_rl_capture"
DEFAULT_CASE_DIR = PARITY_CASE_DIR
DEFAULT_OUTPUT_DIR = PARITY_REPORT_DIR
POWER_TRACK_KEYS = ("power_id", "id", "name", "amount", "is_debuff")
CARD_TRACK_KEYS = ("card_id", "name", "cost", "upgraded", "index", "zone")
HASH_REFERENCE_KEY_TYPES = {
    "player": dict,
    "enemies": list,
    "hand_cards": list,
    "action_candidates": list,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run public-state combat parity checks on saved parity cases.")
    parser.add_argument(
        "--case-dir",
        default=str(DEFAULT_CASE_DIR),
        help="Directory containing combat parity case JSON files.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for parity report outputs.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional max number of cases to run.",
    )
    return parser.parse_args()


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(f"Parity case is not a JSON object: {path}")
    return payload


def _trim_power(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {"name": str(entry or "").strip()}
    return {
        key: entry.get(key)
        for key in POWER_TRACK_KEYS
        if entry.get(key) not in (None, "", [], {})
    }


def _trim_card(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {"name": str(entry or "").strip()}
    return {
        key: entry.get(key)
        for key in CARD_TRACK_KEYS
        if entry.get(key) not in (None, "", [], {})
    }


def _trim_enemy(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        return {}
    intents = []
    for item in list(entry.get("intents", []) or []):
        if not isinstance(item, dict):
            continue
        intents.append(
            {
                key: item.get(key)
                for key in ("intent_type", "label", "damage", "total_damage", "hits")
                if item.get(key) not in (None, "", [], {})
            }
        )
    powers = [_trim_power(item) for item in list(entry.get("powers", []) or [])]
    result = {
        "index": entry.get("index"),
        "enemy_id": entry.get("enemy_id", entry.get("id")),
        "name": entry.get("name"),
        "current_hp": entry.get("current_hp", entry.get("hp")),
        "max_hp": entry.get("max_hp"),
        "block": entry.get("block"),
        "is_alive": entry.get("is_alive"),
        "is_hittable": entry.get("is_hittable"),
        "intent": entry.get("intent"),
        "intents": intents,
        "powers": powers,
    }
    return {key: value for key, value in result.items() if value not in (None, "", [], {})}


def build_reference_public_state(reference_bundle: dict[str, Any]) -> dict[str, Any]:
    bundle = dict(reference_bundle or {})
    identity = dict(bundle.get("identity", {}) or {})
    player = dict(bundle.get("player", {}) or {})
    piles = dict(bundle.get("piles", {}) or {})

    public_state = {
        "schema_version": bundle.get("schema_version"),
        "identity": {
            key: identity.get(key)
            for key in ("run_id", "floor", "turn", "character_id", "screen", "encounter_signature")
            if identity.get(key) not in (None, "", [], {})
        },
        "player": {
            key: player.get(key)
            for key in ("current_hp", "max_hp", "block", "energy", "max_energy", "powers", "relics", "potions")
            if player.get(key) not in (None, "", [], {})
        },
        "enemies": [_trim_enemy(item) for item in list(bundle.get("enemies", []) or []) if isinstance(item, dict)],
        "hand_cards": [_trim_card(item) for item in list(bundle.get("hand_cards", []) or []) if isinstance(item, dict)],
        "piles": {
            key: piles.get(key)
            for key in (
                "draw_count",
                "discard_count",
                "exhaust_count",
                "draw_cards",
                "discard_cards",
                "exhaust_cards",
                "source",
                "exact",
            )
            if piles.get(key) not in (None, "", [], {})
        },
        "action_candidates": [
            {
                key: candidate.get(key)
                for key in (
                    "candidate_id",
                    "action_name",
                    "card_index",
                    "card_id",
                    "card_name",
                    "target_index",
                    "target_name",
                    "enabled",
                )
                if candidate.get(key) not in (None, "", [], {})
            }
            for candidate in list(bundle.get("action_candidates", []) or [])
            if isinstance(candidate, dict)
        ],
        "readiness": dict(bundle.get("readiness", {}) or {}),
    }
    return public_state


def summarize_public_state(public_state: dict[str, Any]) -> dict[str, Any]:
    state = dict(public_state or {})
    identity = dict(state.get("identity", {}) or {})
    player = dict(state.get("player", {}) or {})
    piles = dict(state.get("piles", {}) or {})
    return {
        "identity": {
            key: identity.get(key)
            for key in ("run_id", "floor", "turn", "character_id", "screen", "encounter_signature")
            if identity.get(key) not in (None, "", [], {})
        },
        "player": {
            key: player.get(key)
            for key in ("current_hp", "max_hp", "block", "energy", "max_energy")
            if player.get(key) not in (None, "", [], {})
        },
        "piles": {
            key: piles.get(key)
            for key in ("draw_count", "discard_count", "exhaust_count", "source", "exact")
            if piles.get(key) not in (None, "", [], {})
        },
        "counts": {
            "enemies": len(list(state.get("enemies", []) or [])),
            "hand_cards": len(list(state.get("hand_cards", []) or [])),
            "action_candidates": len(list(state.get("action_candidates", []) or [])),
        },
    }


def describe_reference_hash_coverage(reference_bundle: dict[str, Any]) -> dict[str, Any]:
    bundle = dict(reference_bundle or {})
    missing_keys: list[str] = []
    for key, expected_type in HASH_REFERENCE_KEY_TYPES.items():
        value = bundle.get(key)
        if not isinstance(value, expected_type):
            missing_keys.append(key)
    return {
        "hash_ready": not missing_keys,
        "missing_top_level_keys": missing_keys,
        "reference_bundle_keys": sorted(bundle.keys()),
        "candidate_count_hint": bundle.get("candidate_count"),
    }


def _summarize_diff_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            "type": "dict",
            "keys": sorted(str(key) for key in value.keys())[:12],
            "size": len(value),
        }
    if isinstance(value, list):
        sample = []
        for item in value[:2]:
            if isinstance(item, dict):
                sample.append({"type": "dict", "keys": sorted(str(key) for key in item.keys())[:8], "size": len(item)})
            else:
                sample.append(item)
        return {
            "type": "list",
            "size": len(value),
            "sample": sample,
        }
    return value


def collect_public_state_diffs(
    reference_value: Any,
    actual_value: Any,
    *,
    path: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []

    def _walk(left: Any, right: Any, current_path: str) -> None:
        if len(diffs) >= limit:
            return
        if isinstance(left, dict) and isinstance(right, dict):
            for key in sorted(set(left.keys()) | set(right.keys()), key=str):
                if len(diffs) >= limit:
                    return
                next_path = f"{current_path}.{key}" if current_path else str(key)
                if key not in left:
                    diffs.append(
                        {
                            "path": next_path,
                            "reference": "<missing>",
                            "actual": _summarize_diff_value(right.get(key)),
                        }
                    )
                    continue
                if key not in right:
                    diffs.append(
                        {
                            "path": next_path,
                            "reference": _summarize_diff_value(left.get(key)),
                            "actual": "<missing>",
                        }
                    )
                    continue
                _walk(left.get(key), right.get(key), next_path)
            return
        if isinstance(left, list) and isinstance(right, list):
            if len(left) != len(right):
                diffs.append(
                    {
                        "path": f"{current_path}.__len__" if current_path else "__len__",
                        "reference": len(left),
                        "actual": len(right),
                    }
                )
                if len(diffs) >= limit:
                    return
            for index, (left_item, right_item) in enumerate(zip(left, right)):
                if len(diffs) >= limit:
                    return
                next_path = f"{current_path}[{index}]" if current_path else f"[{index}]"
                _walk(left_item, right_item, next_path)
            return
        if left != right:
            diffs.append(
                {
                    "path": current_path or "<root>",
                    "reference": _summarize_diff_value(left),
                    "actual": _summarize_diff_value(right),
                }
            )

    _walk(reference_value, actual_value, path)
    return diffs


def canonical_public_state_hash(public_state: Any) -> str:
    canonical = json.dumps(public_state, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(canonical.encode("utf-8")).hexdigest()


def project_public_state_like_template(actual_value: Any, template_value: Any) -> Any:
    if isinstance(template_value, dict):
        actual_dict = actual_value if isinstance(actual_value, dict) else {}
        return {
            key: project_public_state_like_template(actual_dict.get(key), value)
            for key, value in template_value.items()
        }
    if isinstance(template_value, list):
        actual_list = actual_value if isinstance(actual_value, list) else []
        if not template_value:
            return []
        return [
            project_public_state_like_template(actual_item, template_item)
            for template_item, actual_item in zip(template_value, actual_list)
        ]
    return actual_value


def compare_step(
    reference_true_rl: dict[str, Any],
    reference_public_snapshot: dict[str, Any],
    actual_public: dict[str, Any],
    actual_hash: str,
) -> dict[str, Any]:
    reference_bundle = dict(reference_true_rl or {})
    stored_snapshot = dict(reference_public_snapshot or {})
    stored_reference_public = dict(stored_snapshot.get("public_state", {}) or {})
    reference_public = stored_reference_public or build_reference_public_state(reference_bundle)
    reference_state = dict(actual_public or {})
    comparison_mode = "stored_reference_public_state" if stored_reference_public else "compact_reference_projection"

    reference_coverage = describe_reference_hash_coverage(reference_bundle)
    reference_coverage.update(
        {
            "comparison_mode": comparison_mode,
            "stored_reference_public": bool(stored_reference_public),
            "stored_reference_hash": bool(str(stored_snapshot.get("hash", "") or "")),
        }
    )

    mismatches: list[str] = []

    reference_identity = dict(reference_public.get("identity", {}) or {})
    actual_identity = dict(reference_state.get("identity", {}) or {})
    for key in ("turn", "floor", "character_id", "encounter_signature"):
        reference_value = reference_identity.get(key)
        if reference_value in (None, ""):
            continue
        if reference_value != actual_identity.get(key):
            mismatches.append(f"identity:{key}")

    reference_piles = dict(reference_public.get("piles", {}) or {})
    actual_piles = dict(reference_state.get("piles", {}) or {})
    for key in ("draw_count", "discard_count", "exhaust_count"):
        reference_value = reference_piles.get(key)
        actual_value = actual_piles.get(key)
        if reference_value in (None, ""):
            continue
        if reference_value != actual_value:
            mismatches.append(f"piles:{key}")

    compared_public = reference_state
    compared_hash = actual_hash
    if comparison_mode == "compact_reference_projection":
        compared_public = project_public_state_like_template(reference_state, reference_public)
        compared_hash = canonical_public_state_hash(compared_public)

    reference_hash_candidate = str(stored_snapshot.get("hash", "") or "")
    if not reference_hash_candidate and reference_public:
        reference_hash_candidate = canonical_public_state_hash(reference_public)

    hash_check = {
        "status": "not_run",
        "reason": "",
    }
    hash_diff_excerpt: list[dict[str, Any]] = []
    if reference_hash_candidate:
        hash_check["status"] = "compared"
        if compared_hash != reference_hash_candidate:
            mismatches.append("hash_mismatch")
            hash_check["status"] = "mismatch"
            hash_diff_excerpt = collect_public_state_diffs(reference_public, compared_public)
        else:
            hash_check["status"] = "matched"
    else:
        hash_check = {
            "status": "skipped_missing_reference_hash",
            "reason": "reference public-state hash unavailable",
        }

    return {
        "passed": not mismatches,
        "reference_hash": reference_hash_candidate,
        "actual_hash": compared_hash,
        "runtime_hash": actual_hash,
        "mismatches": mismatches,
        "hash_check": hash_check,
        "reference_coverage": reference_coverage,
        "reference_public_summary": summarize_public_state(reference_public),
        "actual_public_summary": summarize_public_state(reference_state),
        "hash_diff_excerpt": hash_diff_excerpt,
    }


def run_case(case: dict[str, Any]) -> dict[str, Any]:
    trace = [item for item in list(case.get("trace", []) or []) if isinstance(item, dict)]
    reference_true_rl = dict(case.get("reference_true_rl", {}) or {})
    reference_public_states = dict(case.get("reference_public_states", {}) or {})
    reference_before = dict(reference_true_rl.get("previous", {}) or {})
    reference_after = dict(reference_true_rl.get("next", {}) or {})
    step_results: list[dict[str, Any]] = []

    for index, item in enumerate(trace):
        label = str(item.get("label", f"step_{index}"))
        reference_bundle = reference_before if label == "before" else reference_after
        reference_public_snapshot = (
            dict(reference_public_states.get(label, {}) or {})
            if isinstance(reference_public_states.get(label), dict)
            else {}
        )
        state = copy.deepcopy(item.get("state")) if isinstance(item.get("state"), dict) else {}
        if state and isinstance(reference_bundle, dict) and reference_bundle and not isinstance(state.get(TRUE_RL_HINT_KEY), dict):
            state[TRUE_RL_HINT_KEY] = copy.deepcopy(reference_bundle)
        hashed = hash_public_combat_state(state)
        actual_public = dict(hashed.get("public_state", {}) or {})
        actual_hash = str(hashed.get("hash", "") or "")
        comparison = compare_step(reference_bundle, reference_public_snapshot, actual_public, actual_hash)
        step_results.append(
            {
                "label": label,
                "passed": comparison.get("passed"),
                "reference_hash": comparison.get("reference_hash"),
                "actual_hash": comparison.get("actual_hash"),
                "runtime_hash": comparison.get("runtime_hash"),
                "mismatches": list(comparison.get("mismatches", []) or []),
                "hash_check": dict(comparison.get("hash_check", {}) or {}),
                "reference_coverage": dict(comparison.get("reference_coverage", {}) or {}),
                "reference_public_summary": dict(comparison.get("reference_public_summary", {}) or {}),
                "actual_public_summary": dict(comparison.get("actual_public_summary", {}) or {}),
                "hash_diff_excerpt": list(comparison.get("hash_diff_excerpt", []) or []),
            }
        )

    passed = all(bool(item.get("passed")) for item in step_results)
    return {
        "case_id": case.get("case_id"),
        "transition_id": case.get("transition_id"),
        "benchmark_tag": case.get("benchmark_tag"),
        "passed": passed,
        "steps": step_results,
    }


def main() -> int:
    args = parse_args()
    case_dir = Path(args.case_dir).resolve()
    files = sorted(item for item in case_dir.glob("*.json") if item.is_file())
    if args.limit and args.limit > 0:
        files = files[: int(args.limit)]
    if not files:
        raise FileNotFoundError(f"No parity case files found under {case_dir}")

    results: list[dict[str, Any]] = []
    mismatch_counts: Counter[str] = Counter()
    hash_check_counts: Counter[str] = Counter()
    for path in files:
        case = load_json(path)
        result = run_case(case)
        results.append(result)
        for step in list(result.get("steps", []) or []):
            for mismatch in list(step.get("mismatches", []) or []):
                mismatch_counts[str(mismatch)] += 1
            hash_status = str(((step.get("hash_check") or {}).get("status", "not_run")) or "not_run")
            hash_check_counts[hash_status] += 1

    passed = sum(1 for item in results if item.get("passed"))
    summary = {
        "cases_run": len(results),
        "cases_passed": passed,
        "case_accuracy": round((passed / len(results)), 4) if results else 0.0,
        "mismatch_counts": dict(mismatch_counts.most_common()),
        "hash_check_counts": dict(hash_check_counts.most_common()),
    }

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {"summary": summary, "results": results}
    json_path = output_dir / "latest_parity_report.json"
    md_path = output_dir / "latest_parity_report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8-sig")

    lines = [
        "# Combat Parity Report",
        "",
        f"- cases_run: {summary['cases_run']}",
        f"- cases_passed: {summary['cases_passed']}",
        f"- case_accuracy: {summary['case_accuracy']}",
        "",
        "## Mismatch Counts",
        "",
    ]
    for label, count in mismatch_counts.most_common():
        lines.append(f"- {label}: {count}")
    lines.extend(["", "## Hash Check Counts", ""])
    for label, count in hash_check_counts.most_common():
        lines.append(f"- {label}: {count}")
    lines.extend(["", "## Case Results", ""])
    for item in results:
        lines.append(f"- {item['case_id']}: passed={item['passed']} tag={item.get('benchmark_tag', '')}")
        for step in list(item.get("steps", []) or []):
            hash_status = str(((step.get("hash_check") or {}).get("status", "not_run")) or "not_run")
            comparison_mode = str(((step.get("reference_coverage") or {}).get("comparison_mode", "unknown")) or "unknown")
            lines.append(
                f"  - {step['label']}: passed={step['passed']} mode={comparison_mode} mismatches={','.join(step.get('mismatches', [])) or 'none'} hash_check={hash_status}"
            )
            for diff in list(step.get("hash_diff_excerpt", []) or [])[:3]:
                lines.append(
                    f"    * diff {diff.get('path', '<root>')}: ref={diff.get('reference')} actual={diff.get('actual')}"
                )
    md_path.write_text("\n".join(lines), encoding="utf-8-sig")

    print(f"Cases run: {summary['cases_run']}")
    print(f"Cases passed: {summary['cases_passed']}")
    print(f"Accuracy: {summary['case_accuracy']:.3f}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")
    if mismatch_counts:
        print("Mismatch counts:")
        for label, count in mismatch_counts.most_common():
            print(f"  - {label}: {count}")
    if hash_check_counts:
        print("Hash check counts:")
        for label, count in hash_check_counts.most_common():
            print(f"  - {label}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
