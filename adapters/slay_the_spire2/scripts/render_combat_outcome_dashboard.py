from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
PROJECT_ROOT = ADAPTER_DIR.parent.parent
SVG_NAME = "latest.svg"
JSON_NAME = "latest.json"
MARKDOWN_NAME = "latest.md"
HTML_NAME = "index.html"
TIER_ORDER = ("weak", "normal", "elite", "boss")
TIER_LABELS = {
    "weak": "Weak",
    "normal": "Normal",
    "elite": "Elite",
    "boss": "Boss",
}
OUTCOME_ORDER = ("win", "loss", "truncated")
OUTCOME_LABELS = {
    "win": "Win",
    "loss": "Loss",
    "truncated": "Truncated",
}
OUTCOME_COLORS = {
    "win": "#37C871",
    "loss": "#FF6678",
    "truncated": "#F5C45B",
}
PANEL_BACKGROUND = "#171C22"
CARD_BACKGROUND = "#0F1318"
GRID_COLOR = "#2D3642"
TEXT_COLOR = "#E6EDF5"
MUTED_TEXT_COLOR = "#93A4B8"
BOSS_TOKENS = (
    "Slime Boss",
    "The Guardian",
    "Guardian",
    "Hexaghost",
    "The Collector",
    "Collector",
    "Bronze Automaton",
    "Champ",
    "Awakened One",
    "Time Eater",
    "Donu",
    "Deca",
    "Corrupt Heart",
    "Heart",
    "史莱姆老大",
    "守护者",
    "六火幽魂",
    "收藏家",
    "青铜机械体",
    "冠军",
    "觉醒者",
    "时间吞噬者",
    "多努",
    "德卡",
    "心脏",
)
ELITE_TOKENS = (
    "Gremlin Nob",
    "Nob",
    "Lagavulin",
    "Sentries",
    "Book of Stabbing",
    "Taskmaster",
    "Gremlin Leader",
    "Reptomancer",
    "Giant Head",
    "Nemesis",
    "地精大块头",
    "乐加维林",
    "哨兵",
    "持刀之书",
    "监督者",
    "地精头目",
    "蛇发术士",
    "巨头",
    "复仇幽魂",
)
WEAK_TOKENS = (
    "Jaw Worm",
    "Louse",
    "Slime",
    "Cultist",
    "Fuzzy Worm",
    "Tadpole",
    "Shrinker Beetle",
    "Sludge Spitter",
    "Seapunk",
    "Thieving Hopper",
    "Thief",
    "史莱姆",
    "虱子",
    "颚虫",
    "教徒",
    "毛毛虫",
    "蝌蚪",
    "缩身甲虫",
    "淤泥喷吐者",
)


if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402
from runtime_layout import COMBAT_TRANSITION_DATASET, OUTCOME_DASHBOARD_DIR

DEFAULT_INPUT = COMBAT_TRANSITION_DATASET
DEFAULT_OUTPUT_DIR = OUTCOME_DASHBOARD_DIR

try:
    from combat_encounter_profile import enemy_name_matches  # type: ignore
except Exception:
    def enemy_name_matches(value: Any, *tokens: str, allow_substring: bool = True) -> bool:
        haystack = str(value or "").strip().lower()
        for token in tokens:
            needle = str(token or "").strip().lower()
            if not needle:
                continue
            if allow_substring and needle in haystack:
                return True
            if haystack == needle:
                return True
        return False

try:
    from knowledge.source_knowledge import get_all_source_rows, get_source_db_path  # type: ignore
except Exception:
    def get_all_source_rows(table: str) -> tuple[dict[str, Any], ...]:
        return ()

    def get_source_db_path() -> Path | None:
        return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render a dark SVG dashboard that summarizes STS2 combat encounter outcomes."
    )
    parser.add_argument(
        "--input",
        action="append",
        default=[],
        help=(
            "Transition dataset JSONL file or directory. Directories are scanned for "
            "combat_transition_dataset.jsonl recursively. Can be repeated."
        ),
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory where latest.svg/latest.json/latest.md/index.html will be written.",
    )
    parser.add_argument(
        "--title",
        default="STS2 Combat Outcome Dashboard",
        help="Title shown at the top of the dashboard.",
    )
    parser.add_argument(
        "--top-per-tier",
        type=int,
        default=40,
        help="Maximum encounter rows rendered inside each tier panel.",
    )
    parser.add_argument(
        "--min-samples",
        type=int,
        default=1,
        help="Hide encounter rows below this sample count in the rendered panels.",
    )
    return parser.parse_args()


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (
        " ",
        "\n",
        "\t",
        "\r",
        ":",
        ",",
        ".",
        "!",
        "?",
        "(",
        ")",
        "[",
        "]",
        "{",
        "}",
        "`",
        "'",
        '"',
        "_",
        "-",
        "/",
        "\\",
        "+",
    ):
        text = text.replace(token, "")
    return text


def _split_signature(signature: str) -> list[str]:
    if not str(signature or "").strip():
        return []
    normalized = str(signature).replace(" + ", "__").replace("/", "__").replace("|", "__")
    items = [part.strip() for part in normalized.split("__") if part.strip()]
    if items:
        return items
    return [str(signature).strip()]


def _collect_jsonl_files(raw_inputs: list[str]) -> list[Path]:
    requested = [Path(item).resolve() for item in raw_inputs if str(item or "").strip()]
    if not requested:
        requested = [DEFAULT_INPUT.resolve()]

    files: list[Path] = []
    for path in requested:
        if path.is_file() and path.suffix.lower() == ".jsonl":
            files.append(path)
            continue
        if path.is_dir():
            matched = sorted(item.resolve() for item in path.rglob("combat_transition_dataset.jsonl") if item.is_file())
            if matched:
                files.extend(matched)
                continue
            files.extend(sorted(item.resolve() for item in path.rglob("*.jsonl") if item.is_file()))

    deduped = {str(path.resolve()): path.resolve() for path in files if path.is_file()}
    return sorted(deduped.values())


def _iter_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
    return rows


def _string_or_empty(value: Any) -> str:
    return str(value or "").strip()


def _extract_signature(row: dict[str, Any], outcome: dict[str, Any]) -> str:
    for value in (
        outcome.get("encounter_signature"),
        ((row.get("state_identity") or {}).get("previous") or {}).get("encounter_signature"),
        ((row.get("state_identity") or {}).get("next") or {}).get("encounter_signature"),
    ):
        text = _string_or_empty(value)
        if text:
            return text

    before_state = row.get("before_state", {}) if isinstance(row.get("before_state"), dict) else {}
    combat = before_state.get("combat", {}) if isinstance(before_state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    names = []
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        name = _string_or_empty(enemy.get("name"))
        if name:
            names.append(name)
    return "__".join(sorted(names))


def _extract_tags(row: dict[str, Any], outcome: dict[str, Any]) -> set[str]:
    tags: set[str] = set()
    for value in (
        outcome.get("encounter_profile_id"),
        ((row.get("state_identity") or {}).get("previous") or {}).get("encounter_profile_id"),
        ((row.get("state_identity") or {}).get("next") or {}).get("encounter_profile_id"),
    ):
        text = _string_or_empty(value)
        if text:
            tags.add(text)

    for state_key in ("before_state", "after_state"):
        state = row.get(state_key, {}) if isinstance(row.get(state_key), dict) else {}
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        for tag in list(combat.get("matchup_tags", []) or []):
            text = _string_or_empty(tag)
            if text:
                tags.add(text)
    return tags


def _classify_outcome(outcome: dict[str, Any]) -> str:
    result = _normalize_text(outcome.get("result"))
    complete = bool(outcome.get("complete"))
    player_survived = outcome.get("player_survived")
    if result == "defeat" or player_survived is False:
        return "loss"
    if result in {"victory", "survivedexit"} or player_survived is True:
        return "win"
    if not complete or result in {"partial", "unknown"}:
        return "truncated"
    return "truncated"


def _room_type_to_tier(room_type: Any, is_weak: Any) -> str | None:
    room = _normalize_text(room_type)
    if room == "boss":
        return "boss"
    if room == "elite":
        return "elite"
    if room == "monster":
        return "weak" if bool(is_weak) else "normal"
    return None


def _build_source_encounter_index() -> tuple[dict[str, str], dict[tuple[str, ...], str], str | None]:
    by_name: dict[str, str] = {}
    by_monsters: dict[tuple[str, ...], str] = {}
    db_path = get_source_db_path()
    for row in get_all_source_rows("encounters"):
        if not isinstance(row, dict):
            continue
        tier = _room_type_to_tier(row.get("room_type"), row.get("is_weak"))
        if tier is None:
            continue
        for key in (row.get("id"), row.get("class_name")):
            normalized = _normalize_text(key)
            if normalized and normalized not in by_name:
                by_name[normalized] = tier
        monsters = [
            _normalize_text(item)
            for item in list(row.get("possible_monsters", []) or [])
            if _normalize_text(item)
        ]
        if monsters:
            by_monsters[tuple(sorted(monsters))] = tier
    return by_name, by_monsters, str(db_path.resolve()) if isinstance(db_path, Path) and db_path.exists() else None


SOURCE_NAME_INDEX, SOURCE_MONSTER_INDEX, SOURCE_DB_PATH = _build_source_encounter_index()


def _match_source_tier(signature: str, tags: set[str]) -> str | None:
    signature_key = _normalize_text(signature)
    if signature_key and signature_key in SOURCE_NAME_INDEX:
        return SOURCE_NAME_INDEX[signature_key]

    tag_keys = [_normalize_text(tag) for tag in tags if _normalize_text(tag)]
    for key in tag_keys:
        if key in SOURCE_NAME_INDEX:
            return SOURCE_NAME_INDEX[key]

    monsters = tuple(sorted(_normalize_text(item) for item in _split_signature(signature) if _normalize_text(item)))
    if monsters and monsters in SOURCE_MONSTER_INDEX:
        return SOURCE_MONSTER_INDEX[monsters]
    return None


def _resolve_tier(signature: str, tags: set[str]) -> str:
    source_tier = _match_source_tier(signature, tags)
    if source_tier in TIER_ORDER:
        return source_tier

    lowered_tags = {_normalize_text(tag) for tag in tags}
    if any(token in lowered_tags for token in ("boss", "slimeboss", "timeeater", "guardiansetupwindow", "champsetupwindow")):
        return "boss"
    if any(token in lowered_tags for token in ("elite", "lagavulinsetupwindow")):
        return "elite"
    if "weak" in lowered_tags:
        return "weak"

    if enemy_name_matches(signature, *BOSS_TOKENS):
        return "boss"
    if enemy_name_matches(signature, *ELITE_TOKENS):
        return "elite"
    if enemy_name_matches(signature, *WEAK_TOKENS):
        return "weak"
    return "normal"


def _display_name(signature: str, tags: set[str]) -> str:
    text = _string_or_empty(signature)
    if text:
        return text.replace("__", " + ")
    for tag in sorted(tags):
        if _string_or_empty(tag):
            return _string_or_empty(tag)
    return "Unknown encounter"


def _record_key(path: Path, outcome: dict[str, Any], signature: str) -> str:
    encounter_id = _string_or_empty(outcome.get("encounter_id"))
    if encounter_id:
        return encounter_id
    pieces = [
        str(path.resolve()),
        _string_or_empty(outcome.get("run_id")),
        _string_or_empty(outcome.get("floor")),
        _string_or_empty(outcome.get("encounter_index")),
        _string_or_empty(signature),
    ]
    return "::".join(pieces)


def _prefer_new_record(current: dict[str, Any], candidate: dict[str, Any]) -> bool:
    current_complete = bool(current.get("complete"))
    candidate_complete = bool(candidate.get("complete"))
    if candidate_complete != current_complete:
        return candidate_complete
    current_steps = int(current.get("steps", 0) or 0)
    candidate_steps = int(candidate.get("steps", 0) or 0)
    if candidate_steps != current_steps:
        return candidate_steps >= current_steps
    return int(candidate.get("sequence", 0) or 0) >= int(current.get("sequence", 0) or 0)


def collect_encounter_records(files: list[Path]) -> list[dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    sequence = 0
    for path in files:
        for row in _iter_jsonl(path):
            outcome = row.get("encounter_outcome", {}) if isinstance(row.get("encounter_outcome"), dict) else {}
            if not outcome:
                continue
            sequence += 1
            signature = _extract_signature(row, outcome)
            tags = _extract_tags(row, outcome)
            result_class = _classify_outcome(outcome)
            complete = bool(outcome.get("complete"))
            record = {
                "encounter_id": _record_key(path, outcome, signature),
                "display_name": _display_name(signature, tags),
                "signature": signature,
                "tier": _resolve_tier(signature, tags),
                "result_class": result_class,
                "complete": complete,
                "steps": int(outcome.get("steps", 0) or 0),
                "normalized_hp_loss": outcome.get("normalized_hp_loss"),
                "floor": outcome.get("floor"),
                "run_id": _string_or_empty(outcome.get("run_id")),
                "path": str(path.resolve()),
                "tags": sorted(tags),
                "sequence": sequence,
            }
            existing = records.get(record["encounter_id"])
            if existing is None or _prefer_new_record(existing, record):
                records[record["encounter_id"]] = record
    return list(records.values())


def _rate(count: int, total: int) -> float:
    return float(count) / float(total) if total > 0 else 0.0


def _build_tier_summary(records: list[dict[str, Any]], *, min_samples: int) -> dict[str, Any]:
    outcome_counts: Counter[str] = Counter(record.get("result_class", "truncated") for record in records)
    encounter_counters: dict[str, Counter[str]] = {}
    for record in records:
        name = str(record.get("display_name", "Unknown encounter") or "Unknown encounter")
        encounter_counters.setdefault(name, Counter())
        encounter_counters[name][str(record.get("result_class", "truncated") or "truncated")] += 1

    encounter_rows: list[dict[str, Any]] = []
    for name, counts in encounter_counters.items():
        total = int(sum(int(value) for value in counts.values()))
        if total < max(1, int(min_samples)):
            continue
        encounter_rows.append(
            {
                "name": name,
                "samples": total,
                "win": int(counts.get("win", 0)),
                "loss": int(counts.get("loss", 0)),
                "truncated": int(counts.get("truncated", 0)),
                "win_rate": round(_rate(int(counts.get("win", 0)), total), 6),
                "loss_rate": round(_rate(int(counts.get("loss", 0)), total), 6),
                "truncated_rate": round(_rate(int(counts.get("truncated", 0)), total), 6),
            }
        )

    encounter_rows.sort(key=lambda item: (item["win_rate"], -item["samples"], item["name"]))
    total_samples = len(records)
    return {
        "samples": total_samples,
        "encounters": len(encounter_counters),
        "win": int(outcome_counts.get("win", 0)),
        "loss": int(outcome_counts.get("loss", 0)),
        "truncated": int(outcome_counts.get("truncated", 0)),
        "win_rate": round(_rate(int(outcome_counts.get("win", 0)), total_samples), 6),
        "loss_rate": round(_rate(int(outcome_counts.get("loss", 0)), total_samples), 6),
        "truncated_rate": round(_rate(int(outcome_counts.get("truncated", 0)), total_samples), 6),
        "encounter_rows": encounter_rows,
    }


def build_summary(files: list[Path], records: list[dict[str, Any]], *, title: str, min_samples: int) -> dict[str, Any]:
    tier_records = {
        tier: [record for record in records if record.get("tier") == tier]
        for tier in TIER_ORDER
    }
    overall = _build_tier_summary(records, min_samples=min_samples)
    tiers = {
        tier: _build_tier_summary(tier_records[tier], min_samples=min_samples)
        for tier in TIER_ORDER
    }
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "title": title,
        "input_files": [str(path.resolve()) for path in files],
        "source_database": SOURCE_DB_PATH,
        "overall": overall,
        "tiers": tiers,
    }


def _fmt_pct(value: float) -> str:
    return f"{100.0 * float(value):.1f}%"


def _shorten(text: str, limit: int) -> str:
    raw = str(text or "").strip()
    if len(raw) <= limit:
        return raw
    return raw[: max(1, limit - 1)] + "…"


def _svg_text(x: float, y: float, text: str, *, size: int = 18, fill: str = TEXT_COLOR, anchor: str = "start", weight: str = "400") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" font-size="{size}" '
        f'font-family="Segoe UI, Microsoft YaHei, sans-serif" font-weight="{weight}" text-anchor="{anchor}">'
        f"{escape(text)}</text>"
    )


def _svg_rect(x: float, y: float, width: float, height: float, fill: str, *, stroke: str = "none", rx: float = 0.0) -> str:
    return (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(0.0, width):.1f}" height="{max(0.0, height):.1f}" '
        f'fill="{fill}" stroke="{stroke}" rx="{rx:.1f}" />'
    )


def _render_stacked_bar(x: float, y: float, width: float, height: float, counts: dict[str, int], total: int) -> list[str]:
    parts = [_svg_rect(x, y, width, height, "#222A33", rx=6.0)]
    cursor = x
    for outcome in OUTCOME_ORDER:
        count = int(counts.get(outcome, 0) or 0)
        segment = width * _rate(count, total)
        if segment <= 0:
            continue
        parts.append(_svg_rect(cursor, y, segment, height, OUTCOME_COLORS[outcome], rx=0.0))
        cursor += segment
    parts.append(_svg_rect(x, y, width, height, "none", stroke=GRID_COLOR, rx=6.0))
    return parts


def render_svg(summary: dict[str, Any], *, top_per_tier: int) -> str:
    tiers = summary.get("tiers", {}) if isinstance(summary.get("tiers"), dict) else {}
    overall = summary.get("overall", {}) if isinstance(summary.get("overall"), dict) else {}

    panel_rows = []
    for tier in TIER_ORDER:
        encounter_rows = list(((tiers.get(tier) or {}).get("encounter_rows", []) or []))[: max(1, int(top_per_tier))]
        panel_rows.append((tier, encounter_rows))

    top_height = 250
    margin = 40
    gap = 26
    panel_width = 840
    left_width = 250
    bar_width = 360
    row_height = 18
    header_height = 70
    panel_heights = {}
    for tier, rows in panel_rows:
        panel_heights[tier] = max(120, header_height + max(1, len(rows)) * row_height + 36)

    row1_height = max(panel_heights["weak"], panel_heights["normal"])
    row2_height = max(panel_heights["elite"], panel_heights["boss"])
    width = (margin * 2) + (panel_width * 2) + gap
    height = top_height + gap + row1_height + gap + row2_height + margin

    svg: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        _svg_rect(0, 0, width, height, CARD_BACKGROUND),
        _svg_rect(margin, margin, width - (margin * 2), top_height - 20, PANEL_BACKGROUND, rx=18.0),
        _svg_text(margin + 26, margin + 34, str(summary.get("title", "STS2 Combat Outcome Dashboard")), size=24, weight="700"),
    ]

    overall_line = (
        f"Overall  n={int(overall.get('samples', 0) or 0)}  "
        f"Win {_fmt_pct(float(overall.get('win_rate', 0.0) or 0.0))}  "
        f"Loss {_fmt_pct(float(overall.get('loss_rate', 0.0) or 0.0))}  "
        f"Trunc {_fmt_pct(float(overall.get('truncated_rate', 0.0) or 0.0))}"
    )
    svg.append(_svg_text(margin + 26, margin + 66, overall_line, size=16, fill=MUTED_TEXT_COLOR))
    if str(summary.get("source_database", "") or "").strip():
        svg.append(
            _svg_text(
                margin + 26,
                margin + 90,
                f"Source DB: {Path(str(summary['source_database'])).name}",
                size=13,
                fill=MUTED_TEXT_COLOR,
            )
        )

    legend_x = width - margin - 290
    legend_y = margin + 30
    for index, outcome in enumerate(OUTCOME_ORDER):
        x = legend_x + (index * 92)
        svg.append(_svg_rect(x, legend_y - 10, 18, 10, OUTCOME_COLORS[outcome], rx=2.0))
        svg.append(_svg_text(x + 25, legend_y, OUTCOME_LABELS[outcome], size=13, fill=MUTED_TEXT_COLOR))

    section_title_y = margin + 120
    svg.append(_svg_text(width / 2, section_title_y, "Outcome Rates By Tier", size=16, anchor="middle", weight="600"))

    bar_y = margin + 140
    tier_bar_gap = 34
    tier_bar_width = (width - (margin * 2) - (tier_bar_gap * 3) - 80) / 4
    tier_bar_height = 74
    start_x = margin + 40
    for index, tier in enumerate(TIER_ORDER):
        tier_summary = tiers.get(tier, {}) if isinstance(tiers.get(tier), dict) else {}
        x = start_x + (index * (tier_bar_width + tier_bar_gap))
        counts = {outcome: int(tier_summary.get(outcome, 0) or 0) for outcome in OUTCOME_ORDER}
        total = int(tier_summary.get("samples", 0) or 0)
        svg.extend(_render_stacked_bar(x, bar_y, tier_bar_width, tier_bar_height, counts, total))
        if total > 0:
            svg.append(
                _svg_text(
                    x + (tier_bar_width / 2),
                    bar_y + 33,
                    _fmt_pct(float(tier_summary.get("win_rate", 0.0) or 0.0)),
                    size=20,
                    anchor="middle",
                    weight="700",
                    fill="#102416" if float(tier_summary.get("win_rate", 0.0) or 0.0) >= 0.5 else TEXT_COLOR,
                )
            )
            svg.append(
                _svg_text(
                    x + (tier_bar_width / 2),
                    bar_y + 56,
                    f"n={total}",
                    size=12,
                    anchor="middle",
                    fill=MUTED_TEXT_COLOR,
                )
            )
        else:
            svg.append(_svg_text(x + (tier_bar_width / 2), bar_y + 45, "No data", size=14, anchor="middle", fill=MUTED_TEXT_COLOR))
        svg.append(_svg_text(x + (tier_bar_width / 2), bar_y + 98, TIER_LABELS[tier], size=14, anchor="middle", weight="600"))

    def render_tier_panel(tier: str, rows: list[dict[str, Any]], panel_x: float, panel_y: float, panel_height: float) -> None:
        tier_summary = tiers.get(tier, {}) if isinstance(tiers.get(tier), dict) else {}
        svg.append(_svg_rect(panel_x, panel_y, panel_width, panel_height, PANEL_BACKGROUND, rx=18.0))
        svg.append(_svg_text(panel_x + 20, panel_y + 28, f"{TIER_LABELS[tier]} Encounters", size=18, weight="700"))
        svg.append(
            _svg_text(
                panel_x + 20,
                panel_y + 50,
                (
                    f"encounters={int(tier_summary.get('encounters', 0) or 0)} | "
                    f"samples={int(tier_summary.get('samples', 0) or 0)} | "
                    f"mean win={_fmt_pct(float(tier_summary.get('win_rate', 0.0) or 0.0))}"
                ),
                size=13,
                fill=MUTED_TEXT_COLOR,
            )
        )
        if not rows:
            svg.append(_svg_text(panel_x + (panel_width / 2), panel_y + (panel_height / 2), "No encounters yet", size=16, anchor="middle", fill=MUTED_TEXT_COLOR))
            return

        bar_x = panel_x + left_width
        for index, row in enumerate(rows):
            row_y = panel_y + header_height + (index * row_height)
            total = int(row.get("samples", 0) or 0)
            counts = {outcome: int(row.get(outcome, 0) or 0) for outcome in OUTCOME_ORDER}
            svg.append(_svg_text(panel_x + 20, row_y + 13, _shorten(str(row.get("name", "")), 24), size=13))
            svg.extend(_render_stacked_bar(bar_x, row_y + 1, bar_width, 12, counts, total))
            svg.append(
                _svg_text(
                    panel_x + left_width + bar_width + 16,
                    row_y + 12,
                    f"{_fmt_pct(float(row.get('win_rate', 0.0) or 0.0))} | n={total}",
                    size=12,
                    fill=MUTED_TEXT_COLOR,
                )
            )

    panel_row1_y = top_height + gap
    panel_row2_y = panel_row1_y + row1_height + gap
    render_tier_panel("weak", panel_rows[0][1], margin, panel_row1_y, panel_heights["weak"])
    render_tier_panel("normal", panel_rows[1][1], margin + panel_width + gap, panel_row1_y, panel_heights["normal"])
    render_tier_panel("elite", panel_rows[2][1], margin, panel_row2_y, panel_heights["elite"])
    render_tier_panel("boss", panel_rows[3][1], margin + panel_width + gap, panel_row2_y, panel_heights["boss"])
    svg.append("</svg>")
    return "\n".join(svg)


def render_markdown(summary: dict[str, Any], *, top_per_tier: int) -> str:
    overall = summary.get("overall", {}) if isinstance(summary.get("overall"), dict) else {}
    tiers = summary.get("tiers", {}) if isinstance(summary.get("tiers"), dict) else {}
    lines = [
        f"# {summary.get('title', 'STS2 Combat Outcome Dashboard')}",
        "",
        f"- generated_at: {summary.get('generated_at', '')}",
        f"- total_samples: {int(overall.get('samples', 0) or 0)}",
        f"- overall_win_rate: {_fmt_pct(float(overall.get('win_rate', 0.0) or 0.0))}",
        f"- overall_loss_rate: {_fmt_pct(float(overall.get('loss_rate', 0.0) or 0.0))}",
        f"- overall_truncated_rate: {_fmt_pct(float(overall.get('truncated_rate', 0.0) or 0.0))}",
        "",
    ]
    if str(summary.get("source_database", "") or "").strip():
        lines.append(f"- source_database: {summary.get('source_database')}")
        lines.append("")
    for tier in TIER_ORDER:
        tier_summary = tiers.get(tier, {}) if isinstance(tiers.get(tier), dict) else {}
        lines.extend(
            [
                f"## {TIER_LABELS[tier]}",
                "",
                f"- samples: {int(tier_summary.get('samples', 0) or 0)}",
                f"- encounters: {int(tier_summary.get('encounters', 0) or 0)}",
                f"- win_rate: {_fmt_pct(float(tier_summary.get('win_rate', 0.0) or 0.0))}",
                f"- loss_rate: {_fmt_pct(float(tier_summary.get('loss_rate', 0.0) or 0.0))}",
                f"- truncated_rate: {_fmt_pct(float(tier_summary.get('truncated_rate', 0.0) or 0.0))}",
                "",
            ]
        )
        encounter_rows = list(tier_summary.get("encounter_rows", []) or [])[: max(1, int(top_per_tier))]
        if not encounter_rows:
            lines.append("- no encounters yet")
            lines.append("")
            continue
        for item in encounter_rows:
            lines.append(
                f"- {item.get('name')}: n={item.get('samples')} "
                f"win={_fmt_pct(float(item.get('win_rate', 0.0) or 0.0))} "
                f"loss={_fmt_pct(float(item.get('loss_rate', 0.0) or 0.0))} "
                f"trunc={_fmt_pct(float(item.get('truncated_rate', 0.0) or 0.0))}"
            )
        lines.append("")
    return "\n".join(lines)


def render_html(summary: dict[str, Any]) -> str:
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{escape(str(summary.get("title", "STS2 Combat Outcome Dashboard")))}</title>
  <style>
    :root {{
      color-scheme: dark;
      --bg: #0f1318;
      --panel: #171c22;
      --text: #e6edf5;
      --muted: #93a4b8;
      --link: #75b7ff;
    }}
    body {{
      margin: 0;
      background: radial-gradient(circle at top, #1b2530 0%, var(--bg) 55%);
      color: var(--text);
      font: 15px/1.5 "Segoe UI", "Microsoft YaHei", sans-serif;
    }}
    main {{
      max-width: 1840px;
      margin: 0 auto;
      padding: 24px;
    }}
    .panel {{
      background: rgba(23, 28, 34, 0.96);
      border: 1px solid rgba(147, 164, 184, 0.18);
      border-radius: 18px;
      padding: 18px;
      margin-bottom: 18px;
      box-shadow: 0 20px 40px rgba(0, 0, 0, 0.28);
    }}
    img {{
      width: 100%;
      height: auto;
      display: block;
      border-radius: 12px;
    }}
    a {{
      color: var(--link);
    }}
  </style>
</head>
<body>
  <main>
    <div class="panel">
      <strong>{escape(str(summary.get("title", "STS2 Combat Outcome Dashboard")))}</strong><br />
      <span style="color: var(--muted);">Generated at {escape(str(summary.get("generated_at", "")))}</span><br />
      <span style="color: var(--muted);">Artifacts: <a href="./{SVG_NAME}">{SVG_NAME}</a> | <a href="./{JSON_NAME}">{JSON_NAME}</a> | <a href="./{MARKDOWN_NAME}">{MARKDOWN_NAME}</a></span>
    </div>
    <div class="panel">
      <img src="./{SVG_NAME}" alt="STS2 combat outcome dashboard" />
    </div>
  </main>
</body>
</html>
"""


def write_outputs(output_dir: Path, summary: dict[str, Any], *, top_per_tier: int) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    svg_path = output_dir / SVG_NAME
    json_path = output_dir / JSON_NAME
    markdown_path = output_dir / MARKDOWN_NAME
    html_path = output_dir / HTML_NAME
    svg_path.write_text(render_svg(summary, top_per_tier=top_per_tier), encoding="utf-8")
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown_path.write_text(render_markdown(summary, top_per_tier=top_per_tier), encoding="utf-8")
    html_path.write_text(render_html(summary), encoding="utf-8")
    return {
        "svg": svg_path,
        "json": json_path,
        "markdown": markdown_path,
        "html": html_path,
    }


def main() -> int:
    args = parse_args()
    files = _collect_jsonl_files(list(args.input or []))
    records = collect_encounter_records(files)
    summary = build_summary(
        files,
        records,
        title=str(args.title),
        min_samples=max(1, int(args.min_samples)),
    )
    outputs = write_outputs(Path(args.output_dir).resolve(), summary, top_per_tier=max(1, int(args.top_per_tier)))
    payload = {
        "files_scanned": len(files),
        "encounter_samples": int(((summary.get("overall") or {}).get("samples", 0) or 0)),
        "svg": str(outputs["svg"]),
        "json": str(outputs["json"]),
        "markdown": str(outputs["markdown"]),
        "html": str(outputs["html"]),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
