from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config

from runtime_layout import COMBAT_MLP_CANDIDATE_POLICY, COMBAT_MLP_POLICY, COMBAT_RL_DATASET, EVAL_REPORT_DIR


DEFAULT_OUTPUT_JSON = EVAL_REPORT_DIR / "combat_policy_ab_compare.json"
DEFAULT_OUTPUT_MD = EVAL_REPORT_DIR / "combat_policy_ab_compare.md"
DEFAULT_EVALUATE_SCRIPT = ADAPTER_DIR / "scripts" / "evaluate_combat_rl_policy.py"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate and compare two combat policies on the same dataset. "
            "Outputs machine-readable JSON and a concise markdown summary."
        )
    )
    parser.add_argument("--dataset", default=str(COMBAT_RL_DATASET), help="Combat RL dataset JSONL.")
    parser.add_argument("--policy-a", default=str(COMBAT_MLP_POLICY), help="Baseline policy path.")
    parser.add_argument("--policy-b", default=str(COMBAT_MLP_CANDIDATE_POLICY), help="Candidate policy path.")
    parser.add_argument("--label-a", default="promoted", help="Display name for policy-a.")
    parser.add_argument("--label-b", default="candidate", help="Display name for policy-b.")
    parser.add_argument(
        "--focus-intent",
        action="append",
        default=["output_mid_loss", "transition_setup", "cycle_setup", "output_zero_loss"],
        help="Turn-intent slice key to include in comparison. Can be repeated.",
    )
    parser.add_argument(
        "--focus-tag",
        action="append",
        default=["live_coach", "piles_present", "pressure_none", "pressure_high", "multi_enemy", "single_enemy"],
        help="Capture tag slice key to include in comparison. Can be repeated.",
    )
    parser.add_argument("--min-group-size", type=int, default=2, help="Pass-through to evaluate script.")
    parser.add_argument(
        "--evaluate-script",
        default=str(DEFAULT_EVALUATE_SCRIPT),
        help="Path to evaluate_combat_rl_policy.py.",
    )
    parser.add_argument("--output-json", default=str(DEFAULT_OUTPUT_JSON), help="Output JSON report path.")
    parser.add_argument("--output-md", default=str(DEFAULT_OUTPUT_MD), help="Output markdown report path.")
    return parser.parse_args()


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object in {path}.")
    return payload


def _norm_keys(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in values:
        key = str(raw or "").strip()
        if not key:
            continue
        low = key.lower()
        if low in seen:
            continue
        seen.add(low)
        ordered.append(key)
    return ordered


def _index_breakdown(rows: Any) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    if not isinstance(rows, list):
        return indexed
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key", "") or "").strip()
        if not key:
            continue
        indexed[key.lower()] = row
    return indexed


def _breakdown_value(report: dict[str, Any], field: str, key: str) -> dict[str, Any]:
    index = _index_breakdown(report.get(field))
    row = index.get(str(key or "").strip().lower())
    if not row:
        return {"accuracy": None, "total": 0, "correct": 0}
    return {
        "accuracy": row.get("accuracy"),
        "total": int(row.get("total", 0) or 0),
        "correct": int(row.get("correct", 0) or 0),
    }


def _metric(report: dict[str, Any], key: str) -> float | None:
    value = report.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def run_eval(
    *,
    evaluate_script: Path,
    dataset: Path,
    policy: Path,
    output_json: Path,
    min_group_size: int,
) -> dict[str, Any]:
    command = [
        sys.executable,
        str(evaluate_script),
        "--input",
        str(dataset),
        "--policy",
        str(policy),
        "--min-group-size",
        str(max(1, int(min_group_size))),
        "--output-json",
        str(output_json),
    ]
    subprocess.run(command, check=True)
    return load_json(output_json)


def _delta(new_value: float | None, old_value: float | None) -> float | None:
    if new_value is None or old_value is None:
        return None
    return float(new_value) - float(old_value)


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.4f}"


def _fmt_delta(value: float | None) -> str:
    if value is None:
        return "-"
    sign = "+" if value >= 0 else ""
    return f"{sign}{value:.4f}"


def build_comparison(
    *,
    report_a: dict[str, Any],
    report_b: dict[str, Any],
    label_a: str,
    label_b: str,
    focus_intents: list[str],
    focus_tags: list[str],
) -> dict[str, Any]:
    headline_keys = [
        "accuracy",
        "pairwise_accuracy",
        "top3_accuracy",
        "avg_regret_weighted_error",
    ]
    headline: list[dict[str, Any]] = []
    for key in headline_keys:
        value_a = _metric(report_a, key)
        value_b = _metric(report_b, key)
        headline.append(
            {
                "metric": key,
                label_a: value_a,
                label_b: value_b,
                "delta_b_minus_a": _delta(value_b, value_a),
            }
        )

    intent_rows: list[dict[str, Any]] = []
    for key in focus_intents:
        a = _breakdown_value(report_a, "accuracy_by_turn_intent_class", key)
        b = _breakdown_value(report_b, "accuracy_by_turn_intent_class", key)
        intent_rows.append(
            {
                "key": key,
                label_a: a,
                label_b: b,
                "delta_b_minus_a": _delta(
                    b["accuracy"] if isinstance(b["accuracy"], (int, float)) else None,
                    a["accuracy"] if isinstance(a["accuracy"], (int, float)) else None,
                ),
            }
        )

    tag_rows: list[dict[str, Any]] = []
    for key in focus_tags:
        a = _breakdown_value(report_a, "accuracy_by_capture_tag", key)
        b = _breakdown_value(report_b, "accuracy_by_capture_tag", key)
        tag_rows.append(
            {
                "key": key,
                label_a: a,
                label_b: b,
                "delta_b_minus_a": _delta(
                    b["accuracy"] if isinstance(b["accuracy"], (int, float)) else None,
                    a["accuracy"] if isinstance(a["accuracy"], (int, float)) else None,
                ),
            }
        )

    return {
        "compared_at": datetime.now(timezone.utc).isoformat(),
        "labels": {"a": label_a, "b": label_b},
        "rows": {
            "dataset_rows": int(report_b.get("rows", report_a.get("rows", 0)) or 0),
            "evaluated_a": int(report_a.get("evaluated", 0) or 0),
            "evaluated_b": int(report_b.get("evaluated", 0) or 0),
        },
        "headline_metrics": headline,
        "focus_intent_metrics": intent_rows,
        "focus_tag_metrics": tag_rows,
    }


def build_markdown(comparison: dict[str, Any]) -> str:
    labels = comparison.get("labels", {})
    label_a = str(labels.get("a", "a") or "a")
    label_b = str(labels.get("b", "b") or "b")
    lines: list[str] = []
    lines.append("# Combat Policy A/B Compare")
    lines.append("")
    lines.append(f"- compared_at_utc: {comparison.get('compared_at', '')}")
    rows = comparison.get("rows", {}) if isinstance(comparison.get("rows"), dict) else {}
    lines.append(f"- dataset_rows: {rows.get('dataset_rows', 0)}")
    lines.append("")
    lines.append("## Headline Metrics")
    lines.append("")
    lines.append(f"| metric | {label_a} | {label_b} | delta (b-a) |")
    lines.append("|---|---:|---:|---:|")
    for row in list(comparison.get("headline_metrics", []) or []):
        if not isinstance(row, dict):
            continue
        lines.append(
            f"| {row.get('metric', '')} | {_fmt(row.get(label_a))} | {_fmt(row.get(label_b))} | {_fmt_delta(row.get('delta_b_minus_a'))} |"
        )

    lines.append("")
    lines.append("## Focus Intent Metrics")
    lines.append("")
    lines.append(f"| intent | {label_a} | {label_b} | delta (b-a) |")
    lines.append("|---|---:|---:|---:|")
    for row in list(comparison.get("focus_intent_metrics", []) or []):
        if not isinstance(row, dict):
            continue
        a = row.get(label_a, {}) if isinstance(row.get(label_a), dict) else {}
        b = row.get(label_b, {}) if isinstance(row.get(label_b), dict) else {}
        lines.append(
            f"| {row.get('key', '')} | {_fmt(a.get('accuracy'))} | {_fmt(b.get('accuracy'))} | {_fmt_delta(row.get('delta_b_minus_a'))} |"
        )

    lines.append("")
    lines.append("## Focus Capture-Tag Metrics")
    lines.append("")
    lines.append(f"| tag | {label_a} | {label_b} | delta (b-a) |")
    lines.append("|---|---:|---:|---:|")
    for row in list(comparison.get("focus_tag_metrics", []) or []):
        if not isinstance(row, dict):
            continue
        a = row.get(label_a, {}) if isinstance(row.get(label_a), dict) else {}
        b = row.get(label_b, {}) if isinstance(row.get(label_b), dict) else {}
        lines.append(
            f"| {row.get('key', '')} | {_fmt(a.get('accuracy'))} | {_fmt(b.get('accuracy'))} | {_fmt_delta(row.get('delta_b_minus_a'))} |"
        )

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    args = parse_args()
    dataset = Path(args.dataset).resolve()
    policy_a = Path(args.policy_a).resolve()
    policy_b = Path(args.policy_b).resolve()
    evaluate_script = Path(args.evaluate_script).resolve()
    output_json = Path(args.output_json).resolve()
    output_md = Path(args.output_md).resolve()
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_md.parent.mkdir(parents=True, exist_ok=True)

    tmp_a = output_json.parent / f"{output_json.stem}_{str(args.label_a).strip().lower()}_eval.tmp.json"
    tmp_b = output_json.parent / f"{output_json.stem}_{str(args.label_b).strip().lower()}_eval.tmp.json"

    report_a = run_eval(
        evaluate_script=evaluate_script,
        dataset=dataset,
        policy=policy_a,
        output_json=tmp_a,
        min_group_size=int(args.min_group_size),
    )
    report_b = run_eval(
        evaluate_script=evaluate_script,
        dataset=dataset,
        policy=policy_b,
        output_json=tmp_b,
        min_group_size=int(args.min_group_size),
    )

    focus_intents = _norm_keys(list(args.focus_intent or []))
    focus_tags = _norm_keys(list(args.focus_tag or []))
    comparison = build_comparison(
        report_a=report_a,
        report_b=report_b,
        label_a=str(args.label_a),
        label_b=str(args.label_b),
        focus_intents=focus_intents,
        focus_tags=focus_tags,
    )
    output_json.write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8")
    output_md.write_text(build_markdown(comparison), encoding="utf-8")

    print(f"comparison_json={output_json}")
    print(f"comparison_md={output_md}")
    print(f"{args.label_a}.accuracy={_fmt(_metric(report_a, 'accuracy'))}")
    print(f"{args.label_b}.accuracy={_fmt(_metric(report_b, 'accuracy'))}")
    print(f"delta_accuracy_b_minus_a={_fmt_delta(_delta(_metric(report_b, 'accuracy'), _metric(report_a, 'accuracy')))}")

    for path in (tmp_a, tmp_b):
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
