from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
DEFAULT_BENCHMARK_DIR = ADAPTER_DIR / "fixtures" / "combat_benchmarks"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
TRUE_RL_HINT_KEY = "_ow_true_rl_capture"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402
from runtime_layout import COMBAT_TRANSITION_DATASET, PARITY_CASE_DIR


DEFAULT_TRANSITION_DATASET = COMBAT_TRANSITION_DATASET
DEFAULT_OUTPUT_DIR = PARITY_CASE_DIR

from hash_public_combat_state import hash_public_combat_state


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build combat parity cases from benchmarks and transition rows.")
    parser.add_argument(
        "--transition-dataset",
        default=str(DEFAULT_TRANSITION_DATASET),
        help="Path to combat_transition_dataset.jsonl.",
    )
    parser.add_argument(
        "--benchmark-dir",
        default=str(DEFAULT_BENCHMARK_DIR),
        help="Directory containing combat benchmark fixtures.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for parity case JSON files.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional cap on parity cases to emit.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
    return rows


def slugify(value: Any) -> str:
    text = "".join(ch.lower() if ch.isalnum() else "_" for ch in str(value or "").strip())
    while "__" in text:
        text = text.replace("__", "_")
    return text.strip("_") or "parity_case"


def build_reference_public_snapshot(state: Any, snapshot: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(state, dict):
        return {}
    reference_state = copy.deepcopy(state)
    if snapshot and not isinstance(reference_state.get(TRUE_RL_HINT_KEY), dict):
        reference_state[TRUE_RL_HINT_KEY] = copy.deepcopy(snapshot)
    hashed = hash_public_combat_state(reference_state)
    public_state = dict(hashed.get("public_state", {}) or {}) if isinstance(hashed, dict) else {}
    if not public_state:
        return {}
    return {
        "hash": str(hashed.get("hash", "") or ""),
        "canonical_json": str(hashed.get("canonical_json", "{}") or "{}"),
        "public_state": public_state,
    }


def main() -> int:
    args = parse_args()
    transition_rows = load_jsonl(Path(args.transition_dataset).resolve())
    benchmark_files = sorted(item for item in Path(args.benchmark_dir).resolve().glob("*.json") if item.is_file())
    benchmark_by_transition: dict[str, dict[str, Any]] = {}
    for path in benchmark_files:
        payload = load_json(path)
        transition_id = str(((payload.get("source") or {}).get("transition_id", "") or "")).strip()
        if transition_id:
            benchmark_by_transition[transition_id] = payload

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    written = 0
    for row in transition_rows:
        transition_id = str(row.get("transition_id", "") or "").strip()
        if not transition_id:
            continue
        benchmark = benchmark_by_transition.get(transition_id, {})
        reference_true_rl = dict(row.get("true_rl", {}) or {})
        before_state = row.get("before_state")
        after_state = row.get("after_state")
        before_snapshot = dict(reference_true_rl.get("previous", {}) or {})
        after_snapshot = dict(reference_true_rl.get("next", {}) or {})
        if isinstance(before_state, dict) and before_snapshot:
            before_state = json.loads(json.dumps(before_state, ensure_ascii=False))
            if not isinstance(before_state.get(TRUE_RL_HINT_KEY), dict):
                before_state[TRUE_RL_HINT_KEY] = before_snapshot
        if isinstance(after_state, dict) and after_snapshot:
            after_state = json.loads(json.dumps(after_state, ensure_ascii=False))
            if not isinstance(after_state.get(TRUE_RL_HINT_KEY), dict):
                after_state[TRUE_RL_HINT_KEY] = after_snapshot
        reference_public_states = {
            "before": build_reference_public_snapshot(before_state, before_snapshot),
            "after": build_reference_public_snapshot(after_state, after_snapshot),
        }
        case = {
            "schema_version": "combat_parity_case_v1",
            "case_id": slugify(f"{transition_id}_{(benchmark.get('benchmark_tag') or 'case') if isinstance(benchmark, dict) else 'case'}"),
            "transition_id": transition_id,
            "benchmark_name": benchmark.get("benchmark_name", "") if isinstance(benchmark, dict) else "",
            "benchmark_tag": benchmark.get("benchmark_tag", "") if isinstance(benchmark, dict) else "",
            "identity": dict((row.get("state_identity", {}) or {}).get("previous", {}) or {}),
            "expected_action": dict(row.get("action", {}) or {}),
            "trace": [
                {
                    "label": "before",
                    "state": before_state,
                },
                {
                    "label": "after",
                    "state": after_state,
                },
            ],
            "reference_transition_summary": dict(row.get("transition_summary", {}) or {}),
            "reference_hashes": dict(row.get("state_hashes", {}) or {}),
            "reference_true_rl": reference_true_rl,
            "reference_public_states": reference_public_states,
        }
        path = output_dir / f"{case['case_id']}.json"
        path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8-sig")
        written += 1
        if args.limit and args.limit > 0 and written >= int(args.limit):
            break

    print(f"Transition rows scanned: {len(transition_rows)}")
    print(f"Parity cases written: {written}")
    print(f"Output dir: {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
