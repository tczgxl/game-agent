# event_priority.py - 事件决策优先级系统

from __future__ import annotations

from typing import Any

from .strategy_playbook import build_strategy_snapshot

"""
事件决策系统：
- 每个事件有多个选项
- 每个选项有优先级评分（基于当前状态动态计算）
- AI 根据评分推荐最优选项
"""

EVENT_PRIORITY = {
    # ==================== 常见事件 ====================
    "祝福神殿": {
        "options": [
            {
                "text": "获得一个随机遗物",
                "priority_func": lambda state: 7,  # 固定高优先级
                "reason": "遗物永久收益，性价比高"
            },
            {
                "text": "将一张牌升级",
                "priority_func": lambda state: 8 if state.get("floor", 1) <= 10 else 6,
                "reason": "前期升级核心牌收益高，后期遗物更重要"
            },
            {
                "text": "最大生命值+7",
                "priority_func": lambda state: 9 if state.get("hp", 50) / state.get("max_hp", 80) < 0.5 else 4,
                "reason": "血量<50%时优先，否则收益低"
            }
        ]
    },

    "神秘商人": {
        "options": [
            {
                "text": "花费金币购买一张稀有牌",
                "priority_func": lambda state: 7 if state.get("gold", 0) >= 150 else 2,
                "reason": "金币充裕时考虑，稀有牌强度高"
            },
            {
                "text": "花费HP购买遗物",
                "priority_func": lambda state: 8 if state.get("hp", 50) / state.get("max_hp", 80) > 0.7 else 1,
                "reason": "血量>70%时可以用HP换遗物，否则风险高"
            },
            {
                "text": "离开",
                "priority_func": lambda state: 5,  # 保底选项
                "reason": "保守选择，无风险"
            }
        ]
    },

    "变牌师": {
        "options": [
            {
                "text": "变换一张牌",
                "priority_func": lambda state: 10,  # 最高优先级
                "reason": "塔二变牌收益极高，优先变基础牌（打击/防御）"
            },
            {
                "text": "离开",
                "priority_func": lambda state: 2,
                "reason": "除非牌组已完美，否则不推荐"
            }
        ]
    },

    "删牌师": {
        "options": [
            {
                "text": "删除一张牌",
                "priority_func": lambda state: 9,  # 高优先级
                "reason": "删除基础牌（打击/防御）提升牌组质量"
            },
            {
                "text": "离开",
                "priority_func": lambda state: 3,
                "reason": "除非牌组已精简，否则不推荐"
            }
        ]
    },

    "黄金神殿": {
        "options": [
            {
                "text": "失去所有金币，获得一个稀有遗物",
                "priority_func": lambda state: 8 if state.get("gold", 0) < 200 else 5,
                "reason": "金币少时划算，金币多时亏"
            },
            {
                "text": "离开",
                "priority_func": lambda state: 5,
                "reason": "保守选择"
            }
        ]
    },

    "吸血鬼": {
        "options": [
            {
                "text": "失去5点最大HP，移除所有打击",
                "priority_func": lambda state: 10 if state.get("floor", 1) <= 15 else 7,
                "reason": "前期神选项，直接删除5张打击，牌组质量飞升"
            },
            {
                "text": "拒绝",
                "priority_func": lambda state: 2,
                "reason": "除非血量极低，否则不推荐拒绝"
            }
        ]
    },

    "面具商人": {
        "options": [
            {
                "text": "失去最大HP，获得红色面具（+1能量）",
                "priority_func": lambda state: 10 if state.get("max_hp", 80) > 60 else 5,
                "reason": "+1能量是质变，血量充足时必选"
            },
            {
                "text": "拒绝",
                "priority_func": lambda state: 3,
                "reason": "除非血量极低，否则不推荐拒绝"
            }
        ]
    },

    # ==================== 默认事件 ====================
    "DEFAULT": {
        "options": [
            {
                "text": "未知选项",
                "priority_func": lambda state: 5,
                "reason": "暂无数据，根据截图判断"
            }
        ]
    }
}


def _build_strategy_snapshot_from_state(player_state: Any) -> dict[str, Any] | None:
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


def _top_items(values: list[Any], limit: int = 2) -> str:
    items = [str(item).strip() for item in values if str(item).strip()]
    return "、".join(items[:limit])


def _strategy_reason_for_option(
    event_name: str,
    option_text: str,
    player_state: dict[str, Any],
    snapshot: dict[str, Any] | None,
) -> tuple[float, str]:
    if not isinstance(snapshot, dict):
        return 0.0, ""

    hp = int(player_state.get("hp", 80) or 80)
    max_hp = int(player_state.get("max_hp", 80) or 80)
    hp_ratio = hp / max_hp if max_hp else 1.0
    gold = int(player_state.get("gold", 0) or 0)

    primary_label = str(snapshot.get("primary_archetype", "当前主轴")).strip() or "当前主轴"
    primary_key = str(snapshot.get("primary_archetype_key", "midrange"))
    phase_label = str(snapshot.get("phase_label", "当前阶段")).strip() or "当前阶段"
    goals = list(snapshot.get("goals", []) or [])
    current_plan = str(snapshot.get("current_plan", "")).strip()
    upgrade_targets = _top_items(list(snapshot.get("upgrade_targets", []) or []))
    remove_targets = _top_items(list(snapshot.get("remove_targets", []) or []))
    route_priority = [str(item).strip() for item in list(snapshot.get("route_priority", []) or []) if str(item).strip()]
    delta = 0.0
    reasons: list[str] = []

    if "升级" in option_text:
        if primary_key in {"pain_core", "defense_loop", "big_burn_exhaust", "vulnerable_engine"}:
            delta += 0.8
        elif primary_key == "self_harm":
            delta += 0.4
        if upgrade_targets:
            reasons.append(f"当前【{primary_label}】很吃关键升级，优先位通常就是{upgrade_targets}。")
        elif current_plan:
            reasons.append(f"当前【{primary_label}】更想把关键启动件尽快升级，好把计划落地：{current_plan}")
        if int(player_state.get("floor", 1) or 1) <= 5:
            delta -= 0.9
            reasons.append("开局纯升级事件默认要降权，除非升级目标和当前路线特别契合。")

    if any(keyword in option_text for keyword in ("删除", "移除所有打击", "变换")):
        if primary_key in {"pain_core", "defense_loop", "big_burn_exhaust"}:
            delta += 1.0
        elif primary_key in {"vulnerable_engine", "self_harm"}:
            delta += 0.6
        if remove_targets:
            reasons.append(f"当前【{primary_label}】很重视牌库精简，删改位本来就优先指向{remove_targets}。")
        elif goals:
            reasons.append(f"这和当前要务一致：{goals[0]}。")

    if "遗物" in option_text:
        if hp_ratio >= 0.6 and phase_label != "后期收束":
            delta += 0.4
        reasons.append(f"遗物属于永久补强，只要容错够，通常都能被【{primary_label}】稳定兑现。")

    if any(keyword in option_text for keyword in ("失去", "花费HP", "最大HP")):
        if hp_ratio < 0.45:
            delta -= 2.0
            reasons.append("你当前血线已经偏低，这类扣血交换很容易直接吃掉路线容错。")
        elif primary_key == "self_harm" and hp_ratio > 0.7:
            delta += 0.5
            reasons.append(f"【{primary_label}】本来就能把血量换成回合质量，只要不是进危险线，适度卖血是能接受的。")
        elif primary_key in {"pain_core", "defense_loop", "big_burn_exhaust"}:
            reasons.append(f"这套牌更怕启动回合被压穿，所以扣血收益必须明显高于损失才值得接。")

    if "金币" in option_text:
        if "失去所有金币" in option_text:
            if gold >= 160 or "商店" in route_priority[:2]:
                delta -= 1.0
                reasons.append("你现在金币不少，且当前路线并不排斥商店，直接清空金币会损失后续补强弹性。")
            else:
                reasons.append("如果近期不急着靠商店补件，这笔金币可以拿去直接换永久战力。")
        elif "购买" in option_text and gold >= 150:
            delta += 0.4
            reasons.append("当前金币够用，这个阶段把金币直接换成战力是合理的。")
        elif "购买" in option_text and gold < 120:
            delta -= 0.4
            reasons.append("你现在金币并不宽裕，这类购买要确认它真的是当前主轴缺的那一类补强。")

    if option_text in {"离开", "拒绝"}:
        if hp_ratio < 0.45:
            delta += 0.9
            reasons.append("当前更重要的是保住容错，保守跳过并不亏。")
        elif goals:
            reasons.append(f"如果这个事件给不到当前主轴真正缺的东西，离开也符合当前节奏：{goals[0]}。")

    if event_name == "祝福神殿" and "最大生命值" in option_text and hp_ratio < 0.5:
        reasons.append(f"你当前血线偏紧，补最大生命也能顺手把【{primary_label}】后面的容错垫高。")
    elif event_name == "神秘商人" and "购买一张稀有牌" in option_text and current_plan:
        reasons.append(f"稀有牌不是越贵越该买，重点是它能不能接上当前计划：{current_plan}")
    elif event_name == "吸血鬼" and "移除所有打击" in option_text:
        reasons.append(f"一口气精简多张低质量攻击，对【{primary_label}】这类强调回合质量的牌组尤其赚。")
    elif event_name == "面具商人" and "红色面具" in option_text:
        reasons.append(f"额外能量能直接改善【{primary_label}】的启动与爆发空间，尤其适合需要连段的回合。")

    return delta, " ".join(dict.fromkeys(reason for reason in reasons if reason))


def get_event_priority(event_name, player_state):
    """
    获取事件选项优先级

    Args:
        event_name: 事件名称
        player_state: 玩家状态 {"hp": 70, "max_hp": 80, "gold": 125, "floor": 8, ...}

    Returns:
        排序后的选项列表（按优先级从高到低）
    """
    player_state = dict(player_state or {})
    event = EVENT_PRIORITY.get(event_name, EVENT_PRIORITY["DEFAULT"])
    snapshot = _build_strategy_snapshot_from_state(player_state)

    # 计算每个选项的优先级
    scored_options = []
    for option in event["options"]:
        base_priority = float(option["priority_func"](player_state))
        delta, strategy_reason = _strategy_reason_for_option(event_name, option["text"], player_state, snapshot)
        priority = max(0.0, min(10.0, base_priority + delta))
        reason = str(option["reason"]).strip()
        if strategy_reason:
            reason = f"{reason} {strategy_reason}".strip()
        scored_options.append({
            "text": option["text"],
            "priority": round(priority, 1),
            "reason": reason,
            "base_priority": round(base_priority, 1),
            "strategy_reason": strategy_reason,
        })

    # 按优先级排序
    scored_options.sort(key=lambda x: x["priority"], reverse=True)

    return {
        "event": event_name,
        "recommended": scored_options[0],
        "all_options": scored_options,
        "strategy_snapshot": snapshot,
    }


def evaluate_event_risk(event_name, option_text, player_state):
    """
    评估事件选项风险

    Args:
        event_name: 事件名称
        option_text: 选项文字
        player_state: 玩家状态

    Returns:
        风险评估结果
    """
    hp_ratio = player_state.get("hp", 50) / player_state.get("max_hp", 80)

    # 风险关键词
    high_risk_keywords = ["失去", "损失", "扣除", "HP", "生命值", "最大生命"]
    medium_risk_keywords = ["花费", "金币", "随机"]

    risk_level = "low"
    warnings = []

    # 检测风险关键词
    for keyword in high_risk_keywords:
        if keyword in option_text:
            risk_level = "high"
            if hp_ratio < 0.3:
                warnings.append("⚠️ 血量危急（<30%），禁止选择扣血选项！")
            elif hp_ratio < 0.5:
                warnings.append("⚠️ 血量偏低（<50%），谨慎选择扣血选项")
            break

    for keyword in medium_risk_keywords:
        if keyword in option_text and risk_level == "low":
            risk_level = "medium"

    return {
        "risk_level": risk_level,
        "warnings": warnings,
        "safe_to_choose": len(warnings) == 0 or risk_level == "low"
    }
