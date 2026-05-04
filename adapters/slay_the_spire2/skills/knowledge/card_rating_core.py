from __future__ import annotations

import ast
import re
from typing import Any

from .port_score import build_deck_gap_profile, build_port_profile, score_card_ports
from .threat_score import score_card_threats
from .strategy_playbook import (
    build_strategy_snapshot,
    canonicalize_card_name,
    get_card_guide,
    get_snapshot_archetype_match_keys,
    get_snapshot_support_cards,
)

try:
    from .combo_synergy import calculate_combo_synergy
except Exception:  # pragma: no cover - keep runtime resilient if the combo file breaks
    calculate_combo_synergy = None


TIER_BONUS = {
    "core": 2.2,
    "premium": 1.4,
    "good": 0.7,
    "skip": -2.5,
    "unknown": 0.0,
}

PHASE_ROLE_BONUS = {
    "early": {
        "draw": 1.4,
        "energy": 1.3,
        "consistency": 1.1,
        "premium_block": 1.1,
        "vulnerable": 0.8,
        "aoe": 0.6,
    },
    "mid": {
        "draw": 1.0,
        "energy": 1.0,
        "block_scaling": 1.2,
        "exhaust_core": 1.5,
        "exhaust_payoff": 1.3,
        "finisher": 0.8,
        "scaling": 0.8,
    },
    "late": {
        "scaling": 1.3,
        "finisher": 1.2,
        "premium_block": 0.8,
        "burst": 0.8,
        "exhaust_payoff": 1.0,
    },
}

ROLE_LABELS = {
    "draw": "过牌",
    "energy": "能量",
    "consistency": "过牌和稳定性",
    "premium_block": "高质量防御",
    "block_scaling": "长线防御",
    "vulnerable": "易伤覆盖",
    "aoe": "群伤",
    "scaling": "成长收益",
    "attack": "输出",
    "block": "防御",
    "exhaust": "消耗联动",
    "exhaust_core": "消耗核心",
    "exhaust_payoff": "消耗回报",
    "finisher": "终结手段",
    "burst": "爆发",
    "power": "能力牌成长",
}


def _score_gap_confidence(top_score: float, second_score: float | None) -> float:
    if second_score is None:
        return 0.96

    gap = top_score - second_score
    if gap >= 2.0:
        return 0.94
    if gap >= 1.2:
        return 0.86
    if gap >= 0.6:
        return 0.76
    if gap >= 0.25:
        return 0.66
    return 0.56


def _priority_gap_confidence(top_priority: float, second_priority: float | None) -> float:
    if second_priority is None:
        return 0.95

    gap = top_priority - second_priority
    if gap >= 2.0:
        return 0.93
    if gap >= 1.2:
        return 0.85
    if gap >= 0.6:
        return 0.74
    if gap >= 0.25:
        return 0.64
    return 0.55


def _extract_card_payload(card_name: Any) -> dict[str, Any]:
    if isinstance(card_name, dict):
        energy_cost = card_name.get("energy_cost")
        return {
            "name": str(card_name.get("name", "")).strip(),
            "card_id": str(card_name.get("card_id", "")).strip(),
            "card_type": str(card_name.get("card_type", "")).strip(),
            "rarity": str(card_name.get("rarity", "")).strip(),
            "target_type": str(card_name.get("target_type", card_name.get("target", ""))).strip(),
            "energy_cost": energy_cost if isinstance(energy_cost, int) else None,
        }

    return {
        "name": str(card_name or "").strip(),
        "card_id": "",
        "card_type": "",
        "rarity": "",
        "target_type": "",
        "energy_cost": None,
    }


def _resolve_card_guide(card_name: Any) -> dict[str, Any]:
    return get_card_guide(card_name)


def _render_role_label(role: Any) -> str:
    key = str(role or "").strip()
    if not key:
        return ""
    return ROLE_LABELS.get(key, key)


def _format_role_labels(roles: list[Any] | None, max_items: int = 2) -> str:
    labels = []
    for role in list(roles or []):
        label = _render_role_label(role)
        if label and label not in labels:
            labels.append(label)
    if "过牌和稳定性" in labels:
        labels = [label for label in labels if label != "过牌"]
    if "高质量防御" in labels:
        labels = [label for label in labels if label != "防御"]
    if "消耗核心" in labels:
        labels = [label for label in labels if label != "消耗联动"]
    return "、".join(labels[:max_items])


def format_role_labels(roles: list[Any] | None, max_items: int = 2) -> str:
    return _format_role_labels(roles, max_items=max_items)


def _dedupe_reason_lines(lines: list[str], max_items: int = 4) -> list[str]:
    deduped = []
    seen = set()
    for line in lines:
        text = str(line or "").strip()
        if not text:
            continue
        normalized = re.sub(r"\s+", "", text)
        if normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(text)
    return deduped[:max_items]


def _build_pick_reason(
    card_guide: dict[str, Any],
    strategy_snapshot: dict[str, Any],
    current_deck_names: list[str] | None = None,
    matched_roles: list[str] | None = None,
) -> list[str]:
    reasons = [str(card_guide.get("pick_hint", "")).strip()]
    match_keys = set(get_snapshot_archetype_match_keys(strategy_snapshot))
    support_cards = set(get_snapshot_support_cards(strategy_snapshot))
    canonical_name = canonicalize_card_name(card_guide.get("name", ""))
    deck_set = {
        canonicalize_card_name(card_name) or str(card_name).strip()
        for card_name in list(current_deck_names or [])
        if str(card_name).strip()
    }
    current_plan = str(strategy_snapshot.get("current_plan", "")).strip()
    goals = [str(item).strip() for item in list(strategy_snapshot.get("goals", []) or []) if str(item).strip()]
    role_text = _format_role_labels(matched_roles)
    matched_archetype = bool(match_keys & set(card_guide.get("archetypes", [])))
    is_support_card = canonical_name in support_cards
    tier = str(card_guide.get("tier", "")).strip()
    good_with_cards = [str(item).strip() for item in list(card_guide.get("good_with_cards", []) or []) if str(item).strip()]
    bad_with_cards = [str(item).strip() for item in list(card_guide.get("bad_with_cards", []) or []) if str(item).strip()]
    good_hits = [
        card_name
        for card_name in good_with_cards
        if (canonicalize_card_name(card_name) or card_name) in deck_set
    ]
    bad_hits = [
        card_name
        for card_name in bad_with_cards
        if (canonicalize_card_name(card_name) or card_name) in deck_set
    ]
    trap_cases = str(card_guide.get("trap_cases", "")).strip()
    teaching_point = str(card_guide.get("teaching_point", "")).strip()

    if role_text:
        reasons.append(f"它补的是当前阶段最缺的{role_text}。")

    if matched_archetype:
        reasons.append(f"它和当前的【{strategy_snapshot.get('primary_archetype', '当前方向')}】主轴是同向补强。")
    elif is_support_card:
        reasons.append(f"它虽然不是这条主轴的终端，但正是【{strategy_snapshot.get('primary_archetype', '当前方向')}】需要的关键支撑件。")
    elif tier == "core":
        reasons.append("这类牌本身就是体系核心，值得优先围绕它构筑。")
    elif tier == "skip":
        reasons.append("它更像应该被精简的低质量牌，不适合主动补进牌库。")

    if good_hits:
        reasons.append(f"当前牌组已有{'、'.join(good_hits[:2])}，这张更容易把纸面价值兑现出来。")
    elif trap_cases and tier not in {"core"}:
        reasons.append(f"注意：{trap_cases}")

    if bad_hits and tier not in {"core", "premium"}:
        reasons.append(f"当前牌组里已有{'、'.join(bad_hits[:2])}这类不够理想的搭配，别把它当成无脑补强。")

    if current_plan and tier != "skip" and (matched_archetype or is_support_card or role_text or tier == "core"):
        reasons.append(f"也符合当前计划：{current_plan}")
    elif goals and tier != "skip":
        reasons.append(f"也贴合当前要务：{goals[0]}")

    if teaching_point and (matched_archetype or is_support_card or good_hits or tier in {"core", "premium"}):
        reasons.append(teaching_point)

    return _dedupe_reason_lines(reasons)


def _build_upgrade_reason(card_guide: dict[str, Any], strategy_snapshot: dict[str, Any]) -> str:
    reason = str(card_guide.get("upgrade_hint", "")).strip()
    match_keys = set(get_snapshot_archetype_match_keys(strategy_snapshot))
    support_cards = set(get_snapshot_support_cards(strategy_snapshot))
    canonical_name = canonicalize_card_name(card_guide.get("name", ""))
    current_plan = str(strategy_snapshot.get("current_plan", "")).strip()
    teaching_point = str(card_guide.get("teaching_point", "")).strip()
    if match_keys & set(card_guide.get("archetypes", [])):
        reason += f" 它也是当前【{strategy_snapshot.get('primary_archetype', '主轴')}】的关键升级位。"
    elif canonical_name in support_cards:
        reason += f" 它承担的是当前【{strategy_snapshot.get('primary_archetype', '主轴')}】的运转支撑，升级能直接改善手感和稳定性。"
    elif current_plan and str(card_guide.get("tier", "")).strip() in {"core", "premium", "good"}:
        reason += f" 也符合当前计划：{current_plan}"
    if teaching_point and str(card_guide.get("tier", "")).strip() in {"core", "premium"}:
        reason += f" {teaching_point}"
    return reason


def _build_remove_reason(card_guide: dict[str, Any], strategy_snapshot: dict[str, Any], duplicate_count: int = 1) -> str:
    reason = str(card_guide.get("remove_hint", "")).strip()
    match_keys = set(get_snapshot_archetype_match_keys(strategy_snapshot))
    support_cards = set(get_snapshot_support_cards(strategy_snapshot))
    canonical_name = canonicalize_card_name(card_guide.get("name", ""))
    current_plan = str(strategy_snapshot.get("current_plan", "")).strip()
    goals = [str(item).strip() for item in list(strategy_snapshot.get("goals", []) or []) if str(item).strip()]
    if match_keys & set(card_guide.get("archetypes", [])) and card_guide.get("tier") in {"core", "premium"}:
        return f"这是【{strategy_snapshot.get('primary_archetype', '当前主轴')}】的重要组成，不建议删除。"
    if canonical_name in support_cards and card_guide.get("tier") in {"core", "premium", "good"}:
        return f"它是【{strategy_snapshot.get('primary_archetype', '当前主轴')}】的关键支撑件，通常应晚于离题牌再考虑删除。"
    if duplicate_count > 1 and card_guide.get("tier") not in {"core", "premium"}:
        reason += f" 当前已有 {duplicate_count} 张，重复价值在下降。"
    if current_plan and card_guide.get("tier") not in {"core", "premium"}:
        reason += f" 它也不在当前计划【{current_plan}】最优先保留的那批牌里。"
    elif goals and card_guide.get("tier") not in {"core", "premium"}:
        reason += f" 现阶段更该把位置留给{goals[0]}。"
    return reason


def _canonicalize_deck(deck: list[Any] | None, *, strip_upgrades: bool = True) -> list[str]:
    result = []
    for raw_name in list(deck or []):
        payload = _extract_card_payload(raw_name)
        card_name = canonicalize_card_name(raw_name)
        if not card_name:
            card_name = payload.get("name") or payload.get("card_id") or str(raw_name or "").strip()
        if not card_name:
            continue
        if strip_upgrades:
            card_name = card_name.replace("+", "")
        result.append(card_name)
    return result


def _combo_summary(card_name: str, current_deck: list[str]) -> dict[str, Any]:
    if calculate_combo_synergy is None:
        return {
            "synergy_score": 0.0,
            "matched_combos": [],
            "archetype_progress": {},
            "recommendation": "组合协同模块当前不可用。",
        }

    try:
        result = calculate_combo_synergy(card_name, current_deck)
    except Exception:
        return {
            "synergy_score": 0.0,
            "matched_combos": [],
            "archetype_progress": {},
            "recommendation": "组合协同模块当前不可用。",
        }

    if not isinstance(result, dict):
        return {
            "synergy_score": 0.0,
            "matched_combos": [],
            "archetype_progress": {},
            "recommendation": "组合协同模块当前不可用。",
        }
    return result


def _prettify_combo_reason(text: Any) -> str:
    value = str(text or "").strip()
    if not value:
        return ""

    def _replace_list(match: re.Match[str]) -> str:
        snippet = match.group(0)
        try:
            parsed = ast.literal_eval(snippet)
        except Exception:
            return snippet
        if isinstance(parsed, (list, tuple)) and all(isinstance(item, str) for item in parsed):
            cleaned = [str(item).strip() for item in parsed if str(item).strip()]
            if cleaned:
                return "、".join(cleaned)
        return snippet

    return re.sub(r"\[[^\[\]]*\]", _replace_list, value)


def _stage_bonus(card_guide: dict[str, Any], phase_key: str) -> float:
    stage = str(card_guide.get("stage", "all"))
    if stage == "all" or stage == phase_key:
        return 1.5
    if phase_key == "early" and stage in {"mid", "late"}:
        return -0.7
    if phase_key == "late" and stage == "early":
        return -0.3
    return 0.0


def _role_bonus(card_guide: dict[str, Any], phase_key: str) -> tuple[float, list[str]]:
    bonus_table = PHASE_ROLE_BONUS.get(phase_key, {})
    total = 0.0
    matched_roles = []
    for role in card_guide.get("roles", []):
        if role not in bonus_table:
            continue
        total += bonus_table[role]
        matched_roles.append(role)
    return total, matched_roles


def _archetype_bonus(card_guide: dict[str, Any], strategy_snapshot: dict[str, Any]) -> float:
    primary_key = strategy_snapshot.get("primary_archetype_key", "midrange")
    if set(get_snapshot_archetype_match_keys(strategy_snapshot)) & set(card_guide.get("archetypes", [])):
        return 2.2
    if primary_key == "midrange" and {"draw", "consistency", "premium_block", "vulnerable"} & set(card_guide.get("roles", [])):
        return 0.8
    return 0.0


def _support_bonus(card_guide: dict[str, Any], strategy_snapshot: dict[str, Any]) -> float:
    canonical_name = canonicalize_card_name(card_guide.get("name", ""))
    if canonical_name and canonical_name in set(get_snapshot_support_cards(strategy_snapshot)):
        return 1.2
    return 0.0


def _cost_penalty(card_guide: dict[str, Any], phase_key: str) -> float:
    if phase_key != "early":
        return 0.0
    if card_guide.get("tier") == "premium":
        return 0.0
    if "scaling" in card_guide.get("roles", []) and "energy" not in card_guide.get("roles", []):
        return 0.3
    return 0.0


def _deck_role_counts(current_deck_names: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for card_name in list(current_deck_names or []):
        guide = _resolve_card_guide(card_name)
        roles = {
            str(role).strip()
            for role in list(guide.get("roles", []) or [])
            if str(role).strip()
        }
        if roles & {"basic", "starter"}:
            continue
        for role in roles:
            key = str(role).strip()
            if not key:
                continue
            counts[key] = counts.get(key, 0) + 1
    return counts


def _contextual_pick_adjustment(
    card_guide: dict[str, Any],
    strategy_snapshot: dict[str, Any],
    current_deck_names: list[str],
    deck_gap_profile: dict[str, Any] | None = None,
) -> tuple[float, list[str]]:
    adjustment = 0.0
    reasons: list[str] = []
    phase_key = str(strategy_snapshot.get("phase_key", "early")).strip() or "early"
    card_roles = {str(role).strip() for role in list(card_guide.get("roles", []) or []) if str(role).strip()}
    tier = str(card_guide.get("tier", "unknown")).strip() or "unknown"
    canonical_name = canonicalize_card_name(card_guide.get("name", "")) or str(card_guide.get("name", "")).strip()
    duplicate_count = current_deck_names.count(canonical_name) if canonical_name else 0
    deck_role_counts = _deck_role_counts(current_deck_names)
    gap_profile = deck_gap_profile if isinstance(deck_gap_profile, dict) else {}
    draw_consistency = int(deck_role_counts.get("draw", 0) or 0) + int(deck_role_counts.get("consistency", 0) or 0)
    premium_block = int(deck_role_counts.get("premium_block", 0) or 0)
    energy_sources = int(deck_role_counts.get("energy", 0) or 0)
    aoe_need = float(gap_profile.get("aoe_need", 0.0) or 0.0)

    if "aoe" in card_roles:
        current_aoe = int(deck_role_counts.get("aoe", 0) or 0)
        if current_aoe <= 0:
            aoe_bonus = {"early": 2.8, "mid": 2.1, "late": 0.9}.get(phase_key, 1.4) + min(1.1, aoe_need * 0.9)
            adjustment += aoe_bonus
            reasons.append("当前卡组还缺稳定群伤，这条缺口优先级很高，这张正好在补 AOE。")
        elif current_aoe == 1 and phase_key in {"early", "mid"} and aoe_need >= 0.35:
            aoe_bonus = 0.45 + min(0.35, aoe_need * 0.5)
            adjustment += aoe_bonus
            reasons.append("当前群伤密度仍偏低，多目标战斗里这张的补位价值依然存在。")

    if card_roles & {"draw", "consistency"} and draw_consistency < 2:
        draw_bonus = {"early": 1.0, "mid": 0.75, "late": 0.35}.get(phase_key, 0.5)
        adjustment += draw_bonus
        reasons.append("当前卡组的过牌和运转还不够稳，这张能直接补顺滑度。")

    if card_roles & {"premium_block", "block"} and phase_key == "early" and premium_block < 2:
        adjustment += 0.75
        reasons.append("当前卡组高质量防御偏少，这张能更直接补前期保血。")

    if "energy" in card_roles and phase_key in {"early", "mid"} and len(current_deck_names) >= 12 and energy_sources < 1:
        adjustment += 0.9
        reasons.append("当前卡组还缺稳定能量补件，这张的即时价值会更高。")

    if duplicate_count > 0:
        duplicate_penalty = 0.3 if tier == "core" else 0.65 if tier == "premium" else 0.9
        if duplicate_count >= 2:
            duplicate_penalty += 0.35
        adjustment -= duplicate_penalty
        reasons.append(f"当前卡组里已经有 {duplicate_count} 张同名牌，再拿一张的边际收益在下降。")

    return adjustment, reasons


def get_card_rating(card_name: Any) -> dict[str, Any]:
    guide = _resolve_card_guide(card_name)
    return {
        "power_rating": float(guide.get("power_rating", 5.0)),
        "upgrade_priority": float(guide.get("upgrade_priority", 5.0)),
        "remove_priority": float(guide.get("remove_priority", 5.0)),
        "stage": guide.get("stage", "all"),
        "archetype": list(guide.get("archetypes", [])),
        "reason": str(guide.get("pick_hint", "")),
        "tier": guide.get("tier", "unknown"),
        "roles": list(guide.get("roles", [])),
        "name": guide.get("name", str(card_name or "").strip()),
    }


def recommend_card_pick(
    available_cards,
    current_deck,
    current_floor: int = 1,
    *,
    hp: int = 80,
    max_hp: int = 80,
    gold: int = 99,
):
    available_card_names: list[str] = []
    available_card_payloads: list[Any] = []
    for card in list(available_cards or []):
        payload = _extract_card_payload(card)
        card_name = payload.get("name") or payload.get("card_id") or str(card or "").strip()
        if not card_name:
            continue
        available_card_names.append(card_name)
        available_card_payloads.append(card)

    current_deck_names = _canonicalize_deck(current_deck)
    if not available_card_names:
        return {"error": "未提供可选卡牌。"}

    strategy_snapshot = build_strategy_snapshot(
        current_deck_names,
        current_floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
    )
    phase_key = strategy_snapshot["phase_key"]
    deck_gap_profile = build_deck_gap_profile(
        current_deck_names,
        current_floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
        strategy_snapshot=strategy_snapshot,
    )

    all_options = []
    for raw_card, card_name in zip(available_card_payloads, available_card_names):
        card_guide = _resolve_card_guide(raw_card)
        payload = _extract_card_payload(raw_card)
        display_name = str(payload.get("name") or card_guide.get("name", card_name)).strip() or card_name
        combo_info = _combo_summary(display_name, current_deck_names)
        combo_bonus = min(3.0, float(combo_info.get("synergy_score", 0.0) or 0.0) * 0.35)
        stage_bonus = _stage_bonus(card_guide, phase_key)
        role_bonus, matched_roles = _role_bonus(card_guide, phase_key)
        archetype_bonus = _archetype_bonus(card_guide, strategy_snapshot)
        support_bonus = _support_bonus(card_guide, strategy_snapshot)
        tier_bonus = TIER_BONUS.get(str(card_guide.get("tier", "unknown")), 0.0)
        cost_penalty = _cost_penalty(card_guide, phase_key)
        contextual_adjustment, contextual_reasons = _contextual_pick_adjustment(
            card_guide,
            strategy_snapshot,
            current_deck_names,
            deck_gap_profile=deck_gap_profile,
        )

        build_score = (
            float(card_guide.get("power_rating", 5.0))
            + tier_bonus
            + stage_bonus
            + role_bonus
            + archetype_bonus
            + support_bonus
            + combo_bonus
            + contextual_adjustment
            - cost_penalty
        )
        port_score = score_card_ports(
            raw_card,
            current_deck_names,
            current_floor,
            hp=hp,
            max_hp=max_hp,
            gold=gold,
            strategy_snapshot=strategy_snapshot,
            deck_gap_profile=deck_gap_profile,
        )
        threat_score = score_card_threats(
            raw_card,
            current_deck_names,
            current_floor,
            hp=hp,
            max_hp=max_hp,
            gold=gold,
            strategy_snapshot=strategy_snapshot,
            deck_gap_profile=deck_gap_profile,
        )
        merged_score = (
            float(build_score)
            + float(port_score.get("score", 0.0) or 0.0) * 0.78
            + float(threat_score.get("score", 0.0) or 0.0) * float(deck_gap_profile.get("threat_weight", 0.72) or 0.72)
        )

        matched_role_labels = [_render_role_label(role) for role in matched_roles if _render_role_label(role)]
        reason_lines = _build_pick_reason(
            card_guide,
            strategy_snapshot,
            current_deck_names=current_deck_names,
            matched_roles=matched_roles,
        )
        matched_combos = combo_info.get("matched_combos", [])
        if matched_combos:
            combo_reason = _prettify_combo_reason(matched_combos[0].get("reason", ""))
            if combo_reason:
                reason_lines.append(str(combo_reason).strip())
        if contextual_reasons:
            reason_lines = list(contextual_reasons) + reason_lines
        reason_lines.extend(port_score.get("reasons", []))
        reason_lines.extend(threat_score.get("reasons", []))
        reason_lines = _dedupe_reason_lines(reason_lines)

        all_options.append(
            {
                "card": display_name,
                "score": round(merged_score, 2),
                "build_score": round(build_score, 2),
                "port_score": round(float(port_score.get("score", 0.0) or 0.0), 2),
                "threat_score": round(float(threat_score.get("score", 0.0) or 0.0), 2),
                "base_rating": float(card_guide.get("power_rating", 5.0)),
                "tier": card_guide.get("tier", "unknown"),
                "stage_match": card_guide.get("stage", "all"),
                "archetype_match": "是" if archetype_bonus > 0 else "否",
                "synergy_score": float(combo_info.get("synergy_score", 0.0) or 0.0),
                "matched_roles": matched_roles,
                "matched_role_labels": matched_role_labels,
                "matched_ports": list(port_score.get("matched_ports", []) or []),
                "matched_threats": list(threat_score.get("matched_threats", []) or []),
                "score_breakdown": {
                    "base_rating": round(float(card_guide.get("power_rating", 5.0)), 2),
                    "tier_bonus": round(tier_bonus, 2),
                    "stage_bonus": round(stage_bonus, 2),
                    "role_bonus": round(role_bonus, 2),
                    "archetype_bonus": round(archetype_bonus, 2),
                    "support_bonus": round(support_bonus, 2),
                    "combo_bonus": round(combo_bonus, 2),
                    "context_adjustment": round(contextual_adjustment, 2),
                    "cost_penalty": round(cost_penalty, 2),
                    "port_score": round(float(port_score.get("score", 0.0) or 0.0), 2),
                    "threat_score": round(float(threat_score.get("score", 0.0) or 0.0), 2),
                    "merged_score": round(merged_score, 2),
                },
                "port_breakdown": dict(port_score.get("port_breakdown", {}) or {}),
                "threat_breakdown": dict(threat_score.get("threat_breakdown", {}) or {}),
                "three_axis_summary": {
                    "build": round(build_score, 2),
                    "port": round(float(port_score.get("score", 0.0) or 0.0), 2),
                    "threat": round(float(threat_score.get("score", 0.0) or 0.0), 2),
                },
                "reason": " ".join(reason_lines[:3]).strip(),
            }
        )

    all_options.sort(key=lambda item: item["score"], reverse=True)
    best = all_options[0]
    second = all_options[1] if len(all_options) > 1 else None
    top_gap = round(best["score"] - second["score"], 2) if second else None
    confidence = _score_gap_confidence(best["score"], second["score"] if second else None)
    build_sorted = sorted(all_options, key=lambda item: item.get("build_score", 0.0), reverse=True)
    port_sorted = sorted(all_options, key=lambda item: item.get("port_score", 0.0), reverse=True)
    threat_sorted = sorted(all_options, key=lambda item: item.get("threat_score", 0.0), reverse=True)
    build_top = str(build_sorted[0].get("card", "")).strip() if build_sorted else ""
    port_top = str(port_sorted[0].get("card", "")).strip() if port_sorted else ""
    threat_top = str(threat_sorted[0].get("card", "")).strip() if threat_sorted else ""
    merged_top = str(best.get("card", "")).strip()
    dual_score_agreement = bool(merged_top and merged_top == build_top == port_top)
    triple_score_agreement = bool(merged_top and merged_top == build_top == port_top == threat_top)
    if triple_score_agreement:
        confidence = min(0.99, confidence + 0.07)
    elif dual_score_agreement:
        confidence = min(0.98, confidence + 0.05)
    elif merged_top and (merged_top != port_top or merged_top != threat_top):
        confidence = max(0.56, confidence - 0.05)

    should_skip = best["score"] < 5.8 and best.get("tier") not in {"core", "premium"}
    top_reason = best["reason"]
    if should_skip:
        top_reason = "当前三选都不算高质量补强，强行拿牌更容易污染牌库，优先保持精简。"
        confidence = max(0.68, confidence - 0.05)

    return {
        "decision_engine": "local_build_rules",
        "decision_kind": "card_pick",
        "recommended": "跳过" if should_skip else best["card"],
        "score": best["score"],
        "confidence": round(confidence, 2),
        "top_gap": top_gap,
        "skip_recommended": should_skip,
        "reason": top_reason,
        "dual_score_agreement": dual_score_agreement,
        "triple_score_agreement": triple_score_agreement,
        "dual_score_summary": {
            "build_top": build_top,
            "port_top": port_top,
            "merged_top": merged_top,
        },
        "score_summary": {
            "build_top": build_top,
            "port_top": port_top,
            "threat_top": threat_top,
            "merged_top": merged_top,
        },
        "combo_info": {
            "synergy_score": best.get("synergy_score", 0.0),
        },
        "strategy_snapshot": strategy_snapshot,
        "port_profile": deck_gap_profile,
        "deck_gap_profile": deck_gap_profile,
        "threat_profile": {
            "survival_pressure": deck_gap_profile.get("survival_pressure", 0.0),
            "damage_pressure": deck_gap_profile.get("damage_pressure", 0.0),
            "consistency_pressure": deck_gap_profile.get("consistency_pressure", 0.0),
            "elite_readiness": deck_gap_profile.get("elite_readiness", 0.0),
            "boss_readiness": deck_gap_profile.get("boss_readiness", 0.0),
            "upcoming_threat_tags": list(deck_gap_profile.get("upcoming_threat_tags", []) or []),
        },
        "all_scores": [{"card": item["card"], "score": item["score"]} for item in all_options],
        "all_options": all_options,
    }


def recommend_card_remove(current_deck, gold: int = 99, current_floor: int = 1):
    if gold < 75:
        return {"error": "金币不足，暂时不建议规划删牌。"}

    current_deck_names = _canonicalize_deck(current_deck)
    if not current_deck_names:
        return {"error": "当前牌组为空。"}

    strategy_snapshot = build_strategy_snapshot(current_deck_names, current_floor)
    candidates = []

    for card_name in sorted(set(current_deck_names)):
        card_guide = _resolve_card_guide(card_name)
        duplicate_count = current_deck_names.count(card_name)
        priority = float(card_guide.get("remove_priority", 5.0))

        if duplicate_count > 1 and card_guide.get("tier") not in {"core", "premium"}:
            priority += 1.5

        if (
            (set(get_snapshot_archetype_match_keys(strategy_snapshot)) & set(card_guide.get("archetypes", [])))
            or (canonicalize_card_name(card_guide.get("name", "")) in set(get_snapshot_support_cards(strategy_snapshot)))
        ) and card_guide.get("tier") in {"core", "premium"}:
            priority -= 4.0

        if "basic" in card_guide.get("roles", []):
            priority += 1.0

        candidates.append(
            {
                "card": card_name,
                "priority": round(priority, 2),
                "reason": _build_remove_reason(card_guide, strategy_snapshot, duplicate_count),
            }
        )

    candidates.sort(key=lambda item: item["priority"], reverse=True)
    best = candidates[0] if candidates else None
    second = candidates[1] if len(candidates) > 1 else None
    top_gap = round(best["priority"] - second["priority"], 2) if best and second else None
    confidence = _priority_gap_confidence(
        best["priority"] if best else 0.0,
        second["priority"] if second else None,
    )
    return {
        "decision_engine": "local_build_rules",
        "decision_kind": "card_remove",
        "recommended": best["card"] if best else None,
        "confidence": round(confidence, 2) if best else 0.0,
        "top_gap": top_gap,
        "all_candidates": candidates[:5],
        "strategy_snapshot": strategy_snapshot,
    }


def recommend_card_upgrade(current_deck, available_cards=None, current_floor: int = 1):
    current_deck_names = _canonicalize_deck(current_deck)
    candidate_pairs = []
    for raw_name in list(available_cards if available_cards is not None else current_deck or []):
        payload = _extract_card_payload(raw_name)
        raw_text = payload.get("name") or payload.get("card_id") or str(raw_name or "").strip()
        if not raw_text:
            continue
        candidate_pairs.append((raw_name, raw_text, canonicalize_card_name(raw_name) or canonicalize_card_name(raw_text) or raw_text))

    if not candidate_pairs:
        return {
            "recommended": None,
            "all_candidates": [],
            "strategy_snapshot": build_strategy_snapshot(current_deck_names, current_floor),
        }

    strategy_snapshot = build_strategy_snapshot(current_deck_names, current_floor)
    candidates = []

    for raw_card, raw_name, canonical_name in candidate_pairs:
        if "+" in str(raw_name):
            continue
        card_guide = _resolve_card_guide(raw_card)
        priority = float(card_guide.get("upgrade_priority", 5.0))
        match_keys = set(get_snapshot_archetype_match_keys(strategy_snapshot))
        support_cards = set(get_snapshot_support_cards(strategy_snapshot))
        canonical_name = canonicalize_card_name(card_guide.get("name", canonical_name))
        if match_keys & set(card_guide.get("archetypes", [])):
            priority += 1.0
        elif canonical_name in support_cards:
            priority += 0.7
        if card_guide.get("tier") in {"core", "premium"}:
            priority += 0.8

        candidates.append(
            {
                "card": str(raw_name or card_guide.get("name", canonical_name)).strip() or canonical_name,
                "priority": round(priority, 2),
                "priority_breakdown": {
                    "base_upgrade_priority": round(float(card_guide.get("upgrade_priority", 5.0)), 2),
                    "archetype_bonus": 1.0 if match_keys & set(card_guide.get("archetypes", [])) else 0.0,
                    "support_bonus": 0.7 if canonical_name in support_cards and not (match_keys & set(card_guide.get("archetypes", []))) else 0.0,
                    "tier_bonus": 0.8 if card_guide.get("tier") in {"core", "premium"} else 0.0,
                },
                "reason": _build_upgrade_reason(card_guide, strategy_snapshot),
            }
        )

    candidates.sort(key=lambda item: item["priority"], reverse=True)
    best = candidates[0] if candidates else None
    second = candidates[1] if len(candidates) > 1 else None
    top_gap = round(best["priority"] - second["priority"], 2) if best and second else None
    confidence = _priority_gap_confidence(
        best["priority"] if best else 0.0,
        second["priority"] if second else None,
    )
    return {
        "decision_engine": "local_build_rules",
        "decision_kind": "card_upgrade",
        "recommended": best["card"] if best else None,
        "confidence": round(confidence, 2) if best else 0.0,
        "top_gap": top_gap,
        "all_candidates": candidates[:5],
        "strategy_snapshot": strategy_snapshot,
    }


__all__ = [
    "get_card_rating",
    "recommend_card_pick",
    "recommend_card_remove",
    "recommend_card_upgrade",
]
