from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
DEFAULT_CAPTURE_DIR = ADAPTER_DIR / "fixtures" / "captured" / "live_coach"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config
from runtime_layout import TRUE_RL_BRIDGE_REPORT_DIR

DEFAULT_OUTPUT_DIR = TRUE_RL_BRIDGE_REPORT_DIR

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import skills  # noqa: E402
from combat_pile_memory import reset_live_combat_pile_memory  # noqa: E402
from true_rl_combat_bridge import build_true_rl_combat_bundle  # noqa: E402


def ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate whether captured STS2 combat states are ready for the true-RL combat bridge."
    )
    parser.add_argument(
        "--fixture",
        action="append",
        default=[],
        help="Specific fixture JSON file or directory. Can be repeated.",
    )
    parser.add_argument(
        "--capture-dir",
        default=str(DEFAULT_CAPTURE_DIR),
        help="Default capture directory when --fixture is omitted.",
    )
    parser.add_argument(
        "--latest-only",
        action="store_true",
        help="Warm the pile tracker with recent context but report only the latest combat fixture.",
    )
    parser.add_argument(
        "--history-context",
        type=int,
        default=20,
        help="When using --latest-only, keep this many recent files as tracker context. Default is 20.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional max number of combat fixtures to validate.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for latest_report.json and latest_report.md.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def collect_files(args: argparse.Namespace) -> list[Path]:
    requested = [Path(item).resolve() for item in list(args.fixture or []) if str(item).strip()]
    if not requested:
        requested = [Path(args.capture_dir).resolve()]

    files: list[Path] = []
    for path in requested:
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(sorted(item.resolve() for item in path.rglob("*.json") if item.is_file()))

    files = sorted({str(path): path for path in files}.values(), key=lambda item: item.stat().st_mtime)
    if args.latest_only and files:
        context_size = max(1, int(args.history_context or 1))
        return files[-context_size:]
    if args.limit and args.limit > 0:
        return files[: int(args.limit)]
    return files


def unwrap_state(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict) and isinstance(payload.get("state"), dict):
        return payload["state"]
    return payload if isinstance(payload, dict) else {}


def has_alive_combat_enemies(state: dict[str, Any]) -> bool:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    return any(isinstance(enemy, dict) and bool(enemy.get("is_alive", True)) for enemy in enemies)


def build_report_row(path: Path) -> dict[str, Any] | None:
    payload = load_json(path)
    state = unwrap_state(payload)
    if str(state.get("screen", "UNKNOWN")).upper() != "COMBAT":
        return None
    if not has_alive_combat_enemies(state):
        return None

    rl_payload = skills.query_combat_rl_state(request_state=state)
    bundle = build_true_rl_combat_bundle(payload if isinstance(payload, dict) else state, rl_bundle=rl_payload if isinstance(rl_payload, dict) else None)
    if not bundle:
        return None

    readiness = bundle.get("readiness", {}) if isinstance(bundle.get("readiness"), dict) else {}
    identity = bundle.get("identity", {}) if isinstance(bundle.get("identity"), dict) else {}
    return {
        "fixture_path": str(path),
        "turn": identity.get("turn"),
        "floor": identity.get("floor"),
        "character_id": identity.get("character_id"),
        "encounter_signature": identity.get("encounter_signature"),
        "training_stage": readiness.get("training_stage"),
        "step_policy_ready": bool(readiness.get("step_policy_ready")),
        "lookahead_ready": bool(readiness.get("lookahead_ready")),
        "blocking_issues": list(readiness.get("blocking_issues", []) or []),
        "warnings": list(readiness.get("warnings", []) or []),
        "candidate_count": len(list(bundle.get("action_candidates", []) or [])),
        "enemy_count": len(list(bundle.get("enemies", []) or [])),
        "hand_count": len(list(bundle.get("hand_cards", []) or [])),
        "deck_count": len(list(bundle.get("deck_cards", []) or [])),
        "draw_pile_known_count": len(list(((bundle.get("piles", {}) if isinstance(bundle.get("piles"), dict) else {}).get("draw_cards", []) or []))),
        "discard_pile_known_count": len(list(((bundle.get("piles", {}) if isinstance(bundle.get("piles"), dict) else {}).get("discard_cards", []) or []))),
        "exhaust_pile_known_count": len(list(((bundle.get("piles", {}) if isinstance(bundle.get("piles"), dict) else {}).get("exhaust_cards", []) or []))),
        "pile_source": ((bundle.get("piles", {}) if isinstance(bundle.get("piles"), dict) else {}).get("source")),
        "pile_exact": bool(((bundle.get("piles", {}) if isinstance(bundle.get("piles"), dict) else {}).get("exact", False))),
        "pile_history_depth": ((bundle.get("piles", {}) if isinstance(bundle.get("piles"), dict) else {}).get("history_depth")),
    }


def write_outputs(output_dir: Path, report: dict[str, Any]) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest_report.json"
    md_path = output_dir / "latest_report.md"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8-sig")

    summary = report.get("summary", {}) if isinstance(report.get("summary"), dict) else {}
    rows = list(report.get("rows", []) or [])
    lines = [
        "# True RL Combat Bridge Report",
        "",
        f"- fixtures_scanned: {summary.get('fixtures_scanned', 0)}",
        f"- combat_fixtures: {summary.get('combat_fixtures', 0)}",
        f"- step_policy_ready: {summary.get('step_policy_ready', 0)}",
        f"- lookahead_ready: {summary.get('lookahead_ready', 0)}",
        f"- avg_candidate_count: {summary.get('avg_candidate_count', 0.0)}",
        "",
        "## Top Gaps",
        "",
    ]

    for label, count in list((summary.get("gap_counts", {}) or {}).items()):
        lines.append(f"- {label}: {count}")

    lines.extend(["", "## Sample Rows", ""])
    for row in rows[:20]:
        lines.append(
            f"- stage={row.get('training_stage')} turn={row.get('turn')} candidates={row.get('candidate_count')} "
            f"deck={row.get('deck_count')} draw_known={row.get('draw_pile_known_count')} "
            f"discard_known={row.get('discard_pile_known_count')} exhaust_known={row.get('exhaust_pile_known_count')} "
            f"pile_source={row.get('pile_source', '')} exact={row.get('pile_exact')} "
            f"history={row.get('pile_history_depth', 0)} path={row.get('fixture_path')}"
        )
        if row.get("blocking_issues"):
            lines.append("  blocking: " + ", ".join(str(item) for item in row.get("blocking_issues", [])))
        if row.get("warnings"):
            lines.append("  warnings: " + ", ".join(str(item) for item in row.get("warnings", [])))

    md_path.write_text("\n".join(lines), encoding="utf-8-sig")
    return json_path, md_path


def main() -> int:
    ensure_utf8_stdio()
    args = parse_args()
    files = collect_files(args)
    if not files:
        raise FileNotFoundError("No fixture files found for validation.")
    reset_live_combat_pile_memory()

    all_rows: list[dict[str, Any]] = []
    combat_fixtures = 0

    for path in files:
        try:
            row = build_report_row(path)
        except Exception as exc:
            all_rows.append(
                {
                    "fixture_path": str(path),
                    "training_stage": "load_failed",
                    "step_policy_ready": False,
                    "lookahead_ready": False,
                    "blocking_issues": [f"load_or_build_failed:{exc.__class__.__name__}"],
                    "warnings": [],
                    "candidate_count": 0,
                    "enemy_count": 0,
                    "hand_count": 0,
                    "deck_count": 0,
                    "draw_pile_known_count": 0,
                    "discard_pile_known_count": 0,
                    "exhaust_pile_known_count": 0,
                    "pile_source": "",
                    "pile_exact": False,
                    "pile_history_depth": 0,
                }
            )
            continue
        if not isinstance(row, dict):
            continue
        combat_fixtures += 1
        all_rows.append(row)

    rows = list(all_rows[-1:]) if args.latest_only and all_rows else list(all_rows)
    gap_counts: Counter[str] = Counter()
    for row in rows:
        for item in list(row.get("blocking_issues", []) or []):
            gap_counts[str(item)] += 1
        for item in list(row.get("warnings", []) or []):
            gap_counts[str(item)] += 1

    avg_candidate_count = 0.0
    if rows:
        avg_candidate_count = round(
            sum(float(row.get("candidate_count", 0) or 0) for row in rows) / float(len(rows)),
            2,
        )

    summary = {
        "fixtures_scanned": len(files),
        "combat_fixtures": len(rows),
        "step_policy_ready": sum(1 for row in rows if row.get("step_policy_ready")),
        "lookahead_ready": sum(1 for row in rows if row.get("lookahead_ready")),
        "avg_candidate_count": avg_candidate_count,
        "gap_counts": dict(gap_counts.most_common()),
    }
    report = {
        "summary": summary,
        "rows": rows,
    }

    json_path, md_path = write_outputs(Path(args.output_dir).resolve(), report)

    print(f"Fixtures scanned: {summary['fixtures_scanned']}")
    print(f"Combat fixtures: {summary['combat_fixtures']}")
    print(f"Step-policy ready: {summary['step_policy_ready']}")
    print(f"Lookahead ready: {summary['lookahead_ready']}")
    print(f"Average candidate count: {summary['avg_candidate_count']}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")
    if gap_counts:
        print("Top gaps:")
        for label, count in gap_counts.most_common(10):
            print(f"  - {label}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
