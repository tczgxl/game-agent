from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
FIXTURE_PATH = ADAPTER_DIR / "fixtures" / "fast_decision_smoke.json"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import skills  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run offline STS2 smoke checks for local fast decisions.")
    parser.add_argument(
        "--fixture",
        default=str(FIXTURE_PATH),
        help="Path to the smoke fixture JSON file. Defaults to adapters/slay_the_spire2/fixtures/fast_decision_smoke.json.",
    )
    return parser.parse_args()


def load_scenarios(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, list):
        raise ValueError("Fixture root must be a list.")
    return payload


def install_mock_state(state: dict) -> None:
    state_copy = copy.deepcopy(state)
    skills.api_layer.get_game_state = lambda: copy.deepcopy(state_copy)
    skills.api_layer.get_available_actions_details = lambda: []


def check_subset(actual, expected, path: str = "") -> list[str]:
    errors: list[str] = []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path or 'value'} expected dict, got {type(actual).__name__}"]
        for key, expected_value in expected.items():
            child_path = f"{path}.{key}" if path else str(key)
            errors.extend(check_subset(actual.get(key), expected_value, child_path))
        return errors

    if actual != expected:
        errors.append(f"{path or 'value'} expected {expected!r}, got {actual!r}")
    return errors


def summarize_result(result: dict | None) -> str:
    if not isinstance(result, dict):
        return "None"

    keys = (
        "type",
        "label",
        "action_name",
        "option_index",
        "card_index",
        "target_index",
        "confidence",
    )
    parts = []
    for key in keys:
        if key in result and result.get(key) is not None:
            parts.append(f"{key}={result.get(key)!r}")
    return ", ".join(parts) or "dict"


def run_builder_check(scenario: dict) -> tuple[bool, str]:
    builder_name = str(scenario.get("builder", "")).strip()
    if not builder_name:
        return True, "builder skipped"

    builder = getattr(skills, builder_name, None)
    if not callable(builder):
        return False, f"missing builder {builder_name}"

    state = copy.deepcopy(scenario["state"])
    result = builder(state)
    if result is None:
        return False, f"{builder_name} returned None"

    expected = scenario.get("builder_expect", {})
    errors = check_subset(result, expected)
    if errors:
        return False, "; ".join(errors) + f" | actual: {summarize_result(result)}"

    return True, summarize_result(result)


def run_fast_path_check(scenario: dict) -> tuple[bool, str]:
    expected = scenario.get("fast_path_expect")
    if not isinstance(expected, dict):
        return True, "fast_path skipped"

    response = skills.try_fast_response(
        user_text=str(scenario.get("user_text", "")),
        interaction_mode=str(scenario.get("interaction_mode", "advisor")),
        action_permission=str(scenario.get("action_permission", "analysis_only")),
    )
    if response is None:
        return False, "try_fast_response returned None"

    meta_expect = expected.get("meta", {})
    errors = check_subset(response.get("meta"), meta_expect, "meta")
    if expected.get("reply_nonempty") and not str(response.get("reply", "")).strip():
        errors.append("reply expected non-empty, got empty string")

    if errors:
        meta_summary = summarize_result(response.get("meta"))
        return False, "; ".join(errors) + f" | actual meta: {meta_summary}"

    return True, summarize_result(response.get("meta"))


def main() -> int:
    args = parse_args()
    fixture_path = Path(args.fixture).resolve()
    scenarios = load_scenarios(fixture_path)
    original_get_game_state = skills.api_layer.get_game_state
    original_get_available_actions_details = skills.api_layer.get_available_actions_details

    passed = 0
    total = 0

    try:
        for scenario in scenarios:
            name = str(scenario.get("name", "unnamed"))
            install_mock_state(scenario["state"])

            builder_ok, builder_message = run_builder_check(scenario)
            total += 1
            if builder_ok:
                passed += 1
                print(f"[PASS] builder   {name}: {builder_message}")
            else:
                print(f"[FAIL] builder   {name}: {builder_message}")

            fast_ok, fast_message = run_fast_path_check(scenario)
            total += 1
            if fast_ok:
                passed += 1
                print(f"[PASS] fast_path {name}: {fast_message}")
            else:
                print(f"[FAIL] fast_path {name}: {fast_message}")
    finally:
        skills.api_layer.get_game_state = original_get_game_state
        skills.api_layer.get_available_actions_details = original_get_available_actions_details

    print(f"\nFixture: {fixture_path}")
    print(f"Summary: {passed}/{total} checks passed.")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
