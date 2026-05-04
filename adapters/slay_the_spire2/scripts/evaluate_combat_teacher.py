from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
DEFAULT_BENCHMARK_DIR = ADAPTER_DIR / "fixtures" / "combat_benchmarks"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

import skills  # noqa: E402
from runtime_layout import COMBAT_TEACHER_EVAL_REPORT


DEFAULT_REPORT_JSON = COMBAT_TEACHER_EVAL_REPORT


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate the one-turn combat teacher on benchmark fixtures."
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
    parser.add_argument(
        "--encounter-profile",
        action="append",
        default=[],
        help="Only run cases whose encounter_profile.profile_id matches one of these values.",
    )
    parser.add_argument(
        "--report-json",
        default=str(DEFAULT_REPORT_JSON),
        help="Optional JSON report output path.",
    )
    return parser.parse_args()


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(f"Benchmark file is not a JSON object: {path}")
    return payload


def case_encounter_profile(case: dict[str, Any]) -> dict[str, Any]:
    profile = case.get("encounter_profile")
    if not isinstance(profile, dict):
        profile = case.get("encounter_context", {})
    return dict(profile or {})


def profile_id(profile: dict[str, Any]) -> str:
    return str(profile.get("profile_id", "") or "generic_visible_rollout")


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

    teacher = skills.query_combat_teacher_solution(request_state=copy.deepcopy(state))
    best_action = dict(teacher.get("best_action", {}) or {}) if isinstance(teacher, dict) else {}
    teacher_encounter_profile = dict(teacher.get("encounter_profile", {}) or {}) if isinstance(teacher, dict) else {}
    benchmark_encounter_context = case_encounter_profile(case)
    expected_action = dict(case.get("expected_action", {}) or {})
    passed = action_matches(expected_action, best_action)

    return {
        "benchmark_name": case.get("benchmark_name", path.stem),
        "benchmark_tag": case.get("benchmark_tag", "unknown"),
        "encounter_signature": (case.get("identity", {}) or {}).get("encounter_signature", "unknown"),
        "benchmark_encounter_profile": benchmark_encounter_context.get("profile_id"),
        "teacher_encounter_profile": teacher_encounter_profile.get("profile_id"),
        "encounter_profile_match": (
            str(benchmark_encounter_context.get("profile_id", "") or "").strip()
            == str(teacher_encounter_profile.get("profile_id", "") or "").strip()
            if str(benchmark_encounter_context.get("profile_id", "") or "").strip()
            else None
        ),
        "passed": passed,
        "teacher_solver": teacher.get("solver") if isinstance(teacher, dict) else None,
        "expected_action": {
            "action_name": expected_action.get("action_name"),
            "candidate_id": expected_action.get("candidate_id"),
            "card_name": expected_action.get("card_name"),
            "card_index": expected_action.get("card_index"),
            "target_index": expected_action.get("target_index"),
        },
        "actual_action": {
            "action_name": best_action.get("action_name"),
            "candidate_id": best_action.get("candidate_id"),
            "card_name": best_action.get("card_name"),
            "card_index": best_action.get("card_index"),
            "target_index": best_action.get("target_index"),
            "regret": best_action.get("regret"),
        },
        "search_metadata": dict((teacher.get("search_metadata", {}) if isinstance(teacher, dict) else {}) or {}),
    }


def iso_timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")


def write_report_json(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8-sig")


def main() -> int:
    args = parse_args()
    benchmark_dir = Path(args.benchmark_dir).resolve()
    files = sorted(item for item in benchmark_dir.glob("*.json") if item.is_file())
    allowed_profiles = {
        str(value).strip()
        for value in list(args.encounter_profile or [])
        if str(value).strip()
    }
    if allowed_profiles:
        files = [
            path
            for path in files
            if profile_id(case_encounter_profile(load_json(path))) in allowed_profiles
        ]
    if args.limit and args.limit > 0:
        files = files[: int(args.limit)]
    if not files:
        raise FileNotFoundError(f"No benchmark files found under {benchmark_dir}")

    total = 0
    passed = 0
    by_tag: dict[str, list[int]] = {}
    by_benchmark_profile: dict[str, list[int]] = {}
    failures: list[dict[str, Any]] = []
    solver_counts: Counter[str] = Counter()
    profile_match_counts: Counter[str] = Counter()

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
        benchmark_profile = str(result.get("benchmark_encounter_profile", "unknown") or "unknown")
        profile_stats = by_benchmark_profile.setdefault(benchmark_profile, [0, 0])
        profile_stats[1] += 1
        if result.get("passed"):
            profile_stats[0] += 1
        solver_counts[str(result.get("teacher_solver", "unknown") or "unknown")] += 1
        match_key = "unknown"
        if result.get("encounter_profile_match") is True:
            match_key = "matched"
        elif result.get("encounter_profile_match") is False:
            match_key = "mismatched"
        profile_match_counts[match_key] += 1

    print(f"Benchmarks run: {total}")
    print(f"Passed: {passed}")
    print(f"Accuracy: {(passed / total):.3f}" if total else "Accuracy: 0.000")
    print("By tag:")
    for tag, (tag_passed, tag_total) in sorted(by_tag.items()):
        print(f"  {tag}: {tag_passed}/{tag_total} ({(tag_passed / tag_total):.3f})")
    if by_benchmark_profile:
        print("By benchmark encounter profile:")
        for profile, (profile_passed, profile_total) in sorted(by_benchmark_profile.items()):
            print(f"  {profile}: {profile_passed}/{profile_total} ({(profile_passed / profile_total):.3f})")
    if solver_counts:
        print("Teacher solvers:")
        for label, count in solver_counts.most_common():
            print(f"  - {label}: {count}")
    if profile_match_counts:
        print("Encounter profile detection:")
        for label, count in profile_match_counts.most_common():
            print(f"  - {label}: {count}")
    if failures:
        print("Failures:")
        for item in failures[:12]:
            print(
                "  - "
                f"{item['benchmark_name']} "
                f"profile={item.get('benchmark_encounter_profile')}->{item.get('teacher_encounter_profile')} "
                f"expected={item['expected_action']['action_name']}|{item['expected_action']['card_name']}|{item['expected_action']['target_index']} "
                f"actual={item['actual_action']['action_name']}|{item['actual_action']['card_name']}|{item['actual_action']['target_index']}"
            )

    report = {
        "generated_at": iso_timestamp(),
        "benchmark_dir": str(benchmark_dir),
        "encounter_profile_filter": sorted(allowed_profiles),
        "benchmarks_run": total,
        "passed": passed,
        "accuracy": round((passed / total), 4) if total else 0.0,
        "by_tag": {
            tag: {
                "passed": tag_passed,
                "total": tag_total,
                "accuracy": round((tag_passed / tag_total), 4) if tag_total else 0.0,
            }
            for tag, (tag_passed, tag_total) in sorted(by_tag.items())
        },
        "by_benchmark_encounter_profile": {
            profile: {
                "passed": profile_passed,
                "total": profile_total,
                "accuracy": round((profile_passed / profile_total), 4) if profile_total else 0.0,
            }
            for profile, (profile_passed, profile_total) in sorted(by_benchmark_profile.items())
        },
        "solver_counts": dict(solver_counts.most_common()),
        "encounter_profile_match_counts": dict(profile_match_counts.most_common()),
        "failures": failures,
    }
    if str(args.report_json).strip():
        report_path = Path(args.report_json).resolve()
        write_report_json(report_path, report)
        print(f"JSON report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
