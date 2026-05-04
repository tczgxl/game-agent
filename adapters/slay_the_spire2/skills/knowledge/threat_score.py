from __future__ import annotations

from typing import Any

from .port_score import build_deck_gap_profile
from .strategy_playbook import build_strategy_snapshot, canonicalize_card_name, get_card_guide


THREAT_LABELS = {
    "survival": "近期保血",
    "damage_race": "前台输出",
    "startup": "启动稳定",
    "aoe": "群怪解",
    "elite_window": "精英窗口",
    "boss_window": "Boss窗口",
    "cleanup": "牌组修整",
}


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _extract_energy_cost(card_name: Any) -> int | None:
    if isinstance(card_name, dict):
        value = card_name.get("energy_cost")
        if isinstance(value, int):
            return value
    return None


def _build_pressure_summary(profile: dict[str, Any]) -> str:
    tags = [str(item).strip() for item in list(profile.get("upcoming_threat_tags", []) or []) if str(item).strip()]
    if not tags:
        return "当前近期战损压力相对平稳。"
    labels = [THREAT_LABELS.get(tag, tag) for tag in tags[:3]]
    return "当前更需要优先处理：" + "、".join(labels) + "。"


def score_card_threats(
    card_name: Any,
    current_deck: list[Any] | None,
    current_floor: int = 1,
    *,
    hp: int = 80,
    max_hp: int = 80,
    gold: int = 99,
    strategy_snapshot: dict[str, Any] | None = None,
    deck_gap_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    deck_names = [
        canonicalize_card_name(item) or str(item or "").strip()
        for item in list(current_deck or [])
        if str(item or "").strip()
    ]
    snapshot = strategy_snapshot if isinstance(strategy_snapshot, dict) else build_strategy_snapshot(
        deck_names,
        current_floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
    )
    profile = deck_gap_profile if isinstance(deck_gap_profile, dict) else build_deck_gap_profile(
        deck_names,
        current_floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
        strategy_snapshot=snapshot,
    )

    guide = get_card_guide(card_name)
    roles = {str(role).strip() for role in list(guide.get("roles", []) or []) if str(role).strip()}
    energy_cost = _extract_energy_cost(card_name)
    hp_ratio = float(profile.get("hp_ratio", round(_safe_int(hp, 80) / max(_safe_int(max_hp, 80), 1), 2)) or 0.0)

    survival_pressure = float(profile.get("survival_pressure", 0.0) or 0.0)
    damage_pressure = float(profile.get("damage_pressure", 0.0) or 0.0)
    consistency_pressure = float(profile.get("consistency_pressure", 0.0) or 0.0)
    aoe_need = float(profile.get("aoe_need", 0.0) or 0.0)
    frontload_need = float(profile.get("frontload_need", 0.0) or 0.0)
    elite_readiness = float(profile.get("elite_readiness", 0.0) or 0.0)
    boss_readiness = float(profile.get("boss_readiness", 0.0) or 0.0)
    remove_need = float(profile.get("remove_need", 0.0) or 0.0)

    threat_breakdown = {
        "survival": 0.0,
        "damage_race": 0.0,
        "startup": 0.0,
        "aoe": 0.0,
        "elite_window": 0.0,
        "boss_window": 0.0,
        "cleanup": 0.0,
        "slot_efficiency": 0.0,
        "punish_risk": 0.0,
    }

    if roles & {"premium_block", "block", "block_scaling"}:
        threat_breakdown["survival"] += survival_pressure * (1.0 if "premium_block" in roles else 0.65)
    if roles & {"attack", "burst", "vulnerable"}:
        threat_breakdown["damage_race"] += damage_pressure * (0.65 if "attack" in roles else 0.0)
        threat_breakdown["damage_race"] += frontload_need * (0.45 if "burst" in roles else 0.0)
        threat_breakdown["damage_race"] += frontload_need * (0.35 if "vulnerable" in roles else 0.0)
    if "aoe" in roles:
        threat_breakdown["aoe"] += max(aoe_need, damage_pressure * 0.35)
        threat_breakdown["damage_race"] += frontload_need * 0.25
    if roles & {"draw", "consistency", "energy"}:
        threat_breakdown["startup"] += consistency_pressure * (
            0.95 if "draw" in roles else 0.75 if "consistency" in roles else 0.8
        )
    if roles & {"scaling", "finisher", "power", "block_scaling", "exhaust_core", "exhaust_payoff", "combo"}:
        threat_breakdown["boss_window"] += max(0.0, 0.72 - boss_readiness) * 1.4
    if roles & {"attack", "premium_block", "aoe", "draw", "energy", "vulnerable", "burst"}:
        threat_breakdown["elite_window"] += max(0.0, 0.72 - elite_readiness) * 1.2
    if roles & {"draw", "consistency", "energy"}:
        threat_breakdown["slot_efficiency"] += 0.18
    if roles & {"attack", "premium_block", "aoe"}:
        threat_breakdown["slot_efficiency"] += 0.15
    if remove_need >= 0.7 and roles & {"power", "scaling", "finisher"}:
        threat_breakdown["cleanup"] -= 0.15

    if energy_cost is not None:
        if energy_cost >= 2 and (consistency_pressure >= 1.0 or frontload_need >= 0.95):
            threat_breakdown["punish_risk"] -= 0.35
        if energy_cost == 0:
            threat_breakdown["slot_efficiency"] += 0.16
        elif energy_cost == 1:
            threat_breakdown["slot_efficiency"] += 0.08

    if "power" in roles and hp_ratio < 0.55 and frontload_need >= 0.9:
        threat_breakdown["punish_risk"] -= 0.22
    if roles & {"finisher", "scaling"} and frontload_need >= 1.0 and not (roles & {"attack", "aoe", "vulnerable"}):
        threat_breakdown["punish_risk"] -= 0.18

    score = round(sum(threat_breakdown.values()), 2)
    matched_threats = [
        key
        for key, value in sorted(threat_breakdown.items(), key=lambda item: item[1], reverse=True)
        if key in THREAT_LABELS and value >= 0.3
    ]

    reasons: list[str] = []
    for tag in matched_threats[:2]:
        reasons.append(f"它能直接缓解当前最现实的{THREAT_LABELS.get(tag, tag)}压力。")
    if hp_ratio < 0.5 and roles & {"premium_block", "block", "block_scaling"}:
        reasons.append("当前血量周转偏紧，这种即时保血牌的价值会被明显放大。")
    if aoe_need >= 0.75 and "aoe" in roles:
        reasons.append("接下来群怪风险偏高，这张能更稳地处理多目标战斗。")
    if consistency_pressure >= 1.0 and roles & {"draw", "consistency", "energy"}:
        reasons.append("当前更怕启动失败，这张能减少鬼抽或回合断档。")

    return {
        "score": score,
        "matched_threats": matched_threats,
        "threat_breakdown": {key: round(value, 2) for key, value in threat_breakdown.items()},
        "reasons": reasons[:3],
        "pressure_summary": _build_pressure_summary(profile),
    }


def build_route_threat_bias(
    player_state: dict[str, Any] | None,
    strategy_snapshot: dict[str, Any] | None = None,
    deck_gap_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    player_state = dict(player_state or {})
    deck = list(player_state.get("deck", []) or [])
    hp = _safe_int(player_state.get("hp"), 80)
    max_hp = max(_safe_int(player_state.get("max_hp"), 80), 1)
    gold = _safe_int(player_state.get("gold"), 99)
    floor = _safe_int(player_state.get("floor"), 1)
    snapshot = strategy_snapshot if isinstance(strategy_snapshot, dict) else build_strategy_snapshot(
        deck,
        floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
    )
    profile = deck_gap_profile if isinstance(deck_gap_profile, dict) else build_deck_gap_profile(
        deck,
        floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
        strategy_snapshot=snapshot,
    )

    hp_ratio = float(profile.get("hp_ratio", round(hp / max_hp, 2)) or 0.0)
    survival_pressure = float(profile.get("survival_pressure", 0.0) or 0.0)
    damage_pressure = float(profile.get("damage_pressure", 0.0) or 0.0)
    consistency_pressure = float(profile.get("consistency_pressure", 0.0) or 0.0)
    aoe_need = float(profile.get("aoe_need", 0.0) or 0.0)
    elite_readiness = float(profile.get("elite_readiness", 0.0) or 0.0)
    boss_readiness = float(profile.get("boss_readiness", 0.0) or 0.0)

    category_bias = {
        "monster": 0.0,
        "event": 0.0,
        "shop": 0.0,
        "rest": 0.0,
        "elite": 0.0,
        "treasure": 0.0,
        "boss": 0.0,
    }
    category_reasons: dict[str, str] = {}
    notes: list[str] = []

    def add(category: str, delta: float, reason: str) -> None:
        if category not in category_bias or not delta:
            return
        category_bias[category] += float(delta)
        if reason and category not in category_reasons:
            category_reasons[category] = reason

    if survival_pressure >= 1.0 or hp_ratio < 0.5:
        add("rest", 1.05, "当前更像是在买未来几层的保血空间。")
        add("shop", 0.55, "商店能把血量压力转换成直接战力或修整。")
        add("event", 0.25, "事件仍可能给到低代价的修整机会。")
        add("elite", -1.05, "以现在的保血能力，精英窗口还没真正打开。")
        notes.append("当前路线优先级应围绕血量周转展开。")

    if consistency_pressure >= 1.0:
        add("shop", 0.55, "启动不稳时，更想要删牌、补件和低风险修正。")
        add("event", 0.3, "事件是修整结构和降低鬼抽风险的捷径。")
        add("elite", -0.45, "启动问题没修好前，不值得主动提高对局强度。")

    if damage_pressure >= 0.95 and hp_ratio >= 0.55:
        add("monster", 0.45, "普通战斗更适合补近期的即时输出缺口。")
        add("elite", -0.35 if elite_readiness < 0.72 else 0.2, "先把近期输出做够，再决定要不要吃精英。")

    if aoe_need >= 0.75:
        add("monster", 0.35, "当前更需要稳定奖励去补群怪解。")
        add("event", 0.2, "问号房也可能给到低成本结构修正。")

    if elite_readiness >= 0.78 and hp_ratio >= 0.6:
        add("elite", 0.95, "精英窗口已经打开，可以把路线往高收益节点倾斜。")
        add("treasure", 0.2, "现在更容易把遗物价值稳定兑现出来。")
        notes.append("当前已经具备一定主动吃精英的资本。")

    if boss_readiness < 0.58 and floor >= 12:
        add("rest", 0.45, "临近中后段时，更想先把 Boss 窗口修到可接受。")
        add("shop", 0.25, "商店对补终端和修启动都有帮助。")
        add("elite", -0.25, "Boss 向准备还不够时，不该额外透支血量预算。")

    return {
        "category_bias": {key: round(value, 2) for key, value in category_bias.items()},
        "category_reasons": category_reasons,
        "notes": notes[:4],
        "threat_profile": profile,
        "elite_readiness": round(elite_readiness, 2),
        "boss_readiness": round(boss_readiness, 2),
        "next_horizon": list(profile.get("upcoming_threat_tags", []) or []),
    }


__all__ = [
    "THREAT_LABELS",
    "build_route_threat_bias",
    "score_card_threats",
]
