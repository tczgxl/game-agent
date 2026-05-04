from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config
from runtime_layout import LIVE_COACH_LABEL_QUEUE_DIR


DEFAULT_QUEUE_FILE = LIVE_COACH_LABEL_QUEUE_DIR / "latest_queue.json"
APPROVED_STATUSES = {"approved", "labeled", "done", "confirmed", "ready"}
REJECTED_STATUSES = {"rejected", "skip", "skipped", "ignore", "ignored"}

ANSI_RESET = "\033[0m"
ANSI_BOLD = "\033[1m"
ANSI_DIM = "\033[2m"
ANSI_GREEN = "\033[92m"
ANSI_YELLOW = "\033[93m"
ANSI_CYAN = "\033[96m"
ANSI_RED = "\033[91m"
ANSI_MAGENTA = "\033[95m"


def ensure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def color_enabled(*, no_color: bool) -> bool:
    if no_color or os.environ.get("NO_COLOR"):
        return False
    stream = getattr(sys, "stdout", None)
    return bool(getattr(stream, "isatty", lambda: False)())


def style_text(text: str, color: str, *, enabled: bool, bold: bool = False, dim: bool = False) -> str:
    if not enabled:
        return text
    prefix = ""
    if bold:
        prefix += ANSI_BOLD
    if dim:
        prefix += ANSI_DIM
    prefix += color
    return f"{prefix}{text}{ANSI_RESET}"


def rank_color(rank: int) -> str:
    if rank == 1:
        return ANSI_GREEN
    if rank == 2:
        return ANSI_YELLOW
    if rank == 3:
        return ANSI_CYAN
    return ANSI_MAGENTA


def blank_manual_label() -> dict[str, Any]:
    return {
        "status": "pending",
        "use_for_training": True,
        "approved_rank": None,
        "chosen_action_name": "",
        "chosen_card_name": "",
        "chosen_card_index": None,
        "chosen_target_name": "",
        "chosen_target_index": None,
        "candidate_id": "",
        "confirmed_tags": [],
        "reviewer": "",
        "notes": "",
    }


def blank_label_stub() -> dict[str, Any]:
    return {
        "final_action_name": "",
        "final_card_name": "",
        "final_target_name": "",
        "approved_rank": None,
        "confirmed_tags": [],
        "note": "",
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Interactively label the STS2 live-coach queue."
    )
    parser.add_argument(
        "--queue-file",
        default=str(DEFAULT_QUEUE_FILE),
        help="Queue JSON file to edit. Defaults to the adapter runtime live_coach_label_queue/latest_queue.json file.",
    )
    parser.add_argument(
        "--reviewer",
        default="",
        help="Optional reviewer name written into manual_label.reviewer.",
    )
    parser.add_argument(
        "--start",
        type=int,
        default=1,
        help="1-based item index to start from after filtering. Default is 1.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Maximum number of items to process after filtering. Default is 0 (all).",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=0,
        help="Alias for --limit.",
    )
    parser.add_argument(
        "--all-items",
        "--all",
        action="store_true",
        help="Show approved/rejected items too. Default shows only pending items.",
    )
    parser.add_argument(
        "--list-only",
        "--list",
        action="store_true",
        help="Print the filtered queue items without entering interactive labeling.",
    )
    parser.add_argument(
        "--clear-labels",
        action="store_true",
        help="Reset manual_label and legacy label_stub blocks for every queue item, then save and exit.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color output.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_queue(path: Path) -> tuple[dict[str, Any] | list[Any], list[dict[str, Any]]]:
    payload = load_json(path)
    if isinstance(payload, dict):
        items = payload.get("items", [])
        if not isinstance(items, list):
            raise ValueError("Queue file must contain an 'items' list.")
        return payload, [item for item in items if isinstance(item, dict)]
    if isinstance(payload, list):
        return payload, [item for item in payload if isinstance(item, dict)]
    raise ValueError("Queue file must contain a JSON object or a JSON array.")


def normalized_status(manual_label: dict[str, Any]) -> str:
    return str(manual_label.get("status", "")).strip().lower()


def manual_label_status_allows_export(status: Any) -> bool:
    return str(status or "").strip().lower() in APPROVED_STATUSES


def ensure_manual_label(item: dict[str, Any]) -> dict[str, Any]:
    existing = item.get("manual_label", {}) if isinstance(item.get("manual_label"), dict) else {}
    manual_label = blank_manual_label()
    manual_label.update(existing)
    item["manual_label"] = manual_label
    return manual_label


def reset_item_labels(item: dict[str, Any]) -> None:
    item["manual_label"] = blank_manual_label()
    if isinstance(item.get("label_stub"), dict):
        item["label_stub"] = blank_label_stub()


def item_needs_review(item: dict[str, Any]) -> bool:
    manual_label = ensure_manual_label(item)
    status = normalized_status(manual_label)
    if manual_label_status_allows_export(status):
        return False
    if status in REJECTED_STATUSES:
        return False
    if manual_label.get("use_for_training") is False:
        return False
    return True


def summarize_items(items: list[dict[str, Any]]) -> tuple[Counter[str], Counter[str]]:
    status_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    for item in items:
        manual_label = ensure_manual_label(item)
        status = normalized_status(manual_label) or "pending"
        status_counts[status] += 1
        category_counts[str(item.get("category", "unknown"))] += 1
    return status_counts, category_counts


def update_summary(payload: dict[str, Any] | list[Any], items: list[dict[str, Any]]) -> None:
    if not isinstance(payload, dict):
        return
    summary = payload.get("summary", {}) if isinstance(payload.get("summary"), dict) else {}
    status_counts, category_counts = summarize_items(items)
    summary["item_count"] = len(items)
    summary["status_counts"] = dict(status_counts)
    summary["written_category_counts"] = dict(category_counts)
    summary["approved_count"] = status_counts.get("approved", 0)
    summary["pending_count"] = status_counts.get("pending", 0)
    summary["rejected_count"] = status_counts.get("rejected", 0)
    summary["merged_existing_labels"] = {}
    summary["preserved_existing_labels"] = {}
    payload["summary"] = summary


def save_queue(path: Path, payload: dict[str, Any] | list[Any], items: list[dict[str, Any]]) -> None:
    if isinstance(payload, dict):
        payload["items"] = items
    update_summary(payload, items)
    next_payload: Any = payload if isinstance(payload, dict) else items
    path.write_text(json.dumps(next_payload, ensure_ascii=False, indent=2), encoding="utf-8-sig")


def format_target(target_name: Any, target_index: Any) -> str:
    target = str(target_name or "").strip()
    if isinstance(target_index, int):
        if target:
            return f"{target} [idx {target_index}]"
        return f"[idx {target_index}]"
    return target


def format_card(card_name: Any, card_index: Any) -> str:
    card = str(card_name or "").strip()
    if isinstance(card_index, int) and card:
        return f"{card} [card {card_index}]"
    return card


def format_action(
    action_name: Any,
    card_name: Any,
    target_name: Any,
    target_index: Any = None,
    card_index: Any = None,
) -> str:
    action = str(action_name or "").strip() or "unknown"
    card = format_card(card_name, card_index)
    target = format_target(target_name, target_index)
    if action == "play_card":
        if card and target:
            return f"play {card} -> {target}"
        if card:
            return f"play {card}"
    if action == "end_turn":
        return "end_turn"
    if card and target:
        return f"{action} {card} -> {target}"
    if card:
        return f"{action} {card}"
    return action


def compact_text(value: Any, limit: int = 160) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


def get_recommendation(item: dict[str, Any]) -> dict[str, Any]:
    return item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}


def get_inferred_action(item: dict[str, Any]) -> dict[str, Any]:
    return item.get("inferred_action", {}) if isinstance(item.get("inferred_action"), dict) else {}


def describe_enemy_intent(enemy: dict[str, Any]) -> str:
    intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
    if intents and isinstance(intents[0], dict):
        intent = intents[0]
        intent_type = str(intent.get("intent_type", "") or "").strip() or str(enemy.get("intent", "") or "").strip()
        total_damage = intent.get("total_damage")
        hits = intent.get("hits")
        if isinstance(total_damage, int) and total_damage > 0:
            if isinstance(hits, int) and hits > 1:
                return f"{intent_type} {total_damage} ({hits} hits)"
            return f"{intent_type} {total_damage}"
        return intent_type or "Unknown"
    return str(enemy.get("intent", "") or "Unknown").strip() or "Unknown"


def load_state_summary_from_item(item: dict[str, Any]) -> dict[str, Any]:
    existing = item.get("state_summary", {}) if isinstance(item.get("state_summary"), dict) else {}
    if existing:
        return existing

    for raw_path in (item.get("capture_path"), item.get("capture_file"), item.get("benchmark_file")):
        path_text = str(raw_path or "").strip()
        if not path_text:
            continue
        path = Path(path_text)
        if not path.is_file():
            continue
        try:
            payload = load_json(path)
        except Exception:
            continue
        state = payload.get("state", {}) if isinstance(payload, dict) else {}
        if not isinstance(state, dict):
            continue
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        enemies = [enemy for enemy in list(combat.get("enemies", []) or []) if isinstance(enemy, dict)]
        return {
            "turn": state.get("turn"),
            "player": {
                "current_hp": player.get("current_hp", (state.get("run", {}) if isinstance(state.get("run"), dict) else {}).get("current_hp")),
                "max_hp": player.get("max_hp", (state.get("run", {}) if isinstance(state.get("run"), dict) else {}).get("max_hp")),
                "block": player.get("block"),
                "energy": player.get("energy"),
            },
            "incoming_damage": state.get("incoming_damage"),
            "enemies": [
                {
                    "index": enemy.get("index"),
                    "name": enemy.get("name"),
                    "current_hp": enemy.get("current_hp"),
                    "max_hp": enemy.get("max_hp"),
                    "block": enemy.get("block"),
                    "intent": describe_enemy_intent(enemy),
                }
                for enemy in enemies
            ],
        }
    return {}


def get_choice_for_rank(item: dict[str, Any], rank: int) -> dict[str, Any] | None:
    recommendation = get_recommendation(item)
    top_choices = list(recommendation.get("top_choices", []) or [])
    for choice in top_choices:
        if not isinstance(choice, dict):
            continue
        if int(choice.get("rank", -1) or -1) == rank:
            return choice
    if rank == 1 and recommendation:
        return {
            "rank": 1,
            "action_name": recommendation.get("action_name", recommendation.get("action")),
            "card_name": recommendation.get("card_name", recommendation.get("card")),
            "card_index": recommendation.get("card_index"),
            "target_name": recommendation.get("target_name", recommendation.get("target")),
            "target_index": recommendation.get("target_index"),
            "candidate_id": recommendation.get("candidate_id"),
            "rank_confidence": recommendation.get("confidence"),
            "score": recommendation.get("score"),
            "score_gap_vs_best": recommendation.get("score_gap_vs_best"),
            "score_breakdown": recommendation.get("score_breakdown"),
            "projected_damage": recommendation.get("projected_damage"),
            "projected_block_delta": recommendation.get("projected_block_delta"),
            "projected_prevented_damage": recommendation.get("projected_prevented_damage"),
            "projected_unblocked_after": recommendation.get("projected_unblocked_after"),
            "remaining_energy": recommendation.get("remaining_energy"),
        }
    return None


def format_score_breakdown(breakdown: Any) -> str:
    data = breakdown if isinstance(breakdown, dict) else {}
    bits: list[str] = []
    for key, label in (
        ("rollout_bonus", "rollout"),
        ("encounter_rank_bonus", "enc"),
        ("future_intent_bonus", "future"),
    ):
        value = data.get(key)
        if not isinstance(value, (int, float)):
            continue
        if abs(float(value)) < 0.05:
            continue
        bits.append(f"{label}={float(value):+.2f}")
    return " ".join(bits)


def format_projection_metrics(choice: dict[str, Any]) -> str:
    bits: list[str] = []
    projected_damage = choice.get("projected_damage")
    if isinstance(projected_damage, (int, float)):
        bits.append(f"dmg={float(projected_damage):.0f}")
    projected_block_delta = choice.get("projected_block_delta")
    if isinstance(projected_block_delta, (int, float)):
        bits.append(f"block+={float(projected_block_delta):.0f}")
    projected_prevented = choice.get("projected_prevented_damage")
    if isinstance(projected_prevented, (int, float)) and float(projected_prevented) > 0:
        bits.append(f"prevent={float(projected_prevented):.0f}")
    projected_unblocked = choice.get("projected_unblocked_after")
    if isinstance(projected_unblocked, (int, float)):
        bits.append(f"unblocked_after={float(projected_unblocked):.0f}")
    remaining_energy = choice.get("remaining_energy")
    if isinstance(remaining_energy, (int, float)):
        bits.append(f"energy_left={float(remaining_energy):.0f}")
    return " ".join(bits)


def recommendation_margin_summary(recommendation: dict[str, Any]) -> str:
    bits: list[str] = []
    equivalent_top = recommendation.get("equivalent_top_choice_count")
    next_distinct_rank = recommendation.get("next_distinct_rank")
    next_distinct_gap = recommendation.get("next_distinct_gap")
    if isinstance(equivalent_top, int) and equivalent_top > 1:
        bits.append(f"tied_top={equivalent_top}")
    if isinstance(next_distinct_rank, int):
        bits.append(f"next_distinct_rank={next_distinct_rank}")
    if isinstance(next_distinct_gap, (int, float)):
        bits.append(f"next_distinct_gap={float(next_distinct_gap):.2f}")
    return " | ".join(bits)


def render_state_summary_lines(item: dict[str, Any]) -> list[str]:
    summary = load_state_summary_from_item(item)
    if not summary:
        return []

    lines: list[str] = []
    player = summary.get("player", {}) if isinstance(summary.get("player"), dict) else {}
    player_bits: list[str] = []
    current_hp = player.get("current_hp")
    max_hp = player.get("max_hp")
    if isinstance(current_hp, int):
        if isinstance(max_hp, int):
            player_bits.append(f"hp={current_hp}/{max_hp}")
        else:
            player_bits.append(f"hp={current_hp}")
    block = player.get("block")
    if isinstance(block, int):
        player_bits.append(f"block={block}")
    energy = player.get("energy")
    if isinstance(energy, int):
        player_bits.append(f"energy={energy}")
    incoming_damage = summary.get("incoming_damage")
    if isinstance(incoming_damage, int):
        player_bits.append(f"incoming={incoming_damage}")
    if player_bits:
        lines.append("player: " + " | ".join(player_bits))

    enemies = [enemy for enemy in list(summary.get("enemies", []) or []) if isinstance(enemy, dict)]
    for enemy in enemies[:3]:
        enemy_bits: list[str] = []
        index = enemy.get("index")
        name = str(enemy.get("name", "") or "").strip() or "enemy"
        prefix = f"enemy[{index}]" if isinstance(index, int) else "enemy"
        enemy_bits.append(name)
        current_hp = enemy.get("current_hp")
        max_hp = enemy.get("max_hp")
        if isinstance(current_hp, int):
            if isinstance(max_hp, int):
                enemy_bits.append(f"hp={current_hp}/{max_hp}")
            else:
                enemy_bits.append(f"hp={current_hp}")
        block = enemy.get("block")
        if isinstance(block, int) and block > 0:
            enemy_bits.append(f"block={block}")
        intent = str(enemy.get("intent", "") or "").strip()
        if intent:
            enemy_bits.append(f"intent={intent}")
        lines.append(f"{prefix}: " + " | ".join(enemy_bits))
    return lines


def render_rank_line(item: dict[str, Any], rank: int, *, use_color: bool) -> str:
    choice = get_choice_for_rank(item, rank)
    prefix = style_text(f"#{rank}", rank_color(rank), enabled=use_color, bold=True)
    if not isinstance(choice, dict):
        return f"  {prefix} unavailable"

    action_text = format_action(
        choice.get("action_name"),
        choice.get("card_name", choice.get("label")),
        choice.get("target_name"),
        choice.get("target_index"),
        choice.get("card_index"),
    )
    bits = [action_text]
    score = choice.get("score")
    if isinstance(score, (int, float)):
        bits.append(f"score={float(score):.2f}")
    rel_conf = choice.get("rank_confidence")
    if isinstance(rel_conf, (int, float)):
        bits.append(f"rel_conf={float(rel_conf):.2f}")
    gap = choice.get("score_gap_vs_best")
    if isinstance(gap, (int, float)):
        bits.append(f"gap={float(gap):.2f}")
    projection_text = format_projection_metrics(choice)
    if projection_text:
        bits.append(projection_text)
    breakdown_text = format_score_breakdown(choice.get("score_breakdown"))
    if breakdown_text:
        bits.append(breakdown_text)
    text = " | ".join(bits)
    return "  " + prefix + " " + style_text(text, rank_color(rank), enabled=use_color, bold=(rank == 1))


def available_display_ranks(item: dict[str, Any], limit: int = 3) -> list[int]:
    ranks: list[int] = []
    for rank in range(1, max(1, int(limit)) + 1):
        if isinstance(get_choice_for_rank(item, rank), dict):
            ranks.append(rank)
    return ranks or [1]


def print_summary(items: list[dict[str, Any]]) -> None:
    status_counts, category_counts = summarize_items(items)
    print(f"Queue items: {len(items)}")
    print("Status counts:")
    for label, count in status_counts.most_common():
        print(f"  - {label}: {count}")
    print("Category counts:")
    for label, count in category_counts.most_common():
        print(f"  - {label}: {count}")
    print("")


def print_item(item: dict[str, Any], *, display_index: int, display_total: int, use_color: bool) -> None:
    recommendation = get_recommendation(item)
    inferred = get_inferred_action(item)
    comparison = item.get("comparison", {}) if isinstance(item.get("comparison"), dict) else {}
    encounter_context = item.get("encounter_context", {}) if isinstance(item.get("encounter_context"), dict) else {}
    manual_label = ensure_manual_label(item)

    print("=" * 80)
    print(
        f"[{display_index}/{display_total}] queue_id={item.get('queue_id', '')} "
        f"priority={item.get('priority', '?')} category={item.get('category', 'unknown')}"
    )
    print(
        f"turn={item.get('turn', '?')} encounter={item.get('encounter_signature', '?')} "
        f"capture={item.get('capture_path', '')}"
    )
    for line in render_state_summary_lines(item):
        print(line)
    print(
        f"current_label: status={manual_label.get('status', 'pending')} "
        f"use_for_training={manual_label.get('use_for_training', True)} "
        f"approved_rank={manual_label.get('approved_rank')}"
    )
    top1_bits = [
        "top1: "
        + format_action(
            recommendation.get("action_name", recommendation.get("action")),
            recommendation.get("card_name", recommendation.get("card")),
            recommendation.get("target_name", recommendation.get("target")),
            recommendation.get("target_index"),
            recommendation.get("card_index"),
        )
    ]
    if isinstance(recommendation.get("score"), (int, float)):
        top1_bits.append(f"score={float(recommendation.get('score')):.2f}")
    if isinstance(recommendation.get("confidence"), (int, float)):
        top1_bits.append(f"conf={float(recommendation.get('confidence')):.2f}")
    top1_projection = format_projection_metrics(recommendation)
    if top1_projection:
        top1_bits.append(top1_projection)
    top1_breakdown = format_score_breakdown(recommendation.get("score_breakdown"))
    if top1_breakdown:
        top1_bits.append(top1_breakdown)
    print(" | ".join(top1_bits))
    actual_text = format_action(
        inferred.get("action_name", inferred.get("action")),
        inferred.get("card_name", inferred.get("card")),
        inferred.get("target_name", inferred.get("target")),
        inferred.get("target_index"),
        inferred.get("card_index"),
    )
    print("actual: " + style_text(actual_text, ANSI_RED, enabled=use_color, bold=False) + f" (conf={inferred.get('confidence', '?')})")
    print(f"compare: rank={comparison.get('actual_rank_in_top_choices')} summary={comparison.get('summary', '')}")
    margin_summary = recommendation_margin_summary(recommendation)
    if margin_summary:
        print(f"margins: {margin_summary}")
    forecast_summary = str(
        ((recommendation.get("intent_forecast", {}) if isinstance(recommendation.get("intent_forecast"), dict) else {}).get("summary"))
        or encounter_context.get("intent_forecast_summary", "")
        or ""
    ).strip()
    if forecast_summary:
        print(f"forecast: {compact_text(forecast_summary, 220)}")

    reason = compact_text(recommendation.get("reason", ""), 220)
    if reason:
        print(f"reason: {reason}")

    print("top-3 recommendations:")
    for rank in available_display_ranks(item, limit=3):
        print(render_rank_line(item, rank, use_color=use_color))

    evidence = list(inferred.get("evidence", []) or [])
    if evidence:
        print(f"evidence: {compact_text(' | '.join(str(entry) for entry in evidence), 220)}")
    notes = str(manual_label.get("notes", "") or "").strip()
    if notes:
        print(f"notes: {notes}")
    print("commands: 1/2/3=approve rank, c=custom approve, x=reject(no train), s=skip, q=save and quit")


def prompt_text(label: str) -> str:
    try:
        return input(label).strip()
    except (EOFError, KeyboardInterrupt):
        return "q"


def prompt_optional_int(label: str) -> int | None:
    raw_value = prompt_text(label)
    if raw_value.lower() == "q":
        raise KeyboardInterrupt
    if not raw_value:
        return None
    try:
        return int(raw_value)
    except ValueError:
        print("Please enter an integer, or press Enter to leave it blank.")
        return prompt_optional_int(label)


def apply_rank_approval(item: dict[str, Any], rank: int, reviewer: str) -> str:
    choice = get_choice_for_rank(item, rank)
    if not isinstance(choice, dict):
        return f"Rank #{rank} is unavailable for this item."

    manual_label = ensure_manual_label(item)
    manual_label["status"] = "approved"
    manual_label["use_for_training"] = True
    manual_label["approved_rank"] = int(rank)
    manual_label["chosen_action_name"] = str(choice.get("action_name", "")).strip()
    manual_label["chosen_card_name"] = str(choice.get("card_name", "")).strip()
    manual_label["chosen_card_index"] = choice.get("card_index") if isinstance(choice.get("card_index"), int) else None
    manual_label["chosen_target_name"] = str(choice.get("target_name", "")).strip()
    manual_label["chosen_target_index"] = choice.get("target_index") if isinstance(choice.get("target_index"), int) else None
    manual_label["candidate_id"] = str(choice.get("candidate_id", "")).strip()
    manual_label["notes"] = ""
    manual_label.pop("confidence", None)
    if reviewer:
        manual_label["reviewer"] = reviewer
    choice_confidence = choice.get("rank_confidence")
    if not isinstance(choice_confidence, (int, float)) and rank == 1:
        recommendation = get_recommendation(item)
        choice_confidence = recommendation.get("confidence")
    if isinstance(choice_confidence, (int, float)):
        manual_label["confidence"] = choice_confidence
    return f"Approved rank #{rank}."


def apply_custom_label(item: dict[str, Any], reviewer: str) -> str:
    manual_label = ensure_manual_label(item)
    action_name = prompt_text("chosen_action_name: ")
    if action_name.lower() == "q":
        raise KeyboardInterrupt
    if not action_name:
        return "No change made."

    card_name = prompt_text("chosen_card_name (optional): ")
    if card_name.lower() == "q":
        raise KeyboardInterrupt
    card_index = prompt_optional_int("chosen_card_index (optional): ")
    target_name = prompt_text("chosen_target_name (optional): ")
    if target_name.lower() == "q":
        raise KeyboardInterrupt
    target_index = prompt_optional_int("chosen_target_index (optional): ")
    candidate_id = prompt_text("candidate_id (optional): ")
    if candidate_id.lower() == "q":
        raise KeyboardInterrupt
    notes = prompt_text("notes (optional): ")
    if notes.lower() == "q":
        raise KeyboardInterrupt

    manual_label["status"] = "approved"
    manual_label["use_for_training"] = True
    manual_label["approved_rank"] = None
    manual_label["chosen_action_name"] = action_name
    manual_label["chosen_card_name"] = card_name
    manual_label["chosen_card_index"] = card_index
    manual_label["chosen_target_name"] = target_name
    manual_label["chosen_target_index"] = target_index
    manual_label["candidate_id"] = candidate_id
    manual_label["notes"] = notes
    if reviewer:
        manual_label["reviewer"] = reviewer
    return "Saved custom label."


def apply_rejection(item: dict[str, Any], reviewer: str) -> str:
    manual_label = ensure_manual_label(item)
    notes = prompt_text("reject note (optional): ")
    if notes.lower() == "q":
        raise KeyboardInterrupt
    manual_label["status"] = "rejected"
    manual_label["use_for_training"] = False
    manual_label["approved_rank"] = None
    manual_label["chosen_action_name"] = ""
    manual_label["chosen_card_name"] = ""
    manual_label["chosen_card_index"] = None
    manual_label["chosen_target_name"] = ""
    manual_label["chosen_target_index"] = None
    manual_label["candidate_id"] = ""
    manual_label["notes"] = notes
    if reviewer:
        manual_label["reviewer"] = reviewer
    return "Marked as rejected and excluded from training."


def filter_items(
    items: list[dict[str, Any]],
    *,
    all_items: bool,
    start: int,
    limit: int,
) -> list[tuple[int, dict[str, Any]]]:
    indexed = list(enumerate(items))
    if not all_items:
        indexed = [(index, item) for index, item in indexed if item_needs_review(item)]

    start_index = max(0, int(start) - 1)
    indexed = indexed[start_index:]
    if int(limit) > 0:
        indexed = indexed[: int(limit)]
    return indexed


def compact_top3(item: dict[str, Any], *, use_color: bool) -> str:
    parts: list[str] = []
    for rank in available_display_ranks(item, limit=3):
        choice = get_choice_for_rank(item, rank)
        label = "unavailable"
        if isinstance(choice, dict):
            label = format_action(
                choice.get("action_name"),
                choice.get("card_name", choice.get("label")),
                choice.get("target_name"),
                choice.get("target_index"),
                choice.get("card_index"),
            )
        prefix = style_text(f"#{rank}", rank_color(rank), enabled=use_color, bold=True)
        parts.append(f"{prefix} {label}")
    return " | ".join(parts)


def print_list(indexed_items: list[tuple[int, dict[str, Any]]], *, use_color: bool) -> None:
    for display_index, (_, item) in enumerate(indexed_items, start=1):
        manual_label = ensure_manual_label(item)
        print(
            f"[{display_index}] {item.get('queue_id', '')} "
            f"priority={item.get('priority', '?')} category={item.get('category', 'unknown')} "
            f"status={manual_label.get('status', 'pending')}"
        )
        print("    " + compact_top3(item, use_color=use_color))


def run_interactive(
    queue_path: Path,
    payload: dict[str, Any] | list[Any],
    items: list[dict[str, Any]],
    indexed_items: list[tuple[int, dict[str, Any]]],
    reviewer: str,
    *,
    use_color: bool,
) -> int:
    if not indexed_items:
        print("No items need review.")
        return 0

    total = len(indexed_items)
    for display_index, (_, item) in enumerate(indexed_items, start=1):
        print_item(item, display_index=display_index, display_total=total, use_color=use_color)
        while True:
            command = prompt_text("choose > ").lower()
            if command in {"1", "2", "3"}:
                message = apply_rank_approval(item, int(command), reviewer)
                save_queue(queue_path, payload, items)
                print(message)
                break
            if command in {"c", "custom"}:
                message = apply_custom_label(item, reviewer)
                save_queue(queue_path, payload, items)
                print(message)
                break
            if command in {"x", "reject"}:
                message = apply_rejection(item, reviewer)
                save_queue(queue_path, payload, items)
                print(message)
                break
            if command in {"s", "skip", ""}:
                print("Skipped.")
                break
            if command in {"q", "quit", "exit"}:
                save_queue(queue_path, payload, items)
                print("Saved and exited.")
                return 0
            print("Invalid command. Use 1/2/3/c/x/s/q.")

    save_queue(queue_path, payload, items)
    print("Review pass finished and saved.")
    return 0


def clear_labels(queue_path: Path, payload: dict[str, Any] | list[Any], items: list[dict[str, Any]]) -> int:
    for item in items:
        reset_item_labels(item)
    save_queue(queue_path, payload, items)
    print(f"Cleared manual labels for {len(items)} queue items.")
    return 0


def main() -> int:
    ensure_utf8_stdio()
    args = parse_args()
    queue_path = Path(args.queue_file).resolve()
    if not queue_path.exists():
        raise FileNotFoundError(f"Queue file not found: {queue_path}")

    payload, items = load_queue(queue_path)
    use_color = color_enabled(no_color=bool(args.no_color))
    limit = int(args.max_items) if int(args.max_items) > 0 else int(args.limit)

    if args.clear_labels:
        return clear_labels(queue_path, payload, items)

    print(f"Queue file: {queue_path}")
    print_summary(items)

    indexed_items = filter_items(
        items,
        all_items=bool(args.all_items),
        start=int(args.start),
        limit=limit,
    )
    print(f"Filtered items: {len(indexed_items)}")

    if args.list_only:
        print_list(indexed_items, use_color=use_color)
        return 0

    return run_interactive(
        queue_path,
        payload,
        items,
        indexed_items,
        str(args.reviewer or "").strip(),
        use_color=use_color,
    )


if __name__ == "__main__":
    raise SystemExit(main())
