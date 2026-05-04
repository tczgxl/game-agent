from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parents[3]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

try:
    import project_config
except ImportError:
    project_config = None

try:
    from ..memory.case_log import load_case_log
except ImportError:
    from case_log import load_case_log


TOPIC_RULES = (
    {
        "id": "quantum_rules",
        "label": "量子规则与量子月亮",
        "keywords": ("量子", "quantum", "量子月", "quantum moon", "solanum", "索拉纳姆"),
        "scene_guesses": ("quantum_moon",),
        "scene_tags": ("quantum", "moon"),
    },
    {
        "id": "ash_twin_project",
        "label": "灰烬双星计划与传送塔",
        "keywords": (
            "灰烬双星",
            "ash twin",
            "ash twin project",
            "atp",
            "传送塔",
            "warp tower",
            "高能实验室",
            "high energy lab",
            "太阳站",
            "sun station",
        ),
        "scene_guesses": ("ash_twin_project", "segment:ash_twin_project"),
        "scene_tags": ("warp", "timing", "project_thread"),
    },
    {
        "id": "vessel_route",
        "label": "Vessel 终局路线",
        "keywords": (
            "vessel",
            "黑棘星",
            "dark bramble",
            "逃生舱",
            "escape pod",
            "眼睛坐标",
            "eye coordinates",
        ),
        "scene_guesses": ("vessel_route", "segment:final_route_ready", "segment:coordinates_recovered"),
        "scene_tags": ("vessel", "route", "endgame"),
    },
    {
        "id": "signals_and_travelers",
        "label": "旅行者与信号望远镜",
        "keywords": (
            "旅行者",
            "traveler",
            "信号望远镜",
            "signalscope",
            "signal scope",
            "esker",
            "riebeck",
            "chert",
            "gabbro",
            "feldspar",
        ),
        "scene_guesses": ("signals_and_travelers", "segment:signals_and_travelers"),
        "scene_tags": ("signals", "traveler"),
    },
    {
        "id": "nomai_ruins",
        "label": "诺麦遗迹与翻译器",
        "keywords": ("诺麦", "nomai", "翻译器", "translator", "遗迹", "文字"),
        "scene_guesses": ("nomai_ruins", "segment:nomai_literacy"),
        "scene_tags": ("nomai", "translation", "ruins"),
    },
    {
        "id": "ghost_matter",
        "label": "幽灵物质与危险识别",
        "keywords": ("幽灵物质", "ghost matter"),
        "scene_guesses": ("ghost_matter",),
        "scene_tags": ("ghost_matter", "hazard"),
    },
    {
        "id": "dlc_stranger",
        "label": "异星客梦境与文物",
        "keywords": (
            "陌生人",
            "stranger",
            "星际异客",
            "dream",
            "梦境",
            "artifact",
            "文物",
            "reel",
            "幻灯片",
            "echoes",
        ),
        "scene_guesses": ("dlc_stranger", "segment:dlc_dream_entry", "segment:dlc_archives_opened"),
        "scene_tags": ("dlc", "stranger", "dream"),
    },
)


def _display_path(value: str) -> str:
    clean = str(value or "").strip()
    if not clean:
        return ""

    if project_config is not None:
        try:
            return project_config.compact_path(clean)
        except Exception:
            pass

    resolved = Path(clean).resolve()
    try:
        return resolved.relative_to(PROJECT_DIR).as_posix()
    except ValueError:
        return str(resolved)
WIKI_FILE_NAME = "ow_wiki.json"
MAX_TOPICS = 5


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").strip().lower().split())


def _candidate_wiki_paths(adapter_dir: str = "") -> list[Path]:
    base_dir = Path(adapter_dir) if adapter_dir else Path(__file__).resolve().parent.parent
    current_dir = Path(__file__).resolve().parent
    candidates = [
        base_dir / "data" / WIKI_FILE_NAME,
        base_dir / WIKI_FILE_NAME,
        base_dir / "skills" / WIKI_FILE_NAME,
        current_dir / WIKI_FILE_NAME,
    ]
    unique_paths: list[Path] = []
    for path in candidates:
        resolved = path.resolve()
        if resolved not in unique_paths:
            unique_paths.append(resolved)
    return unique_paths


def load_local_wiki(adapter_dir: str = "") -> tuple[dict[str, Any], str]:
    for path in _candidate_wiki_paths(adapter_dir):
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict):
            return data, str(path)
    return {}, ""


def _build_wiki_haystacks(wiki_data: dict[str, Any]) -> list[tuple[str, str]]:
    haystacks: list[tuple[str, str]] = []
    for key, value in wiki_data.items():
        content = key
        if isinstance(value, (dict, list)):
            content += " " + json.dumps(value, ensure_ascii=False)
        else:
            content += " " + str(value)
        haystacks.append((str(key), _normalize_text(content)))
    return haystacks


def _count_by_field(cases: list[dict[str, Any]], field: str, *, limit: int = 5) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for case in cases:
        value = str(case.get(field, "")).strip()
        if not value:
            continue
        counts[value] = counts.get(value, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]


def _topic_rule_score(case: dict[str, Any], rule: dict[str, Any]) -> int:
    score = 0
    scene_guess = str(case.get("scene_guess", "")).strip()
    if scene_guess in rule.get("scene_guesses", ()):
        score += 3

    case_tags = {item.strip() for item in str(case.get("scene_tags", "")).split(",") if item.strip()}
    rule_tags = set(rule.get("scene_tags", ()))
    score += len(case_tags & rule_tags)

    text_pool = _normalize_text(
        " ".join(
            [
                str(case.get("player_question", "")).strip(),
                str(case.get("missing_knowledge", "")).strip(),
                str(case.get("followup_needed", "")).strip(),
            ]
        )
    )
    if any(keyword in text_pool for keyword in rule.get("keywords", ())):
        score += 2
    return score


def _find_wiki_match(rule: dict[str, Any], wiki_haystacks: list[tuple[str, str]]) -> str:
    keywords = tuple(_normalize_text(item) for item in rule.get("keywords", ()))
    for key, haystack in wiki_haystacks:
        if any(keyword and keyword in haystack for keyword in keywords):
            return key
    return ""


def analyze_wiki_gaps(adapter_dir: str = "") -> dict[str, Any]:
    case_data = load_case_log(adapter_dir)
    cases = [case for case in case_data.get("cases", []) if isinstance(case, dict)]
    wiki_data, wiki_path = load_local_wiki(adapter_dir)
    wiki_haystacks = _build_wiki_haystacks(wiki_data)

    report = {
        "available": True,
        "wiki_available": bool(wiki_data),
        "wiki_path": _display_path(wiki_path),
        "total_cases": len(cases),
        "unresolved_cases": sum(1 for case in cases if not bool(case.get("resolved"))),
        "auto_cases": sum(1 for case in cases if str(case.get("source", "")).strip() == "auto"),
        "manual_cases": sum(1 for case in cases if str(case.get("source", "")).strip() != "auto"),
        "wiki_search_cases": sum(1 for case in cases if str(case.get("used_wiki_topics", "")).strip()),
        "top_scenes": [{"name": name, "count": count} for name, count in _count_by_field(cases, "scene_guess")],
        "top_need_types": [{"name": name, "count": count} for name, count in _count_by_field(cases, "player_need_type")],
        "top_missing_knowledge": [
            {"name": name, "count": count} for name, count in _count_by_field(cases, "missing_knowledge")
        ],
        "topic_candidates": [],
        "recommended_topics": [],
    }

    if not cases:
        return report

    topic_candidates: list[dict[str, Any]] = []
    for rule in TOPIC_RULES:
        matching_cases = [case for case in cases if _topic_rule_score(case, rule) > 0]
        if not matching_cases:
            continue

        matched_wiki_key = _find_wiki_match(rule, wiki_haystacks)
        scene_counts = _count_by_field(matching_cases, "scene_guess", limit=2)
        missing_counts = _count_by_field(matching_cases, "missing_knowledge", limit=1)
        candidate = {
            "topic_id": str(rule["id"]),
            "label": str(rule["label"]),
            "case_count": len(matching_cases),
            "unresolved_count": sum(1 for case in matching_cases if not bool(case.get("resolved"))),
            "coverage": "covered" if matched_wiki_key else "missing",
            "matched_wiki_entry": matched_wiki_key,
            "top_scene": scene_counts[0][0] if scene_counts else "",
            "top_missing_knowledge": missing_counts[0][0] if missing_counts else "",
            "recommendation_reason": (
                "Repeated case demand exists but no matching local wiki coverage was found."
                if not matched_wiki_key
                else "This topic already has local wiki coverage but still appears often in cases."
            ),
        }
        topic_candidates.append(candidate)

    topic_candidates.sort(
        key=lambda item: (-int(item["case_count"]), -int(item["unresolved_count"]), str(item["label"]))
    )
    report["topic_candidates"] = topic_candidates[:MAX_TOPICS]
    report["recommended_topics"] = [
        candidate for candidate in report["topic_candidates"] if candidate.get("coverage") == "missing"
    ]
    return report


def format_wiki_gap_report(report: dict[str, Any]) -> str:
    lines = [
        "Wiki gap report:",
        (
            f"- total_cases={report.get('total_cases', 0)} | "
            f"unresolved={report.get('unresolved_cases', 0)} | "
            f"wiki_search_cases={report.get('wiki_search_cases', 0)}"
        ),
        (
            f"- wiki_available={report.get('wiki_available', False)}"
            + (f" | wiki_path={report.get('wiki_path', '')}" if report.get("wiki_path") else "")
        ),
    ]

    top_scenes = report.get("top_scenes", [])
    if top_scenes:
        lines.append("- hot_scenes=" + " / ".join(f"{item['name']}({item['count']})" for item in top_scenes[:3]))
    top_need_types = report.get("top_need_types", [])
    if top_need_types:
        lines.append("- help_types=" + " / ".join(f"{item['name']}({item['count']})" for item in top_need_types[:3]))
    top_missing = report.get("top_missing_knowledge", [])
    if top_missing:
        lines.append(
            "- repeated_missing_knowledge="
            + " / ".join(f"{item['name']}({item['count']})" for item in top_missing[:2])
        )

    candidates = report.get("topic_candidates", [])
    if not candidates:
        lines.append("- recommendation=Not enough case evidence yet to identify wiki gaps.")
        return "\n".join(lines)

    for candidate in candidates:
        coverage_text = candidate.get("coverage", "missing")
        matched_entry = str(candidate.get("matched_wiki_entry", "")).strip()
        coverage_suffix = f" -> {matched_entry}" if matched_entry else ""
        lines.append(
            "- topic="
            f"{candidate.get('label', 'unknown')} | cases={candidate.get('case_count', 0)} | "
            f"unresolved={candidate.get('unresolved_count', 0)} | coverage={coverage_text}{coverage_suffix}"
        )

    recommended = report.get("recommended_topics", [])
    if recommended:
        lines.append("- suggested_additions=" + " / ".join(item["label"] for item in recommended[:3]))
    else:
        lines.append("- suggested_additions=No obvious missing wiki topic was detected from current cases.")
    return "\n".join(lines)


def read_wiki_gap_report(view: str = "summary", adapter_dir: str = "", **_kwargs) -> str:
    report = analyze_wiki_gaps(adapter_dir=adapter_dir)
    if view == "all":
        return json.dumps(report, ensure_ascii=False, indent=2)
    return format_wiki_gap_report(report)
