# combo_synergy.py - 套组协同评分系统
# 基于【晓夫九】战士A10连胜攻略

"""
套组协同系统：
- 小配合套组：2-3张牌的简单配合（如：放血+浴火）
- 大成配合套组：完整的终局体系（如：祭品+天才+燃烧契约+剑柄打击）
- 动态评分：根据当前牌组已有的牌，计算新牌的协同价值
"""

from .strategy_playbook import canonicalize_card_name

# ==================== 小配合套组 ====================
SMALL_COMBOS = {
    "放血组合": {
        "core_cards": ["放血"],
        "synergy_cards": ["浴火", "怨恨", "突破", "绯红披风", "全身撞击", "撕裂"],
        "description": "二代最强组合，扣血触发效果",
        "power_level": 10,
        "reason": "放血是白卡易获得，配合牌数值都很高，前中后期都强"
    },

    "消耗组合": {
        "core_cards": ["燃烧契约", "天才", "恶魔之焰"],
        "synergy_cards": ["无惧疼痛", "灰烬打击", "痛殴", "重振精神"],
        "description": "消耗其他牌精简卡组，最终形成无限循环",
        "power_level": 10,
        "reason": "战士核心运转体系，燃烧契约=过牌+消耗，天才=抽9张"
    },

    "过牌组合": {
        "core_cards": ["战斗专注", "剑柄打击"],
        "synergy_cards": ["武装", "恶魔之焰", "头槌", "狂怒", "愤怒"],
        "description": "提升手牌循环速度",
        "power_level": 8,
        "reason": "战士过牌能力差，必须依赖过牌牌才能运转"
    },

    "全身撞击组合": {
        "core_cards": ["全身撞击"],
        "synergy_cards": ["坚定不移", "武装", "铁壁", "耸肩", "狂怒"],
        "description": "防御转输出，防沙流终端",
        "power_level": 8,
        "reason": "二代战士偏防沙，全身撞击越精简越厉害"
    },

    "易伤组合": {
        "core_cards": ["闪电霹雳", "挑衅"],
        "synergy_cards": ["凶恶", "凌虐"],
        "description": "易伤覆盖提升输出",
        "power_level": 6,
        "reason": "二代易伤牌少，闪电霹雳兼具AOE，但整体不如其他组合"
    },

    "力量组合": {
        "core_cards": ["燃烧"],
        "synergy_cards": ["零费牌（狂怒、愤怒）", "怨恨", "剑柄打击"],
        "description": "力量流，中期数值",
        "power_level": 6,
        "reason": "力量来源只剩燃烧，配合零费牌中期可用"
    },

    "金桃组合": {
        "core_cards": ["金桃"],
        "synergy_cards": ["上勾拳", "痛击", "凌虐", "无情猛攻", "完美打击"],
        "description": "释放两费牌数值，本质是加费牌",
        "power_level": 7,
        "reason": "可以解锁很多两费牌，配合过牌能力提升时越来越强"
    },

    "放血循环启动组": {
        "core_cards": ["放血"],
        "synergy_cards": ["剑柄打击", "战斗专注", "破灭", "跃跃欲试", "被遗忘的仪式"],
        "description": "产费加过牌的循环启动框架",
        "power_level": 9,
        "reason": "放血只有在产费、过牌和精简能力同时在线时，才会变成真正的循环引擎",
        "value_type": "运转启动",
        "works_when": "牌组已经过一定精简，且放血产出的费用有牌可出。",
        "fails_when": "缺乏过牌链，或打出放血后手牌质量不足。",
        "priority_hint": "优先把过牌和精简能力补齐，再让产费真正兑现。",
        "teaching_point": "这套不是有放血就算成型，而是产费、过牌、精简三件事必须同时在线。",
    },

    "巨象减伤组": {
        "core_cards": ["巨象"],
        "synergy_cards": ["闪电霹雳", "挑衅", "上勾拳", "凶恶"],
        "description": "易伤覆盖换取稳定减伤",
        "power_level": 7,
        "reason": "巨象本身不够稳定，必须靠低费易伤覆盖把减伤效果常态化",
        "value_type": "防御",
        "works_when": "已有低费且稳定的挂易伤手段，能让巨象持续触发减伤。",
        "fails_when": "只有巨象，没有可靠易伤源，或易伤费用过高导致启动过慢。",
        "priority_hint": "先补低费稳定易伤，再考虑继续投资条件防御。",
        "teaching_point": "巨象不是万能防牌，只有覆盖率够稳时才是真正的抗压核心。",
    },

    "地狱狂徒启动组": {
        "core_cards": ["地狱狂徒"],
        "synergy_cards": ["剑柄打击", "打击", "痛击"],
        "description": "依赖攻击密度的前中期辅费组",
        "power_level": 6,
        "reason": "地狱狂徒更像前中期启动件，只有攻击牌密度够高时才不会变成纯卡手",
        "value_type": "爆发加费与过牌",
        "works_when": "前期攻击牌密度还够，能把它转成补费与节奏收益。",
        "fails_when": "攻击牌过少、牌组已偏防守化，或它本身太卡手。",
        "priority_hint": "优先补带过牌的攻击牌，而不是单纯继续堆更多重牌。",
        "teaching_point": "地狱狂徒本质上是启动件，不是单拿就强的独立核心。",
    },

    "痛殴回捞组": {
        "core_cards": ["痛殴"],
        "synergy_cards": ["头槌", "好勇斗狠", "重振精神", "杂耍", "坚定不移"],
        "description": "单核终端的回捞与养成框架",
        "power_level": 8,
        "reason": "痛殴只有在能反复回收、压缩并稳定再打时，才会真正成长成可依赖的终端",
        "value_type": "单核养成",
        "works_when": "牌组已经有回捞或压缩件，能让痛殴反复出手并持续成长。",
        "fails_when": "只有痛殴本体，没有回收、过牌或防线支撑时，它很容易只是笨重单卡。",
        "priority_hint": "先补能回捞和维持回合质量的组件，再把痛殴当作真正主轴来养。",
        "teaching_point": "痛殴强在单核反复兑现，不是拿到一张之后自然就会越打越强。",
    },

    "凶恶覆盖组": {
        "core_cards": ["凶恶"],
        "synergy_cards": ["闪电霹雳", "挑衅", "上勾拳", "Shockwave", "Uppercut", "巨象", "金桃"],
        "description": "靠稳定易伤覆盖兑现凶恶收益",
        "power_level": 7,
        "reason": "凶恶必须建立在低费稳定易伤之上，易伤越稳，它越像主轴运转件而不是未来投资牌",
        "value_type": "易伤运转",
        "works_when": "已有低费易伤和节奏支撑，能让凶恶持续把覆盖率转成回合质量。",
        "fails_when": "只有零散高费易伤，或根本没有稳定挂易伤手段时，凶恶会显得又慢又卡。",
        "priority_hint": "先补低费稳定易伤，再考虑继续投资凶恶或其他收益端。",
        "teaching_point": "凶恶这条线的核心不是抽得多，而是每回合都能先把易伤稳定挂上去。",
    },

    "战鼓头槌保护组": {
        "core_cards": ["战鼓", "恶魔之焰"],
        "synergy_cards": ["头槌"],
        "description": "大烧体系的关键牌回收保护",
        "power_level": 8,
        "reason": "只要牌组在用大烧精简，就需要头槌这类工具把关键终端捞回来",
        "value_type": "精简防鬼抽",
        "works_when": "牌组里有需要保护的单核终端，且你准备靠大烧快速精简。",
        "fails_when": "没有回收工具时，大烧很容易把胜利条件一起烧掉。",
        "priority_hint": "一旦决定用大烧精简，就要同步补回收或检索，不然上限反而不稳。",
        "teaching_point": "大烧不是只看烧得快，更关键的是烧完以后关键牌还能回来。",
    },
}


# ==================== 大成配合套组（终局体系）====================
ENDGAME_ARCHETYPES = {
    "无限循环（放血启动）": {
        "required_cards": {
            "加费": ["放血"],
            "过牌": ["剑柄打击", "战斗专注"],
            "消耗": ["燃烧契约", "天才"],
        },
        "optional_cards": {
            "启动": ["祭品", "黑暗之拥"],
            "终端输出": ["灰烬打击", "怨恨"],
            "终端防御": ["狂怒", "耸肩"],
        },
        "description": "最常见的无限循环体系，依赖放血加费",
        "power_level": 10,
        "win_condition": "启动后消耗所有杂牌，剩余核心牌无限循环",
        "example": "祭品→天才抽9张→燃烧契约消耗杂牌→剑柄打击过牌→放血加费→无限循环"
    },

    "无限循环（被遗忘的仪式启动）": {
        "required_cards": {
            "加费": ["被遗忘的仪式", "跃跃欲试"],
            "过牌": ["剑柄打击"],
            "消耗": ["燃烧契约"],
        },
        "optional_cards": {
            "启动": ["祭品", "天才"],
        },
        "description": "最终形态无限循环，不依赖放血",
        "power_level": 10,
        "win_condition": "最后只剩4张牌：被遗忘的仪式+跃跃欲试+剑柄打击+燃烧契约=无敌无限",
        "example": "启动后消耗所有牌，剩余4张核心牌，直接秒杀三层所有Boss"
    },

    "防沙流（全身撞击终端）": {
        "required_cards": {
            "防御": ["坚定不移", "武装", "铁壁"],
            "终端": ["全身撞击"],
            "运转": ["剑柄打击", "燃烧契约"],
        },
        "optional_cards": {
            "加费": ["放血", "祭品"],
            "启动": ["天才", "黑暗之拥"],
        },
        "description": "防御转输出，越精简越强",
        "power_level": 9,
        "win_condition": "堆叠大量格挡，全身撞击转化为输出",
        "example": "坚定不移翻倍格挡→武装+铁壁叠防御→全身撞击输出"
    },

    "消耗流（无惧疼痛防御）": {
        "required_cards": {
            "消耗": ["燃烧契约", "天才", "恶魔之焰"],
            "防御": ["无惧疼痛"],
            "运转": ["剑柄打击"],
        },
        "optional_cards": {
            "加费": ["放血", "祭品"],
            "启动": ["凶恶"],
        },
        "description": "消耗牌提供防御，辅助启动",
        "power_level": 8,
        "win_condition": "每消耗1张牌+3格挡，启动过程也能防御",
        "example": "无惧疼痛→天才消耗9张牌→获得27格挡"
    },
}


# ==================== 核心牌评级（基于攻略）====================
CORE_CARD_TIERS = {
    "T0_必抓": [
        "祭品",      # 三费环境=重开回合，封神卡
        "天才",      # 抽9张，消耗流启动器
        "燃烧契约",  # 过牌+消耗，唯一兼具两属性
        "黑暗之拥",  # 依然强大，但难获得
        "剑柄打击",  # 过牌+终端，白卡无理由跳过
    ],

    "T1_优先": [
        "放血",      # 中后期运转核心，白卡易获得
        "战斗专注",  # 前中期最强，后期可能卡祭品
        "好勇斗狠",  # 数值强+补手牌+免费升级
        "坚定不移",  # 翻倍格挡，最强防御牌
        "武装",      # 战士最强白卡，前后期都强
    ],

    "T2_可抓": [
        "凶恶",      # 需要易伤牌配合
        "劫掠",      # 低配剑柄打击
        "腐化",      # 强大但碰到频率低
        "被遗忘的仪式",  # 中后期加费
        "薪火之源",  # 稳定两费，启动成本高
        "金桃",      # 前期释放数值，后期价值降低
    ],

    "不推荐": [
        "连环拳",    # 没有四费，完全废牌
        "青蟹",      # NO SL完全垃圾
        "地狱之刃",  # 与防沙思路格格不入
        "与我一战",  # 数值低+负面大
        "禁",        # 数值低+负面大
        "预备打击",  # 数值太低
    ],
}


def _count_card(deck: list[str], target: str) -> int:
    canonical_target = canonicalize_card_name(target)
    if not canonical_target:
        return 0
    return sum(1 for card in deck if card == canonical_target)


def _count_any(deck: list[str], targets: list[str]) -> int:
    canonical_targets = {canonicalize_card_name(card) for card in list(targets or [])}
    canonical_targets.discard("")
    if not canonical_targets:
        return 0
    return sum(1 for card in deck if card in canonical_targets)


def _attack_density(deck: list[str]) -> int:
    attack_like = {
        "打击",
        "痛击",
        "剑柄打击",
        "头槌",
        "愤怒",
        "狂怒",
        "上勾拳",
        "无情猛攻",
        "完美打击",
        "旋风斩",
        "浴火",
        "突破",
        "恶魔之焰",
        "灰烬打击",
    }
    return _count_any(deck, list(attack_like))


def _build_small_combo_reason(
    combo_name: str,
    combo_data: dict,
    normalized_new_card: str,
    normalized_deck: list[str],
    *,
    is_core: bool,
    is_synergy: bool,
) -> str:
    owned_core = [
        card for card in [canonicalize_card_name(card) for card in combo_data.get("core_cards", [])] if card in normalized_deck
    ]
    owned_synergy = [
        card for card in [canonicalize_card_name(card) for card in combo_data.get("synergy_cards", [])] if card in normalized_deck
    ]
    value_type = str(combo_data.get("value_type", "")).strip()
    teaching_point = str(combo_data.get("teaching_point", "")).strip()
    priority_hint = str(combo_data.get("priority_hint", "")).strip()
    works_when = str(combo_data.get("works_when", "")).strip()
    fails_when = str(combo_data.get("fails_when", "")).strip()

    if combo_name == "放血循环启动组":
        draw_count = _count_any(normalized_deck + [normalized_new_card], ["剑柄打击", "战斗专注"])
        fee_count = _count_any(normalized_deck + [normalized_new_card], ["放血", "破灭", "跃跃欲试", "被遗忘的仪式"])
        if is_synergy and owned_core:
            if normalized_new_card in {canonicalize_card_name("剑柄打击"), canonicalize_card_name("战斗专注")}:
                return f"已有放血，这张是在补过牌链，能把【{combo_name}】从单纯产费往可运转方向推进。"
            return f"已有放血，这张是在补精简或辅费支撑，能让【{combo_name}】更容易把产费兑现成回合质量。"
        if is_core and owned_synergy:
            return f"牌组已经有{'、'.join(owned_synergy[:2])}这类过牌/辅费件，补上放血后更接近真正的循环启动框架。"
        if draw_count <= 0:
            return "这套循环最怕只有产费没有过牌，当前应优先补能把费用转成运转的过牌件。"
        if fee_count <= 1 and priority_hint:
            return priority_hint

    if combo_name == "巨象减伤组":
        vulnerable_sources = _count_any(normalized_deck + [normalized_new_card], ["闪电霹雳", "挑衅", "上勾拳", "凶恶"])
        if is_synergy and owned_core:
            return f"已有巨象，这张能补稳定易伤覆盖，让条件防御更容易常态化。"
        if is_core and owned_synergy:
            return f"牌组已经有{'、'.join(owned_synergy[:2])}这类易伤源，巨象进来后更容易从条件牌变成稳定抗压点。"
        if vulnerable_sources <= 1 and fails_when:
            return fails_when

    if combo_name == "地狱狂徒启动组":
        attack_count = _attack_density(normalized_deck + [normalized_new_card])
        if is_synergy and owned_core:
            return f"已有地狱狂徒，这张能补攻击密度或过牌，让它更容易兑现成前中期补费节奏。"
        if is_core and owned_synergy:
            return f"牌组已经有{'、'.join(owned_synergy[:2])}这类攻击组件，地狱狂徒更容易从卡手牌变成启动件。"
        if attack_count < 7 and fails_when:
            return fails_when

    if combo_name == "痛殴回捞组":
        recycle_count = _count_any(normalized_deck + [normalized_new_card], ["头槌", "好勇斗狠", "重振精神", "杂耍"])
        if is_synergy and owned_core:
            if normalized_new_card == canonicalize_card_name("头槌"):
                return "已有痛殴，头槌能直接把单核终端捞回，最能稳定兑现成长收益。"
            return f"已有痛殴，这张是在补回捞、压缩或防线支撑，让【{combo_name}】更像能长期赢牌的主轴。"
        if is_core and owned_synergy:
            return f"牌组已经有{'、'.join(owned_synergy[:2])}这类回捞/压缩件，痛殴进来后更容易被养成真正的单核终端。"
        if recycle_count <= 1 and fails_when:
            return fails_when

    if combo_name == "凶恶覆盖组":
        vulnerable_sources = _count_any(normalized_deck + [normalized_new_card], ["闪电霹雳", "挑衅", "上勾拳", "Shockwave", "Uppercut"])
        if is_synergy and owned_core:
            if normalized_new_card in {
                canonicalize_card_name("闪电霹雳"),
                canonicalize_card_name("挑衅"),
                canonicalize_card_name("上勾拳"),
                canonicalize_card_name("Shockwave"),
                canonicalize_card_name("Uppercut"),
            }:
                return "已有凶恶，这张是在补低费稳定易伤覆盖，能把条件收益更稳定地兑现成回合质量。"
            return f"已有凶恶，这张能补收益兑现或节奏支撑，让【{combo_name}】更像完整主轴。"
        if is_core and owned_synergy:
            return f"牌组已经有{'、'.join(owned_synergy[:2])}这类易伤覆盖，凶恶进来后更容易从未来投资牌变成稳定收益件。"
        if vulnerable_sources <= 1 and fails_when:
            return fails_when

    if combo_name == "战鼓头槌保护组":
        finishers = _count_any(normalized_deck, ["痛殴", "灰烬打击", "全身撞击", "恶魔之焰"])
        if is_synergy and owned_core:
            return "已有大烧精简件，这张能补关键回收，明显降低把终端一起烧掉的风险。"
        if is_core and owned_synergy:
            return f"牌组已经有{'、'.join(owned_synergy[:2])}这类回收工具，加入大烧件后更像受控精简，而不是赌命乱烧。"
        if finishers > 0 and fails_when:
            return fails_when

    if is_synergy and owned_core:
        lead = f"已有{'、'.join(owned_core[:2])}，这张能推进【{combo_name}】这条{value_type or '组合'}。"
    elif is_core and owned_synergy:
        lead = f"牌组已经有{'、'.join(owned_synergy[:2])}，补上核心后更接近【{combo_name}】。"
    else:
        lead = str(combo_data.get("reason", "")).strip()

    extras = [item for item in (priority_hint, teaching_point, works_when) if item]
    if extras:
        return lead + " " + extras[0]
    return lead


def _build_archetype_reason(archetype_name: str, category: str, progress: dict, progress_ratio: float) -> str:
    current = int(progress.get("current", 0) or 0)
    total = int(progress.get("total", 0) or 0)
    if category:
        return f"它在【{archetype_name}】里补的是{category}位，当前完整度约 {current}/{total}。"
    return f"它能推进【{archetype_name}】的关键拼图，当前完整度约 {current}/{total}。"


def calculate_combo_synergy(new_card, current_deck):
    """
    计算新牌与当前牌组的套组协同评分

    Args:
        new_card: 新牌名称
        current_deck: 当前牌组列表

    Returns:
        {
            "synergy_score": 0-10,
            "matched_combos": [...],
            "archetype_progress": {...},
            "recommendation": "..."
        }
    """
    normalized_new_card = canonicalize_card_name(new_card)
    normalized_deck = [canonicalize_card_name(card) for card in list(current_deck or [])]
    normalized_deck = [card for card in normalized_deck if card]

    synergy_score = 0
    matched_combos = []
    archetype_progress = {}

    # 1. 检查小配合套组
    for combo_name, combo_data in SMALL_COMBOS.items():
        combo_core_cards = [canonicalize_card_name(card) for card in combo_data["core_cards"]]
        combo_synergy_cards = [canonicalize_card_name(card) for card in combo_data["synergy_cards"]]

        # 检查当前牌组是否有核心牌
        has_core = any(core in normalized_deck for core in combo_core_cards)

        # 检查新牌是否是协同牌
        is_synergy = normalized_new_card in combo_synergy_cards

        # 检查新牌是否是核心牌
        is_core = normalized_new_card in combo_core_cards

        if has_core and is_synergy:
            score_gain = combo_data["power_level"] * 0.3
            synergy_score += score_gain
            matched_combos.append({
                "combo": combo_name,
                "type": "small",
                "score_gain": round(score_gain, 2),
                "reason": _build_small_combo_reason(
                    combo_name,
                    combo_data,
                    normalized_new_card,
                    normalized_deck,
                    is_core=False,
                    is_synergy=True,
                ),
            })

        if is_core:
            # 检查牌组中有多少协同牌
            synergy_count = sum(1 for card in normalized_deck if card in combo_synergy_cards)
            if synergy_count > 0:
                score_gain = combo_data["power_level"] * 0.2 * synergy_count
                synergy_score += score_gain
                matched_combos.append({
                    "combo": combo_name,
                    "type": "small_core",
                    "score_gain": round(score_gain, 2),
                    "reason": _build_small_combo_reason(
                        combo_name,
                        combo_data,
                        normalized_new_card,
                        normalized_deck,
                        is_core=True,
                        is_synergy=False,
                    ),
                })

    # 2. 检查大成套组进度
    for archetype_name, archetype_data in ENDGAME_ARCHETYPES.items():
        progress = {"total": 0, "current": 0, "missing": []}

        # 检查必需牌
        triggered_category = ""
        for category, cards in archetype_data["required_cards"].items():
            normalized_cards = [canonicalize_card_name(card) for card in cards]
            progress["total"] += 1
            has_any = any(card in normalized_deck or card == normalized_new_card for card in normalized_cards)
            if has_any:
                progress["current"] += 1
                if not triggered_category and normalized_new_card in normalized_cards:
                    triggered_category = category
            else:
                progress["missing"].append(f"{category}: {cards}")

        # 检查可选牌
        optional_count = 0
        for category, cards in archetype_data.get("optional_cards", {}).items():
            normalized_cards = [canonicalize_card_name(card) for card in cards]
            has_any = any(card in normalized_deck or card == normalized_new_card for card in normalized_cards)
            if has_any:
                optional_count += 1

        # 计算进度百分比
        progress_ratio = progress["current"] / progress["total"]
        archetype_progress[archetype_name] = {
            "progress": f"{progress['current']}/{progress['total']}",
            "percentage": int(progress_ratio * 100),
            "optional": optional_count,
            "missing": progress["missing"]
        }

        # 如果新牌推进了套组进度
        if any(normalized_new_card in [canonicalize_card_name(card) for card in cards] for cards in archetype_data["required_cards"].values()):
            score_gain = archetype_data["power_level"] * 0.4 * progress_ratio
            synergy_score += score_gain
            matched_combos.append({
                "combo": archetype_name,
                "type": "archetype",
                "score_gain": round(score_gain, 2),
                "reason": _build_archetype_reason(archetype_name, triggered_category, progress, progress_ratio),
            })

    matched_combos.sort(key=lambda item: float(item.get("score_gain", 0.0) or 0.0), reverse=True)

    # 3. 生成推荐
    if synergy_score >= 7:
        recommendation = f"强烈推荐！协同评分{synergy_score:.1f}/10，与当前牌组配合极佳"
    elif synergy_score >= 4:
        recommendation = f"推荐。协同评分{synergy_score:.1f}/10，有一定配合"
    else:
        recommendation = f"协同一般。评分{synergy_score:.1f}/10，可能不适合当前牌组方向"

    return {
        "synergy_score": round(synergy_score, 1),
        "matched_combos": matched_combos,
        "archetype_progress": archetype_progress,
        "recommendation": recommendation
    }


def get_archetype_recommendation(current_deck):
    """
    根据当前牌组推荐最适合的终局体系

    Args:
        current_deck: 当前牌组

    Returns:
        推荐的终局体系
    """
    best_archetype = None
    best_score = 0

    normalized_deck = [canonicalize_card_name(card) for card in list(current_deck or [])]
    normalized_deck = [card for card in normalized_deck if card]

    for archetype_name, archetype_data in ENDGAME_ARCHETYPES.items():
        score = 0

        # 计算必需牌完成度
        for category, cards in archetype_data["required_cards"].items():
            normalized_cards = [canonicalize_card_name(card) for card in cards]
            if any(card in normalized_deck for card in normalized_cards):
                score += 3

        # 计算可选牌完成度
        for category, cards in archetype_data.get("optional_cards", {}).items():
            normalized_cards = [canonicalize_card_name(card) for card in cards]
            if any(card in normalized_deck for card in normalized_cards):
                score += 1

        if score > best_score:
            best_score = score
            best_archetype = archetype_name

    return {
        "recommended_archetype": best_archetype,
        "score": best_score,
        "description": ENDGAME_ARCHETYPES[best_archetype]["description"],
        "win_condition": ENDGAME_ARCHETYPES[best_archetype]["win_condition"]
    }
