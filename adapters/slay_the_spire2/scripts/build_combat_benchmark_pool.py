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
DEFAULT_OUTPUT_DIR = ADAPTER_DIR / "fixtures" / "combat_benchmarks"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

import skills  # noqa: E402
from combat_encounter_profile import detect_encounter_profile_from_candidates  # noqa: E402
from runtime_layout import COMBAT_TRANSITION_DATASET


DEFAULT_DATASET = COMBAT_TRANSITION_DATASET


PREFERRED_TAG_ORDER = (
    "lethal_push",
    "survive_block",
    "trade_hp_for_tempo",
    "power_setup",
    "draw_cycle",
    "exhaust_setup",
    "loop_setup",
    "turn_commit",
)

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a combat micro-benchmark pool from exported combat transition rows."
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_DATASET),
        help="Path to combat_transition_dataset.jsonl.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for benchmark fixture JSON files.",
    )
    parser.add_argument(
        "--per-tag-limit",
        type=int,
        default=6,
        help="Maximum benchmark cases to keep per benchmark tag.",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=0.6,
        help="Only keep transitions whose inferred action confidence meets this threshold.",
    )
    return parser.parse_args()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if not isinstance(payload, dict):
                raise ValueError(f"Line {line_number} is not a JSON object.")
            rows.append(payload)
    return rows


def slugify(value: Any) -> str:
    text = "".join(ch.lower() if ch.isalnum() else "_" for ch in str(value or "").strip())
    while "__" in text:
        text = text.replace("__", "_")
    return text.strip("_") or "benchmark"


def benchmark_tags(action: dict[str, Any], transition_summary: dict[str, Any]) -> list[str]:
    tags = [str(item).strip() for item in list(action.get("decision_tags", []) or []) if str(item).strip()]
    selected: list[str] = []
    for preferred in PREFERRED_TAG_ORDER:
        if preferred in tags:
            selected.append(preferred)
    if not selected:
        if bool(transition_summary.get("turn_advanced")):
            selected.append("turn_commit")
        elif str(action.get("action_name", "")) == "play_card":
            selected.append("general_play")
        else:
            selected.append("general_transition")
    return selected


def query_candidate_bundle(state: dict[str, Any]) -> dict[str, Any]:
    payload = skills.query_combat_rl_candidates(request_state=copy.deepcopy(state))
    return payload if isinstance(payload, dict) else {}


def choose_expected_candidate(candidates: list[dict[str, Any]], action: dict[str, Any]) -> dict[str, Any]:
    target_candidate_id = str(action.get("candidate_id", "") or "").strip()
    if target_candidate_id:
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            if str(candidate.get("candidate_id", "") or "").strip() == target_candidate_id:
                return candidate
    action_name = str(action.get("action_name", "") or "").strip()
    card_index = action.get("card_index")
    target_index = action.get("target_index")
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        if str(candidate.get("action_name", "") or "").strip() != action_name:
            continue
        if isinstance(card_index, int) and candidate.get("card_index") != card_index:
            continue
        if isinstance(target_index, int) and candidate.get("target_index") != target_index:
            continue
        return candidate
    return {}


def build_case(row: dict[str, Any], *, benchmark_tag: str) -> dict[str, Any]:
    action = dict(row.get("action", {}) or {})
    state_identity = dict((row.get("state_identity", {}) or {}).get("previous", {}) or {})
    transition_summary = dict(row.get("transition_summary", {}) or {})
    state = dict(row.get("before_state", {}) or {})
    candidate_bundle = query_candidate_bundle(state)
    candidates = [item for item in list(candidate_bundle.get("candidates", []) or []) if isinstance(item, dict)]
    expected_candidate = choose_expected_candidate(candidates, action)
    encounter_profile = detect_encounter_profile_from_candidates(candidates, combat_state=state)
    encounter = str(state_identity.get("encounter_signature", "") or "unknown_encounter")
    turn = state_identity.get("turn")
    transition_id = str(row.get("transition_id", "") or "")

    name = f"{benchmark_tag}__{slugify(encounter)}__turn_{turn}__{transition_id[:8]}"
    case = {
        "schema_version": "combat_benchmark_v1",
        "benchmark_name": name,
        "benchmark_tag": benchmark_tag,
        "source": {
            "transition_id": transition_id,
            "session_id": row.get("session_id"),
            "session_path": row.get("session_path"),
            "transition_index": row.get("transition_index"),
            "mode": row.get("mode"),
            "source_type": "transition_dataset",
        },
        "identity": state_identity,
        "encounter_context": encounter_profile,
        "encounter_profile": encounter_profile,
        "state": state,
        "expected_action": {
            "action_name": action.get("action_name"),
            "candidate_id": action.get("candidate_id"),
            "card_id": action.get("card_id"),
            "card_name": action.get("card_name"),
            "card_index": action.get("card_index"),
            "target_name": action.get("target_name"),
            "target_index": action.get("target_index"),
            "confidence": action.get("confidence"),
            "decision_tags": list(action.get("decision_tags", []) or []),
        },
        "expected_candidate": expected_candidate,
        "transition_summary": transition_summary,
        "notes": {
            "label_quality": action.get("label_quality"),
            "summary": action.get("summary"),
        },
    }
    return case


def main() -> int:
    args = parse_args()
    rows = load_jsonl(Path(args.input).resolve())
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    tag_counts: Counter[str] = Counter()
    written = 0
    for row in rows:
        action = dict(row.get("action", {}) or {})
        if str((row.get("previous_screen") or "")).upper() != "COMBAT":
            continue
        confidence = float(action.get("confidence", 0.0) or 0.0)
        if confidence < float(args.min_confidence):
            continue
        state = row.get("before_state")
        if not isinstance(state, dict) or str(state.get("screen", "")).upper() != "COMBAT":
            continue

        transition_summary = dict(row.get("transition_summary", {}) or {})
        for benchmark_tag in benchmark_tags(action, transition_summary):
            if tag_counts[benchmark_tag] >= int(args.per_tag_limit):
                continue
            case = build_case(row, benchmark_tag=benchmark_tag)
            path = output_dir / f"{slugify(case['benchmark_name'])}.json"
            path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8-sig")
            tag_counts[benchmark_tag] += 1
            written += 1
            break

    print(f"Rows scanned: {len(rows)}")
    print(f"Benchmarks written: {written}")
    print(f"Output dir: {output_dir}")
    if tag_counts:
        print("Benchmark tags:")
        for label, count in tag_counts.most_common():
            print(f"  - {label}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
