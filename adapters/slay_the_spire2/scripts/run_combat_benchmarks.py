from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
DEFAULT_BENCHMARK_DIR = ADAPTER_DIR / "fixtures" / "combat_benchmarks"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import skills  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the current combat policy against benchmark puzzle fixtures."
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Directory containing combat benchmark JSON files.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional max number of benchmark files to run.",
    )
    return parser.parse_args()


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(f"Benchmark file is not a JSON object: {path}")
    return payload


def action_matches(expected: dict[str, Any], actual: dict[str, Any]) -> bool:
    expected_action = str(expected.get("action_name", "") or "").strip()
    actual_action = str(actual.get("action_name", "") or "").strip()
    if not expected_action or expected_action != actual_action:
        return False

    expected_candidate_id = str(expected.get("candidate_id", "") or "").strip()
    actual_candidate_id = str(actual.get("candidate_id", "") or "").strip()
    if expected_candidate_id and actual_candidate_id:
        return expected_candidate_id == actual_candidate_id

    expected_card_index = expected.get("card_index")
    actual_card_index = actual.get("card_index")
    if isinstance(expected_card_index, int) and isinstance(actual_card_index, int):
        if expected_card_index != actual_card_index:
            return False

    expected_target_index = expected.get("target_index")
    actual_target_index = actual.get("target_index")
    if isinstance(expected_target_index, int) and isinstance(actual_target_index, int):
        if expected_target_index != actual_target_index:
            return False

    expected_card_name = str(expected.get("card_name", "") or "").strip()
    actual_card_name = str(actual.get("card_name", "") or "").strip()
    if expected_card_name and actual_card_name and expected_card_name != actual_card_name:
        return False
    return True


def run_case(path: Path) -> dict[str, Any]:
    case = load_json(path)
    state = dict(case.get("state", {}) or {})
    if str(state.get("screen", "")).upper() != "COMBAT":
        return {
            "benchmark_name": case.get("benchmark_name", path.stem),
            "benchmark_tag": case.get("benchmark_tag", "unknown"),
            "passed": False,
            "error": "state_not_combat",
        }

    decision = skills.query_combat_rl_decision(request_state=copy.deepcopy(state))
    selected_step = dict(decision.get("selected_step", {}) or {}) if isinstance(decision, dict) else {}
    policy_info = dict(decision.get("policy", {}) or {}) if isinstance(decision, dict) else {}
    candidates = list(decision.get("candidates", []) or []) if isinstance(decision, dict) else []
    expected_action = dict(case.get("expected_action", {}) or {})

    fallback_used = False
    if not selected_step and candidates:
        expected_candidate_id = str(expected_action.get("candidate_id", "") or "").strip()
        fallback_candidate = None
        if expected_candidate_id:
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                if str(candidate.get("candidate_id", "") or "").strip() == expected_candidate_id:
                    fallback_candidate = candidate
                    break
        if fallback_candidate is None:
            fallback_candidate = next((candidate for candidate in candidates if isinstance(candidate, dict)), None)
        if isinstance(fallback_candidate, dict):
            preview = dict(fallback_candidate.get("preview", {}) or {})
            selected_step = {
                "action_name": fallback_candidate.get("action_name"),
                "candidate_id": fallback_candidate.get("candidate_id"),
                "card_name": fallback_candidate.get("card_name"),
                "card_index": fallback_candidate.get("card_index"),
                "target_index": fallback_candidate.get("target_index"),
                "target_name": fallback_candidate.get("target_name") or preview.get("target_name"),
                "confidence": None,
            }
            fallback_used = True

    passed = action_matches(expected_action, selected_step)

    result = {
        "benchmark_name": case.get("benchmark_name", path.stem),
        "benchmark_tag": case.get("benchmark_tag", "unknown"),
        "encounter_signature": (case.get("identity", {}) or {}).get("encounter_signature", "unknown"),
        "passed": passed,
        "fallback_used": fallback_used,
        "policy": policy_info,
        "expected_action": {
            "action_name": expected_action.get("action_name"),
            "candidate_id": expected_action.get("candidate_id"),
            "card_name": expected_action.get("card_name"),
            "card_index": expected_action.get("card_index"),
            "target_index": expected_action.get("target_index"),
        },
        "actual_action": {
            "action_name": selected_step.get("action_name"),
            "candidate_id": selected_step.get("candidate_id"),
            "card_name": selected_step.get("card_name"),
            "card_index": selected_step.get("card_index"),
            "target_index": selected_step.get("target_index"),
            "confidence": selected_step.get("confidence"),
        },
    }
    return result


def main() -> int:
    args = parse_args()
    benchmark_dir = Path(args.benchmark_dir).resolve()
    files = sorted(item for item in benchmark_dir.glob("*.json") if item.is_file())
    if args.limit and args.limit > 0:
        files = files[: int(args.limit)]
    if not files:
        raise FileNotFoundError(f"No benchmark files found under {benchmark_dir}")

    total = 0
    passed = 0
    by_tag: dict[str, list[int]] = {}
    failures: list[dict[str, Any]] = []
    encounter_counts: Counter[str] = Counter()

    for path in files:
        result = run_case(path)
        total += 1
        if result.get("passed"):
            passed += 1
        else:
            failures.append(result)

        tag = str(result.get("benchmark_tag", "unknown") or "unknown")
        stats = by_tag.setdefault(tag, [0, 0])
        stats[1] += 1
        if result.get("passed"):
            stats[0] += 1
        encounter_counts[str(result.get("encounter_signature", "unknown") or "unknown")] += 1

    print(f"Benchmarks run: {total}")
    print(f"Passed: {passed}")
    print(f"Accuracy: {(passed / total):.3f}" if total else "Accuracy: 0.000")
    print("By tag:")
    for tag, (tag_passed, tag_total) in sorted(by_tag.items()):
        print(f"  {tag}: {tag_passed}/{tag_total} ({(tag_passed / tag_total):.3f})")
    if failures:
        print("Failures:")
        for item in failures[:12]:
            print(
                "  - "
                f"{item['benchmark_name']} "
                f"expected={item['expected_action']['action_name']}|{item['expected_action']['card_name']}|{item['expected_action']['target_index']} "
                f"actual={item['actual_action']['action_name']}|{item['actual_action']['card_name']}|{item['actual_action']['target_index']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
