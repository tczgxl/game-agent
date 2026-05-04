from __future__ import annotations

from typing import Any

from .strategy_playbook import build_strategy_snapshot, canonicalize_card_name, get_card_guide


PORT_ORDER = (
    "offense_transition",
    "defense_transition",
    "engine_startup",
    "offense_terminal",
    "defense_terminal",
    "engine_terminal",
)

PORT_LABELS = {
    "offense_transition": "短线输出",
    "defense_transition": "短线防御",
    "engine_startup": "启动 / 过牌能量",
    "offense_terminal": "长线输出",
    "defense_terminal": "长线防御",
    "engine_terminal": "循环终端",
}

PHASE_PORT_TARGETS = {
    "early": {
        "offense_transition": 2.8,
        "defense_transition": 2.3,
        "engine_startup": 2.2,
        "offense_terminal": 0.8,
        "defense_terminal": 0.8,
        "engine_terminal": 0.6,
    },
    "mid": {
        "offense_transition": 2.2,
        "defense_transition": 1.9,
        "engine_startup": 2.0,
        "offense_terminal": 1.5,
        "defense_terminal": 1.4,
        "engine_terminal": 1.4,
    },
    "late": {
        "offense_transition": 1.4,
        "defense_transition": 1.4,
        "engine_startup": 1.7,
        "offense_terminal": 2.0,
        "defense_terminal": 1.9,
        "engine_terminal": 1.9,
    },
}

ROLE_PORT_WEIGHTS = {
    "attack": {"offense_transition": 0.7},
    "aoe": {"offense_transition": 1.25},
    "vulnerable": {"offense_transition": 0.85, "offense_terminal": 0.2},
    "burst": {"offense_transition": 0.7, "offense_terminal": 0.35},
    "premium_block": {"defense_transition": 1.0, "defense_terminal": 0.35},
    "block": {"defense_transition": 0.55},
    "block_scaling": {"defense_terminal": 1.0},
    "draw": {"engine_startup": 1.0, "engine_terminal": 0.25},
    "consistency": {"engine_startup": 0.85},
    "energy": {"engine_startup": 0.75, "engine_terminal": 0.7},
    "scaling": {"offense_terminal": 0.95},
    "finisher": {"offense_terminal": 1.0},
    "power": {"offense_terminal": 0.65, "defense_terminal": 0.25},
    "exhaust_core": {"engine_terminal": 1.0},
    "exhaust_payoff": {"offense_terminal": 0.45, "defense_terminal": 0.7, "engine_terminal": 0.4},
    "combo": {"engine_terminal": 0.8, "offense_terminal": 0.35},
}

TIER_SCORE_BONUS = {
    "core": 0.45,
    "premium": 0.25,
    "good": 0.1,
    "skip": -0.7,
}


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _empty_port_map() -> dict[str, float]:
    return {port: 0.0 for port in PORT_ORDER}


def _add_port_values(target: dict[str, float], delta: dict[str, float] | None) -> None:
    if not isinstance(delta, dict):
        return
    for port, value in delta.items():
        if port not in target:
            continue
        target[port] += float(value or 0.0)


def _role_counts(current_deck_names: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for card_name in list(current_deck_names or []):
        guide = get_card_guide(card_name)
        for role in list(guide.get("roles", []) or []):
            key = str(role).strip()
            if not key:
                continue
            counts[key] = counts.get(key, 0) + 1
    return counts


def _port_counts(current_deck_names: list[str]) -> dict[str, float]:
    counts = _empty_port_map()
    for card_name in list(current_deck_names or []):
        guide = get_card_guide(card_name)
        for role in list(guide.get("roles", []) or []):
            _add_port_values(counts, ROLE_PORT_WEIGHTS.get(str(role).strip(), {}))
    return counts


def _phase_targets(phase_key: str) -> dict[str, float]:
    return dict(PHASE_PORT_TARGETS.get(phase_key, PHASE_PORT_TARGETS["mid"]))


def build_port_profile(
    current_deck: list[Any] | None,
    current_floor: int = 1,
    *,
    hp: int = 80,
    max_hp: int = 80,
    gold: int = 99,
    strategy_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    deck_names = [
        canonicalize_card_name(card_name) or str(card_name or "").strip()
        for card_name in list(current_deck or [])
        if str(card_name or "").strip()
    ]
    snapshot = strategy_snapshot if isinstance(strategy_snapshot, dict) else build_strategy_snapshot(
        deck_names,
        current_floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
    )

    phase_key = str(snapshot.get("phase_key", "mid")).strip() or "mid"
    hp_now = _safe_int(hp, 80)
    hp_max = max(_safe_int(max_hp, 80), 1)
    hp_ratio = hp_now / hp_max
    deck_size = len(deck_names)
    role_counts = _role_counts(deck_names)
    port_counts = _port_counts(deck_names)
    targets = _phase_targets(phase_key)
    notes: list[str] = []

    draw_count = role_counts.get("draw", 0) + role_counts.get("consistency", 0)
    energy_count = role_counts.get("energy", 0)
    aoe_count = role_counts.get("aoe", 0)
    premium_block_count = role_counts.get("premium_block", 0)
    terminal_offense_count = role_counts.get("scaling", 0) + role_counts.get("finisher", 0) + role_counts.get("power", 0)
    terminal_defense_count = role_counts.get("block_scaling", 0) + role_counts.get("exhaust_payoff", 0)
    engine_terminal_count = role_counts.get("exhaust_core", 0) + role_counts.get("combo", 0)
    primary_key = str(snapshot.get("primary_archetype_key", "midrange")).strip() or "midrange"

    if hp_ratio < 0.55:
        targets["defense_transition"] += 1.0
        notes.append("当前血线偏低，短线防御的优先级要明显上调。")
    if hp_ratio < 0.42:
        targets["defense_terminal"] += 0.8
        notes.append("这套牌还需要更可靠的长线防御终端。")
    if draw_count < 2:
        targets["engine_startup"] += 0.9
        notes.append("当前牌组的过牌和稳定性还明显不够。")
    if energy_count < 1 and current_floor >= 7:
        targets["engine_startup"] += 0.7
        notes.append("中期以前还没补到稳定能量端。")
    if aoe_count < 1:
        aoe_target_bonus = {"early": 1.25, "mid": 0.95, "late": 0.45}.get(phase_key, 0.75)
        targets["offense_transition"] += aoe_target_bonus
        notes.append("当前还缺一张可靠的群伤过渡牌。")
    elif aoe_count == 1 and phase_key in {"early", "mid"}:
        targets["offense_transition"] += 0.35
        notes.append("当前还缺一张可靠的群伤过渡牌。")
    if premium_block_count < 2 and current_floor <= 20:
        targets["defense_transition"] += 0.55
    if phase_key != "early" and terminal_offense_count < 1:
        targets["offense_terminal"] += 0.55
    if phase_key == "late" and terminal_defense_count < 1:
        targets["defense_terminal"] += 0.65
    if primary_key in {"exhaust", "defense_loop", "big_burn_exhaust", "pain_core"} and engine_terminal_count < 1:
        targets["engine_terminal"] += 0.8
        notes.append("当前主轴还缺稳定的循环 / 回收组件。")
    if deck_size >= 23:
        targets["engine_startup"] += 0.35
        notes.append("牌组开始变厚，启动质量会变得更重要。")

    shortages = {
        port: round(targets[port] - port_counts.get(port, 0.0), 2)
        for port in PORT_ORDER
    }
    need_weights = {
        port: round(max(shortages[port], 0.0), 2)
        for port in PORT_ORDER
    }
    transition_ready = (
        min(port_counts["offense_transition"] / max(targets["offense_transition"], 1.0), 1.2)
        + min(port_counts["defense_transition"] / max(targets["defense_transition"], 1.0), 1.2)
        + min(port_counts["engine_startup"] / max(targets["engine_startup"], 1.0), 1.2)
    ) / 3.0
    terminal_ready = (
        min(port_counts["offense_terminal"] / max(targets["offense_terminal"], 1.0), 1.2)
        + min(port_counts["defense_terminal"] / max(targets["defense_terminal"], 1.0), 1.2)
        + min(port_counts["engine_terminal"] / max(targets["engine_terminal"], 1.0), 1.2)
    ) / 3.0
    survival_pressure = max(
        max(shortages["defense_transition"], 0.0),
        max(shortages["defense_terminal"], 0.0) * 0.7,
        max(0.55 - hp_ratio, 0.0) * 2.4,
    )
    damage_pressure = max(
        max(shortages["offense_transition"], 0.0),
        max(shortages["offense_terminal"], 0.0) * 0.85,
    )
    consistency_pressure = max(
        max(shortages["engine_startup"], 0.0),
        max(shortages["engine_terminal"], 0.0) * 0.65,
    )
    aoe_need = min(
        1.6,
        1.05 if aoe_count < 1 and phase_key == "early"
        else 0.85 if aoe_count < 1 and phase_key == "mid"
        else 0.45 if aoe_count < 1
        else 0.35 if aoe_count < 2 and phase_key in {"early", "mid"}
        else 0.0,
    )
    frontload_need = round(
        max(0.0, max(shortages["offense_transition"], 0.0) * 0.7 + max(shortages["defense_transition"], 0.0) * 0.45),
        2,
    )
    cleanup_need = round(max(0.0, (deck_size - 18) * 0.12), 2)
    remove_need = round(max(cleanup_need, 0.55 if deck_size >= 22 else 0.0), 2)
    upgrade_need = round(
        max(
            0.0,
            0.55 if transition_ready < 0.74 else 0.0,
            0.35 if terminal_ready < 0.7 and phase_key != "early" else 0.0,
        ),
        2,
    )
    shop_need = round(max(remove_need, consistency_pressure * 0.45, 0.6 if gold >= 140 else 0.0), 2)
    elite_readiness = max(
        0.0,
        min(
            1.0,
            0.34 * transition_ready
            + 0.23 * terminal_ready
            + 0.18 * min(hp_ratio / 0.65, 1.0)
            + 0.15 * min(1.0 / max(aoe_need, 1.0), 1.0)
            + 0.1 * min(1.0 / max(frontload_need, 1.0), 1.0),
        ),
    )
    boss_readiness = max(
        0.0,
        min(
            1.0,
            0.42 * terminal_ready
            + 0.28 * transition_ready
            + 0.18 * min(hp_ratio / 0.7, 1.0)
            + 0.12 * min(1.0 / max(consistency_pressure, 1.0), 1.0),
        ),
    )
    upcoming_threat_tags: list[str] = []
    if survival_pressure >= 1.0:
        upcoming_threat_tags.append("survival")
    if damage_pressure >= 1.0:
        upcoming_threat_tags.append("damage_race")
    if consistency_pressure >= 1.0:
        upcoming_threat_tags.append("startup")
    if aoe_need >= 0.75:
        upcoming_threat_tags.append("aoe")
    if elite_readiness < 0.62:
        upcoming_threat_tags.append("elite_window")
    if boss_readiness < 0.58 and phase_key != "early":
        upcoming_threat_tags.append("boss_window")
    if remove_need >= 0.7:
        upcoming_threat_tags.append("cleanup")
    threat_weight = round(
        min(
            1.2,
            0.45
            + max(0.0, 0.62 - hp_ratio) * 1.2
            + max(0.0, 0.68 - elite_readiness) * 0.55
            + max(0.0, 0.68 - boss_readiness) * 0.35,
        ),
        2,
    )

    return {
        "phase_key": phase_key,
        "targets": {port: round(targets[port], 2) for port in PORT_ORDER},
        "counts": {port: round(port_counts.get(port, 0.0), 2) for port in PORT_ORDER},
        "shortages": shortages,
        "need_weights": need_weights,
        "role_counts": role_counts,
        "hp_ratio": round(hp_ratio, 2),
        "deck_size": deck_size,
        "transition_ready": round(transition_ready, 2),
        "terminal_ready": round(terminal_ready, 2),
        "survival_pressure": round(survival_pressure, 2),
        "damage_pressure": round(damage_pressure, 2),
        "consistency_pressure": round(consistency_pressure, 2),
        "elite_readiness": round(elite_readiness, 2),
        "boss_readiness": round(boss_readiness, 2),
        "aoe_need": round(aoe_need, 2),
        "frontload_need": frontload_need,
        "cleanup_need": cleanup_need,
        "remove_need": remove_need,
        "upgrade_need": upgrade_need,
        "shop_need": shop_need,
        "upcoming_threat_tags": upcoming_threat_tags,
        "threat_weight": threat_weight,
        "notes": notes[:4],
    }


def build_deck_gap_profile(
    current_deck: list[Any] | None,
    current_floor: int = 1,
    *,
    hp: int = 80,
    max_hp: int = 80,
    gold: int = 99,
    strategy_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return build_port_profile(
        current_deck,
        current_floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
        strategy_snapshot=strategy_snapshot,
    )


def score_card_ports(
    card_name: Any,
    current_deck: list[Any] | None,
    current_floor: int = 1,
    *,
    hp: int = 80,
    max_hp: int = 80,
    gold: int = 99,
    strategy_snapshot: dict[str, Any] | None = None,
    port_profile: dict[str, Any] | None = None,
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
    profile = deck_gap_profile if isinstance(deck_gap_profile, dict) else port_profile if isinstance(port_profile, dict) else build_deck_gap_profile(
        deck_names,
        current_floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
        strategy_snapshot=snapshot,
    )

    guide = get_card_guide(card_name)
    card_roles = [str(role).strip() for role in list(guide.get("roles", []) or []) if str(role).strip()]
    port_breakdown = _empty_port_map()
    reasons: list[str] = []
    duplicate_count = 0
    canonical_name = canonicalize_card_name(guide.get("name", card_name))
    if canonical_name:
        duplicate_count = deck_names.count(canonical_name)

    for role in card_roles:
        role_ports = ROLE_PORT_WEIGHTS.get(role, {})
        for port, role_weight in role_ports.items():
            port_breakdown[port] += float(profile.get("need_weights", {}).get(port, 0.0) or 0.0) * float(role_weight)

    score = sum(port_breakdown.values())
    tier = str(guide.get("tier", "unknown")).strip() or "unknown"
    score += TIER_SCORE_BONUS.get(tier, 0.0)

    if duplicate_count > 0 and tier not in {"core", "premium"}:
        duplicate_penalty = 0.55 + max(duplicate_count - 1, 0) * 0.25
        score -= duplicate_penalty
        reasons.append(f"牌组里已经有 {duplicate_count} 张同名牌，再拿一张的边际收益在下降。")

    transition_ready = float(profile.get("transition_ready", 0.0) or 0.0)
    terminal_ready = float(profile.get("terminal_ready", 0.0) or 0.0)
    startup_roles = {"draw", "consistency", "energy"}
    terminal_roles = {"scaling", "finisher", "power", "block_scaling", "exhaust_core", "exhaust_payoff", "combo"}
    if transition_ready < 0.72 and terminal_roles & set(card_roles) and not (startup_roles & set(card_roles)):
        score -= 0.5
        reasons.append("当前启动端还没补齐，纯终端收益牌要先降一点权。")
    if terminal_ready < 0.68 and {"scaling", "finisher"} & set(card_roles) and not ({"attack", "aoe", "vulnerable"} & set(card_roles)):
        score -= 0.25

    sorted_ports = sorted(port_breakdown.items(), key=lambda item: item[1], reverse=True)
    matched_ports = [port for port, value in sorted_ports if value >= 0.45]
    for port, value in sorted_ports[:2]:
        if value < 0.45:
            continue
        reasons.append(f"它能直接补当前最缺的{PORT_LABELS.get(port, port)}。")

    return {
        "score": round(score, 2),
        "matched_ports": matched_ports,
        "port_breakdown": {port: round(value, 2) for port, value in port_breakdown.items()},
        "reasons": reasons[:3],
    }


def build_route_port_bias(
    player_state: dict[str, Any] | None,
    strategy_snapshot: dict[str, Any] | None = None,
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
    profile = build_deck_gap_profile(
        deck,
        floor,
        hp=hp,
        max_hp=max_hp,
        gold=gold,
        strategy_snapshot=snapshot,
    )

    hp_ratio = hp / max_hp
    deck_size = int(profile.get("deck_size", len(deck)) or len(deck))
    phase_key = str(snapshot.get("phase_key", "mid")).strip() or "mid"
    need_weights = dict(profile.get("need_weights", {}) or {})
    transition_ready = float(profile.get("transition_ready", 0.0) or 0.0)
    terminal_ready = float(profile.get("terminal_ready", 0.0) or 0.0)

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

    if phase_key == "early":
        add("event", 0.75, "前期发育更看重事件的删牌、变牌和高弹性收益。")
        add("rest", 0.65, "前期篝火不只是回血，关键升级和保血都会明显改善后续路线。")
        add("monster", -0.3, "前期发育阶段不该把普通战斗当成默认最高收益节点。")
        notes.append("前期路线默认更偏向问号房和篝火，而不是多打一场普通战斗。")

    if hp_ratio < 0.5:
        add("rest", 1.55, "当前血线不舒服，篝火价值会明显上升。")
        add("shop", 0.8, "商店能立刻买到容错和修正。")
        add("event", 0.35, "事件更容易换到删牌、变牌这类结构修正。")
        add("elite", -1.8, "以当前血线去硬吃额外精英，容错明显不够。")
        add("monster", -0.45, "在稳血阶段，单纯多打一场普通战斗不够划算。")
        notes.append("当前路线压力的核心是先保住血线。")

    if need_weights.get("engine_startup", 0.0) >= 1.0 or deck_size >= 23:
        add("shop", 0.95, "当前更想要更薄、更顺的启动回合。")
        add("event", 0.7, "事件是删牌、变牌和修结构的重要来源。")
        add("elite", -0.7, "启动质量没修好之前，额外精英的收益没那么高。")
        notes.append("当前牌组更缺启动质量，而不是继续硬提战斗压力。")

    if need_weights.get("offense_transition", 0.0) >= 1.0 and hp_ratio >= 0.55:
        add("monster", 0.55, "普通战斗更容易把短线输出缺口转成安全的奖励牌。")
        add("event", 0.25, "事件也有机会补早期输出缺口。")
        add("elite", -0.6, "短线输出没补上之前，不该太早强吃精英。")

    if need_weights.get("defense_transition", 0.0) >= 1.0:
        add("rest", 0.75, "篝火能更稳地补即时防御问题。")
        add("shop", 0.45, "商店也更容易直接买到防御质量。")
        add("elite", -0.9, "当前短线防御还偏薄，不适合太贪。")

    if need_weights.get("engine_terminal", 0.0) >= 0.9 and str(snapshot.get("primary_archetype_key", "")).strip() in {
        "exhaust",
        "defense_loop",
        "big_burn_exhaust",
        "pain_core",
    }:
        add("shop", 0.45, "当前主轴还想找循环 / 回收组件。")
        add("event", 0.3, "比起继续打杂战，灵活事件更容易补结构。")

    if terminal_ready >= 0.95 and transition_ready >= 0.9 and hp_ratio >= 0.65 and floor >= 12:
        add("elite", 1.05, "当前各个端口已经比较齐，精英更容易转成正收益。")
        add("treasure", 0.25, "现在也更容易把额外遗物价值兑现出来。")
        add("monster", 0.2, "牌组稳定后，普通战斗的可接受度也更高。")
        notes.append("当前牌组已经比较稳，可以适度把路线往上限倾斜。")

    if gold >= 190:
        add("shop", 1.1, "当前金币已接近 200，商店节点的即时收益需要明显上调。")
    elif gold >= 170:
        add("shop", 0.75, "当前金币已经逼近 200，商店节点开始显著升值。")
    elif gold >= 150:
        add("shop", 0.35, "当前金币很多，商店价值自然更高。")
    if deck_size >= 25:
        add("shop", 0.35, "牌组已经够厚了，商店修牌的价值会继续上升。")
        add("event", 0.3, "厚牌组也更吃事件给的灵活修正。")

    return {
        "category_bias": {key: round(value, 2) for key, value in category_bias.items()},
        "category_reasons": category_reasons,
        "notes": notes[:4],
        "deck_gap_profile": profile,
        "port_profile": profile,
    }


__all__ = [
    "PORT_LABELS",
    "build_deck_gap_profile",
    "build_port_profile",
    "build_route_port_bias",
    "score_card_ports",
]
