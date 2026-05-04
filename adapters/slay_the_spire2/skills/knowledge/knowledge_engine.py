from __future__ import annotations

from collections import Counter

from .card_rating import recommend_card_pick, recommend_card_remove
from .card_rating_core import format_role_labels
from .event_priority import get_event_priority
from .monster_guide import query_monster_strategy
from .relic_guide import get_relic_route_bias
from .route_priority import get_route_strategy, recommend_route
from .strategy_playbook import (
    ARCHETYPE_PLAYBOOK,
    build_strategy_snapshot,
    canonicalize_card_name,
    get_card_guide,
    get_snapshot_archetype_match_keys,
    get_snapshot_support_cards,
)


def _render_strategy_snapshot(snapshot: dict | None) -> list[str]:
    if not isinstance(snapshot, dict):
        return []

    lines = [
        "【当前构筑判断】",
        f"阶段：{snapshot.get('phase_label', '未知')}",
        f"主轴：{snapshot.get('primary_archetype', '未知')}",
        f"主轴说明：{snapshot.get('archetype_summary', '暂无')}",
    ]
    secondary_archetype = str(snapshot.get("secondary_archetype", "")).strip()
    if secondary_archetype:
        lines.append(f"副轴：{secondary_archetype}")
    goals = snapshot.get("goals", [])
    if goals:
        lines.append("当前要务：" + "；".join(str(item) for item in goals[:2]))
    current_plan = str(snapshot.get("current_plan", "")).strip()
    if current_plan:
        lines.append("当前计划：" + current_plan)
    matched_support_cards = snapshot.get("matched_support_cards", [])
    if matched_support_cards:
        lines.append("已匹配支持：" + "、".join(str(item) for item in matched_support_cards[:3]))
    teaching_point = str(snapshot.get("teaching_point", "")).strip()
    if teaching_point:
        lines.append("教学点：" + teaching_point)
    return lines


def _build_strategy_snapshot_from_player_state(player_state: dict | None) -> dict | None:
    if not isinstance(player_state, dict):
        return None
    deck = list(player_state.get("deck", []) or [])
    if not deck:
        return None
    return build_strategy_snapshot(
        deck_names=deck,
        floor=int(player_state.get("floor", 1) or 1),
        hp=int(player_state.get("hp", 80) or 80),
        max_hp=int(player_state.get("max_hp", 80) or 80),
        gold=int(player_state.get("gold", 99) or 99),
    )


def _player_state_overview(player_state: dict | None) -> str:
    if not isinstance(player_state, dict):
        return ""

    hp = _safe_int(player_state.get("hp"), 0)
    max_hp = _safe_int(player_state.get("max_hp"), 0)
    gold = _safe_int(player_state.get("gold"), 0)
    floor = _safe_int(player_state.get("floor"), 0)
    relics = list(player_state.get("relics", []) or [])

    hp_label = ""
    if max_hp > 0:
        hp_ratio = hp / max(max_hp, 1)
        if hp_ratio < 0.35:
            hp_label = "危险"
        elif hp_ratio < 0.55:
            hp_label = "偏低"
        elif hp_ratio > 0.8:
            hp_label = "健康"
        else:
            hp_label = "中等"

    parts = []
    if floor > 0:
        parts.append(f"楼层 {floor}")
    if max_hp > 0:
        hp_text = f"血线 {hp}/{max_hp}"
        if hp_label:
            hp_text += f"（{hp_label}）"
        parts.append(hp_text)
    parts.append(f"金币 {gold}")
    if relics:
        parts.append(f"遗物 {len(relics)}")
    return "当前状态：" + " | ".join(parts) if parts else ""


def _build_shop_context_notes(
    snapshot: dict | None,
    player_state: dict | None,
    *,
    removal_available: bool,
    removal_price: int | None,
    best_remove: dict | None,
) -> list[str]:
    if not isinstance(player_state, dict):
        return []

    notes: list[str] = []
    hp = _safe_int(player_state.get("hp"), 0)
    max_hp = _safe_int(player_state.get("max_hp"), 0)
    gold = _safe_int(player_state.get("gold"), 0)
    deck = list(player_state.get("deck", []) or [])
    hp_ratio = float(snapshot.get("hp_ratio", 1.0) or 1.0) if isinstance(snapshot, dict) else (hp / max(max_hp, 1) if max_hp else 1.0)
    current_plan = str(snapshot.get("current_plan", "")).strip() if isinstance(snapshot, dict) else ""

    if hp_ratio < 0.45:
        notes.append("当前血线偏低，这家店优先考虑立刻改善运转和容错，少做高波动投资。")
    elif hp_ratio > 0.70 and gold >= 150:
        notes.append("当前血线和金币都还允许主动投资，可以接受更偏主轴上限的购买。")

    if removal_available and removal_price is not None and gold >= removal_price and len(deck) <= 18 and best_remove:
        notes.append("当前牌组不算厚，删掉一张低质量基础牌，往往比买一张普通强牌更直接提升回合质量。")
    elif removal_available and removal_price is not None and gold < removal_price:
        notes.append("这家店连删牌都付不起时，消费要更谨慎，尽量只买真正改变主轴质量的东西。")

    if current_plan:
        notes.append("这家店的选择也要围绕当前计划：" + current_plan)

    return notes[:3]


def _build_remove_context_notes(
    snapshot: dict | None,
    current_deck: list[object],
    gold: int,
) -> list[str]:
    notes: list[str] = []
    deck_size = len(list(current_deck or []))
    hp_ratio = float(snapshot.get("hp_ratio", 1.0) or 1.0) if isinstance(snapshot, dict) else 1.0
    current_plan = str(snapshot.get("current_plan", "")).strip() if isinstance(snapshot, dict) else ""

    if hp_ratio < 0.45:
        notes.append("当前血线偏低时，删牌更该优先处理会拖慢防守和抽牌质量的低价值牌。")
    if deck_size <= 18:
        notes.append("现在牌组还不算厚，删掉一张离题牌的收益会很直接。")
    if gold <= 90:
        notes.append("这次金币窗口不宽，删牌最好直接服务当前主轴，不要做模糊调整。")
    if current_plan:
        notes.append("删牌也要围绕当前计划：" + current_plan)
    return notes[:3]


def _build_postmortem_context_note(snapshot: dict | None, player_state: dict | None) -> str:
    if not isinstance(snapshot, dict) or not isinstance(player_state, dict):
        return ""

    floor = _safe_int(player_state.get("floor"), 0)
    gold = _safe_int(player_state.get("gold"), 0)
    relics = list(player_state.get("relics", []) or [])
    hp = _safe_int(player_state.get("hp"), 0)
    max_hp = _safe_int(player_state.get("max_hp"), 0)

    parts = []
    if floor > 0:
        parts.append(f"倒下时在第 {floor} 层")
    if max_hp > 0:
        parts.append(f"当时血线 {hp}/{max_hp}")
    parts.append(f"持有金币 {gold}")
    if relics:
        parts.append(f"遗物 {len(relics)}")
    return "对局背景：" + " | ".join(parts) if parts else ""


def _format_confidence(confidence: object) -> str:
    try:
        return f"{float(confidence):.2f}"
    except Exception:
        return "未知"


def _brief_reason(text: object) -> str:
    value = str(text or "").strip()
    if not value:
        return "暂无本地说明。"
    if len(value) > 140:
        return value[:137].rstrip() + "..."
    return value


def _render_pick_option_line(item: dict, *, include_score: bool = False) -> str:
    card_name = str(item.get("card", "未知")).strip() or "未知"
    tier = str(item.get("tier", "unknown")).strip() or "unknown"
    reason = _brief_reason(item.get("reason"))
    suffix = f" | 评分 {float(item.get('score', 0.0)):.1f}" if include_score else ""
    return f"- {card_name}（{tier}）{suffix}：{reason}"


def _render_route_option_line(item: dict) -> str:
    label = str(item.get("display_label", item.get("type", "未知节点"))).strip() or "未知节点"
    reason = _brief_reason(item.get("reason"))
    future_summary = str(item.get("future_summary", "")).strip()
    branch_summary = str(item.get("branch_summary", "")).strip()
    continuation_summary = str(item.get("continuation_summary", "")).strip()
    milestone_summary = str(item.get("milestone_summary", "")).strip()
    known_monsters = [str(name).strip() for name in list(item.get("known_monsters", []) or []) if str(name).strip()]
    if future_summary:
        reason += f" {future_summary}。"
    if branch_summary:
        reason += f" {branch_summary}。"
    if continuation_summary:
        reason += f" {continuation_summary}。"
    if milestone_summary:
        reason += f" {milestone_summary}。"
    if known_monsters:
        reason += f" 已知敌人：{'、'.join(known_monsters[:2])}。"
    return f"- {label}：{float(item.get('priority', 0.0)):.1f} | {reason}"


def _route_summary_value(text: object, prefix: str | tuple[str, ...]) -> str:
    value = str(text or "").strip()
    if not value:
        return ""
    if value.startswith(("后续第", "后续1-", "后续")) and "层:" in value:
        return value.split("层:", 1)[1].strip()
    prefixes = (prefix,) if isinstance(prefix, str) else prefix
    for current_prefix in prefixes:
        if value.startswith(current_prefix):
            return value[len(current_prefix):].strip()
    return value


def _route_counts(item: dict | None) -> Counter:
    if not isinstance(item, dict):
        return Counter()
    counts = item.get("branch_counts", {})
    if isinstance(counts, dict):
        return Counter({str(key): int(value) for key, value in counts.items() if isinstance(value, (int, float))})
    return Counter()


def _route_earliest(item: dict | None) -> dict[str, int]:
    if not isinstance(item, dict):
        return {}
    earliest = item.get("earliest_nodes", {})
    if not isinstance(earliest, dict):
        return {}
    normalized: dict[str, int] = {}
    for key, value in earliest.items():
        if isinstance(value, (int, float)):
            normalized[str(key)] = int(value)
    return normalized


def _route_upside_score(item: dict | None) -> float:
    if not isinstance(item, dict):
        return float("-inf")
    counts = _route_counts(item)
    earliest = _route_earliest(item)
    score = float(item.get("priority", 0.0) or 0.0) * 0.15
    score += counts.get("精英", 0) * 3.0
    score += counts.get("宝箱", 0) * 2.2
    score += counts.get("商店", 0) * 1.0
    score += counts.get("问号房", 0) * 0.4
    score -= counts.get("篝火", 0) * 0.2
    earliest_elite = earliest.get("精英")
    earliest_treasure = earliest.get("宝箱")
    if earliest_elite is not None:
        score += max(0.0, 8.0 - float(earliest_elite)) * 0.7
    if earliest_treasure is not None:
        score += max(0.0, 8.0 - float(earliest_treasure)) * 0.5
    return round(score, 2)


def _select_route_plans(recommended: dict | None, all_options: list[dict] | None = None) -> list[tuple[str, dict]]:
    options = [item for item in list(all_options or []) if isinstance(item, dict)]
    plans: list[tuple[str, dict]] = []
    used_labels: set[str] = set()

    def _push(kind: str, item: dict | None) -> None:
        if not isinstance(item, dict):
            return
        label = str(item.get("display_label", item.get("type", ""))).strip()
        if not label or label in used_labels:
            return
        plans.append((kind, item))
        used_labels.add(label)

    _push("稳健路线", recommended)

    remaining = [item for item in options if str(item.get("display_label", item.get("type", ""))).strip() not in used_labels]
    if remaining:
        high_reward = max(remaining, key=_route_upside_score)
        _push("高收益路线", high_reward)
    return plans


def _route_style_line(title: str, item: dict) -> str:
    counts = _route_counts(item)
    earliest = _route_earliest(item)
    if title == "稳健路线":
        parts = ["更看重当前容错和主轴成型速度。"]
        if earliest.get("商店") is not None:
            parts.append(f"这条线最早第{earliest['商店']}层接商店。")
        if earliest.get("篝火") is not None:
            parts.append(f"最早第{earliest['篝火']}层接篝火。")
        return " ".join(parts[:3])

    if title == "高收益路线":
        parts = ["更偏向上限，愿意承受更高波动去换奖励质量。"]
        if counts.get("精英", 0):
            elite_depth = earliest.get("精英")
            if elite_depth is not None:
                parts.append(f"这条线最早第{elite_depth}层能接精英。")
            else:
                parts.append(f"这条线后面可接{counts.get('精英', 0)}个精英。")
        elif counts.get("宝箱", 0):
            treasure_depth = earliest.get("宝箱")
            if treasure_depth is not None:
                parts.append(f"这条线最早第{treasure_depth}层能接宝箱。")
        elif earliest.get("商店") is not None:
            parts.append(f"这条线最早第{earliest['商店']}层接商店。")
        return " ".join(parts[:3])

    return ""


def _build_route_plan_lines(title: str, item: dict) -> list[str]:
    label = str(item.get("display_label", item.get("type", "当前路线"))).strip() or "当前路线"
    reason = _brief_reason(item.get("reason"))
    lines = [f"{title}：{label}。"]
    if reason:
        lines.append(f"- 理由：{reason}")
    return lines


def _build_route_direct_reply(recommended: dict | None, all_options: list[dict] | None = None) -> str:
    plans = _select_route_plans(recommended, all_options)
    if not plans:
        return ""

    lines: list[str] = []
    for index, (title, item) in enumerate(plans[:2]):
        if index:
            lines.append("")
        lines.extend(_build_route_plan_lines(title, item))
    return "\n".join(line for line in lines if line.strip() or line == "")


def _safe_int(value: object, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _extract_shop_item_name(item: object) -> str:
    if isinstance(item, dict):
        return str(item.get("name", "")).strip()
    return str(item or "").strip()


def _render_shop_candidate_line(item: dict) -> str:
    label = str(item.get("label", "未知")).strip() or "未知"
    priority = float(item.get("priority", 0.0) or 0.0)
    price = item.get("price")
    price_text = f" | {price}金" if isinstance(price, int) else ""
    return f"- {label}：{priority:.1f}{price_text} | {_brief_reason(item.get('reason'))}"


def _count_role_density(deck_names: list[str]) -> Counter:
    counter: Counter = Counter()
    for card_name in deck_names:
        guide = get_card_guide(card_name)
        for role in list(guide.get("roles", []) or []):
            counter[str(role).strip()] += 1
    return counter


def _is_axis_aligned(card_name: str, snapshot: dict | None) -> bool:
    if not isinstance(snapshot, dict):
        return False
    guide = get_card_guide(card_name)
    match_keys = set(get_snapshot_archetype_match_keys(snapshot))
    support_cards = set(get_snapshot_support_cards(snapshot))
    canonical_name = canonicalize_card_name(card_name) or str(card_name).strip()
    if canonical_name in support_cards:
        return True
    if match_keys & set(guide.get("archetypes", [])):
        return True
    return str(guide.get("tier", "")).strip() in {"core", "premium"}


def _summarize_missing_support(snapshot: dict | None, deck_names: list[str], limit: int = 4) -> list[str]:
    if not isinstance(snapshot, dict):
        return []
    deck_set = {canonicalize_card_name(name) or str(name).strip() for name in deck_names if str(name).strip()}
    missing = []
    for card_name in list(get_snapshot_support_cards(snapshot) or []):
        canonical_name = canonicalize_card_name(card_name) or str(card_name).strip()
        if canonical_name and canonical_name not in deck_set and canonical_name not in missing:
            missing.append(canonical_name)
    return missing[:limit]


def _summarize_off_axis_cards(deck_names: list[str], snapshot: dict | None, limit: int = 5) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw_name in deck_names:
        card_name = canonicalize_card_name(raw_name) or str(raw_name).strip()
        if not card_name or card_name in seen or card_name in {"打击", "防御"}:
            continue
        guide = get_card_guide(card_name)
        if _is_axis_aligned(card_name, snapshot):
            continue
        if str(guide.get("tier", "")).strip() not in {"skip", "unknown", "good"}:
            continue
        seen.add(card_name)
        result.append(card_name)
        if len(result) >= limit:
            break
    return result


def _evaluate_shop_cards(shop_cards: list[dict], current_deck: list, current_floor: int, gold: int, removal_price: int | None) -> list[dict]:
    if not shop_cards:
        return []

    pick_result = recommend_card_pick(shop_cards, current_deck, current_floor)
    option_lookup = {
        str(item.get("card", "")).strip(): item
        for item in list(pick_result.get("all_options", []) or [])
        if isinstance(item, dict)
    }

    ranked: list[dict] = []
    for raw_card in shop_cards:
        if not isinstance(raw_card, dict):
            continue
        card_name = _extract_shop_item_name(raw_card)
        if not card_name:
            continue
        option = option_lookup.get(card_name, {})
        price = _safe_int(raw_card.get("price"), 999)
        can_afford = price <= gold
        leaves_remove_open = removal_price is None or gold - price >= removal_price
        tier = str(option.get("tier", "unknown")).strip()
        tier_bonus = {"core": 1.6, "premium": 1.1, "good": 0.4}.get(tier, 0.0)
        score = float(option.get("score", 5.0) or 5.0) + tier_bonus - (price / 42.0)
        if not can_afford:
            score -= 6.0
        elif not leaves_remove_open:
            score -= 1.2
        reason = _brief_reason(option.get("reason"))
        if not can_afford:
            reason += " 当前金币不够，先不作为本商店主方案。"
        elif not leaves_remove_open:
            reason += " 但买完后大概率会失去本次删牌窗口。"
        ranked.append(
            {
                "kind": "card",
                "label": card_name,
                "price": price,
                "priority": round(score, 2),
                "reason": reason,
                "tier": tier,
                "can_afford": can_afford,
            }
        )

    ranked.sort(key=lambda item: item["priority"], reverse=True)
    return ranked


def _evaluate_shop_relics(shop_relics: list[dict], gold: int) -> list[dict]:
    ranked: list[dict] = []
    for raw_relic in shop_relics:
        if not isinstance(raw_relic, dict):
            continue
        relic_name = _extract_shop_item_name(raw_relic)
        if not relic_name:
            continue
        price = _safe_int(raw_relic.get("price"), 999)
        can_afford = price <= gold
        relic_info = get_relic_route_bias([raw_relic])
        bias_total = sum(float(value or 0.0) for value in dict(relic_info.get("node_bias", {})).values())
        notes = list(relic_info.get("notes", []) or [])
        score = 6.8 + bias_total - (price / 65.0)
        if not notes:
            score -= 0.8
        if not can_afford:
            score -= 6.0
        reason = notes[0] if notes else "本地遗物库暂无更细的商店购买评价，先按保守优先级处理。"
        if not can_afford:
            reason += " 当前金币不够。"
        ranked.append(
            {
                "kind": "relic",
                "label": relic_name,
                "price": price,
                "priority": round(score, 2),
                "reason": reason,
                "can_afford": can_afford,
            }
        )
    ranked.sort(key=lambda item: item["priority"], reverse=True)
    return ranked


def _evaluate_shop_potions(shop_potions: list[dict], gold: int, removal_price: int | None) -> list[dict]:
    ranked: list[dict] = []
    for raw_potion in shop_potions:
        if not isinstance(raw_potion, dict):
            continue
        potion_name = _extract_shop_item_name(raw_potion)
        if not potion_name:
            continue
        price = _safe_int(raw_potion.get("price"), 999)
        can_afford = price <= gold
        score = 4.8 - (price / 70.0)
        if removal_price is not None and gold >= removal_price and gold - price < removal_price:
            score -= 1.2
        if not can_afford:
            score -= 6.0
        reason = "药水偏向短线补强，只有在本次商店没有更高质量删牌或核心补件时才考虑。"
        if not can_afford:
            reason += " 当前金币不够。"
        ranked.append(
            {
                "kind": "potion",
                "label": potion_name,
                "price": price,
                "priority": round(score, 2),
                "reason": reason,
                "can_afford": can_afford,
            }
        )
    ranked.sort(key=lambda item: item["priority"], reverse=True)
    return ranked


def query_card_pick(available_cards, current_deck, current_floor=1, **kwargs):
    if not available_cards:
        return {"sys_msg": "未提供可选卡牌。"}

    result = recommend_card_pick(available_cards, current_deck, current_floor)
    if "error" in result:
        return {"sys_msg": result["error"]}

    snapshot = result.get("strategy_snapshot")
    all_options = list(result.get("all_options", []))
    best = all_options[0] if all_options else {}
    alternatives = all_options[1:3]
    matched_roles = list(best.get("matched_roles", [])) if isinstance(best, dict) else []

    lines: list[str] = []
    lines.extend(_render_strategy_snapshot(snapshot))
    if lines:
        lines.append("")

    lines.append("【选卡建议】")
    lines.append("决策来源：本地构筑规则")
    lines.append(f"推荐：{result.get('recommended', '未知')}")
    lines.append(f"置信度：{_format_confidence(result.get('confidence'))}")
    if result.get("top_gap") is not None:
        lines.append(f"领先分差：{float(result['top_gap']):.2f}")

    if result.get("skip_recommended"):
        lines.append("结论：这组三选都不算高质量补强，优先保持牌库精简。")
    else:
        lines.append(f"核心理由：{_brief_reason(result.get('reason'))}")
        role_text = format_role_labels(matched_roles)
        if role_text:
            lines.append("补强资源位：" + role_text)

    if alternatives:
        lines.append("")
        lines.append("【另外两张暂不优先】")
        for item in alternatives:
            lines.append(_render_pick_option_line(item))

    lines.append("")
    lines.append("【三选排序】")
    for item in all_options[:3]:
        lines.append(_render_pick_option_line(item, include_score=True))

    return {"sys_msg": "\n".join(lines)}


def query_card_remove(current_deck, gold=99, current_floor=1, **kwargs):
    if not current_deck:
        return {"sys_msg": "未提供当前牌组。"}

    result = recommend_card_remove(current_deck, gold, current_floor=current_floor)
    if "error" in result:
        return {"sys_msg": result["error"]}

    lines: list[str] = []
    lines.extend(_render_strategy_snapshot(result.get("strategy_snapshot")))
    if lines:
        lines.append("")

    lines.append("【删牌建议】")
    lines.append("决策来源：本地构筑规则")
    lines.append(f"推荐删除：{result.get('recommended', '未知')}")
    lines.append(f"置信度：{_format_confidence(result.get('confidence'))}")
    if result.get("top_gap") is not None:
        lines.append(f"领先分差：{float(result['top_gap']):.2f}")
    lines.append(f"当前金币：{gold}")

    for note in _build_remove_context_notes(result.get("strategy_snapshot"), current_deck, gold):
        lines.append(note)

    candidates = list(result.get("all_candidates", []))
    if candidates:
        lines.append(f"核心理由：{_brief_reason(candidates[0].get('reason'))}")
        lines.append("")
        lines.append("【删牌优先级】")
        for index, item in enumerate(candidates[:5], 1):
            card_name = str(item.get("card", "未知")).strip() or "未知"
            priority = float(item.get("priority", 0.0))
            lines.append(f"{index}. {card_name} | 优先级 {priority:.1f}")
            lines.append(f"   理由：{_brief_reason(item.get('reason'))}")

    return {"sys_msg": "\n".join(lines)}


def query_shop_analysis(shop_state=None, player_state=None, **kwargs):
    player_state = dict(player_state or {})
    shop_state = dict(shop_state or {})

    current_deck = list(player_state.get("deck", []) or [])
    if not current_deck:
        return {"sys_msg": "未提供当前牌组，暂时无法做构筑相关商店分析。"}

    gold = _safe_int(player_state.get("gold"), 0)
    current_floor = _safe_int(player_state.get("floor"), 1)
    snapshot = _build_strategy_snapshot_from_player_state(player_state)

    shop_cards = list(shop_state.get("cards", []) or [])
    shop_relics = list(shop_state.get("relics", []) or [])
    shop_potions = list(shop_state.get("potions", []) or [])
    removal = shop_state.get("card_removal", {}) if isinstance(shop_state.get("card_removal"), dict) else {}
    removal_price = _safe_int(removal.get("price"), 75) if removal else None
    removal_available = bool(removal.get("available")) if removal else False

    remove_result = recommend_card_remove(current_deck, gold=max(gold, removal_price or 0), current_floor=current_floor)
    remove_candidates = list(remove_result.get("all_candidates", []) or [])
    best_remove = remove_candidates[0] if remove_candidates else None

    action_candidates: list[dict] = []
    if best_remove and removal_available and removal_price is not None:
        remove_score = 8.5 + float(best_remove.get("priority", 0.0) or 0.0) * 0.45
        if len(current_deck) <= 18:
            remove_score += 0.8
        if removal_price > gold:
            remove_score -= 6.0
        action_candidates.append(
            {
                "kind": "remove",
                "label": f"删牌：{best_remove.get('card', '未知')}",
                "price": removal_price,
                "priority": round(remove_score, 2),
                "reason": _brief_reason(best_remove.get("reason")),
                "can_afford": removal_price <= gold,
            }
        )

    card_candidates = _evaluate_shop_cards(shop_cards, current_deck, current_floor, gold, removal_price if removal_available else None)
    relic_candidates = _evaluate_shop_relics(shop_relics, gold)
    potion_candidates = _evaluate_shop_potions(shop_potions, gold, removal_price if removal_available else None)
    action_candidates.extend(card_candidates[:2])
    action_candidates.extend(relic_candidates[:2])
    action_candidates.extend(potion_candidates[:1])
    action_candidates.sort(key=lambda item: item["priority"], reverse=True)

    lines: list[str] = []
    lines.extend(_render_strategy_snapshot(snapshot))
    if lines:
        lines.append("")

    lines.append("【商店分析】")
    lines.append(f"当前金币：{gold}")
    state_overview = _player_state_overview(player_state)
    if state_overview:
        lines.append(state_overview)
    if removal_available and removal_price is not None:
        lines.append(f"删牌服务：可用，价格 {removal_price} 金")
    elif removal_price is not None:
        lines.append(f"删牌服务：本次不可用，价格 {removal_price} 金")

    shop_notes = _build_shop_context_notes(
        snapshot,
        player_state,
        removal_available=removal_available,
        removal_price=removal_price,
        best_remove=best_remove,
    )
    if shop_notes:
        lines.append("本次商店侧重点：")
        for note in shop_notes:
            lines.append(f"- {note}")

    best_action = next((item for item in action_candidates if item.get("can_afford")), None)
    if not best_action:
        lines.append("推荐：先不消费。")
        lines.append("核心理由：当前金币或商店内容都不足以支持高质量补强，强买更容易错过后续更关键节点。")
    else:
        lines.append(f"推荐：{best_action.get('label', '未知')}")
        lines.append(f"优先级分：{float(best_action.get('priority', 0.0)):.1f}")
        lines.append(f"核心理由：{_brief_reason(best_action.get('reason'))}")

    if best_remove and removal_available:
        lines.append("")
        lines.append("【删牌位】")
        lines.append(f"首选删除：{best_remove.get('card', '未知')}")
        lines.append(f"理由：{_brief_reason(best_remove.get('reason'))}")

    if card_candidates:
        lines.append("")
        lines.append("【商店卡牌排序】")
        for item in card_candidates[:3]:
            lines.append(_render_shop_candidate_line(item))

    if relic_candidates:
        lines.append("")
        lines.append("【商店遗物排序】")
        for item in relic_candidates[:3]:
            lines.append(_render_shop_candidate_line(item))

    if potion_candidates:
        lines.append("")
        lines.append("【药水位】")
        for item in potion_candidates[:2]:
            lines.append(_render_shop_candidate_line(item))

    return {"sys_msg": "\n".join(lines)}


def query_route_planning(available_nodes=None, player_state=None, **kwargs):
    if not player_state:
        player_state = {"hp": 70, "max_hp": 80, "gold": 125, "floor": 8, "relics": [], "deck": []}

    lines: list[str] = []
    if available_nodes:
        route_result = recommend_route(available_nodes, player_state)
        recommended = route_result.get("recommended")
        all_options = route_result.get("all_options", [])
        route_plans = _select_route_plans(recommended, all_options)
        if route_plans:
            lines.append("【路线规划】")
            for index, (title, item) in enumerate(route_plans[:2]):
                if index:
                    lines.append("")
                lines.extend(_build_route_plan_lines(title, item))
            while lines and not str(lines[-1]).strip():
                lines.pop()
        direct_reply = _build_route_direct_reply(recommended, all_options)
        reply_lock = None
        if recommended:
            reply_lock = {
                "decision_kind": "route_planning",
                "recommended_label": str(recommended.get("display_label", recommended.get("type", "当前路线"))).strip(),
                "option_index": recommended.get("option_index"),
                "confidence": route_result.get("confidence"),
                "top_gap": route_result.get("top_gap"),
                "reason_summary": str(recommended.get("reason", "")).strip(),
                "continuation_summary": str(recommended.get("continuation_summary", "")).strip(),
                "milestone_summary": str(recommended.get("milestone_summary", "")).strip(),
            }
        reply = {
            "sys_msg": direct_reply or "\n".join(lines) or "路线分析已完成。",
            "direct_reply": direct_reply or "",
        }
        if reply_lock:
            reply["reply_lock"] = reply_lock
        if isinstance(route_result, dict):
            route_choice_source = [item for _, item in route_plans[:2] if isinstance(item, dict)] if route_plans else []
            if not route_choice_source:
                route_choice_source = [
                    item
                    for item in list(all_options or [])
                    if isinstance(item, dict)
                ][:2]
            reply["choices"] = [
                {
                    "label": item.get("display_label"),
                    "reason": item.get("reason"),
                }
                for item in route_choice_source
                if isinstance(item, dict)
            ]
            reply["local_result"] = {
                "recommended": recommended.get("display_label") if isinstance(recommended, dict) else "",
                "confidence": route_result.get("confidence"),
                "top_gap": route_result.get("top_gap"),
                "reason": recommended.get("reason") if isinstance(recommended, dict) else "",
                "choices": reply["choices"],
            }
            if route_plans:
                reply["local_result"]["choices"] = [
                    {"label": item.get("display_label"), "reason": item.get("reason")}
                    for _, item in route_plans[:2]
                    if isinstance(item, dict)
                ]
        return reply

    return {"sys_msg": "路线分析已完成。"}


def query_run_postmortem(player_state=None, **kwargs):
    player_state = dict(player_state or {})
    deck = list(player_state.get("deck", []) or [])
    if not deck:
        return {"sys_msg": "未提供当前牌组，暂时无法做失败复盘。"}

    snapshot = _build_strategy_snapshot_from_player_state(player_state)
    if not snapshot:
        return {"sys_msg": "当前牌组信息不足，暂时无法做失败复盘。"}

    deck_names = [canonicalize_card_name(name) or str(name).strip() for name in deck if str(name).strip()]
    deck_size = len(deck_names)
    basics = sum(1 for name in deck_names if name in {"打击", "防御"})
    role_density = _count_role_density(deck_names)
    draw_density = int(role_density.get("draw", 0) + role_density.get("consistency", 0))
    energy_density = int(role_density.get("energy", 0))
    block_density = int(role_density.get("premium_block", 0) + role_density.get("block_scaling", 0))
    matched_core = [str(item).strip() for item in list(snapshot.get("matched_core_cards", []) or []) if str(item).strip()]
    matched_support = [str(item).strip() for item in list(snapshot.get("matched_support_cards", []) or []) if str(item).strip()]
    missing_support = _summarize_missing_support(snapshot, deck_names)
    off_axis_cards = _summarize_off_axis_cards(deck_names, snapshot)

    problems: list[str] = []
    if draw_density <= 2:
        problems.append("启动和过牌密度偏低，关键牌更容易摸不到。")
    if energy_density == 0 and snapshot.get("primary_archetype_key") in {"defense_loop", "strength", "self_harm", "big_burn_exhaust"}:
        problems.append("主轴已经开始要费用或节奏，但牌组里几乎没有真正的加费支撑。")
    if basics >= 6 or (deck_size >= 16 and basics / max(deck_size, 1) >= 0.35):
        problems.append("基础打防占比仍然偏高，牌库没有压到足够薄。")
    if len(matched_core) <= 1 and len(matched_support) <= 2:
        problems.append("主轴识别得到的关键件太少，方向有了，但成型度还不够。")
    if len(off_axis_cards) >= 3:
        problems.append("牌组里有一批离主轴较远的牌，在拖慢抽牌质量和回合质量。")
    if block_density == 0 and snapshot.get("primary_archetype_key") in {"block", "defense_loop", "pain_core"}:
        problems.append("这条轴本来很依赖高质量防守，但当前防守支撑没有真正到位。")

    if not problems:
        problems.append("大方向不算错，更像是成型速度慢于当前承受的战斗压力。")

    next_steps: list[str] = []
    if basics:
        next_steps.append("优先删基础打击，其次再看多余防御，先把牌组压薄。")
    if draw_density <= 2:
        next_steps.append("下一把继续优先补过牌和稳定性，不要先抢慢速终端。")
    if energy_density == 0 and snapshot.get("primary_archetype_key") in {"defense_loop", "strength", "self_harm", "big_burn_exhaust"}:
        next_steps.append("把加费件视作刚需位，至少先补到能支撑主轴启动。")
    if missing_support:
        next_steps.append("主轴支撑缺口优先补：" + "、".join(missing_support[:3]) + "。")
    if off_axis_cards:
        next_steps.append("后续拿牌更严格，少拿与主轴无关的中等强度单卡。")
    if not next_steps:
        next_steps.append("继续沿当前主轴收束，优先修启动、删牌和关键升级。")

    primary_key = str(snapshot.get("primary_archetype_key", "")).strip()
    archetype_guide = ARCHETYPE_PLAYBOOK.get(primary_key, {})

    lines: list[str] = []
    lines.extend(_render_strategy_snapshot(snapshot))
    if lines:
        lines.append("")

    lines.append("【失败复盘】")
    context_note = _build_postmortem_context_note(snapshot, player_state)
    if context_note:
        lines.append(context_note)
    lines.append(
        "牌组概览："
        f"共 {deck_size} 张 | 基础牌 {basics} | 过牌/稳定性 {draw_density} | 能量支撑 {energy_density} | 高质量防守 {block_density}"
    )
    lines.append("结论：" + problems[0])

    lines.append("")
    lines.append("【和主轴的匹配情况】")
    lines.append("已到位：" + ("、".join(matched_core[:3] + matched_support[:2]) if (matched_core or matched_support) else "暂时还没有形成稳定核心包。"))
    if missing_support:
        lines.append("缺的支撑：" + "、".join(missing_support[:4]))
    if off_axis_cards:
        lines.append("离题拖速牌：" + "、".join(off_axis_cards[:5]))
    weak_points = [str(item).strip() for item in list(archetype_guide.get("weak_points", []) or []) if str(item).strip()]
    if weak_points:
        lines.append("这条轴的天然短板：" + "；".join(weak_points[:2]))

    lines.append("")
    lines.append("【最可能输的原因】")
    for index, item in enumerate(problems[:3], 1):
        lines.append(f"{index}. {item}")

    lines.append("")
    lines.append("【下把修正优先级】")
    for item in next_steps[:4]:
        lines.append(f"- {item}")

    return {"sys_msg": "\n".join(lines)}


def query_event_decision(event_name, player_state=None, **kwargs):
    if not player_state:
        player_state = {"hp": 70, "max_hp": 80, "gold": 125, "floor": 8}

    priority_data = get_event_priority(event_name, player_state)
    if not priority_data:
        return {"sys_msg": f"未找到事件【{event_name}】的决策数据。"}

    best = priority_data.get("recommended")
    all_options = priority_data.get("all_options", [])
    lines: list[str] = []
    lines.extend(_render_strategy_snapshot(priority_data.get("strategy_snapshot") or _build_strategy_snapshot_from_player_state(player_state)))
    if lines:
        lines.append("")

    lines.extend([f"【事件决策】{event_name}", "决策来源：本地事件规则 + 主轴修正"])

    if best:
        lines.append(f"推荐：{best['text']}")
        lines.append(f"优先级：{best['priority']}/10")
        lines.append(f"核心理由：{best['reason']}")

    if all_options:
        lines.extend(["", "【所有选项】"])
        for index, item in enumerate(all_options, 1):
            lines.append(f"{index}. {item['text']} | 优先级 {item['priority']}/10")
            lines.append(f"   理由：{item['reason']}")

    return {"sys_msg": "\n".join(lines)}


def query_monster_guide(monster_names, player_state=None, **kwargs):
    return {"sys_msg": query_monster_strategy(monster_names, player_state=player_state)}
