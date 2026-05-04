from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
CURRENT_DIR = Path(__file__).resolve().parent
DEFAULT_CAPTURE_DIR = ADAPTER_DIR / "fixtures" / "captured"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))
PROJECT_ROOT = ADAPTER_DIR.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402

import skills  # noqa: E402
from runtime_layout import (
    COMBAT_MLP_POLICY,
    COMBAT_POLICY_ROUTER,
    COMBAT_TRANSITION_DATASET,
    HIGH_DISAGREEMENT_QUEUE_DIR,
)
from build_live_capture_encounter_queue import (  # noqa: E402
    build_recommendation,
    build_state_summary,
    compact_text,
    format_candidate_choice,
    infer_encounter_signature,
    sanitize_existing_items,
    summarize_top_choice_group,
    unique_texts,
)
from build_live_coach_label_queue import (  # noqa: E402
    load_existing_queue_items,
    merge_label_state,
    preserve_existing_labeled_items,
)
from combat_encounter_profile import detect_encounter_profile_from_state  # noqa: E402
from combat_rl import LinearCandidateRanker, MlpCandidateRanker  # noqa: E402
from live_combat_coach import build_scene_key, compare_recommendation_to_inference  # noqa: E402


DEFAULT_TRANSITION_DATASET = COMBAT_TRANSITION_DATASET
DEFAULT_OUTPUT_DIR = HIGH_DISAGREEMENT_QUEUE_DIR
DEFAULT_GLOBAL_POLICY = COMBAT_MLP_POLICY
DEFAULT_ROUTER_POLICY = COMBAT_POLICY_ROUTER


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
        description="Build a high-disagreement combat review queue from captured STS2 transition data."
    )
    parser.add_argument(
        "--transition-dataset",
        default=str(DEFAULT_TRANSITION_DATASET),
        help="Combat transition dataset JSONL path.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for queue JSON/Markdown outputs.",
    )
    parser.add_argument(
        "--capture-dir",
        default=str(DEFAULT_CAPTURE_DIR),
        help="Optional capture directory used to back-link queue items to capture files.",
    )
    parser.add_argument(
        "--global-policy",
        default=str(DEFAULT_GLOBAL_POLICY),
        help="Global combat policy JSON path.",
    )
    parser.add_argument(
        "--router-policy",
        default=str(DEFAULT_ROUTER_POLICY),
        help="Router combat policy path (.py or .json).",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=40,
        help="Maximum number of prioritized queue items to write before preserved labels are appended.",
    )
    parser.add_argument(
        "--per-encounter-limit",
        type=int,
        default=16,
        help="Maximum number of written items per encounter signature. Default: 16.",
    )
    parser.add_argument(
        "--encounter-profile",
        action="append",
        default=[],
        help="Only include the given encounter profile id. Can be repeated.",
    )
    parser.add_argument(
        "--include-routine",
        action="store_true",
        help="Also include routine non-disagreement rows instead of only high-divergence review targets.",
    )
    parser.add_argument(
        "--no-capture-index",
        action="store_true",
        help="Skip scanning fixtures/captured for scene-key back-links.",
    )
    parser.add_argument(
        "--max-teacher-confidence",
        type=float,
        default=0.82,
        help="Treat teacher top-1 as uncertain when confidence is at or below this value.",
    )
    parser.add_argument(
        "--max-top-gap",
        type=float,
        default=5.0,
        help="Treat teacher top-1 as close-call when the next distinct gap is at or below this value.",
    )
    parser.add_argument(
        "--high-hp-loss-threshold",
        type=float,
        default=0.2,
        help="Treat rows at or above this normalized HP loss as high-damage review targets.",
    )
    parser.add_argument(
        "--severe-hp-loss-threshold",
        type=float,
        default=0.45,
        help="Treat rows at or above this normalized HP loss as severe review targets.",
    )
    parser.add_argument(
        "--low-action-confidence",
        type=float,
        default=0.84,
        help="Treat inferred transition actions at or below this confidence as review-worthy.",
    )
    parser.add_argument(
        "--teacher-candidates",
        type=int,
        default=6,
        help="Max teacher candidates to request per state. Default: 6.",
    )
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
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


def normalize_text(value: Any) -> str:
    return str(value or "").strip().lower()


def load_policy(path: Path) -> tuple[Any | None, str]:
    resolved = path.resolve()
    if not resolved.exists():
        return None, f"missing_policy:{resolved}"

    if resolved.suffix.lower() == ".json":
        payload = load_json(resolved)
        if not isinstance(payload, dict):
            return None, f"invalid_policy_json:{resolved}"
        policy_type = str(payload.get("type", "linear_candidate_ranker") or "linear_candidate_ranker").strip()
        if policy_type == "linear_candidate_ranker":
            return LinearCandidateRanker(payload), ""
        if policy_type == "mlp_candidate_ranker":
            return MlpCandidateRanker(payload), ""
        return None, f"unsupported_policy_type:{policy_type}"

    if resolved.suffix.lower() == ".py":
        module_name = f"sts2_high_disagreement_policy_{abs(hash(str(resolved)))}"
        spec = importlib.util.spec_from_file_location(module_name, resolved)
        if spec is None or spec.loader is None:
            return None, f"cannot_import_policy:{resolved}"
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        policy = getattr(module, "POLICY", None)
        if policy is not None:
            return policy, ""
        for builder_name in ("load_policy", "build_policy"):
            builder = getattr(module, builder_name, None)
            if callable(builder):
                return builder(), ""
        if callable(getattr(module, "score_candidates", None)):
            return module, ""
        return None, f"python_policy_missing_entrypoint:{resolved}"

    return None, f"unsupported_policy_suffix:{resolved.suffix.lower()}"


def normalize_policy_result(result: Any, candidate_count: int) -> tuple[list[float] | None, dict[str, Any]]:
    if isinstance(result, dict):
        scores = result.get("scores")
        if isinstance(scores, list) and len(scores) == candidate_count:
            return [float(score or 0.0) for score in scores], dict(result)
    if isinstance(result, list) and len(result) == candidate_count:
        return [float(score or 0.0) for score in result], {}
    return None, {}


def run_policy(
    policy: Any,
    observation: dict[str, Any],
    candidates: list[dict[str, Any]],
    context: dict[str, Any],
) -> tuple[list[float] | None, dict[str, Any]]:
    if hasattr(policy, "score_candidates") and callable(policy.score_candidates):
        result = policy.score_candidates(observation, candidates, context)
        return normalize_policy_result(result, len(candidates))
    if hasattr(policy, "predict") and callable(policy.predict):
        result = policy.predict(observation, candidates, context)
        return normalize_policy_result(result, len(candidates))
    if callable(policy):
        result = policy(observation, candidates, context)
        return normalize_policy_result(result, len(candidates))
    return None, {"error": "policy_not_callable"}


def margin_confidence(scores: list[float], explicit_confidence: Any = None) -> float:
    if isinstance(explicit_confidence, (int, float)):
        return max(0.0, min(1.0, float(explicit_confidence)))
    if not scores:
        return 0.0
    if len(scores) == 1:
        return 0.9
    sorted_scores = sorted(scores, reverse=True)
    margin = sorted_scores[0] - sorted_scores[1]
    return max(0.0, min(0.99, 0.5 + (0.45 * math.tanh(margin / 4.0))))


def top_rank_confidences(scores: list[float], ranked_indices: list[int], limit: int = 3) -> dict[int, float]:
    top_indices = list(ranked_indices[:limit])
    if not top_indices:
        return {}
    top_scores = [float(scores[index]) for index in top_indices]
    max_score = max(top_scores)
    spread = max_score - min(top_scores)
    temperature = max(0.75, spread / 1.8)
    shifted = [math.exp((score - max_score) / temperature) for score in top_scores]
    total = sum(shifted)
    if total <= 0:
        uniform = 1.0 / float(len(top_indices))
        return {index: round(uniform, 4) for index in top_indices}
    return {
        top_indices[offset]: round(shifted[offset] / total, 4)
        for offset in range(len(top_indices))
    }


def format_policy_choice(candidate: dict[str, Any], *, rank: int, score: float, best_score: float, rank_confidence: float) -> dict[str, Any]:
    preview = candidate.get("preview", {}) if isinstance(candidate.get("preview"), dict) else {}
    score_like_candidate = {
        **dict(candidate),
        "teacher_score": score,
        "teacher_probability": rank_confidence,
        "margin_vs_best": round(best_score - score, 4),
    }
    choice = format_candidate_choice(score_like_candidate, rank)
    choice["label"] = candidate.get("label")
    choice["reason"] = candidate.get("reason", preview.get("reason"))
    return choice


def build_policy_choice_bundle(
    *,
    label: str,
    policy: Any | None,
    observation: dict[str, Any],
    candidates: list[dict[str, Any]],
    context: dict[str, Any],
) -> dict[str, Any]:
    if policy is None:
        return {
            "available": False,
            "label": label,
        }

    scores, meta = run_policy(policy, observation, candidates, context)
    if not isinstance(scores, list) or len(scores) != len(candidates):
        return {
            "available": False,
            "label": label,
            "error": str(meta.get("error", "scores_unavailable") or "scores_unavailable"),
        }

    ranked_indices = sorted(range(len(candidates)), key=lambda index: scores[index], reverse=True)
    if not ranked_indices:
        return {
            "available": False,
            "label": label,
            "error": "no_candidates",
        }

    explicit_confidence = meta.get("confidence")
    confidence = margin_confidence(scores, explicit_confidence=explicit_confidence)
    top_confidences = top_rank_confidences(scores, ranked_indices, limit=3)
    best_index = ranked_indices[0]
    best_candidate = candidates[best_index]
    best_score = float(scores[best_index])
    top_choices = [
        format_policy_choice(
            candidates[candidate_index],
            rank=rank,
            score=float(scores[candidate_index]),
            best_score=best_score,
            rank_confidence=top_confidences.get(candidate_index, 0.0),
        )
        for rank, candidate_index in enumerate(ranked_indices[:3], start=1)
    ]
    top_choice_summary = summarize_top_choice_group(top_choices)
    preview = best_candidate.get("preview", {}) if isinstance(best_candidate.get("preview"), dict) else {}
    return {
        "available": True,
        "label": label,
        "policy_name": str(meta.get("policy_name", "") or getattr(policy, "name", "") or label).strip(),
        "policy_type": str(meta.get("policy_type", "") or getattr(policy, "policy_type", "") or "").strip(),
        "router_selected_policy": str(meta.get("router_selected_policy", "") or "").strip(),
        "router_policy_path": str(meta.get("router_policy_path", "") or "").strip(),
        "action_name": best_candidate.get("action_name"),
        "card_name": best_candidate.get("card_name"),
        "card_index": best_candidate.get("card_index"),
        "target_name": best_candidate.get("target_name"),
        "target_index": best_candidate.get("target_index"),
        "candidate_id": best_candidate.get("candidate_id"),
        "confidence": round(confidence, 4),
        "score": round(best_score, 4),
        "reason": best_candidate.get("reason", preview.get("reason")),
        "equivalent_top_choice_count": top_choice_summary.get("equivalent_top_choice_count"),
        "next_distinct_rank": top_choice_summary.get("next_distinct_rank"),
        "next_distinct_gap": top_choice_summary.get("next_distinct_gap"),
        "top_choices": top_choices,
    }


def build_actual_action(action: dict[str, Any]) -> dict[str, Any]:
    return {
        "action_name": action.get("action_name"),
        "card_name": action.get("card_name"),
        "card_index": action.get("card_index"),
        "target_name": action.get("target_name"),
        "target_index": action.get("target_index"),
        "candidate_id": action.get("candidate_id"),
        "confidence": action.get("confidence"),
        "decision_tags": list(action.get("decision_tags", []) or []),
        "label_quality": action.get("label_quality"),
        "evidence": [str(action.get("summary", "")).strip()] if str(action.get("summary", "")).strip() else [],
    }


def actions_match(left: dict[str, Any] | None, right: dict[str, Any] | None) -> bool:
    lhs = left if isinstance(left, dict) else {}
    rhs = right if isinstance(right, dict) else {}
    left_action = str(lhs.get("action_name", "") or "").strip()
    right_action = str(rhs.get("action_name", "") or "").strip()
    if not left_action or left_action != right_action:
        return False

    left_candidate_id = str(lhs.get("candidate_id", "") or "").strip()
    right_candidate_id = str(rhs.get("candidate_id", "") or "").strip()
    if left_candidate_id and right_candidate_id:
        return left_candidate_id == right_candidate_id

    left_card_index = lhs.get("card_index")
    right_card_index = rhs.get("card_index")
    if isinstance(left_card_index, int) and isinstance(right_card_index, int):
        if left_card_index != right_card_index:
            return False

    left_target_index = lhs.get("target_index")
    right_target_index = rhs.get("target_index")
    if isinstance(left_target_index, int) and isinstance(right_target_index, int):
        if left_target_index != right_target_index:
            return False

    left_card_name = str(lhs.get("card_name", "") or "").strip()
    right_card_name = str(rhs.get("card_name", "") or "").strip()
    if left_card_name and right_card_name and left_card_name != right_card_name:
        return False

    left_target_name = str(lhs.get("target_name", "") or "").strip()
    right_target_name = str(rhs.get("target_name", "") or "").strip()
    if left_target_name and right_target_name and left_target_name != right_target_name:
        return False

    return True


def action_rank_in_top_choices(action: dict[str, Any], top_choices: list[dict[str, Any]]) -> int | None:
    for choice in top_choices:
        if not isinstance(choice, dict):
            continue
        if actions_match(action, choice):
            rank = choice.get("rank")
            if isinstance(rank, int):
                return rank
    return None


def has_enabled_play_card(candidates: list[dict[str, Any]]) -> bool:
    return any(
        isinstance(candidate, dict)
        and bool(candidate.get("enabled", False))
        and str(candidate.get("action_name", "") or "") == "play_card"
        for candidate in candidates
    )


def build_capture_scene_index(capture_dir: Path) -> tuple[dict[str, dict[str, Any]], list[str], Counter[str]]:
    index: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    stats: Counter[str] = Counter()
    if not capture_dir.exists():
        warnings.append(f"Capture dir does not exist: {capture_dir}")
        return index, warnings, stats

    for path in sorted(capture_dir.rglob("*.json"), key=lambda item: item.stat().st_mtime):
        stats["files_seen"] += 1
        try:
            payload = load_json(path)
        except Exception as exc:
            warnings.append(f"Failed to load capture {path}: {exc}")
            continue
        stats["files_loaded"] += 1
        state = payload.get("state") if isinstance(payload, dict) else None
        if not isinstance(state, dict):
            continue
        if str(state.get("screen", "")).upper() != "COMBAT":
            continue
        stats["combat_states"] += 1
        scene_key = build_scene_key(state)
        index[scene_key] = {
            "path": str(path.resolve()),
            "captured_at": payload.get("captured_at"),
            "tags": list(payload.get("tags", []) or []),
            "combat_summary": dict(payload.get("combat_summary", {}) or {}),
        }
    return index, warnings, stats


def effective_normalized_hp_loss(row: dict[str, Any], before_state: dict[str, Any]) -> float | None:
    encounter_outcome = row.get("encounter_outcome", {}) if isinstance(row.get("encounter_outcome"), dict) else {}
    normalized_hp_loss = encounter_outcome.get("normalized_hp_loss")
    if isinstance(normalized_hp_loss, (int, float)):
        return float(normalized_hp_loss)

    encounter_progress = row.get("encounter_progress", {}) if isinstance(row.get("encounter_progress"), dict) else {}
    hp_loss_so_far = encounter_progress.get("hp_loss_so_far")
    if not isinstance(hp_loss_so_far, (int, float)):
        return None

    run = before_state.get("run", {}) if isinstance(before_state.get("run"), dict) else {}
    combat = before_state.get("combat", {}) if isinstance(before_state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    max_hp = run.get("max_hp", player.get("max_hp"))
    if not isinstance(max_hp, (int, float)) or float(max_hp) <= 0:
        return None
    return float(hp_loss_so_far) / float(max_hp)


def build_category(signals: dict[str, Any]) -> str:
    if signals.get("complete_defeat"):
        return "defeat_review"
    if signals.get("severe_hp_loss"):
        return "severe_hp_loss_review"
    if signals.get("actual_vs_teacher_mismatch"):
        return "teacher_actual_disagreement"
    if signals.get("router_vs_global_mismatch"):
        return "policy_router_split"
    if signals.get("teacher_uncertain"):
        return "teacher_uncertain_review"
    return "combat_high_disagreement_review"


def build_priority(
    *,
    row: dict[str, Any],
    actual_action: dict[str, Any],
    recommendation: dict[str, Any],
    comparison: dict[str, Any],
    router_choice: dict[str, Any],
    global_choice: dict[str, Any],
    candidates: list[dict[str, Any]],
    hp_loss: float | None,
    high_hp_loss_threshold: float,
    severe_hp_loss_threshold: float,
    max_teacher_confidence: float,
    max_top_gap: float,
    low_action_confidence: float,
) -> tuple[float, list[str], dict[str, Any], bool]:
    priority = 0.0
    reasons: list[str] = []
    signals: dict[str, Any] = {}

    encounter_outcome = row.get("encounter_outcome", {}) if isinstance(row.get("encounter_outcome"), dict) else {}
    result = str(encounter_outcome.get("result", "") or "").strip().lower()
    complete = bool(encounter_outcome.get("complete"))

    signals["complete_defeat"] = complete and result == "defeat"
    if signals["complete_defeat"]:
        priority += 120.0
        reasons.append("complete encounter defeat should be reviewed first")

    if isinstance(hp_loss, (int, float)):
        if float(hp_loss) >= float(severe_hp_loss_threshold):
            signals["severe_hp_loss"] = True
            priority += 42.0
            reasons.append(
                f"normalized HP loss {float(hp_loss):.3f} reached the severe threshold {float(severe_hp_loss_threshold):.2f}"
            )
        elif float(hp_loss) >= float(high_hp_loss_threshold):
            signals["high_hp_loss"] = True
            priority += 22.0
            reasons.append(
                f"normalized HP loss {float(hp_loss):.3f} reached the high-loss threshold {float(high_hp_loss_threshold):.2f}"
            )
        elif float(hp_loss) >= 0.1:
            priority += 8.0
            reasons.append(f"normalized HP loss is already noticeable at {float(hp_loss):.3f}")

    actual_confidence = actual_action.get("confidence")
    if isinstance(actual_confidence, (int, float)) and float(actual_confidence) <= float(low_action_confidence):
        signals["actual_confidence_low"] = True
        priority += 8.0
        reasons.append("inferred transition action confidence is still low")

    actual_label_quality = normalize_text(actual_action.get("label_quality"))
    if actual_label_quality in {"low", "unknown"}:
        signals["action_label_quality_low"] = True
        priority += 6.0
        reasons.append("transition action label quality is low/unknown")

    if comparison.get("matches_top_choice") is False:
        signals["actual_vs_teacher_mismatch"] = True
        priority += 24.0
        reasons.append("actual action diverged from teacher top-1")
        if comparison.get("matches_top3") is False:
            signals["actual_outside_teacher_top3"] = True
            priority += 10.0
            reasons.append("actual action is outside teacher top-3")
        else:
            actual_rank = comparison.get("actual_rank_in_top_choices")
            if isinstance(actual_rank, int) and actual_rank > 1:
                priority += max(2.0, 8.0 - float(actual_rank))
                reasons.append(f"actual action only appears as teacher ranked choice #{actual_rank}")

    teacher_confidence = recommendation.get("confidence")
    if isinstance(teacher_confidence, (int, float)) and float(teacher_confidence) <= float(max_teacher_confidence):
        signals["teacher_uncertain"] = True
        priority += 9.0
        reasons.append("teacher confidence is still low/moderate")

    teacher_gap = recommendation.get("next_distinct_gap")
    if isinstance(teacher_gap, (int, float)) and float(teacher_gap) <= float(max_top_gap):
        signals["teacher_small_gap"] = True
        priority += 11.0
        reasons.append("teacher top-1 and next distinct option are still close")

    router_matches_teacher = actions_match(router_choice, recommendation) if router_choice.get("available") else None
    global_matches_teacher = actions_match(global_choice, recommendation) if global_choice.get("available") else None
    router_matches_global = (
        actions_match(router_choice, global_choice)
        if router_choice.get("available") and global_choice.get("available")
        else None
    )
    actual_matches_router = actions_match(actual_action, router_choice) if router_choice.get("available") else None
    actual_matches_global = actions_match(actual_action, global_choice) if global_choice.get("available") else None

    signals["router_vs_teacher_mismatch"] = router_matches_teacher is False
    signals["global_vs_teacher_mismatch"] = global_matches_teacher is False
    signals["router_vs_global_mismatch"] = router_matches_global is False

    if router_matches_teacher is False:
        priority += 14.0
        reasons.append("current router policy disagrees with teacher top-1")
    if global_matches_teacher is False:
        priority += 8.0
        reasons.append("global policy disagrees with teacher top-1")
    if router_matches_global is False:
        priority += 16.0
        reasons.append("router policy and global policy currently pick different actions")
    if actual_matches_router is False:
        priority += 7.0
        reasons.append("actual action diverged from the router policy choice")
    if actual_matches_global is False:
        priority += 4.0
        reasons.append("actual action diverged from the global policy choice")

    end_turn_with_playables = bool(has_enabled_play_card(candidates))
    if end_turn_with_playables and str(actual_action.get("action_name", "") or "") == "end_turn":
        signals["actual_end_turn_with_playables"] = True
        priority += 10.0
        reasons.append("actual action ended the turn while playable cards still existed")
    if end_turn_with_playables and str(recommendation.get("action_name", "") or "") == "end_turn":
        signals["teacher_end_turn_with_playables"] = True
        priority += 6.0
        reasons.append("teacher preferred end_turn despite playable cards")
    if end_turn_with_playables and router_choice.get("available") and str(router_choice.get("action_name", "") or "") == "end_turn":
        signals["router_end_turn_with_playables"] = True
        priority += 6.0
        reasons.append("router policy preferred end_turn despite playable cards")

    if isinstance(actual_action.get("target_index"), int):
        priority += 2.0
        reasons.append("targeted action needs target-position verification")

    keep_item = bool(
        signals.get("complete_defeat")
        or signals.get("severe_hp_loss")
        or signals.get("high_hp_loss")
        or signals.get("actual_vs_teacher_mismatch")
        or signals.get("router_vs_global_mismatch")
        or signals.get("router_vs_teacher_mismatch")
        or signals.get("teacher_uncertain")
        or signals.get("teacher_small_gap")
        or signals.get("actual_end_turn_with_playables")
        or signals.get("teacher_end_turn_with_playables")
        or signals.get("router_end_turn_with_playables")
    )
    return round(priority, 2), reasons, signals, keep_item


def build_queue_item(
    *,
    row: dict[str, Any],
    before_state: dict[str, Any],
    raw_profile: dict[str, Any],
    teacher: dict[str, Any],
    recommendation: dict[str, Any],
    actual_action: dict[str, Any],
    comparison: dict[str, Any],
    router_choice: dict[str, Any],
    global_choice: dict[str, Any],
    capture_match: dict[str, Any] | None,
    hp_loss: float | None,
    priority: float,
    priority_reasons: list[str],
    signals: dict[str, Any],
) -> dict[str, Any]:
    encounter_outcome = row.get("encounter_outcome", {}) if isinstance(row.get("encounter_outcome"), dict) else {}
    encounter_progress = row.get("encounter_progress", {}) if isinstance(row.get("encounter_progress"), dict) else {}
    identity = row.get("state_identity", {}) if isinstance(row.get("state_identity"), dict) else {}
    previous_identity = identity.get("previous", {}) if isinstance(identity.get("previous"), dict) else {}
    scene_key = str(previous_identity.get("scene_key", "") or "").strip() or build_scene_key(before_state)
    teacher_profile = teacher.get("encounter_profile", {}) if isinstance(teacher.get("encounter_profile"), dict) else {}
    capture_tags = list((capture_match or {}).get("tags", []) or [])
    router_policy_name = str(router_choice.get("router_selected_policy", "") or "").strip()
    transition_id = str(row.get("transition_id", "") or "").strip() or scene_key[:12]
    category = build_category(signals)

    return {
        "queue_id": f"{transition_id}__{scene_key[:12]}",
        "priority": priority,
        "priority_score": priority,
        "priority_reasons": priority_reasons,
        "category": category,
        "screen": "COMBAT",
        "turn": before_state.get("turn"),
        "encounter_signature": infer_encounter_signature(before_state),
        "scene_key": scene_key,
        "transition_id": transition_id,
        "transition_index": row.get("transition_index"),
        "session_id": row.get("session_id"),
        "session_path": row.get("session_path"),
        "capture_file": str((capture_match or {}).get("path", "") or ""),
        "capture_path": str((capture_match or {}).get("path", "") or ""),
        "capture_tags": unique_texts(
            capture_tags
            + list(raw_profile.get("active_tags", []) or [])
            + list(teacher_profile.get("active_tags", []) or [])
            + list(actual_action.get("decision_tags", []) or [])
        ),
        "encounter_context": {
            "state_profile_id": raw_profile.get("profile_id"),
            "state_display_name": raw_profile.get("display_name"),
            "state_active_tags": list(raw_profile.get("active_tags", []) or []),
            "teacher_profile_id": teacher_profile.get("profile_id"),
            "teacher_display_name": teacher_profile.get("display_name"),
            "teacher_active_tags": list(teacher_profile.get("active_tags", []) or []),
            "review_focus": "Review rows where battle loss or model disagreement suggests high training value.",
            "router_selected_policy": router_policy_name or "global_default",
            "router_policy_path": router_choice.get("router_policy_path"),
            "encounter_result": encounter_outcome.get("result"),
            "normalized_hp_loss": hp_loss,
        },
        "state_summary": build_state_summary(before_state),
        "recommendation": recommendation,
        "inferred_action": actual_action,
        "comparison": comparison,
        "policy_comparison": {
            "router_prediction": router_choice,
            "global_prediction": global_choice,
            "teacher_matches_router": actions_match(recommendation, router_choice) if router_choice.get("available") else None,
            "teacher_matches_global": actions_match(recommendation, global_choice) if global_choice.get("available") else None,
            "actual_matches_router": actions_match(actual_action, router_choice) if router_choice.get("available") else None,
            "actual_matches_global": actions_match(actual_action, global_choice) if global_choice.get("available") else None,
            "actual_rank_in_router_top_choices": action_rank_in_top_choices(actual_action, list(router_choice.get("top_choices", []) or [])),
            "actual_rank_in_global_top_choices": action_rank_in_top_choices(actual_action, list(global_choice.get("top_choices", []) or [])),
            "teacher_rank_in_router_top_choices": action_rank_in_top_choices(recommendation, list(router_choice.get("top_choices", []) or [])),
            "teacher_rank_in_global_top_choices": action_rank_in_top_choices(recommendation, list(global_choice.get("top_choices", []) or [])),
        },
        "disagreement_focus": {
            "selected": True,
            "signals": signals,
            "high_level_reason": compact_text(" | ".join(priority_reasons), 240),
        },
        "transition_summary": {
            "screen_transition": ((row.get("transition_summary") or {}) if isinstance(row.get("transition_summary"), dict) else {}).get("screen_transition"),
            "same_turn": ((row.get("transition_summary") or {}) if isinstance(row.get("transition_summary"), dict) else {}).get("same_turn"),
            "turn_advanced": ((row.get("transition_summary") or {}) if isinstance(row.get("transition_summary"), dict) else {}).get("turn_advanced"),
            "source_type": "combat_transition_dataset",
            "action_label_quality": actual_action.get("label_quality"),
            "action_confidence": actual_action.get("confidence"),
        },
        "encounter_progress": encounter_progress,
        "encounter_outcome": encounter_outcome,
        "before_state": before_state,
        "label_stub": {
            "final_action_name": "",
            "final_card_name": "",
            "final_target_name": "",
            "approved_rank": None,
            "confirmed_tags": [],
            "note": "",
        },
        "manual_label": {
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
        },
    }


def collect_queue_items(
    transition_rows: list[dict[str, Any]],
    *,
    encounter_profiles: set[str],
    include_routine: bool,
    teacher_candidates: int,
    max_teacher_confidence: float,
    max_top_gap: float,
    high_hp_loss_threshold: float,
    severe_hp_loss_threshold: float,
    low_action_confidence: float,
    capture_index: dict[str, dict[str, Any]],
    global_policy: Any | None,
    router_policy: Any | None,
) -> tuple[list[dict[str, Any]], Counter[str], Counter[str], Counter[str]]:
    queue_items: list[dict[str, Any]] = []
    stats: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    router_route_counts: Counter[str] = Counter()

    for row in transition_rows:
        stats["rows_seen"] += 1
        before_state = row.get("before_state") if isinstance(row.get("before_state"), dict) else None
        if not isinstance(before_state, dict):
            stats["missing_before_state"] += 1
            continue
        if str(before_state.get("screen", "")).upper() != "COMBAT":
            stats["non_combat_rows"] += 1
            continue

        raw_profile = detect_encounter_profile_from_state(before_state)
        raw_profile_id = str(raw_profile.get("profile_id", "") or "").strip()
        if encounter_profiles and raw_profile_id not in encounter_profiles:
            stats["profile_filtered_out"] += 1
            continue

        rl_payload = skills.query_combat_rl_state(request_state=copy.deepcopy(before_state))
        if not isinstance(rl_payload, dict):
            stats["rl_state_unavailable"] += 1
            continue
        observation = rl_payload.get("observation", {}) if isinstance(rl_payload.get("observation"), dict) else {}
        candidates = [item for item in list(rl_payload.get("candidates", []) or []) if isinstance(item, dict)]
        if not observation or not candidates:
            stats["rl_candidates_missing"] += 1
            continue

        teacher = skills.query_combat_teacher_solution(
            request_state=copy.deepcopy(before_state),
            max_candidates=teacher_candidates,
        )
        if not isinstance(teacher, dict) or not teacher.get("available"):
            stats["teacher_unavailable"] += 1
            continue

        recommendation = build_recommendation(teacher, raw_profile)
        actual_action = build_actual_action(row.get("action", {}) if isinstance(row.get("action"), dict) else {})
        comparison = compare_recommendation_to_inference(recommendation, actual_action)
        identity = row.get("state_identity", {}) if isinstance(row.get("state_identity"), dict) else {}
        previous_identity = identity.get("previous", {}) if isinstance(identity.get("previous"), dict) else {}
        scene_key = str(previous_identity.get("scene_key", "") or "").strip() or build_scene_key(before_state)
        capture_match = capture_index.get(scene_key)

        teacher_profile = teacher.get("encounter_profile", {}) if isinstance(teacher.get("encounter_profile"), dict) else {}
        teacher_profile_id = str(teacher_profile.get("profile_id", "") or "").strip()
        context = {
            "metadata": {
                "encounter_profile_id": raw_profile_id,
                "teacher_encounter_profile_id": teacher_profile_id,
                "encounter_signature": infer_encounter_signature(before_state),
            },
            "candidate_feature_names": list(rl_payload.get("candidate_feature_names", []) or []),
            "observation_feature_names": list((observation.get("observation_feature_names") or observation.get("feature_names") or []) or []),
        }
        router_choice = build_policy_choice_bundle(
            label="router",
            policy=router_policy,
            observation=observation,
            candidates=candidates,
            context=context,
        )
        global_choice = build_policy_choice_bundle(
            label="global",
            policy=global_policy,
            observation=observation,
            candidates=candidates,
            context=context,
        )
        router_route = str(router_choice.get("router_selected_policy", "") or "").strip()
        if router_route:
            router_route_counts[router_route] += 1

        hp_loss = effective_normalized_hp_loss(row, before_state)
        priority, priority_reasons, signals, keep_item = build_priority(
            row=row,
            actual_action=actual_action,
            recommendation=recommendation,
            comparison=comparison,
            router_choice=router_choice,
            global_choice=global_choice,
            candidates=candidates,
            hp_loss=hp_loss,
            high_hp_loss_threshold=high_hp_loss_threshold,
            severe_hp_loss_threshold=severe_hp_loss_threshold,
            max_teacher_confidence=max_teacher_confidence,
            max_top_gap=max_top_gap,
            low_action_confidence=low_action_confidence,
        )
        if not include_routine and not keep_item:
            stats["routine_filtered_out"] += 1
            continue

        queue_item = build_queue_item(
            row=row,
            before_state=before_state,
            raw_profile=raw_profile,
            teacher=teacher,
            recommendation=recommendation,
            actual_action=actual_action,
            comparison=comparison,
            router_choice=router_choice,
            global_choice=global_choice,
            capture_match=capture_match,
            hp_loss=hp_loss,
            priority=priority,
            priority_reasons=priority_reasons,
            signals=signals,
        )
        queue_items.append(queue_item)
        category_counts[str(queue_item.get("category", "unknown"))] += 1
        stats["queue_candidates"] += 1

    queue_items.sort(
        key=lambda item: (
            float(item.get("priority", 0.0) or 0.0),
            str(item.get("turn", "")),
            str(item.get("queue_id", "")),
        ),
        reverse=True,
    )
    return queue_items, stats, category_counts, router_route_counts


def apply_limits(
    queue_items: list[dict[str, Any]],
    *,
    per_encounter_limit: int,
) -> tuple[list[dict[str, Any]], Counter[str]]:
    if per_encounter_limit <= 0:
        return queue_items, Counter()

    counts: Counter[str] = Counter()
    limited_items: list[dict[str, Any]] = []
    for item in queue_items:
        encounter_signature = str(item.get("encounter_signature", "") or "").strip() or "unknown_encounter"
        if counts[encounter_signature] >= per_encounter_limit:
            continue
        limited_items.append(item)
        counts[encounter_signature] += 1
    return limited_items, counts


def write_outputs(output_dir: Path, queue_items: list[dict[str, Any]], summary: dict[str, Any]) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest_queue.json"
    md_path = output_dir / "latest_queue.md"
    payload = {"summary": summary, "items": queue_items}
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8-sig")

    lines = [
        "# Combat High-Disagreement Review Queue",
        "",
        f"- item_count: {summary.get('item_count', 0)}",
        f"- transition_rows_seen: {summary.get('rows_seen', 0)}",
        f"- queue_candidates: {summary.get('queue_candidates', 0)}",
        f"- routine_filtered_out: {summary.get('routine_filtered_out', 0)}",
        f"- capture_matches: {summary.get('capture_matches', 0)}",
        "",
        "## Written Categories",
        "",
    ]
    for category, count in list(summary.get("written_category_counts", {}).items()):
        lines.append(f"- {category}: {count}")
    if not summary.get("written_category_counts"):
        lines.append("- none")

    lines.extend(["", "## Router Routes", ""])
    for route_id, count in list(summary.get("router_route_counts", {}).items()):
        lines.append(f"- {route_id}: {count}")
    if not summary.get("router_route_counts"):
        lines.append("- none")

    merged_existing_labels = dict(summary.get("merged_existing_labels", {}) or {})
    if merged_existing_labels:
        lines.extend(["", "## Merged Existing Labels", ""])
        for label_type, count in merged_existing_labels.items():
            lines.append(f"- {label_type}: {count}")

    preserved_existing_labels = dict(summary.get("preserved_existing_labels", {}) or {})
    if preserved_existing_labels:
        lines.extend(["", "## Preserved Existing Labels", ""])
        for label_type, count in preserved_existing_labels.items():
            lines.append(f"- {label_type}: {count}")

    lines.extend(["", "## Top Items", ""])
    for item in queue_items[:20]:
        recommendation = item.get("recommendation", {}) if isinstance(item.get("recommendation"), dict) else {}
        inferred = item.get("inferred_action", {}) if isinstance(item.get("inferred_action"), dict) else {}
        policy_comparison = item.get("policy_comparison", {}) if isinstance(item.get("policy_comparison"), dict) else {}
        router_prediction = policy_comparison.get("router_prediction", {}) if isinstance(policy_comparison.get("router_prediction"), dict) else {}
        global_prediction = policy_comparison.get("global_prediction", {}) if isinstance(policy_comparison.get("global_prediction"), dict) else {}
        encounter_outcome = item.get("encounter_outcome", {}) if isinstance(item.get("encounter_outcome"), dict) else {}
        lines.append(
            f"- [{item.get('priority')}] {item.get('category')} "
            f"turn={item.get('turn', '?')} "
            f"teacher={recommendation.get('action_name')}:{recommendation.get('card_name')} "
            f"actual={inferred.get('action_name')}:{inferred.get('card_name')} "
            f"router={router_prediction.get('action_name')}:{router_prediction.get('card_name')} "
            f"global={global_prediction.get('action_name')}:{global_prediction.get('card_name')} "
            f"result={encounter_outcome.get('result')} "
            f"hp_loss={encounter_outcome.get('normalized_hp_loss')}"
        )
        lines.append(f"  reasons: {compact_text(' | '.join(list(item.get('priority_reasons', []) or [])), 240)}")
        lines.append(
            f"  capture: {item.get('capture_path', '') or item.get('session_path', '')} "
            f"scene={item.get('scene_key', '')}"
        )
        for choice in list(recommendation.get("top_choices", []) or [])[:3]:
            if not isinstance(choice, dict):
                continue
            lines.append(
                f"  teacher_top#{choice.get('rank')} {choice.get('action_name')}:{choice.get('card_name')} "
                f"target={choice.get('target_name')}#{choice.get('target_index')} "
                f"score={choice.get('score')} rel_conf={choice.get('rank_confidence')} gap={choice.get('score_gap_vs_best')}"
            )

    md_path.write_text("\n".join(lines), encoding="utf-8-sig")
    return json_path, md_path


def main() -> int:
    ensure_utf8_stdio()
    args = parse_args()
    transition_dataset = Path(args.transition_dataset).resolve()
    output_dir = Path(args.output_dir).resolve()
    capture_dir = Path(args.capture_dir).resolve()
    encounter_profiles = {
        str(item).strip()
        for item in list(args.encounter_profile or [])
        if str(item).strip()
    }

    transition_rows = load_jsonl(transition_dataset)
    existing_items, existing_warnings = load_existing_queue_items(output_dir)
    existing_items = sanitize_existing_items(existing_items)

    capture_index: dict[str, dict[str, Any]] = {}
    capture_warnings: list[str] = []
    capture_stats: Counter[str] = Counter()
    if not bool(args.no_capture_index):
        capture_index, capture_warnings, capture_stats = build_capture_scene_index(capture_dir)

    global_policy, global_policy_error = load_policy(Path(args.global_policy))
    router_policy, router_policy_error = load_policy(Path(args.router_policy))

    queue_items, stats, category_counts, router_route_counts = collect_queue_items(
        transition_rows,
        encounter_profiles=encounter_profiles,
        include_routine=bool(args.include_routine),
        teacher_candidates=max(1, int(args.teacher_candidates)),
        max_teacher_confidence=float(args.max_teacher_confidence),
        max_top_gap=float(args.max_top_gap),
        high_hp_loss_threshold=float(args.high_hp_loss_threshold),
        severe_hp_loss_threshold=float(args.severe_hp_loss_threshold),
        low_action_confidence=float(args.low_action_confidence),
        capture_index=capture_index,
        global_policy=global_policy,
        router_policy=router_policy,
    )
    queue_items, limited_signature_counts = apply_limits(
        queue_items,
        per_encounter_limit=max(0, int(args.per_encounter_limit or 0)),
    )
    queue_items, merge_stats = merge_label_state(queue_items, existing_items)
    queue_items, preserve_stats = preserve_existing_labeled_items(queue_items, existing_items, int(args.max_items))
    written_category_counts: Counter[str] = Counter(
        str(item.get("category", "unknown")) for item in queue_items
    )

    capture_matches = sum(1 for item in queue_items if str(item.get("capture_path", "")).strip())
    summary = {
        "transition_dataset": str(transition_dataset),
        "rows_seen": stats.get("rows_seen", 0),
        "queue_candidates": stats.get("queue_candidates", 0),
        "item_count": len(queue_items),
        "profile_filtered_out": stats.get("profile_filtered_out", 0),
        "routine_filtered_out": stats.get("routine_filtered_out", 0),
        "missing_before_state": stats.get("missing_before_state", 0),
        "non_combat_rows": stats.get("non_combat_rows", 0),
        "rl_state_unavailable": stats.get("rl_state_unavailable", 0),
        "rl_candidates_missing": stats.get("rl_candidates_missing", 0),
        "teacher_unavailable": stats.get("teacher_unavailable", 0),
        "capture_dir": str(capture_dir),
        "capture_index_size": len(capture_index),
        "capture_index_stats": dict(capture_stats),
        "capture_matches": capture_matches,
        "global_policy_path": str(Path(args.global_policy).resolve()),
        "router_policy_path": str(Path(args.router_policy).resolve()),
        "global_policy_error": global_policy_error,
        "router_policy_error": router_policy_error,
        "requested_encounter_profiles": sorted(encounter_profiles),
        "written_category_counts": dict(written_category_counts),
        "total_category_counts": dict(category_counts),
        "router_route_counts": dict(router_route_counts),
        "limited_signature_counts": dict(limited_signature_counts),
        "merged_existing_labels": dict(merge_stats),
        "preserved_existing_labels": dict(preserve_stats),
    }
    json_path, md_path = write_outputs(output_dir, queue_items, summary)

    print(f"Transition dataset: {transition_dataset}")
    print(f"Rows seen: {summary['rows_seen']}")
    print(f"Queue candidates: {summary['queue_candidates']}")
    print(f"Queue items: {summary['item_count']}")
    print(f"Capture matches: {summary['capture_matches']}")
    for category, count in written_category_counts.most_common():
        print(f"  - {category}: {count}")
    for route_id, count in router_route_counts.most_common():
        print(f"  - route {route_id}: {count}")
    for label_type, count in merge_stats.items():
        print(f"  - merged {label_type}: {count}")
    for label_type, count in preserve_stats.items():
        print(f"  - preserved {label_type}: {count}")
    if global_policy_error:
        print(f"Global policy warning: {global_policy_error}")
    if router_policy_error:
        print(f"Router policy warning: {router_policy_error}")
    print(f"JSON: {json_path}")
    print(f"Markdown: {md_path}")

    warnings = existing_warnings + capture_warnings
    if warnings:
        print("Warnings:")
        for warning in warnings[:20]:
            print(f"  - {warning}")
        if len(warnings) > 20:
            print(f"  - ... {len(warnings) - 20} more warnings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
