from __future__ import annotations

from collections import Counter
import re
from typing import Any

from .reference_knowledge import lookup_card_behavior_reference, lookup_card_reference


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (
        " ",
        "\n",
        "\t",
        "\r",
        ":",
        "：",
        ",",
        "，",
        ".",
        "。",
        "!",
        "！",
        "?",
        "？",
        "(",
        "（",
        ")",
        "）",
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
    ):
        text = text.replace(token, "")
    return text


REFERENCE_POWER_RATING = {
    "starter": 3.0,
    "basic": 3.0,
    "common": 5.0,
    "uncommon": 5.7,
    "rare": 6.4,
    "ancient": 6.9,
    "event": 5.2,
    "quest": 2.0,
    "status": 0.2,
    "curse": 0.1,
}

REFERENCE_REMOVE_PRIORITY = {
    "starter": 8.0,
    "basic": 8.0,
    "common": 5.6,
    "uncommon": 4.8,
    "rare": 2.6,
    "ancient": 2.2,
    "event": 4.5,
    "quest": 7.5,
    "status": 9.5,
    "curse": 9.8,
}

REFERENCE_UPGRADE_PRIORITY = {
    "starter": 2.5,
    "basic": 2.5,
    "common": 4.8,
    "uncommon": 5.8,
    "rare": 6.8,
    "ancient": 7.2,
    "event": 4.5,
    "quest": 1.0,
    "status": 0.5,
    "curse": 0.5,
}


PHASE_PLAYBOOK: dict[str, dict[str, Any]] = {
    "early": {
        "label": "前期发育",
        "floor_max": 17,
        "goals": [
            "优先精简牌库，尽早处理低质量基础牌",
            "先补过牌、能量、稳定防御，再谈慢速终局",
            "问号和篝火通常比无脑多拿牌更值钱，金币接近 200 时商店价值要重估",
        ],
        "route_priority": ["问号房", "篝火", "商店", "普通战斗", "精英"],
        "advice": "前期先保证牌组运转，优先问号和篝火，避免为了幻想后期而拿一堆慢牌；金币接近 200 时要主动重估商店节点。",
        "remove_targets": ["打击", "多余的防御", "不成体系的高费慢牌"],
        "upgrade_targets": ["痛击", "武装", "战斗专注", "稳定终结牌"],
    },
    "mid": {
        "label": "中期成型",
        "floor_max": 34,
        "goals": [
            "确认主轴，不再什么都拿一点",
            "补核心启动件和支撑件，开始筛掉离题卡",
            "血量和遗物允许时提高精英占比",
        ],
        "route_priority": ["问号房", "精英", "篝火", "商店", "普通战斗"],
        "advice": "中期最重要的是定方向。核心牌到位后，路线可以更激进，主动换遗物和高质量奖励。",
        "remove_targets": ["离主轴很远的单卡", "重复低质牌", "后期会卡手的纯数值牌"],
        "upgrade_targets": ["主轴核心牌", "关键防御牌", "高频过牌牌"],
    },
    "late": {
        "label": "后期收束",
        "floor_max": 99,
        "goals": [
            "围绕现有终局继续收束牌组",
            "Boss 前优先保血和修关键升级",
            "减少低上限奖励，优先稳定通关率",
        ],
        "route_priority": ["篝火", "商店", "问号房", "精英", "普通战斗"],
        "advice": "后期不需要再贪太多边角收益，优先修整牌组完整度和 Boss 战稳定性。",
        "remove_targets": ["最后几张杂牌", "冗余启动件", "和终局完全不搭的牌"],
        "upgrade_targets": ["Boss 战关键牌", "终结牌", "关键保命牌"],
    },
}


ARCHETYPE_PLAYBOOK: dict[str, dict[str, Any]] = {
    "midrange": {
        "label": "中速稳健",
        "summary": "还没完全定型，靠高质量单卡、易伤和稳健防御过渡。",
        "core_cards": ["痛击", "武装", "战斗专注", "耸肩", "剑柄打击", "坚毅", "战吼"],
        "support_cards": ["打击", "防御", "见红", "缴械"],
        "route_bias": "优先问号和篝火，稳定过渡到中期。",
    },
    "exhaust": {
        "label": "消耗循环",
        "summary": "靠过牌和消耗压缩牌库，成型后上限最高，但启动件不够时会很尴尬。",
        "core_cards": ["燃烧契约", "祭品", "天才", "无惧疼痛", "黑暗之拥", "腐化", "SecondWind"],
        "support_cards": ["战斗专注", "武装", "恶魔之焰", "坚毅", "硬撑", "战吼", "见红"],
        "route_bias": "问号、篝火和高质量精英遗物都很值钱。",
    },
    "block": {
        "label": "防杀撞击",
        "summary": "先把防御质量堆起来，再用全身撞击把格挡转成输出。",
        "core_cards": ["全身撞击", "坚定不移", "铁壁", "耸肩", "无惧疼痛", "壁垒", "巩固"],
        "support_cards": ["武装", "防御", "烈焰屏障", "硬撑", "坚毅", "SecondWind", "GhostlyArmor", "IronWave", "StoneArmor"],
        "route_bias": "篝火和商店价值很高，Boss 前要保证关键升级。",
    },
    "strength": {
        "label": "力量成长",
        "summary": "靠易伤和力量放大伤害，前中期压制力强，但也容易拿得太散。",
        "core_cards": ["恶魔形态", "剑刃旋风", "痛击", "放血", "见红", "Inflame", "LimitBreak", "Aggression"],
        "support_cards": ["武装", "战斗专注", "剑柄打击", "缴械", "Shockwave", "Uppercut", "SpotWeakness", "Cruelty"],
        "route_bias": "血量健康时可以主动打精英拿遗物。",
    },
    "self_harm": {
        "label": "自残卖血",
        "summary": "用可控掉血换能量、力量或超模数值，前中期靠高质量单卡直接压制战斗。",
        "core_cards": ["放血", "Rupture", "Hemokinesis", "BloodForBlood", "Combust"],
        "support_cards": ["祭品", "见红", "Brutality", "Immolate", "剑柄打击"],
        "route_bias": "血量和回复有保障时可以主动争夺精英收益，但依然要把保血放在心上。",
        "focus_points": ["先确认卖血换来的能量和伤害能真正兑现，不要空转掉血", "没有回复和容错时先保血，不硬顶高压路线"],
        "entry_signals": ["前期拿到放血、突破、浴火等高质量自残牌", "生存压力尚可，能承受主动换血节奏"],
        "abort_signals": ["迟迟没有撕裂、Rupture 或稳定收尾，只有卖血没有收益", "防守端太差，卖血后很快被反杀"],
        "weak_points": ["长线高压 Boss 战会放大卖血代价", "缺防守时容易在启动前暴毙"],
        "pivot_paths": ["转为放血支撑的中速数值流", "保留个别卖血强牌，主轴改为消耗或力量"],
        "early_plan": "前期用突破、浴火这类高质量单卡先打穿普通战斗和精英，但篝火尽量优先保血。",
        "mid_plan": "一旦拿到撕裂或 Rupture，就开始把卖血转换成真正的力量或爆发收益。",
        "late_plan": "中后期不必强追无限，只要能靠少数高质量卖血牌在 2 到 3 回合内解决 Boss 就够了。",
        "teaching_point": "自残流不是为了掉血而掉血，而是要把每一点血都换成更高质量的回合。",
    },
    "big_burn_exhaust": {
        "label": "消耗大烧流",
        "summary": "通过大烧和消耗快速蒸发杂牌，把卡组压缩到少数高质量终端；上限很高，但必须保护好终端不要被自己烧掉。",
        "core_cards": ["天柴", "战鼓", "燃烧契约", "天才", "灰烬打击"],
        "support_cards": ["重振精神", "黑暗之拥", "杂耍", "无惧疼痛"],
        "route_bias": "更想要篝火和问号来精简、升级和找燃料，血量健康时再争精英。",
        "parent_archetypes": ["exhaust", "self_harm"],
        "focus_points": ["保护单核终端，不要把赢牌手段一起烧掉", "中期开始压缩杂牌，少拿与大烧无关的数值牌"],
        "entry_signals": ["已经拿到天柴、战鼓、燃烧契约这类大烧/消耗引擎", "牌组里已有灰烬打击等值得保护的终端"],
        "abort_signals": ["一直没有稳定终端，只剩大烧却没有收尾", "NO/SL 环境下回收和检索不足，容易把核心一起烧没"],
        "weak_points": ["极怕把唯一终端提前烧掉", "启动顺序差时会显得又慢又脆"],
        "pivot_paths": ["转为防守反击消耗", "保留消耗壳，终端换成痛殴或全身撞击"],
        "early_plan": "前期拿大烧当高质量过渡牌，用它们处理杂兵和精英，先活下来。",
        "mid_plan": "补回收、过牌和稳定防御，开始把多余打防和状态牌当燃料烧掉。",
        "late_plan": "停止添杂牌，只围绕终端保护、回捞和启动速度继续收束。",
        "teaching_point": "大烧流的关键不是烧得快，而是烧完后剩下的几张牌仍然能赢。",
        "route_priority_override": ["问号房", "篝火", "商店", "精英", "普通战斗"],
    },
    "vulnerable_engine": {
        "label": "易伤过牌流",
        "summary": "依靠低费稳定挂易伤，把凶恶和巨象这类卡从中庸单卡变成稳定引擎；核心是易伤覆盖频率，不是单张高费大牌。",
        "core_cards": ["凶恶", "闪电霹雳", "挑衅", "上勾拳", "巨象"],
        "support_cards": ["痛击", "Shockwave", "Uppercut", "战斗专注", "Cruelty"],
        "route_bias": "更看重问号、篝火和稳定升级，避免血量太差时硬吃精英。",
        "parent_archetypes": [],
        "focus_points": ["优先补足低费易伤源，再补凶恶这类吃覆盖率的收益牌", "有巨象时要同步保证易伤覆盖，否则它只是偏弱防牌"],
        "entry_signals": ["已拥有两张以上稳定易伤牌", "已有凶恶或巨象作为收益端"],
        "abort_signals": ["只有高费易伤，没有低费稳定挂印", "拿了凶恶却缺加费和过牌，导致手感过慢"],
        "weak_points": ["启动慢，遇到清 Debuff 或高爆发怪会断档", "只堆收益牌不补覆盖率时，整套会很卡手"],
        "pivot_paths": ["把易伤当外挂，转回中速数值流", "仅保留巨象，转成偏防守的中速构筑"],
        "early_plan": "前期把闪电霹雳、挑衅当作正常优质过渡牌拿，不急着先抓凶恶。",
        "mid_plan": "等加费与过牌稍稳后，再补第一张凶恶或巨象，把收益端接上。",
        "late_plan": "继续收束易伤密度和回合质量，避免塞入与挂易伤无关的笨重大牌。",
        "teaching_point": "易伤流真正吃的是覆盖率和回合质量，不是单卡纸面伤害。",
        "route_priority_override": ["问号房", "篝火", "精英", "商店", "普通战斗"],
    },
    "pain_core": {
        "label": "痛殴单核流",
        "summary": "以痛殴为单核终端，靠头槌和精简高频复用；越薄、越稳、越能把一张成长牌养成真正终结。",
        "core_cards": ["痛殴", "头槌", "好勇斗狠", "坚定不移"],
        "support_cards": ["杂耍", "重振精神", "战斗专注", "武装"],
        "route_bias": "篝火、商店和删牌收益都很高，路线目标是让牌组更薄、更稳、更能回捞痛殴。",
        "parent_archetypes": ["midrange", "block"],
        "focus_points": ["优先保证痛殴能反复回来，不要只顾堆表面输出", "路线和删牌都要服务于牌组变薄"],
        "entry_signals": ["早期直接拿到痛殴", "已经有头槌、杂耍、重振精神这类回捞或复制工具"],
        "abort_signals": ["一直没有任何回捞手段，牌组却已经膨胀", "前中期生存端太差，来不及把痛殴养起来"],
        "weak_points": ["起步慢，前两轮伤害低", "被快攻或高压精英逼节奏时很容易暴露短板"],
        "pivot_paths": ["保留痛殴作副终端，转回防守反击", "若复制/回捞不足，改做普通中速强单卡构筑"],
        "early_plan": "先靠高质量防御和过渡单卡活下来，把痛殴留作后续培养对象。",
        "mid_plan": "补头槌和回捞工具，让痛殴能稳定多次出手，开始真正滚伤害。",
        "late_plan": "停止添杂牌，把每一次抽牌、删牌和升级都服务于痛殴循环。",
        "teaching_point": "痛殴流不是靠一张牌自己强，而是靠整副牌围着这张牌服务。",
        "route_priority_override": ["篝火", "商店", "问号房", "普通战斗", "精英"],
    },
    "defense_loop": {
        "label": "防杀小循环/无限流",
        "summary": "前期用防守和过牌过渡，中后期靠消耗、加费和精简进入高频小循环；不是纯输出爆发，而是越转越稳、越转越薄。",
        "core_cards": ["燃烧契约", "放血", "战斗专注", "剑柄打击", "重振精神", "战鼓"],
        "support_cards": ["无惧疼痛", "天才", "祭品", "跃跃欲试", "被遗忘的仪式", "全身撞击", "痛殴", "灰烬打击", "StoneArmor"],
        "route_bias": "问号、篝火和商店都很关键，目标是精简、升级和补齐循环件；血量稳时再主动打精英。",
        "parent_archetypes": ["exhaust", "block"],
        "focus_points": ["优先补过牌和加费，再补终端，别只拿赢家不拿启动件", "从中期开始严格拒绝离题杂牌，维持小循环密度"],
        "entry_signals": ["早期就拿到过牌、加费或关键消耗件中的两类", "已经有重振精神、战鼓这类有利于压缩的卡"],
        "abort_signals": ["牌组超过 25 张仍缺过牌或加费", "只有终端没有启动件，导致循环永远转不起来"],
        "weak_points": ["首轮很怕被高压怪卡启动", "被大量状态牌或首回合压制时会影响循环密度"],
        "pivot_paths": ["保留消耗壳，终端改成全身撞击", "如果彻底无限无望，就做防守反击小循环"],
        "early_plan": "优先抓过渡防御和优质过牌，少拿只会拖牌组的纯输出牌。",
        "mid_plan": "明确把升级位和删牌位留给循环件，先让牌组转起来，再谈终端上限。",
        "late_plan": "停拿非核心牌，围绕启动速度、循环稳定性和 Boss 战容错继续收束。",
        "teaching_point": "小循环的底层不是无限两个字，而是过牌、加费、精简三件事同时在线。",
        "route_priority_override": ["问号房", "篝火", "商店", "精英", "普通战斗"],
    },
}


DETAILED_ARCHETYPE_KEYS = {
    "self_harm",
    "big_burn_exhaust",
    "vulnerable_engine",
    "pain_core",
    "defense_loop",
}


def _archetype_match_keys(archetype_key: str) -> list[str]:
    guide = ARCHETYPE_PLAYBOOK.get(archetype_key, {})
    keys = [archetype_key]
    keys.extend(list(guide.get("parent_archetypes", []) or []))
    return list(dict.fromkeys(str(item).strip() for item in keys if str(item).strip()))


def _count_matching_cards(deck_names: list[str], candidates: list[str]) -> int:
    deck_set = set(deck_names)
    normalized_candidates = {
        canonicalize_card_name(card_name) or str(card_name).strip()
        for card_name in candidates
        if str(card_name).strip()
    }
    return sum(1 for card_name in normalized_candidates if card_name in deck_set)


CARD_GUIDES: dict[str, dict[str, Any]] = {
    "打击": {
        "aliases": ["Strike", "StrikeIronclad"],
        "power_rating": 2.0,
        "upgrade_priority": 1.0,
        "remove_priority": 9.0,
        "stage": "early",
        "archetypes": [],
        "roles": ["basic", "attack"],
        "tier": "skip",
        "pick_hint": "基础攻击牌，越早精简越好。",
        "upgrade_hint": "除非没有更好的升级目标，否则不建议升级。",
        "remove_hint": "最稳定的删牌目标之一。",
    },
    "防御": {
        "aliases": ["Defend", "DefendIronclad"],
        "power_rating": 3.0,
        "upgrade_priority": 2.0,
        "remove_priority": 7.5,
        "stage": "early",
        "archetypes": ["block"],
        "roles": ["basic", "block"],
        "tier": "skip",
        "pick_hint": "基础防御牌，前期能用，但后面最好逐步替换。",
        "upgrade_hint": "只有在很缺防御且没有更高收益升级时才考虑。",
        "remove_hint": "在防御质量足够后可以慢慢处理。",
    },
    "痛击": {
        "aliases": ["Bash"],
        "power_rating": 6.5,
        "upgrade_priority": 7.5,
        "remove_priority": 2.0,
        "stage": "all",
        "archetypes": ["midrange", "strength", "vulnerable_engine"],
        "roles": ["attack", "vulnerable", "starter_core"],
        "tier": "good",
        "pick_hint": "稳定挂易伤，前中期交换质量很好，也是力量线的好支点。",
        "upgrade_hint": "前期很好的篝火升级目标，升级后易伤覆盖更稳定。",
        "remove_hint": "通常会留很久，不建议太早删。",
    },
    "武装": {
        "aliases": ["Armaments"],
        "power_rating": 7.5,
        "upgrade_priority": 8.5,
        "remove_priority": 1.5,
        "stage": "all",
        "archetypes": ["midrange", "block", "strength", "defense_loop"],
        "roles": ["block", "upgrade", "consistency"],
        "tier": "premium",
        "pick_hint": "泛用性极高，前中后期都有价值，能明显提升整套牌的质量。",
        "upgrade_hint": "常见的高收益升级目标，通常不会亏。",
        "remove_hint": "泛用核心，不建议删除。",
    },
    "战斗专注": {
        "aliases": ["BattleTrance"],
        "power_rating": 8.0,
        "upgrade_priority": 8.0,
        "remove_priority": 1.0,
        "stage": "all",
        "archetypes": ["midrange", "exhaust", "strength", "defense_loop"],
        "roles": ["draw", "consistency"],
        "tier": "premium",
        "pick_hint": "高质量过牌，能直接改善回合质量，是前中期最缺的一类牌。",
        "upgrade_hint": "升级后通常更顺手，常常值得篝火处理。",
        "remove_hint": "运转牌，除非成型后数量明显过多，否则别删。",
    },
    "放血": {
        "aliases": ["Bloodletting"],
        "power_rating": 7.0,
        "upgrade_priority": 7.0,
        "remove_priority": 2.5,
        "stage": "mid",
        "archetypes": ["strength", "exhaust", "self_harm", "defense_loop"],
        "roles": ["energy", "combo"],
        "tier": "good",
        "pick_hint": "有配套过牌或高费收益牌时很强，没有支撑时容易空转。",
        "upgrade_hint": "在能量紧张的中期很值得升。",
        "remove_hint": "只有当牌组完全不缺能量时才考虑处理。",
    },
    "燃烧契约": {
        "aliases": ["BurningPact"],
        "power_rating": 9.5,
        "upgrade_priority": 9.0,
        "remove_priority": 0.5,
        "stage": "all",
        "archetypes": ["exhaust", "defense_loop", "big_burn_exhaust"],
        "roles": ["draw", "exhaust_core", "consistency"],
        "tier": "core",
        "pick_hint": "消耗体系最关键的启动件之一，能同时解决过牌和压缩牌库。",
        "upgrade_hint": "核心牌，看到后通常值得尽快升级。",
        "remove_hint": "消耗体系关键件，基本不删。",
    },
    "祭品": {
        "aliases": ["Offering"],
        "power_rating": 9.0,
        "upgrade_priority": 9.5,
        "remove_priority": 0.5,
        "stage": "all",
        "archetypes": ["exhaust", "strength", "defense_loop"],
        "roles": ["draw", "energy", "burst"],
        "tier": "core",
        "pick_hint": "爆发回合质量极高，能量和过牌一起给，经常能直接改写战斗节奏。",
        "upgrade_hint": "顶级升级目标之一，越早升级越舒服。",
        "remove_hint": "爆发核心，通常绝不删除。",
    },
    "天才": {
        "aliases": [],
        "power_rating": 8.8,
        "upgrade_priority": 9.0,
        "remove_priority": 0.5,
        "stage": "all",
        "archetypes": ["exhaust", "defense_loop", "big_burn_exhaust"],
        "roles": ["draw", "exhaust_core"],
        "tier": "core",
        "pick_hint": "一旦有消耗和能量支撑，天花板非常高，是消耗循环的重要拼图。",
        "upgrade_hint": "体系内优先升级。",
        "remove_hint": "成型核心，不建议删。",
    },
    "无惧疼痛": {
        "aliases": ["FeelNoPain"],
        "power_rating": 8.2,
        "upgrade_priority": 8.5,
        "remove_priority": 0.5,
        "stage": "mid",
        "archetypes": ["exhaust", "block", "defense_loop", "pain_core"],
        "roles": ["block", "exhaust_payoff"],
        "tier": "core",
        "pick_hint": "能把启动回合顺手变成防御回合，是消耗和防沙两条线的关键收益牌。",
        "upgrade_hint": "只要消耗密度够，升级回报就很高。",
        "remove_hint": "体系收益牌，别轻易删。",
    },
    "全身撞击": {
        "aliases": ["BodySlam"],
        "power_rating": 7.8,
        "upgrade_priority": 8.0,
        "remove_priority": 1.0,
        "stage": "mid",
        "archetypes": ["block", "defense_loop"],
        "roles": ["finisher", "block_payoff"],
        "tier": "core",
        "pick_hint": "有稳定格挡来源时价值极高，没有防御骨架时先别急着拿太多。",
        "upgrade_hint": "只要防御基础已经搭起来，就是很好的升级对象。",
        "remove_hint": "防沙终结牌，不建议删。",
    },
    "坚定不移": {
        "aliases": [],
        "power_rating": 8.0,
        "upgrade_priority": 8.5,
        "remove_priority": 1.5,
        "stage": "mid",
        "archetypes": ["block", "pain_core"],
        "roles": ["block", "block_scaling"],
        "tier": "premium",
        "pick_hint": "如果牌组已经有不错格挡量，它就是很好的放大器。",
        "upgrade_hint": "防沙路线里的关键升级位。",
        "remove_hint": "有全身撞击或厚防御时应保留。",
    },
    "耸肩": {
        "aliases": ["ShrugItOff", "耸肩无视"],
        "power_rating": 7.2,
        "upgrade_priority": 7.0,
        "remove_priority": 2.0,
        "stage": "all",
        "archetypes": ["block", "midrange", "defense_loop"],
        "roles": ["block", "draw", "consistency"],
        "tier": "good",
        "pick_hint": "防御和过牌一起给，属于最不容易出错的中速好牌。",
        "upgrade_hint": "通常不会亏，尤其是中期缺运转时。",
        "remove_hint": "泛用性很强，不会是早期删牌目标。",
    },
    "烈焰屏障": {
        "aliases": ["FlameBarrier"],
        "power_rating": 7.4,
        "upgrade_priority": 7.6,
        "remove_priority": 1.8,
        "stage": "all",
        "archetypes": ["block", "midrange", "strength"],
        "roles": ["block", "premium_block", "aoe"],
        "tier": "good",
        "pick_hint": "一张牌就能同时给防御和反击，是非常稳定的过渡牌。",
        "upgrade_hint": "血线有压力时的可靠升级位，Boss 前尤其值得考虑。",
        "remove_hint": "高质量防御牌，一般不会是删牌目标。",
    },
    "铁壁": {
        "aliases": ["Impervious", "小金人", "坚不可摧", "岿然不动", "小金人 (根据文义极似二费“灵体”防卡 / Impervious)"],
        "power_rating": 7.6,
        "upgrade_priority": 7.8,
        "remove_priority": 1.5,
        "stage": "all",
        "archetypes": ["block", "midrange"],
        "roles": ["block", "premium_block"],
        "tier": "good",
        "pick_hint": "高质量防御牌，能让很多危险回合直接稳下来。",
        "upgrade_hint": "在血线压力大的时候，常常比贪输出升级更值。",
        "remove_hint": "防御骨架的一部分，不建议乱删。",
    },
    "战吼": {
        "aliases": ["Warcry"],
        "power_rating": 7.0,
        "upgrade_priority": 7.5,
        "remove_priority": 1.5,
        "stage": "all",
        "archetypes": ["midrange", "exhaust", "defense_loop"],
        "roles": ["draw", "consistency", "exhaust_core"],
        "tier": "good",
        "pick_hint": "它的价值在于调手，在启动件多或需要把某张牌放回牌库时很有用。",
        "upgrade_hint": "升级后才更值得用，如果牌组很吃运转可以早升。",
        "remove_hint": "如果它只是纯调手而没有明显同步，后期可以更换。",
    },
    "剑柄打击": {
        "aliases": ["PommelStrike"],
        "power_rating": 6.8,
        "upgrade_priority": 6.8,
        "remove_priority": 2.8,
        "stage": "all",
        "archetypes": ["midrange", "strength", "defense_loop"],
        "roles": ["attack", "draw", "consistency"],
        "tier": "good",
        "pick_hint": "稳定输出加一张过牌，是铁甲常见的高质量过渡牌。",
        "upgrade_hint": "升级后不会惊艳，但通常都不亏。",
        "remove_hint": "只要牌组还缺顺滑度，它就有留下来的理由。",
    },
    "坚毅": {
        "aliases": ["TrueGrit", "TrueGrit+"],
        "power_rating": 7.4,
        "upgrade_priority": 7.8,
        "remove_priority": 1.8,
        "stage": "all",
        "archetypes": ["block", "exhaust", "midrange"],
        "roles": ["block", "exhaust_core", "consistency"],
        "tier": "premium",
        "pick_hint": "防御、精简、消耗三件套同在一张牌上，在铁甲这里很少会过时。",
        "upgrade_hint": "升级后变得可控，因此稳定性明显提升，很值得早点投资。",
        "remove_hint": "只要你还想精简牌库或走消耗，它就通常值得留。",
    },
    "壁垒": {
        "aliases": ["Barricade"],
        "power_rating": 8.1,
        "upgrade_priority": 8.6,
        "remove_priority": 0.8,
        "stage": "mid",
        "archetypes": ["block"],
        "roles": ["power", "block_scaling", "scaling"],
        "tier": "core",
        "pick_hint": "只要格挡质量够高，它就能把整副牌的上限直接拔高。",
        "upgrade_hint": "防杀撞击成型时的顶级升级位之一。",
        "remove_hint": "关键放大器，防杀体系基本不会考虑删掉。",
    },
    "硬撑": {
        "aliases": ["PowerThrough"],
        "power_rating": 7.5,
        "upgrade_priority": 7.0,
        "remove_priority": 2.0,
        "stage": "mid",
        "archetypes": ["block", "exhaust", "defense_loop"],
        "roles": ["block", "premium_block", "exhaust_core"],
        "tier": "good",
        "pick_hint": "单卡提供大量防御，在有消耗、过牌或防御放大时尤其好用。",
        "upgrade_hint": "危险回合需要更厚防御时，它是可以优先升级的。",
        "remove_hint": "有处理伤口的手段时要留，没有时再看它是否偏慢。",
    },
    "见红": {
        "aliases": ["SeeingRed"],
        "power_rating": 7.3,
        "upgrade_priority": 7.6,
        "remove_priority": 2.0,
        "stage": "mid",
        "archetypes": ["strength", "exhaust", "midrange"],
        "roles": ["energy", "burst", "exhaust_core"],
        "tier": "good",
        "pick_hint": "很优秀的爆发能量牌，配合高费牌或同回合过牌时收益明显。",
        "upgrade_hint": "升级后的手感会更好，不缺防御时值得早升。",
        "remove_hint": "只有牌组完全不缺能量时才考虑处理。",
    },
    "腐化": {
        "aliases": ["Corruption"],
        "power_rating": 9.4,
        "upgrade_priority": 9.2,
        "remove_priority": 0.3,
        "stage": "mid",
        "archetypes": ["exhaust", "defense_loop", "big_burn_exhaust"],
        "roles": ["power", "exhaust_core", "scaling"],
        "tier": "core",
        "pick_hint": "消耗线的最强放大器之一，能把技能牌全部转成启动和压缩资源。",
        "upgrade_hint": "成型后属于顶级升级目标，越早升越舒服。",
        "remove_hint": "消耗体系关键件，基本不删。",
    },
    "缴械": {
        "aliases": ["Disarm"],
        "power_rating": 6.9,
        "upgrade_priority": 7.2,
        "remove_priority": 2.2,
        "stage": "all",
        "archetypes": ["midrange", "block", "strength"],
        "roles": ["consistency", "premium_block"],
        "tier": "good",
        "pick_hint": "对直接进攻型敌人的压制力很强，是一张很好的保血功能牌。",
        "upgrade_hint": "要抗精英或 Boss 的局里，升级回报通常很可观。",
        "remove_hint": "不是成型核心，但在很多危险战斗都很有实战价值。",
    },
    "巩固": {
        "aliases": ["Entrench"],
        "power_rating": 7.0,
        "upgrade_priority": 8.0,
        "remove_priority": 1.8,
        "stage": "mid",
        "archetypes": ["block"],
        "roles": ["block_scaling", "block_payoff"],
        "tier": "premium",
        "pick_hint": "只要你有稳定厚防御，它就是单回合爆发最强的放大器之一。",
        "upgrade_hint": "有厚防御基础时，升级后的回报非常高。",
        "remove_hint": "只有防御基础完全没搭起来时，它才会显得偏卡手。",
    },
    "SecondWind": {
        "aliases": ["重振精神", "震"],
        "power_rating": 8.2,
        "upgrade_priority": 8.3,
        "remove_priority": 1.0,
        "stage": "mid",
        "archetypes": ["exhaust", "block", "defense_loop", "big_burn_exhaust"],
        "roles": ["block", "exhaust_core", "premium_block", "consistency"],
        "tier": "core",
        "pick_hint": "防御和大量消耗一次性给到位，是铁甲消耗和防杀共用的顶级启动件。",
        "upgrade_hint": "升级后每张被消耗的牌提供更高格挡，在危险战斗里回报很大。",
        "remove_hint": "只要牌组还想走消耗或厚防御，它就是不该动的核心件。",
    },
    "GhostlyArmor": {
        "aliases": ["幽灵铠甲"],
        "power_rating": 6.8,
        "upgrade_priority": 6.8,
        "remove_priority": 2.4,
        "stage": "early",
        "archetypes": ["block", "midrange"],
        "roles": ["block", "premium_block"],
        "tier": "good",
        "pick_hint": "前中期单卡防御质量不错，特别适合用来度过血线压力大的段落。",
        "upgrade_hint": "如果当前明显缺防御或需要抗精英，可以把它当成稳定升级点。",
        "remove_hint": "当有更强的防御核心或牌组已经不缺防御时，它可以给更高上限的牌让路。",
    },
    "IronWave": {
        "aliases": ["铁斩波"],
        "power_rating": 6.4,
        "upgrade_priority": 6.2,
        "remove_priority": 3.0,
        "stage": "early",
        "archetypes": ["midrange", "block"],
        "roles": ["attack", "block", "consistency"],
        "tier": "good",
        "pick_hint": "一张牌同时补到攻击和防御，前期用来保血和稳定曲线都很实用。",
        "upgrade_hint": "升级收益不算爆炸，但在前期缺运转时一般不亏。",
        "remove_hint": "它的价值在前中期过渡，后面如果牌库已经成型可以优先替换。",
    },
    "Headbutt": {
        "aliases": ["头槌"],
        "power_rating": 6.9,
        "upgrade_priority": 6.7,
        "remove_priority": 2.6,
        "stage": "all",
        "archetypes": ["midrange", "strength", "pain_core"],
        "roles": ["attack", "consistency"],
        "tier": "good",
        "pick_hint": "它的价值在于回收关键牌，可以更稳定地重复打出 Bash、力量牌或终结牌。",
        "upgrade_hint": "如果牌组很依赖某几张关键牌的重复出牌，它的升级就很值。",
        "remove_hint": "只要牌组还有明确的关键卡想要回收，它就比纯数值攻击牌更值得留。",
        "good_with_cards": ["痛殴", "灰烬打击", "全身撞击", "恶魔之焰", "战鼓"],
        "trap_cases": "如果牌组里没有值得反复捞回的关键牌，它就只是偏慢的朴素攻击。",
        "teaching_point": "头槌强不强，不看面板，而看你有没有那张值得反复回收的核心牌。",
    },
    "Uppercut": {
        "aliases": ["上勾拳"],
        "power_rating": 7.8,
        "upgrade_priority": 8.0,
        "remove_priority": 1.7,
        "stage": "all",
        "archetypes": ["strength", "midrange", "vulnerable_engine"],
        "roles": ["attack", "vulnerable", "premium_block"],
        "tier": "premium",
        "pick_hint": "一张牌同时给伤害、易伤和虚弱，是铁甲最稳定的高质量交换牌之一。",
        "upgrade_hint": "升级后异常状态覆盖更持久，在精英和 Boss 战回报很高。",
        "remove_hint": "泛用性很强，除非牌组已经完全不缺这种交换节奏，否则不会太早动它。",
    },
    "Shockwave": {
        "aliases": ["震荡波"],
        "power_rating": 8.3,
        "upgrade_priority": 8.5,
        "remove_priority": 1.0,
        "stage": "mid",
        "archetypes": ["strength", "midrange", "vulnerable_engine"],
        "roles": ["vulnerable", "premium_block", "aoe", "consistency"],
        "tier": "core",
        "pick_hint": "群体施加易伤和虚弱，对精英和多怪战斗都是非常强的战斗节奏牌。",
        "upgrade_hint": "升级后状态回合数更长，往往可以直接把难打的战斗变成稳定局。",
        "remove_hint": "它是兼具保血和放大伤害的功能牌，核心牌库一般不要删。",
    },
    "Inflame": {
        "aliases": ["发火"],
        "power_rating": 7.2,
        "upgrade_priority": 7.4,
        "remove_priority": 2.0,
        "stage": "mid",
        "archetypes": ["strength"],
        "roles": ["power", "scaling"],
        "tier": "good",
        "pick_hint": "简单直接的力量成长，当牌组已有多段攻击或 Whirlwind 类收割后价值会很稳。",
        "upgrade_hint": "力量线成型时升级收益很直观，但不要在缺防御时只顾着升它。",
        "remove_hint": "力量收益牌，除非牌组放大力量的方式已经过多，否则通常留。",
    },
    "SpotWeakness": {
        "aliases": ["原始力量"],
        "power_rating": 7.3,
        "upgrade_priority": 7.2,
        "remove_priority": 2.1,
        "stage": "mid",
        "archetypes": ["strength"],
        "roles": ["scaling", "consistency"],
        "tier": "good",
        "pick_hint": "在怪物会打你的回合，它是铁甲相当高效的力量收益来源。",
        "upgrade_hint": "升级后力量回报更高，如果你能较稳定地打到它，就值得投资。",
        "remove_hint": "它怕的是空转，所以只有当牌组过牌很差或力量收益已经足够时才考虑去留。",
    },
    "LimitBreak": {
        "aliases": ["打破极限"],
        "power_rating": 8.4,
        "upgrade_priority": 9.0,
        "remove_priority": 0.8,
        "stage": "mid",
        "archetypes": ["strength"],
        "roles": ["scaling", "burst"],
        "tier": "core",
        "pick_hint": "只要牌组能稳定拥有力量，它就是把上限直接拉高的核心放大器。",
        "upgrade_hint": "升级后不再消耗，在力量体系里几乎属于顶级升级位。",
        "remove_hint": "只要你的力量来源不是零个，它通常都是不能动的核心牌。",
    },
    "Bludgeon": {
        "aliases": ["重锤"],
        "power_rating": 7.2,
        "upgrade_priority": 7.4,
        "remove_priority": 2.0,
        "stage": "early",
        "archetypes": ["midrange", "strength", "pain_core"],
        "roles": ["attack", "finisher"],
        "tier": "good",
        "pick_hint": "前中期单卡爆发极高，能直接解决精英和小怪战的关键回合，但前提是牌组扛得住高费节奏。",
        "upgrade_hint": "如果当前已经有过牌或额外能量，升级后的斩杀压力会很可观。",
        "remove_hint": "当牌组后期已经有更成熟的成长终结手段时，它可以从高费单卡位上退下来。",
    },
    "Carnage": {
        "aliases": ["痛殴"],
        "power_rating": 7.4,
        "upgrade_priority": 7.2,
        "remove_priority": 2.2,
        "stage": "early",
        "archetypes": ["midrange", "strength", "pain_core"],
        "roles": ["attack", "finisher"],
        "tier": "good",
        "pick_hint": "前期最直接的高质量输出牌之一，能让铁甲更轻松地通过精英前几层。",
        "upgrade_hint": "如果你准备走前中期压制路线，它是很自然的升级点。",
        "remove_hint": "后期当高费位竞争激烈或节奏更偏成长时，它比核心成长件更容易被替换。",
    },
    "Cleave": {
        "aliases": ["顺劈斩"],
        "power_rating": 6.9,
        "upgrade_priority": 6.8,
        "remove_priority": 2.7,
        "stage": "early",
        "archetypes": ["midrange", "strength", "vulnerable_engine"],
        "roles": ["aoe", "attack"],
        "tier": "good",
        "pick_hint": "稳定群伤让你前期打多怪舒服很多，是很实在的保血牌。",
        "upgrade_hint": "在第一幕多怪压力明显时，升级收益很直接。",
        "remove_hint": "等牌组有更强的群伤或战斗上限后，它通常会先于核心牌被换掉。",
    },
    "Clothesline": {
        "aliases": ["晾衣绳"],
        "power_rating": 6.8,
        "upgrade_priority": 6.9,
        "remove_priority": 2.6,
        "stage": "early",
        "archetypes": ["midrange", "strength"],
        "roles": ["attack", "premium_block"],
        "tier": "good",
        "pick_hint": "带虚弱的攻击牌很适合铁甲前期保血，属于不华丽但稳定的实战牌。",
        "upgrade_hint": "如果当前缺的是抗伤能力而不是纯输出，它的升级会比看上去更值。",
        "remove_hint": "当牌组已经有更强的减益或更成熟的防御结构时，它可以让位。",
    },
    "Dropkick": {
        "aliases": ["飞身踢"],
        "power_rating": 7.1,
        "upgrade_priority": 7.0,
        "remove_priority": 2.3,
        "stage": "mid",
        "archetypes": ["strength", "midrange"],
        "roles": ["attack", "draw", "energy", "consistency"],
        "tier": "good",
        "pick_hint": "只要易伤覆盖稳定，它就能把攻击、过牌和能量连成一体，打出很顺的回合。",
        "upgrade_hint": "在 Bash、Uppercut、Shockwave 这类易伤来源到位后，升级会明显改善连段体验。",
        "remove_hint": "如果牌组无法稳定挂易伤，它就会退化成普通攻击牌，这时再评估去留。",
    },
    "HeavyBlade": {
        "aliases": ["重刃"],
        "power_rating": 7.6,
        "upgrade_priority": 8.0,
        "remove_priority": 1.8,
        "stage": "mid",
        "archetypes": ["strength"],
        "roles": ["attack", "finisher", "scaling"],
        "tier": "premium",
        "pick_hint": "它是最典型的力量收益兑现牌之一，力量一旦堆起来，伤害会非常夸张。",
        "upgrade_hint": "力量体系里很常见的高收益升级位，尤其当你已经有 Inflame 或 Demon Form 时。",
        "remove_hint": "力量线的核心收尾牌，除非路线改了，否则一般不删。",
    },
    "Metallicize": {
        "aliases": ["金属化"],
        "power_rating": 6.7,
        "upgrade_priority": 6.9,
        "remove_priority": 2.3,
        "stage": "early",
        "archetypes": ["block", "midrange"],
        "roles": ["power", "block_scaling", "scaling"],
        "tier": "good",
        "pick_hint": "它不是爆发防御，但能把很多普通回合慢慢垫稳，适合想保血过渡的牌组。",
        "upgrade_hint": "如果你当前更怕被小伤慢慢磨血，它是可接受的升级点。",
        "remove_hint": "后期若防御已经由更强的厚防或消耗体系接管，它的优先级会下降。",
    },
    "StoneArmor": {
        "aliases": ["岩石铠甲"],
        "power_rating": 7.5,
        "upgrade_priority": 7.9,
        "remove_priority": 1.7,
        "stage": "mid",
        "archetypes": ["block", "defense_loop", "midrange"],
        "roles": ["power", "block_scaling", "premium_block", "scaling"],
        "tier": "premium",
        "pick_hint": "它能把防御主轴从单回合格挡，推进到更偏长期资源的镀层运营，是偏坦克路线的重要成长件。",
        "upgrade_hint": "如果你已经在走防杀撞击、势不可当或别的长线防御路线，升级后的长线回报很扎实。",
        "remove_hint": "只有当牌组已经完全不靠长线防御，或者防御体系被更直接的终端接管时，才会考虑让位。",
    },
    "Pummel": {
        "aliases": ["连击"],
        "power_rating": 7.0,
        "upgrade_priority": 7.3,
        "remove_priority": 2.2,
        "stage": "mid",
        "archetypes": ["strength"],
        "roles": ["attack", "finisher", "burst"],
        "tier": "good",
        "pick_hint": "多段攻击和力量的相性很好，能把力量收益快速兑现成爆发伤害。",
        "upgrade_hint": "当力量来源稳定时，它的升级收益会明显放大。",
        "remove_hint": "如果牌组不走力量，或者终结位已经拥挤，它就不再是优先保留的牌。",
    },
    "Reaper": {
        "aliases": ["收割"],
        "power_rating": 8.2,
        "upgrade_priority": 8.0,
        "remove_priority": 1.0,
        "stage": "mid",
        "archetypes": ["strength"],
        "roles": ["aoe", "finisher", "scaling", "premium_block"],
        "tier": "core",
        "pick_hint": "它能把力量直接转成清场和回血，是力量铁甲最强的保血与终结兼备牌之一。",
        "upgrade_hint": "力量线里升级回报非常扎实，尤其当它已经能显著回大量血时。",
        "remove_hint": "只要你还有力量来源，它通常都属于整套牌最不想动的牌之一。",
    },
    "Sentinel": {
        "aliases": ["哨卫"],
        "power_rating": 6.9,
        "upgrade_priority": 7.1,
        "remove_priority": 2.0,
        "stage": "mid",
        "archetypes": ["exhaust", "block"],
        "roles": ["block", "energy", "exhaust_core"],
        "tier": "good",
        "pick_hint": "在消耗体系里，它能把防御位和能量位连接起来，让启动回合更顺。",
        "upgrade_hint": "如果你的消耗牌已经成套，升级后的能量回报会很舒服。",
        "remove_hint": "没有稳定消耗它时价值会普通；有消耗时则往往值得继续留。",
    },
    "SeverSoul": {
        "aliases": ["断魂斩"],
        "power_rating": 7.3,
        "upgrade_priority": 7.4,
        "remove_priority": 1.9,
        "stage": "mid",
        "archetypes": ["exhaust", "midrange"],
        "roles": ["attack", "exhaust_core", "finisher"],
        "tier": "good",
        "pick_hint": "它能把手里多余的低质牌直接换成爆发伤害，是很实战的消耗攻击牌。",
        "upgrade_hint": "当牌组经常有伤口、打击或临时废牌时，升级会变得很值。",
        "remove_hint": "如果牌组已经更偏稳定循环而不需要这种爆发消耗，它才会考虑让位。",
    },
    "WildStrike": {
        "aliases": ["狂野打击"],
        "power_rating": 6.2,
        "upgrade_priority": 5.8,
        "remove_priority": 3.2,
        "stage": "early",
        "archetypes": ["midrange", "exhaust"],
        "roles": ["attack", "exhaust_core"],
        "tier": "good",
        "pick_hint": "前期面板不错，能帮你更快打掉敌人，但代价是往牌库塞伤口。",
        "upgrade_hint": "如果当前就是缺前期输出，它还能接受；否则升级优先级不高。",
        "remove_hint": "没有消耗或伤口处理时它的副作用会越来越明显，通常是中后期较早处理的攻击牌。",
    },
    "Brutality": {
        "aliases": [],
        "power_rating": 7.4,
        "upgrade_priority": 7.6,
        "remove_priority": 1.8,
        "stage": "mid",
        "archetypes": ["strength", "exhaust", "self_harm"],
        "roles": ["draw", "scaling", "power", "consistency"],
        "tier": "good",
        "pick_hint": "它提供的是长期过牌质量，适合能承受卖血、并且希望每回合更稳定展开的铁甲牌组。",
        "upgrade_hint": "当你已经有保血能力或回血手段时，升级后的持续收益会更明显。",
        "remove_hint": "如果当前环境血线压力很大、又没有回血或快速终结，它会比别的成长件更容易让位。",
    },
    "Cruelty": {
        "aliases": ["残酷"],
        "power_rating": 7.4,
        "upgrade_priority": 7.6,
        "remove_priority": 1.8,
        "stage": "mid",
        "archetypes": ["strength", "vulnerable_engine"],
        "roles": ["scaling", "burst", "vulnerable"],
        "tier": "good",
        "pick_hint": "它更像是易伤体系里的放大器，能把 Tremble、Bully 这类牌的收益进一步推高，让处决回合更容易成型。",
        "upgrade_hint": "当你的易伤覆盖已经稳定、并且牌组里有明确的吃增伤终端时，升级回报会更明显。",
        "remove_hint": "如果牌组并没有稳定挂易伤、只是单纯想要泛用成长，它就不如更直接的力量或运转牌稳定。",
    },
    "Evolve": {
        "aliases": ["进化"],
        "power_rating": 7.1,
        "upgrade_priority": 7.5,
        "remove_priority": 1.9,
        "stage": "mid",
        "archetypes": ["exhaust", "midrange"],
        "roles": ["draw", "consistency", "scaling"],
        "tier": "good",
        "pick_hint": "一旦环境里会塞很多状态牌，或你自己会制造伤口，它就能把副作用反过来变成资源。",
        "upgrade_hint": "面对会大量塞状态的战斗时，升级的回报会非常扎实。",
        "remove_hint": "如果当前路线根本不吃状态牌联动，它就只是偏针对性的功能位，可以视局评估。",
    },
    "Exhume": {
        "aliases": ["掘坟"],
        "power_rating": 7.8,
        "upgrade_priority": 8.2,
        "remove_priority": 1.2,
        "stage": "mid",
        "archetypes": ["exhaust", "strength"],
        "roles": ["consistency", "burst", "exhaust_payoff"],
        "tier": "premium",
        "pick_hint": "它的强度取决于你墓地里有什么，能把祭品、恶魔之焰、见红这类高收益消耗牌再打一遍。",
        "upgrade_hint": "只要牌组里已经有明确的高价值消耗目标，它就是很强的升级位。",
        "remove_hint": "没有值得回收的关键牌时它会偏空；有目标时则通常是重要的体系件。",
    },
    "Flex": {
        "aliases": ["双臂健身"],
        "power_rating": 6.6,
        "upgrade_priority": 6.7,
        "remove_priority": 2.8,
        "stage": "early",
        "archetypes": ["strength", "midrange"],
        "roles": ["burst", "scaling"],
        "tier": "good",
        "pick_hint": "它更像短线爆发工具，适合有多段攻击、旋风斩或想抢前期节奏的牌组。",
        "upgrade_hint": "如果牌组能稳定把这一回合的力量兑现掉，升级收益会比表面高。",
        "remove_hint": "后期若路线改成长期成长或爆发窗口不足，它通常会先于核心力量牌离队。",
    },
    "Anger": {
        "aliases": ["愤怒"],
        "power_rating": 6.7,
        "upgrade_priority": 6.5,
        "remove_priority": 2.9,
        "stage": "early",
        "archetypes": ["strength", "midrange"],
        "roles": ["attack", "burst", "consistency"],
        "tier": "good",
        "pick_hint": "0 费且能自我复制，前中期很适合拿来提速和填充攻击频次，尤其在力量或 Rage 体系里手感不错。",
        "upgrade_hint": "如果牌组当前就是靠攻击密度和前期压制过图，它的升级收益会比面板看起来更实用。",
        "remove_hint": "后期当牌组开始收束、怕牌库膨胀或终端位更成熟时，它往往会从过渡强牌退下来。",
    },
    "Hemokinesis": {
        "aliases": ["御血术"],
        "power_rating": 7.3,
        "upgrade_priority": 7.2,
        "remove_priority": 2.3,
        "stage": "early",
        "archetypes": ["midrange", "strength", "self_harm"],
        "roles": ["attack", "finisher", "burst"],
        "tier": "good",
        "pick_hint": "前期高额单卡伤害很值，铁甲常常愿意用少量血量换更快结束战斗。",
        "upgrade_hint": "如果你当前就是靠高质量单卡压制战斗，它是很自然的升级点。",
        "remove_hint": "当牌组已经不再需要这种卖血换输出的过渡牌时，它可以被更高上限的成长件替换。",
    },
    "Intimidate": {
        "aliases": ["威吓"],
        "power_rating": 6.9,
        "upgrade_priority": 6.8,
        "remove_priority": 2.5,
        "stage": "early",
        "archetypes": ["midrange", "block"],
        "roles": ["premium_block", "aoe", "consistency"],
        "tier": "good",
        "pick_hint": "群体虚弱对多怪战和精英战都很实用，本质上是一张优秀的保血节奏牌。",
        "upgrade_hint": "如果当前经常输在扛不住第一轮输出，它的升级是有意义的。",
        "remove_hint": "当牌组已经有更稳定的群体减益或厚防体系时，它可以作为功能位让路。",
    },
    "BloodWall": {
        "aliases": ["血墙"],
        "power_rating": 7.1,
        "upgrade_priority": 7.0,
        "remove_priority": 2.2,
        "stage": "early",
        "archetypes": ["self_harm", "block", "midrange"],
        "roles": ["block", "premium_block", "consistency"],
        "tier": "good",
        "pick_hint": "这是很扎实的厚防牌，用少量掉血换高质量格挡，前中期既能保血，也能顺手触发自伤体系收益。",
        "upgrade_hint": "如果你正缺能单卡顶住危险回合的防御，升级后的格挡提升会很直观。",
        "remove_hint": "当后期绝对防御和终局结构已经成型，或牌组不再想承担自伤代价时，它可以让位。",
    },
    "Rage": {
        "aliases": ["狂怒"],
        "power_rating": 6.8,
        "upgrade_priority": 7.0,
        "remove_priority": 2.2,
        "stage": "mid",
        "archetypes": ["strength", "midrange"],
        "roles": ["block", "consistency", "burst"],
        "tier": "good",
        "pick_hint": "攻击越密集，它提供的防御就越夸张，适合多段攻击或同回合连打的铁甲路线。",
        "upgrade_hint": "在攻击密度高的牌组里，升级后的每回合防御收益会明显提升。",
        "remove_hint": "如果牌组不再依赖连续攻击来运转，它的价值会迅速下降。",
    },
    "Rampage": {
        "aliases": ["暴走"],
        "power_rating": 6.7,
        "upgrade_priority": 7.3,
        "remove_priority": 2.4,
        "stage": "early",
        "archetypes": ["midrange", "strength"],
        "roles": ["attack", "scaling", "consistency"],
        "tier": "good",
        "pick_hint": "它属于越打越强的滚雪球攻击牌，前提是你有办法较频繁地再次抽到它。",
        "upgrade_hint": "如果牌组里有 Headbutt、过牌或足够长的战斗，升级收益会更明显。",
        "remove_hint": "缺少回收和运转时它会显得很慢，这时不如保留更直接的高质量牌。",
    },
    "TwinStrike": {
        "aliases": ["双重打击", "双发"],
        "power_rating": 6.1,
        "upgrade_priority": 5.9,
        "remove_priority": 3.1,
        "stage": "early",
        "archetypes": ["strength", "midrange"],
        "roles": ["attack", "burst"],
        "tier": "good",
        "pick_hint": "它的价值主要来自多段攻击能更好兑现力量和临时增伤，前期算是可用的过渡输出牌。",
        "upgrade_hint": "如果当前已经有力量来源，它的升级会比纯看面板更好一些。",
        "remove_hint": "当牌组输出位开始拥挤时，它通常比高上限力量牌更早被淘汰。",
    },
    "BloodForBlood": {
        "aliases": ["以血还血"],
        "power_rating": 7.2,
        "upgrade_priority": 7.1,
        "remove_priority": 2.1,
        "stage": "mid",
        "archetypes": ["strength", "midrange", "self_harm"],
        "roles": ["attack", "burst", "finisher"],
        "tier": "good",
        "pick_hint": "在铁甲经常掉血的对局里，它会自然变成高性价比输出，属于很有角色特色的中期爆发牌。",
        "upgrade_hint": "如果你的对局节奏经常让它降费，升级后的伤害兑现会很舒服。",
        "remove_hint": "当牌组不再依赖卖血换爆发，或者高费位已经有更稳定的终结手段时，它就可以退位。",
    },
    "Clash": {
        "aliases": ["交锋"],
        "power_rating": 5.8,
        "upgrade_priority": 5.2,
        "remove_priority": 3.8,
        "stage": "early",
        "archetypes": ["midrange"],
        "roles": ["attack", "burst"],
        "tier": "skip",
        "pick_hint": "它的面板看起来诱人，但出牌条件太苛刻，铁甲很容易被防御牌、状态牌和能力牌卡住。",
        "upgrade_hint": "除非你非常明确地在打极端快攻，否则通常不值得投入升级。",
        "remove_hint": "它常常是前中期就想处理掉的高风险攻击牌，尤其当牌组里非攻击牌越来越多时。",
    },
    "DualWield": {
        "aliases": ["杂耍"],
        "power_rating": 7.0,
        "upgrade_priority": 7.8,
        "remove_priority": 2.0,
        "stage": "mid",
        "archetypes": ["strength", "block", "exhaust", "pain_core"],
        "roles": ["consistency", "burst", "scaling"],
        "tier": "good",
        "pick_hint": "它本身不提供数值，但能复制关键牌，所以强度完全取决于你已经拥有什么高价值目标。",
        "upgrade_hint": "一旦牌组里有 Reaper、HeavyBlade、Impervious、Dark Embrace 这类强目标，升级回报会非常可观。",
        "remove_hint": "没有明确复制目标时它会偏空；有高质量目标时则能充当放大器。",
    },
    "EvilEye": {
        "aliases": ["邪眼"],
        "power_rating": 7.3,
        "upgrade_priority": 8.0,
        "remove_priority": 2.3,
        "stage": "mid",
        "archetypes": ["exhaust", "block"],
        "roles": ["block", "premium_block", "exhaust_core"],
        "tier": "good",
        "pick_hint": "它的裸出手感一般，但只要牌组有战鼓、契约或其他主动烧牌手段，就能把这张高数值防御稳定变成收益。",
        "upgrade_hint": "文档明确认为它很吃升级，准备把它当中后期防线核心时，篝火投入很值。",
        "remove_hint": "如果路线后来没有主动处理手牌的能力，它就会重新变笨重，届时可以再评估去留。",
    },
    "Juggernaut": {
        "aliases": ["势不可当"],
        "power_rating": 7.4,
        "upgrade_priority": 7.6,
        "remove_priority": 1.8,
        "stage": "mid",
        "archetypes": ["block", "strength"],
        "roles": ["power", "scaling", "block_payoff"],
        "tier": "good",
        "pick_hint": "它能把防御动作也转成输出，适合本来就会频繁叠格挡或打很多小防御回合的牌组。",
        "upgrade_hint": "如果你的牌组每回合都有稳定格挡来源，它的升级会带来持续输出提升。",
        "remove_hint": "当牌组并不依赖频繁防御、或者终结手段已经更成熟时，它不是最高优先级保留牌。",
    },
    "PerfectedStrike": {
        "aliases": ["完美打击"],
        "power_rating": 5.7,
        "upgrade_priority": 5.5,
        "remove_priority": 4.0,
        "stage": "early",
        "archetypes": ["midrange"],
        "roles": ["attack", "finisher"],
        "tier": "skip",
        "pick_hint": "它只在大量保留打击系牌的路线里才强，但那条路线通常上限和稳定性都不高。",
        "upgrade_hint": "如果不是明确玩击打体系，升级资源通常有更好的去处。",
        "remove_hint": "随着你开始删打击、转向正常主轴，它会越来越不合群，属于较自然的处理对象。",
    },
    "Rupture": {
        "aliases": ["撕裂"],
        "power_rating": 7.1,
        "upgrade_priority": 7.3,
        "remove_priority": 2.0,
        "stage": "mid",
        "archetypes": ["strength", "self_harm"],
        "roles": ["power", "scaling"],
        "tier": "good",
        "pick_hint": "只要牌组里有稳定自伤来源，它就能把掉血转成长期力量收益，是很有特色的成长引擎。",
        "upgrade_hint": "当你已经有 Hemokinesis、Brutality、Combust 一类自伤来源时，升级价值会明显抬高。",
        "remove_hint": "没有稳定自伤时它会偏空转，所以要和牌组里的触发器一起评估。",
    },
    "SearingBlow": {
        "aliases": ["灼热攻击"],
        "power_rating": 6.3,
        "upgrade_priority": 9.5,
        "remove_priority": 2.8,
        "stage": "early",
        "archetypes": ["midrange"],
        "roles": ["attack", "scaling", "finisher"],
        "tier": "good",
        "pick_hint": "它不是普通攻击牌，而是一张要求你把整局篝火资源大量投入进去的专精路线牌。",
        "upgrade_hint": "如果决定走这条路线，升级优先级会极端地高；如果没决定围绕它玩，就不要碰。",
        "remove_hint": "不打锻击流时它只是笨重攻击牌；真决定走锻击流时则会变成整副牌的核心。",
    },
    "Combust": {
        "aliases": ["燃烧"],
        "power_rating": 7.4,
        "upgrade_priority": 7.5,
        "remove_priority": 1.8,
        "stage": "mid",
        "archetypes": ["strength", "midrange", "self_harm"],
        "roles": ["power", "aoe", "scaling"],
        "tier": "good",
        "pick_hint": "它能把每回合稳定清杂和压血线这件事自动化，尤其适合怕多怪战的铁甲中期。",
        "upgrade_hint": "如果你希望靠持续群伤稳住节奏，升级后的回报会很实在。",
        "remove_hint": "当牌组已经有更成熟的群伤或自伤收益不再划算时，它可以让位。",
    },
    "Feed": {
        "aliases": ["狂宴", "浴血", "浴血术", "浴血 / 浴血术"],
        "power_rating": 8.0,
        "upgrade_priority": 8.1,
        "remove_priority": 1.2,
        "stage": "all",
        "archetypes": ["midrange", "strength", "self_harm"],
        "roles": ["attack", "finisher", "scaling"],
        "tier": "premium",
        "pick_hint": "它最大的价值不是当下伤害，而是长期抬高血量上限，能让整局容错明显提升。",
        "upgrade_hint": "只要你还有机会稳定吃到人头，它就是非常值得投入的升级位。",
        "remove_hint": "成长收益会贯穿整局，通常不该轻易删除，除非路线已经完全不需要它。",
    },
    "Havoc": {
        "aliases": ["浩劫"],
        "power_rating": 6.8,
        "upgrade_priority": 7.0,
        "remove_priority": 2.3,
        "stage": "mid",
        "archetypes": ["midrange", "strength", "exhaust"],
        "roles": ["consistency", "burst"],
        "tier": "good",
        "pick_hint": "它能把牌库顶端的高价值牌直接偷成爆发节奏，适合高费牌多、或牌库已较精简的铁甲。",
        "upgrade_hint": "升级后不耗能会让它从花活变成很实用的节奏牌。",
        "remove_hint": "当牌组高费目标不足或顶牌质量不稳定时，它会偏飘，可以视局替换。",
    },
    "Aggression": {
        "aliases": ["好勇斗狠"],
        "power_rating": 7.6,
        "upgrade_priority": 7.8,
        "remove_priority": 1.6,
        "stage": "mid",
        "archetypes": ["strength", "midrange", "pain_core"],
        "roles": ["consistency", "scaling", "burst"],
        "tier": "premium",
        "pick_hint": "它能持续把攻击牌回收到手里并越打越值，适合想靠高质量攻击牌把中期回合越滚越顺的铁甲构筑。",
        "upgrade_hint": "升级后启动更快，适合已经有明确攻击终端、希望每回合都能稳定摸到并放大的牌组。",
        "remove_hint": "如果牌组攻击牌质量不高，或者终端更依赖能力牌与防御联动，它就没那么值得长期占位。",
        "good_with_cards": ["痛殴", "头槌", "无情猛攻", "完美打击"],
        "trap_cases": "如果攻击位大多还是低质量基础牌，它更像把差牌重复拿回手里。",
        "teaching_point": "好勇斗狠的价值，不是单卡数值，而是把高质量攻击的出场频率抬高。",
    },
    "Hellraiser": {
        "aliases": ["地狱狂徒"],
        "power_rating": 7.2,
        "upgrade_priority": 7.0,
        "remove_priority": 2.0,
        "stage": "mid",
        "archetypes": ["midrange", "strength"],
        "roles": ["consistency", "attack", "scaling"],
        "tier": "good",
        "pick_hint": "它会明显抬高基础打击牌的利用率，适合还没完全删净基础牌、但想把抽到打击也变成有效回合的路线。",
        "upgrade_hint": "如果当前还保留了多张打击，且路线想靠连续攻击抢节奏，它的升级会更容易兑现。",
        "remove_hint": "当牌组已经很薄、基础打击基本删光，或者终端不再依赖连续攻击时，它的优先级会下降。",
        "good_with_cards": ["打击", "痛击", "剑柄打击", "无情猛攻"],
        "trap_cases": "当基础打击已经删得差不多，或牌组开始偏防守与消耗时，它会很快退化成过渡件。",
        "teaching_point": "地狱狂徒吃的是攻击密度，只适合前中期过渡，不是后期必须长期保留的主轴核心。",
    },
    "HowlFromBeyond": {
        "aliases": ["彼岸咆哮"],
        "power_rating": 7.4,
        "upgrade_priority": 7.5,
        "remove_priority": 2.0,
        "stage": "mid",
        "archetypes": ["exhaust", "big_burn_exhaust", "midrange"],
        "roles": ["aoe", "finisher", "exhaust_payoff", "burst"],
        "tier": "good",
        "pick_hint": "它适合会主动把牌送进消耗堆的牌组，多怪战里能反复返场补群伤，属于中期很有威胁的收场牌。",
        "upgrade_hint": "如果当前已经有燃烧契约、祭品或别的消耗启动件，升级后的回报会更容易兑现。",
        "remove_hint": "当牌组并没有稳定消耗能力，或终端已经更成熟时，它会比真正的核心启动件更容易让位。",
    },
    "FightMe": {
        "aliases": ["与我一战"],
        "power_rating": 2.8,
        "upgrade_priority": 1.5,
        "remove_priority": 7.2,
        "stage": "all",
        "archetypes": [],
        "roles": ["attack", "burst"],
        "tier": "skip",
        "pick_hint": "文档整体评价偏差，认为它的副作用和节奏代价很难被稳定兑现，常规局面默认不该主动拿。",
        "upgrade_hint": "除非已经有非常明确的专用场景，否则不值得把升级资源投进去。",
        "remove_hint": "如果它进了牌组却始终只是在制造波动，通常可以视作优先清理的离题攻击牌。",
    },
    "Immolate": {
        "aliases": ["浴火"],
        "power_rating": 8.4,
        "upgrade_priority": 8.2,
        "remove_priority": 1.4,
        "stage": "all",
        "archetypes": ["midrange", "strength", "self_harm"],
        "roles": ["aoe", "finisher", "attack"],
        "tier": "premium",
        "pick_hint": "这是铁甲最简单粗暴的高质量群伤之一，能显著降低多怪战和第一幕精英的压力。",
        "upgrade_hint": "如果你当前很缺清场能力，升级后的战斗改善会立刻体现出来。",
        "remove_hint": "即使会塞废牌，它通常仍然足够强，除非牌组已经完全不缺群伤。",
    },
    "劫掠": {
        "aliases": [],
        "power_rating": 7.3,
        "upgrade_priority": 7.1,
        "remove_priority": 2.2,
        "stage": "mid",
        "archetypes": ["midrange", "strength", "exhaust"],
        "roles": ["draw", "consistency", "burst"],
        "tier": "good",
        "pick_hint": "当你缺纯过牌、又希望顺手把攻击密度转成更顺的回合时，它是很实用的中期润滑牌。",
        "upgrade_hint": "如果牌组已经有不错的攻击浓度或能控制牌序，升级后会更容易把它打成高质量过牌。",
        "remove_hint": "当牌组后期已经有更稳定的纯过牌核心，或攻击密度明显下降时，它可以让位给更专精的组件。",
    },
    "InfernalBlade": {
        "aliases": ["地狱之刃"],
        "power_rating": 6.9,
        "upgrade_priority": 7.2,
        "remove_priority": 2.1,
        "stage": "mid",
        "archetypes": ["midrange", "strength"],
        "roles": ["consistency", "burst", "energy"],
        "tier": "good",
        "pick_hint": "它的本质是低成本换一次随机高质量进攻机会，适合想提速的中期铁甲。",
        "upgrade_hint": "升级后临时牌免费，能明显提高爆发回合的舒适度。",
        "remove_hint": "如果牌组更需要稳定而不是随机爆发，它就不是必须保留的牌。",
    },
    "SwordBoomerang": {
        "aliases": ["飞剑"],
        "power_rating": 6.6,
        "upgrade_priority": 6.8,
        "remove_priority": 2.6,
        "stage": "mid",
        "archetypes": ["strength"],
        "roles": ["attack", "burst", "finisher"],
        "tier": "good",
        "pick_hint": "多段攻击让它吃力量非常好，在力量路线里是朴素但高效的伤害兑现牌。",
        "upgrade_hint": "只要力量来源已经到位，它的升级收益就会相当直观。",
        "remove_hint": "不走力量时它只是普通输出；力量线成型时则常常值得留到中后期。",
    },
    "Thunderclap": {
        "aliases": ["闪电霹雳"],
        "power_rating": 7.1,
        "upgrade_priority": 7.2,
        "remove_priority": 2.2,
        "stage": "early",
        "archetypes": ["midrange", "strength", "vulnerable_engine"],
        "roles": ["aoe", "vulnerable", "attack", "consistency"],
        "tier": "good",
        "pick_hint": "群体易伤加少量群伤很适合铁甲前期提速，也能为后续的多段攻击和旋风斩铺路。",
        "upgrade_hint": "在多怪压力和易伤连段都很常见的阶段，它的升级并不亏。",
        "remove_hint": "当牌组已有更强的易伤覆盖或群伤体系时，它可以从功能位退出。",
    },
    "恶魔形态": {
        "aliases": ["DemonForm"],
        "power_rating": 8.0,
        "upgrade_priority": 8.5,
        "remove_priority": 1.0,
        "stage": "mid",
        "archetypes": ["strength"],
        "roles": ["scaling", "power"],
        "tier": "premium",
        "pick_hint": "上限很高，但前提是你能活过启动回合，所以别忽视防御和过牌。",
        "upgrade_hint": "力量路线成型时很值，没防御时不要只顾着升它。",
        "remove_hint": "力量线终局牌，不建议删。",
    },
    "剑刃旋风": {
        "aliases": ["Whirlwind", "旋风斩"],
        "power_rating": 7.8,
        "upgrade_priority": 8.0,
        "remove_priority": 1.5,
        "stage": "all",
        "archetypes": ["strength"],
        "roles": ["aoe", "finisher"],
        "tier": "premium",
        "pick_hint": "力量和额外能量一到位就会非常强，兼顾清场和终结。",
        "upgrade_hint": "力量线和能量线都很喜欢的升级目标。",
        "remove_hint": "强力收割牌，不建议轻易删除。",
    },
    "黑暗之拥": {
        "aliases": ["DarkEmbrace"],
        "power_rating": 8.8,
        "upgrade_priority": 8.5,
        "remove_priority": 0.5,
        "stage": "mid",
        "archetypes": ["exhaust", "big_burn_exhaust", "defense_loop"],
        "roles": ["draw", "exhaust_payoff"],
        "tier": "core",
        "pick_hint": "消耗体系的滚雪球来源之一，让启动件变成持续资源。",
        "upgrade_hint": "消耗体系里属于优先级很高的强化位。",
        "remove_hint": "成型核心，别删。",
    },
    "恶魔之焰": {
        "aliases": ["FiendFire", "灰烬打击"],
        "power_rating": 8.4,
        "upgrade_priority": 8.2,
        "remove_priority": 1.0,
        "stage": "mid",
        "archetypes": ["exhaust", "big_burn_exhaust", "defense_loop"],
        "roles": ["finisher", "exhaust_payoff"],
        "tier": "premium",
        "pick_hint": "能把一手废牌直接变成爆发输出，但更适合有过牌和回收能力的套牌。",
        "upgrade_hint": "消耗线常见强升级位。",
        "remove_hint": "体系收尾牌，不建议删。",
    },
    "凶恶": {
        "aliases": [],
        "power_rating": 6.8,
        "upgrade_priority": 6.2,
        "remove_priority": 2.4,
        "stage": "mid",
        "archetypes": ["strength", "vulnerable_engine"],
        "roles": ["draw", "consistency", "scaling"],
        "tier": "good",
        "pick_hint": "更像未来投资牌，只有低费易伤覆盖稳定时，它才会从卡手牌变成高上限运转件。",
        "upgrade_hint": "本体升级优先级不高，先确保易伤源和能量链条成型，再考虑继续投资。",
        "remove_hint": "如果牌组迟迟补不出稳定易伤，它就会偏空，可以作为转向时的调整位。",
        "good_with_cards": ["闪电霹雳", "挑衅", "上勾拳", "Shockwave", "Uppercut", "金桃"],
        "trap_cases": "只有高费易伤或易伤密度太稀时，它很容易又慢又卡，不该当成裸抓强牌。",
        "teaching_point": "凶恶真正吃的是低费易伤覆盖率，不是谁先拿到凶恶谁就算成型。",
    },
    "被遗忘的仪式": {
        "aliases": [],
        "power_rating": 7.5,
        "upgrade_priority": 8.1,
        "remove_priority": 1.8,
        "stage": "mid",
        "archetypes": ["exhaust", "strength", "self_harm", "defense_loop"],
        "roles": ["energy", "scaling", "combo"],
        "tier": "premium",
        "pick_hint": "很强的辅助加费件，但前提是牌组已经有启动条件和一定掌控力。",
        "upgrade_hint": "准备把它当主力加费件时，升级后的稳定性和收益都会明显改善。",
        "remove_hint": "只要牌组仍然依赖它补关键费用，就不该轻易删掉。",
        "good_with_cards": ["放血", "战斗专注", "战鼓", "燃烧契约", "重振精神", "跃跃欲试"],
        "trap_cases": "如果牌组既缺过牌又缺容错，只是单纯想靠它补费，常会把回合打散而不是打强。",
        "teaching_point": "加费件的价值取决于你能否把费用转成回合质量，而不是费用本身看起来很多。",
    },
    "薪火之源": {
        "aliases": ["星火"],
        "power_rating": 6.6,
        "upgrade_priority": 6.5,
        "remove_priority": 2.6,
        "stage": "late",
        "archetypes": ["midrange", "strength"],
        "roles": ["energy", "scaling"],
        "tier": "good",
        "pick_hint": "更适合中后期长线局，想靠它补常驻能量，前提是牌组已经有足够防线撑到价值兑现。",
        "upgrade_hint": "升级不是刚需，通常先把更直接的运转牌和保命牌处理好。",
        "remove_hint": "如果牌组后来转成短线爆发或轻循环，它往往会比核心启动件更先让位。",
    },
    "巨象": {
        "aliases": [],
        "power_rating": 7.1,
        "upgrade_priority": 6.4,
        "remove_priority": 2.1,
        "stage": "mid",
        "archetypes": ["block", "strength", "vulnerable_engine"],
        "roles": ["premium_block", "consistency"],
        "tier": "good",
        "pick_hint": "典型的条件防御牌，只要牌组能稳定挂易伤，就能把中后期很多危险回合压到可接受范围。",
        "upgrade_hint": "优先级不高，通常先处理负责挂易伤和维持运转的关键牌。",
        "remove_hint": "如果牌组缺少稳定易伤来源，它就只是偏笨重的防御件，路线偏离时可以再评估去留。",
        "good_with_cards": ["闪电霹雳", "挑衅", "上勾拳", "Shockwave", "Uppercut"],
        "trap_cases": "没有稳定易伤时它只是条件很苛刻的防御牌，不该被当成泛用厚防。",
        "teaching_point": "巨象强在让危险回合可控，前提是易伤覆盖要稳定，而不是只靠它自己站场。",
    },
    "挑衅": {
        "aliases": [],
        "power_rating": 6.4,
        "upgrade_priority": 7.0,
        "remove_priority": 2.7,
        "stage": "early",
        "archetypes": ["midrange", "strength", "vulnerable_engine"],
        "roles": ["block", "vulnerable", "consistency"],
        "tier": "good",
        "pick_hint": "更像易伤体系的廉价铺路件，本身数值一般，但能把凶恶和巨象这类条件牌抬到可用区间。",
        "upgrade_hint": "如果你已经在吃易伤联动，升级带来的节奏改善会比单看面板更实在。",
        "remove_hint": "没有易伤联动时它只是普通过渡牌，后期通常可以让给更高上限的功能位。",
        "good_with_cards": ["凶恶", "巨象", "上勾拳"],
        "trap_cases": "不走易伤联动时，它更像普通过渡牌，后期很难长期占住核心位。",
        "teaching_point": "挑衅的价值不在单卡面板，而在于它能把后续易伤收益牌从条件件变成可运转组件。",
    },
    "地狱狂徒": {
        "aliases": ["狂徒"],
        "power_rating": 6.2,
        "upgrade_priority": 7.8,
        "remove_priority": 2.8,
        "stage": "early",
        "archetypes": ["midrange"],
        "roles": ["energy", "burst", "attack"],
        "tier": "good",
        "pick_hint": "只能当前中期辅费和保节奏的过渡件看，攻击牌密度够高时能帮你顶住前中期费用压力。",
        "upgrade_hint": "如果准备继续用它过渡，升级带来的手感改善非常明显。",
        "remove_hint": "一旦牌组开始精简或攻击牌占比下降，它就会迅速掉出主轴。",
    },
    "跳跳欲试": {
        "aliases": ["跃跃欲试"],
        "power_rating": 6.7,
        "upgrade_priority": 7.6,
        "remove_priority": 2.7,
        "stage": "mid",
        "archetypes": ["midrange", "exhaust", "self_harm", "defense_loop"],
        "roles": ["energy", "combo", "consistency"],
        "tier": "good",
        "pick_hint": "更像配套型辅费件，只有在牌组已经有战鼓、放血或其他高上限连段时，它才会从花活变成提速器。",
        "upgrade_hint": "如果你准备把它当作中后期连段的一部分，升级后带来的费用舒适度会明显上升。",
        "remove_hint": "没有明确配套时它很容易空转，路线没往连段和大回合发展时可以作为调整位。",
        "good_with_cards": ["放血", "战鼓", "被遗忘的仪式", "燃烧契约", "重振精神"],
        "trap_cases": "没有明确连段和费用出口时，它常常只是在做不够赚的花活。",
        "teaching_point": "跃跃欲试不是泛用加费牌，它只在已经有高质量大回合框架时才算真正提速。",
    },
    "突破": {
        "aliases": ["Breakthrough"],
        "power_rating": 7.8,
        "upgrade_priority": 8.0,
        "remove_priority": 1.9,
        "stage": "early",
        "archetypes": ["self_harm", "midrange"],
        "roles": ["aoe", "burst", "finisher", "attack"],
        "tier": "premium",
        "pick_hint": "这是很扎实的前期 AOE 和卖血压制牌，既能处理群怪，也能顺手触发自伤体系的收益。",
        "upgrade_hint": "如果你前中期正靠它保血过图，升级带来的清场阈值提升会非常直接。",
        "remove_hint": "后期当牌组已有更成熟的群伤和终结结构时，它会从过渡强牌退成可替换位。",
    },
    "绯红披风": {
        "aliases": [],
        "power_rating": 7.0,
        "upgrade_priority": 6.8,
        "remove_priority": 2.4,
        "stage": "early",
        "archetypes": ["self_harm", "block", "midrange"],
        "roles": ["block", "premium_block", "consistency"],
        "tier": "good",
        "pick_hint": "本质是泛用厚防牌，额外的受伤代价在自伤线里反而能顺手转成收益，前中期保血能力很稳。",
        "upgrade_hint": "当你需要单卡扛住危险回合，又没有更高质量的绝对防御时，可以把它当成可接受的升级位。",
        "remove_hint": "如果后期防御已经由更强的核心件接管，或者不再需要自伤触发，它就可以慢慢让位。",
    },
    "战鼓": {
        "aliases": [],
        "power_rating": 7.6,
        "upgrade_priority": 6.8,
        "remove_priority": 1.9,
        "stage": "mid",
        "archetypes": ["exhaust", "midrange", "defense_loop", "big_burn_exhaust"],
        "roles": ["draw", "exhaust_core", "consistency"],
        "tier": "premium",
        "pick_hint": "能在有容错的环境里快速清理杂牌和状态牌，但越是单核、越怕误烧的牌组越要谨慎。",
        "upgrade_hint": "升级不是绝对刚需，先确保牌组里已经有头槌或其他回收工具再继续投资。",
        "remove_hint": "如果路线越来越依赖少数高价值核心牌，它会因误烧风险上升而变成可调整位。",
        "good_with_cards": ["头槌", "痛殴", "灰烬打击", "恶魔之焰", "重振精神"],
        "trap_cases": "如果牌组只有少数单核终端却没有回收工具，战鼓很可能先把赢牌手段烧掉。",
        "teaching_point": "战鼓强在受控精简，不在无脑烧牌；能不能把关键牌捞回来，决定了它是神卡还是事故源。",
    },
    "破灭": {
        "aliases": [],
        "power_rating": 7.7,
        "upgrade_priority": 8.1,
        "remove_priority": 1.7,
        "stage": "all",
        "archetypes": ["exhaust", "self_harm"],
        "roles": ["energy", "exhaust_core", "burst"],
        "tier": "premium",
        "pick_hint": "把加费和烧牌绑在一起，只要牌组已经有过牌跟进，就是很强的启动提速件。",
        "upgrade_hint": "明显吃升级，想把它当核心启动件时应尽早处理。",
        "remove_hint": "只要牌组仍在依赖它补费用和精简牌库，就不该随便删掉。",
    },
    "天柴": {
        "aliases": [],
        "power_rating": 7.2,
        "upgrade_priority": 6.4,
        "remove_priority": 2.6,
        "stage": "early",
        "archetypes": ["midrange", "exhaust", "self_harm", "big_burn_exhaust"],
        "roles": ["attack", "burst", "exhaust_core"],
        "tier": "good",
        "pick_hint": "它更像道中的强势过渡数值牌，能帮你迅速度过前中期输出压力，但不该被当成后期唯一终端。",
        "upgrade_hint": "升级不是最高优先级，通常先确保真正负责运转和保命的关键牌到位。",
        "remove_hint": "当牌组后期已经形成更成熟的终局结构时，它会从强过渡牌慢慢退成可替换位。",
        "good_with_cards": ["战鼓", "燃烧契约", "重振精神", "黑暗之拥"],
        "trap_cases": "如果把它当后期唯一终端，而不是过渡火力或大烧燃料，后面常会出现伤害不够。",
        "teaching_point": "天柴更像帮你过渡到成型牌组的强牌，而不是单靠一张就包办整局终结。",
    },
    "无情猛攻": {
        "aliases": [],
        "power_rating": 7.4,
        "upgrade_priority": 8.0,
        "remove_priority": 2.3,
        "stage": "early",
        "archetypes": ["midrange", "strength"],
        "roles": ["attack", "burst", "consistency"],
        "tier": "good",
        "pick_hint": "它属于前中期很强的过渡攻击件，费用效率高，适合拿来顶精英和多怪战的数值压力。",
        "upgrade_hint": "文档认为升级后的费用兑现很夸张，准备拿它扛前中期时，升级回报会非常直接。",
        "remove_hint": "后期当牌组不再缺这类纯数值过渡攻击时，它会自然让位给更高上限的终端。",
    },
    "金桃": {
        "aliases": [],
        "power_rating": 7.0,
        "upgrade_priority": 7.8,
        "remove_priority": 2.5,
        "stage": "early",
        "archetypes": ["midrange", "strength"],
        "roles": ["consistency", "burst", "energy"],
        "tier": "good",
        "pick_hint": "它更像高费攻击牌的启动加速器，能明显缓解前中期因为重型攻击太多而卡手的问题。",
        "upgrade_hint": "如果当前高费攻击浓度已经不低，升级后对起手节奏的改善会很明显。",
        "remove_hint": "当牌组逐渐转向轻循环或不再依赖高费攻击时，它比核心输出件更早退出主轴。",
        "good_with_cards": ["上勾拳", "痛击", "无情猛攻", "完美打击"],
        "trap_cases": "如果牌组走的是轻循环、控制或低费运转，它提供的加速会明显溢出。",
        "teaching_point": "金桃本质上是在帮高费攻击牌提前兑现，不是所有铁甲构筑都需要的泛用优质牌。",
    },
    "好勇斗狠": {
        "aliases": [],
        "power_rating": 7.6,
        "upgrade_priority": 6.9,
        "remove_priority": 2.1,
        "stage": "early",
        "archetypes": ["midrange", "strength", "exhaust", "pain_core"],
        "roles": ["draw", "upgrade", "consistency"],
        "tier": "premium",
        "pick_hint": "它不只是敲位补丁，本质上还是持续改善手牌质量的运转件，前中期缺运转时很值得拿。",
        "upgrade_hint": "如果你已经打算靠它补节奏和提升核心牌质量，升级后的稳定性会更好。",
        "remove_hint": "只要牌组还在依赖它维持过牌和核心单卡质量，它通常不该太早离队。",
    },
    "倾泻": {
        "aliases": ["青蟹"],
        "power_rating": 6.8,
        "upgrade_priority": 8.0,
        "remove_priority": 2.7,
        "stage": "late",
        "archetypes": ["exhaust", "midrange"],
        "roles": ["draw", "burst", "consistency"],
        "tier": "good",
        "pick_hint": "这是高风险高回报的大过牌工具，只有在牌组已经有很强的容错和连段规划时，才会真正变成引擎而不是事故源。",
        "upgrade_hint": "如果决定围绕它打大回合，升级优先级会明显抬高。",
        "remove_hint": "当牌组掌控力不够、或者无法承担大过牌带来的波动时，它就是最该被收掉的花活位。",
    },
    "践踏": {
        "aliases": [],
        "power_rating": 5.9,
        "upgrade_priority": 5.8,
        "remove_priority": 3.2,
        "stage": "early",
        "archetypes": ["midrange", "strength"],
        "roles": ["aoe", "burst"],
        "tier": "ok",
        "pick_hint": "它是条件比较苛刻的 AOE 牌，只有在牌组本来就很擅长连续出攻击、且能承担断防风险时才值得考虑。",
        "upgrade_hint": "升级能稍微改善阈值，但通常不值得压过更稳定的运转或保命牌。",
        "remove_hint": "一旦牌组不再满足它的连段条件，它会很快从可用过渡牌掉成离题位。",
    },
    "双发": {
        "aliases": [],
        "power_rating": 3.2,
        "upgrade_priority": 2.0,
        "remove_priority": 6.8,
        "stage": "late",
        "archetypes": [],
        "roles": ["burst"],
        "tier": "skip",
        "pick_hint": "文档共识偏弱，它对牌组要求高、回报又不稳定，常规对局通常不值得专门为它留位置。",
        "upgrade_hint": "除非已经有非常明确的高费终端配合，否则不建议把升级资源投在它身上。",
        "remove_hint": "如果它进了牌组却没有稳定配套，通常可以视为优先处理的离题卡。",
    },
    "Devour": {
        "aliases": ["吞噬", "吃人"],
        "power_rating": 7.6,
        "upgrade_priority": 6.4,
        "remove_priority": 2.0,
        "stage": "early",
        "archetypes": ["midrange", "strength"],
        "roles": ["scaling", "finisher", "consistency"],
        "tier": "premium",
        "pick_hint": "它的价值在于长期抬高血量上限，只要路线还能稳定多打小怪并安全收人头，就能把劣势局慢慢撑回来。",
        "upgrade_hint": "不是最急的升级位，通常先保证能稳定吃到人头，再考虑继续投资。",
        "remove_hint": "成长收益贯穿整局，只要还能吃到价值，它通常不是优先删掉的牌。",
    },
    "火瓶": {
        "aliases": [],
        "power_rating": 6.9,
        "upgrade_priority": 5.8,
        "remove_priority": 2.8,
        "stage": "early",
        "archetypes": ["block", "midrange"],
        "roles": ["premium_block", "consistency"],
        "tier": "good",
        "pick_hint": "它更像对策防御牌，面对多段小怪或高频连打环境时价值会明显抬高，能补足前中期防线短板。",
        "upgrade_hint": "升级收益一般，除非当前局面就是被多段伤害持续压血，否则不必抢着处理。",
        "remove_hint": "如果后面怪物环境不再需要它的对策价值，它会比泛用核心防牌更早退出主轴。",
    },
    "Brand": {
        "aliases": ["烙印"],
        "power_rating": 7.0,
        "upgrade_priority": 5.9,
        "remove_priority": 2.3,
        "stage": "mid",
        "archetypes": ["self_harm", "exhaust", "strength"],
        "roles": ["scaling", "exhaust_core", "consistency"],
        "tier": "good",
        "pick_hint": "0 费、稳定自伤、还能顺手处理手里的废牌，是很优秀的辅烧兼自伤触发器。",
        "upgrade_hint": "本体不是最急的升级位，通常先把真正负责过牌、加费和保命的关键牌处理好。",
        "remove_hint": "如果牌组还在依赖它稳定触发自伤和烧牌收益，就不该轻易删掉。",
    },
    "凌虐": {
        "aliases": [],
        "power_rating": 5.4,
        "upgrade_priority": 4.8,
        "remove_priority": 3.7,
        "stage": "mid",
        "archetypes": ["midrange", "strength"],
        "roles": ["attack", "premium_block"],
        "tier": "ok",
        "pick_hint": "它是比较偏场景的金卡，只在需要处理单体高压、且牌组有办法解决费用和节奏问题时才值得考虑。",
        "upgrade_hint": "除非你已经确认会长期用它应对特定大伤回合，否则升级优先级不高。",
        "remove_hint": "泛用性不足是它最大问题，正常局面下往往会比核心单卡更早被换掉。",
    },
    "契约终结": {
        "aliases": [],
        "power_rating": 3.0,
        "upgrade_priority": 1.5,
        "remove_priority": 6.7,
        "stage": "all",
        "archetypes": [],
        "roles": ["burst"],
        "tier": "skip",
        "pick_hint": "文档对它的评价明显偏弱，认为它既尴尬又缺乏泛用价值，正常对局不值得为它占金卡位。",
        "upgrade_hint": "不建议投入升级资源。",
        "remove_hint": "如果它进入牌组却长期没有明确作用，可以视作较优先的清理对象。",
    },
    "预备打击": {
        "aliases": [],
        "power_rating": 3.8,
        "upgrade_priority": 2.5,
        "remove_priority": 5.8,
        "stage": "early",
        "archetypes": ["midrange"],
        "roles": ["attack"],
        "tier": "skip",
        "pick_hint": "更像一层被迫补输出时的下位过渡牌，只在奖励极差且必须补点即时战力时才勉强考虑。",
        "upgrade_hint": "通常不值得为这种低质量过渡攻击浪费篝火。",
        "remove_hint": "一旦有更像样的输出牌进组，它就属于很自然的处理对象。",
    },
    "余烬": {
        "aliases": ["于禁"],
        "power_rating": 2.8,
        "upgrade_priority": 1.3,
        "remove_priority": 6.4,
        "stage": "all",
        "archetypes": [],
        "roles": ["attack"],
        "tier": "skip",
        "pick_hint": "文档结论很明确，这是一张低下限、低回报的混子牌，正常构筑里没有主动抓取理由。",
        "upgrade_hint": "不建议升级。",
        "remove_hint": "如果它已经占了牌位，通常应尽快被更高质量的牌替换掉。",
    },
    "Dismantle": {
        "aliases": ["拆卸"],
        "power_rating": 4.9,
        "upgrade_priority": 3.8,
        "remove_priority": 4.8,
        "stage": "early",
        "archetypes": ["midrange"],
        "roles": ["attack", "consistency"],
        "tier": "ok",
        "pick_hint": "它只能算带一点附加功能的低强度过渡牌，真正价值取决于你是否确实缺这类小工具位。",
        "upgrade_hint": "除非当前正好很缺这一档的小功能牌，否则一般不值得投入升级。",
        "remove_hint": "当牌组开始收束后，它往往会因为上限太低而最先被换掉。",
    },
    "破机": {
        "aliases": [],
        "power_rating": 2.6,
        "upgrade_priority": 1.2,
        "remove_priority": 6.9,
        "stage": "all",
        "archetypes": [],
        "roles": ["attack"],
        "tier": "skip",
        "pick_hint": "文档评价很差，认为它是高代价、低回报的劣质金位，常规局面下应默认直接跳过。",
        "upgrade_hint": "不建议升级这类低效金卡。",
        "remove_hint": "如果已经进组且始终没有明确贡献，通常应尽快清掉。",
    },
    "Tremble": {
        "aliases": ["颤栗"],
        "power_rating": 5.8,
        "upgrade_priority": 5.7,
        "remove_priority": 3.5,
        "stage": "early",
        "archetypes": ["midrange", "strength"],
        "roles": ["vulnerable", "consistency"],
        "tier": "ok",
        "pick_hint": "它更像一张条件一般的易伤工具牌，只有在你确实缺低费挂易伤、且收益牌能跟上的时候才有补位价值。",
        "upgrade_hint": "升级回报普通，通常排在更稳定的运转牌和保命牌后面。",
        "remove_hint": "当牌组已有更成熟的易伤来源时，它会自然退出功能位。",
    },
    "残酷": {
        "aliases": [],
        "power_rating": 2.9,
        "upgrade_priority": 1.4,
        "remove_priority": 6.5,
        "stage": "late",
        "archetypes": ["strength"],
        "roles": ["burst"],
        "tier": "skip",
        "pick_hint": "它的适用面很窄，只在极少数已经成型的大卡爆发路线里才有勉强补位价值，常规对局默认跳过。",
        "upgrade_hint": "除非已经明确是那条特化路线，否则不建议投入升级资源。",
        "remove_hint": "如果拿了却没有对应配套，它通常会成为优先处理的窄用金卡。",
    },
    "Dominate": {
        "aliases": ["主宰"],
        "power_rating": 3.6,
        "upgrade_priority": 2.4,
        "remove_priority": 5.9,
        "stage": "late",
        "archetypes": ["strength"],
        "roles": ["scaling"],
        "tier": "skip",
        "pick_hint": "它节奏慢、当下战力差，只有在长线 Boss 局且牌组已有稳定防线时才有一点补慢速上限的意义。",
        "upgrade_hint": "常规局面不建议为这种慢成长牌投入升级。",
        "remove_hint": "如果牌组需要的是即时战力或更稳定的成长，它会比核心力量牌更早被淘汰。",
    },
    "熔融之拳": {
        "aliases": [],
        "power_rating": 5.0,
        "upgrade_priority": 5.0,
        "remove_priority": 5.0,
        "stage": "all",
        "archetypes": [],
        "roles": ["unknown"],
        "tier": "unknown",
        "pick_hint": "本地攻略库未收录这张牌的稳定评价，暂时只能把它视为待确认新卡。",
        "upgrade_hint": "效果不明前不要急着围绕它投入升级资源。",
        "remove_hint": "如果它长期表现平庸，再考虑处理。",
    },
    "咆哮": {
        "aliases": ["带变咆哮"],
        "power_rating": 1.5,
        "upgrade_priority": 1.0,
        "remove_priority": 8.5,
        "stage": "all",
        "archetypes": [],
        "roles": ["unknown"],
        "tier": "skip",
        "pick_hint": "本地攻略把它视为意义不明的负收益卡，正常局面没有主动抓取理由。",
        "upgrade_hint": "不建议为它投入篝火资源。",
        "remove_hint": "如果它长期占位，通常应尽快处理掉。",
    },
    "岩石铠甲": {
        "aliases": [],
        "power_rating": 2.0,
        "upgrade_priority": 1.5,
        "remove_priority": 7.8,
        "stage": "all",
        "archetypes": [],
        "roles": ["block"],
        "tier": "skip",
        "pick_hint": "文档评价非常低，认为它的防御效率和稳定性都不足以承担二代的真实压力，通常直接跳过。",
        "upgrade_hint": "不值得投入升级。",
        "remove_hint": "如果牌组里有它且明显拖累抽牌质量，可以尽早处理。",
    },
    "焚烧": {
        "aliases": [],
        "power_rating": 1.8,
        "upgrade_priority": 1.2,
        "remove_priority": 8.0,
        "stage": "all",
        "archetypes": [],
        "roles": ["aoe"],
        "tier": "skip",
        "pick_hint": "高费但数值质量太低，既不能承担终端，也不值得作为过渡群伤，常规局面应直接跳过。",
        "upgrade_hint": "不建议升级这类低质量高费牌。",
        "remove_hint": "如果它占着高费位却没有明显战斗贡献，通常可以优先清理。",
    },
    "擒拿": {
        "aliases": [],
        "power_rating": 1.9,
        "upgrade_priority": 1.3,
        "remove_priority": 7.9,
        "stage": "all",
        "archetypes": [],
        "roles": ["attack"],
        "tier": "skip",
        "pick_hint": "攻略评价它为低质量高费单卡，既不稳定也不具备后期价值，正常情况下没有拿取必要。",
        "upgrade_hint": "不建议投入升级资源。",
        "remove_hint": "如果它在牌组里长期卡手，可以作为可优先删掉的离题牌。",
    },
}


def _build_alias_index() -> dict[str, str]:
    alias_index: dict[str, str] = {}
    for canonical_name, guide in CARD_GUIDES.items():
        alias_index[_normalize_text(canonical_name)] = canonical_name
        for alias in guide.get("aliases", []):
            alias_index[_normalize_text(alias)] = canonical_name

    # Prefer verified in-game Chinese names over older placeholder entries.
    alias_index[_normalize_text("岿然不动")] = "铁壁"
    alias_index[_normalize_text("彼岸咆哮")] = "HowlFromBeyond"
    alias_index[_normalize_text("震荡波")] = "Shockwave"
    alias_index[_normalize_text("岩石铠甲")] = "StoneArmor"
    alias_index[_normalize_text("金属化")] = "Metallicize"
    alias_index[_normalize_text("火焰屏障")] = "烈焰屏障"
    alias_index[_normalize_text("双重打击")] = "TwinStrike"
    alias_index[_normalize_text("双发")] = "TwinStrike"
    alias_index[_normalize_text("御血术")] = "Hemokinesis"
    alias_index[_normalize_text("势不可当")] = "Juggernaut"
    alias_index[_normalize_text("暴走")] = "Rampage"
    alias_index[_normalize_text("残酷")] = "Cruelty"
    alias_index[_normalize_text("好勇斗狠")] = "Aggression"
    alias_index[_normalize_text("地狱狂徒")] = "Hellraiser"

    alias_index[_normalize_text("Shockwave")] = "Shockwave"
    alias_index[_normalize_text("Uppercut")] = "Uppercut"
    alias_index[_normalize_text("Headbutt")] = "Headbutt"
    alias_index[_normalize_text("Thunderclap")] = "Thunderclap"
    alias_index[_normalize_text("Rupture")] = "Rupture"
    return alias_index


CARD_ALIAS_INDEX = _build_alias_index()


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


def _normalize_reference_rarity(value: Any) -> str:
    normalized = _normalize_text(value)
    mapping = {
        "starter": "starter",
        "basic": "starter",
        "common": "common",
        "uncommon": "uncommon",
        "rare": "rare",
        "ancient": "ancient",
        "event": "event",
        "quest": "quest",
        "status": "status",
        "curse": "curse",
    }
    return mapping.get(normalized, "common")


def _normalize_reference_type(value: Any) -> str:
    normalized = _normalize_text(value)
    mapping = {
        "attack": "attack",
        "skill": "skill",
        "power": "power",
        "status": "status",
        "curse": "curse",
        "quest": "quest",
    }
    return mapping.get(normalized, "")


def _reference_roles(card_type: str, rarity: str) -> list[str]:
    roles: list[str] = []
    type_key = _normalize_reference_type(card_type)
    rarity_key = _normalize_reference_rarity(rarity)

    if type_key == "attack":
        roles.append("attack")
    elif type_key == "skill":
        roles.append("consistency")
    elif type_key == "power":
        roles.append("scaling")
    elif type_key in {"status", "curse", "quest"}:
        roles.append("basic")

    if rarity_key == "starter" and "basic" not in roles:
        roles.append("basic")

    return roles or ["unknown"]


def _reference_power_rating(rarity: str, card_type: str) -> float:
    rarity_key = _normalize_reference_rarity(rarity)
    type_key = _normalize_reference_type(card_type)
    rating = REFERENCE_POWER_RATING.get(rarity_key, 5.0)
    if type_key == "power":
        rating += 0.3
    elif type_key == "status":
        rating = min(rating, 0.2)
    elif type_key == "curse":
        rating = min(rating, 0.1)
    return round(rating, 1)


def _reference_upgrade_priority(rarity: str, card_type: str) -> float:
    rarity_key = _normalize_reference_rarity(rarity)
    type_key = _normalize_reference_type(card_type)
    priority = REFERENCE_UPGRADE_PRIORITY.get(rarity_key, 5.0)
    if type_key == "power":
        priority += 0.4
    return round(priority, 1)


def _reference_remove_priority(rarity: str, card_type: str) -> float:
    rarity_key = _normalize_reference_rarity(rarity)
    type_key = _normalize_reference_type(card_type)
    if type_key == "curse":
        return 9.8
    if type_key == "status":
        return 9.5
    return round(REFERENCE_REMOVE_PRIORITY.get(rarity_key, 5.0), 1)


def _extract_behavior_number(text: str, key: str) -> int | None:
    if not text:
        return None
    match = re.search(rf"{re.escape(key)}\(([-]?\d+)m?", text)
    if not match:
        return None
    try:
        return int(match.group(1))
    except Exception:
        return None


def _extract_power_number(text: str, power_name: str) -> int | None:
    if not text:
        return None
    match = re.search(rf"PowerVar<[^>]*{re.escape(power_name)}[^>]*>\(([-]?\d+)m?", text)
    if not match:
        return None
    try:
        return int(match.group(1))
    except Exception:
        return None


def _build_behavior_summary(metadata_text: str, behavior: dict[str, Any] | None) -> str:
    if not isinstance(behavior, dict):
        return f"STS2 离线资料识别为 {metadata_text}。"

    vars_text = str(behavior.get("vars", "")).strip()
    commands_text = str(behavior.get("commands", "")).strip()
    pieces: list[str] = []

    damage = _extract_behavior_number(vars_text, "DamageVar")
    if "DamageCmd.Attack" in commands_text:
        pieces.append(f"造成{damage}点伤害" if damage is not None else "造成伤害")

    block = _extract_behavior_number(vars_text, "BlockVar")
    if "CreatureCmd.GainBlock" in commands_text:
        pieces.append(f"获得{block}点格挡" if block is not None else "获得格挡")

    draw = _extract_behavior_number(vars_text, "CardsVar")
    if "CardPileCmd.Draw" in commands_text:
        pieces.append(f"抽{draw}张牌" if draw is not None else "抽牌")

    energy = _extract_behavior_number(vars_text, "EnergyVar")
    if "PlayerCmd.GainEnergy" in commands_text:
        pieces.append(f"获得{energy}点能量" if energy is not None else "获得能量")

    vulnerable = _extract_power_number(vars_text, "VulnerablePower")
    if "VulnerablePower" in commands_text:
        pieces.append(f"施加{vulnerable}层易伤" if vulnerable is not None else "施加易伤")

    weak = _extract_power_number(vars_text, "WeakPower")
    if "WeakPower" in commands_text:
        pieces.append(f"施加{weak}层虚弱" if weak is not None else "施加虚弱")

    strength = _extract_power_number(vars_text, "StrengthPower")
    if "StrengthPower" in vars_text or "DemonFormPower" in commands_text:
        if "DemonFormPower" in commands_text:
            pieces.append(f"提供力量成长（数值 {strength}）" if strength is not None else "提供力量成长")
        elif strength is not None:
            pieces.append(f"提供{strength}点力量")
        else:
            pieces.append("提供力量")

    if "CardCmd.Exhaust" in commands_text:
        pieces.append("涉及消耗牌")

    if "CardCmd.Upgrade" in commands_text or "FromHandForUpgrade" in commands_text:
        pieces.append("可以升级手牌")

    if not pieces:
        return f"STS2 离线资料识别为 {metadata_text}，且行为表已记录该牌效果。"

    return f"STS2 离线资料识别为 {metadata_text}；行为表显示它会" + "、".join(pieces[:4]) + "。"


def _behavior_roles(card_type: str, rarity: str, target_type: str, behavior: dict[str, Any] | None) -> list[str]:
    roles = set(_reference_roles(card_type, rarity))
    if not isinstance(behavior, dict):
        return list(roles or {"unknown"})

    vars_text = str(behavior.get("vars", "")).strip()
    commands_text = str(behavior.get("commands", "")).strip()
    normalized_target = _normalize_text(target_type)

    if "DamageCmd.Attack" in commands_text:
        roles.add("attack")
    if "CardPileCmd.Draw" in commands_text:
        roles.update({"draw", "consistency"})
    if "CardPileCmd.Add" in commands_text or "CardSelectCmd.FromSimpleGrid" in commands_text:
        roles.add("consistency")
    if "CreatureCmd.GainBlock" in commands_text:
        roles.add("block")
        block = _extract_behavior_number(vars_text, "BlockVar")
        if isinstance(block, int) and block >= 10:
            roles.add("premium_block")
    if "PlayerCmd.GainEnergy" in commands_text:
        roles.add("energy")
    if "VulnerablePower" in commands_text:
        roles.add("vulnerable")
    if "WeakPower" in commands_text:
        roles.add("premium_block")
    if "CardCmd.Exhaust" in commands_text:
        roles.add("exhaust_core")
    if "DarkEmbracePower" in commands_text or "FeelNoPainPower" in commands_text:
        roles.add("exhaust_payoff")
    if "CorruptionPower" in commands_text:
        roles.update({"exhaust_core", "scaling"})
    if "StrengthPower" in vars_text or "DemonFormPower" in commands_text or "PowerCmd.Apply<StrengthPower>" in commands_text:
        roles.add("scaling")
    if "CalculatedDamageVar" in vars_text and "CreatureCmd.GainBlock" in commands_text:
        roles.update({"block_payoff", "finisher"})
    if normalized_target == "allenemies":
        roles.add("aoe")
        if "DamageCmd.Attack" in commands_text:
            roles.add("finisher")

    return list(roles or {"unknown"})


def _roles_to_reference_archetypes(roles: list[str]) -> list[str]:
    role_set = set(roles)
    archetypes: list[str] = []
    if role_set & {"draw", "consistency", "vulnerable", "attack", "premium_block", "energy"}:
        archetypes.append("midrange")
    if role_set & {"block", "premium_block", "block_payoff"}:
        archetypes.append("block")
    if role_set & {"exhaust_core", "exhaust_payoff"}:
        archetypes.append("exhaust")
    if role_set & {"scaling", "vulnerable", "aoe"}:
        archetypes.append("strength")
    return archetypes


def _reference_tier_from_roles(rarity: str, card_type: str, roles: list[str]) -> str:
    rarity_key = _normalize_reference_rarity(rarity)
    type_key = _normalize_reference_type(card_type)
    role_set = set(roles)

    if type_key in {"curse", "status"}:
        return "skip"
    if not role_set or role_set == {"unknown"}:
        return "unknown"

    if {"exhaust_core", "exhaust_payoff"} <= role_set:
        return "core"
    if "scaling" in role_set and type_key == "power" and rarity_key in {"rare", "ancient"}:
        return "core"

    score = 0.0
    score += {
        "starter": 0.0,
        "common": 0.6,
        "uncommon": 1.0,
        "rare": 1.3,
        "ancient": 1.5,
        "event": 0.7,
    }.get(rarity_key, 0.4)
    score += {
        "attack": 0.2,
        "skill": 0.5,
        "power": 0.8,
    }.get(type_key, 0.0)

    for role in role_set:
        score += {
            "draw": 0.9,
            "consistency": 0.8,
            "energy": 0.9,
            "premium_block": 0.8,
            "block_payoff": 0.8,
            "exhaust_core": 0.7,
            "exhaust_payoff": 1.0,
            "scaling": 0.9,
            "vulnerable": 0.6,
            "aoe": 0.4,
            "burst": 0.6,
            "block": 0.4,
        }.get(role, 0.0)

    if score >= 3.8:
        return "premium"
    if score >= 2.1:
        return "good"
    if score <= 0.8:
        return "skip"
    return "unknown"


def _build_reference_card_guide(card_name: Any, canonical_name: str) -> dict[str, Any] | None:
    payload = _extract_card_payload(card_name)
    reference = lookup_card_reference(payload.get("card_id") or payload.get("name"))
    if not reference:
        return None

    display_name = payload.get("name") or canonical_name or reference.get("name") or "未知卡牌"
    rarity = payload.get("rarity") or reference.get("rarity") or "Common"
    card_type = payload.get("card_type") or reference.get("card_type") or "Skill"
    target_type = payload.get("target_type") or reference.get("target") or ""
    energy_cost = payload.get("energy_cost")

    metadata_parts = []
    if isinstance(energy_cost, int):
        metadata_parts.append(f"{energy_cost}费")
    elif str(reference.get("cost", "")).strip():
        metadata_parts.append(f"{reference['cost']}费")
    if str(rarity).strip():
        metadata_parts.append(str(rarity).strip())
    if str(card_type).strip():
        metadata_parts.append(str(card_type).strip())
    if str(target_type).strip() and str(target_type).strip().lower() != "none":
        metadata_parts.append(f"目标:{str(target_type).strip()}")

    metadata_text = "，".join(metadata_parts) if metadata_parts else "离线资料可识别"
    behavior = lookup_card_behavior_reference(payload.get("card_id") or reference.get("name") or payload.get("name"))
    roles = _behavior_roles(card_type, rarity, target_type, behavior)
    archetypes = _roles_to_reference_archetypes(roles)
    fact_summary = _build_behavior_summary(metadata_text, behavior)
    upgrades_text = str((behavior or {}).get("upgrades", "")).strip()
    return {
        "name": display_name,
        "aliases": [reference["name"]] if reference.get("name") and reference.get("name") != display_name else [],
        "power_rating": _reference_power_rating(rarity, card_type),
        "upgrade_priority": _reference_upgrade_priority(rarity, card_type),
        "remove_priority": _reference_remove_priority(rarity, card_type),
        "stage": "all",
        "archetypes": archetypes,
        "roles": roles,
        "tier": _reference_tier_from_roles(rarity, card_type, roles),
        "pick_hint": fact_summary + " 先按 STS2 事实层做保守评估，不补不存在的效果。",
        "upgrade_hint": (
            fact_summary + (f" 升级条目已在 STS2 行为表登记：{upgrades_text}。" if upgrades_text else " 升级收益细节只在 STS2 行为表中登记，先不额外脑补。")
        ),
        "remove_hint": "这张牌已有 STS2 离线事实资料，但还没有更细的本地攻略结论。去留先根据当前牌组方向和实战表现判断。",
        "source": "sts2_reference",
    }


def canonicalize_card_name(card_name: Any) -> str:
    payload = _extract_card_payload(card_name)
    raw_name = payload.get("name", "")
    raw_key = _normalize_text(raw_name)
    if raw_key in CARD_ALIAS_INDEX:
        return CARD_ALIAS_INDEX[raw_key]

    stripped_name = str(raw_name or "").rstrip("+").strip()
    stripped_key = _normalize_text(stripped_name)
    if stripped_key in CARD_ALIAS_INDEX:
        return CARD_ALIAS_INDEX[stripped_key]

    reference = lookup_card_reference(payload.get("card_id"))
    if reference and reference.get("name"):
        reference_name = str(reference.get("name", "")).strip()
        reference_key = _normalize_text(reference_name)
        if reference_key in CARD_ALIAS_INDEX:
            return CARD_ALIAS_INDEX[reference_key]
        if raw_name:
            return raw_name
        return reference_name

    if not raw_name:
        return ""
    return raw_name


def get_phase_key(floor: int) -> str:
    if floor <= PHASE_PLAYBOOK["early"]["floor_max"]:
        return "early"
    if floor <= PHASE_PLAYBOOK["mid"]["floor_max"]:
        return "mid"
    return "late"


def get_phase_guide(floor: int) -> dict[str, Any]:
    return PHASE_PLAYBOOK[get_phase_key(floor)]


def get_card_guide(card_name: Any) -> dict[str, Any]:
    canonical_name = canonicalize_card_name(card_name)
    guide = CARD_GUIDES.get(canonical_name)
    if guide:
        base_guide = {
            "name": canonical_name,
            "source": "manual",
            **guide,
        }
        if str(base_guide.get("tier", "unknown")) != "unknown":
            return base_guide

        reference_guide = _build_reference_card_guide(card_name, canonical_name)
        if reference_guide:
            merged_aliases = list(
                dict.fromkeys(list(base_guide.get("aliases", [])) + list(reference_guide.get("aliases", [])))
            )
            return {
                **reference_guide,
                "name": canonical_name or str(reference_guide.get("name", "")).strip(),
                "aliases": merged_aliases,
                "source": "manual+sts2_reference",
            }
        return base_guide

    reference_guide = _build_reference_card_guide(card_name, canonical_name)
    if reference_guide:
        return reference_guide

    return {
        "name": canonical_name or str(card_name or "").strip() or "未知卡牌",
        "aliases": [],
        "power_rating": 5.0,
        "upgrade_priority": 5.0,
        "remove_priority": 5.0,
        "stage": "all",
        "archetypes": [],
        "roles": ["unknown"],
        "tier": "unknown",
        "pick_hint": "本地攻略库未收录这张牌的稳定评价，暂按通用强度处理。",
        "upgrade_hint": "本地攻略库未收录，升级优先级暂时未知。",
        "remove_hint": "本地攻略库未收录，先观察实战表现再决定去留。",
        "source": "fallback",
    }


def _archetype_score_from_deck(deck_names: list[str]) -> Counter:
    scores: Counter = Counter()
    for raw_name in deck_names:
        guide = get_card_guide(raw_name)
        roles = set(str(role).strip() for role in list(guide.get("roles", []) or []) if str(role).strip())
        if roles & {"basic", "starter"}:
            continue
        tier = str(guide.get("tier", "unknown"))
        weight = 2 if tier in {"core", "premium"} else 1
        for archetype in guide.get("archetypes", []):
            scores[archetype] += weight
    return scores


def _detailed_archetype_score_from_deck(deck_names: list[str], base_scores: Counter) -> Counter:
    scores: Counter = Counter()
    deck_size = len(deck_names)

    vulnerable_sources = _count_matching_cards(deck_names, ["闪电霹雳", "挑衅", "上勾拳", "Shockwave", "Uppercut", "痛击"])
    vulnerable_payoffs = _count_matching_cards(deck_names, ["凶恶", "巨象"])
    if vulnerable_sources >= 2 and vulnerable_payoffs >= 1:
        scores["vulnerable_engine"] += vulnerable_sources * 2 + vulnerable_payoffs * 3
        scores["vulnerable_engine"] += base_scores.get("strength", 0) * 0.4
        scores["vulnerable_engine"] += base_scores.get("midrange", 0) * 0.2
        if _count_matching_cards(deck_names, ["凶恶"]) >= 1:
            scores["vulnerable_engine"] += 2
        if _count_matching_cards(deck_names, ["巨象"]) >= 1:
            scores["vulnerable_engine"] += 1

    pain_support = _count_matching_cards(deck_names, ["头槌", "好勇斗狠", "坚定不移", "杂耍", "重振精神", "战斗专注"])
    if _count_matching_cards(deck_names, ["痛殴"]) >= 1:
        scores["pain_core"] += 4 + pain_support * 2
        scores["pain_core"] += base_scores.get("midrange", 0) * 0.2
        scores["pain_core"] += base_scores.get("strength", 0) * 0.2
        if _count_matching_cards(deck_names, ["头槌"]) >= 1:
            scores["pain_core"] += 2
        if deck_size and deck_size <= 18:
            scores["pain_core"] += 1
        if deck_size >= 30:
            scores["pain_core"] -= 1

    loop_engine = _count_matching_cards(
        deck_names,
        ["燃烧契约", "放血", "战斗专注", "剑柄打击", "重振精神", "战鼓", "无惧疼痛", "天才", "祭品", "跃跃欲试", "被遗忘的仪式"],
    )
    loop_finishers = _count_matching_cards(deck_names, ["全身撞击", "痛殴", "灰烬打击"])
    if loop_engine >= 3 and _count_matching_cards(deck_names, ["燃烧契约", "放血", "战斗专注", "剑柄打击", "战鼓", "重振精神"]) >= 3:
        scores["defense_loop"] += loop_engine + loop_finishers * 2
        scores["defense_loop"] += base_scores.get("exhaust", 0) * 0.6
        scores["defense_loop"] += base_scores.get("block", 0) * 0.6
        if _count_matching_cards(deck_names, ["放血", "祭品", "跃跃欲试", "被遗忘的仪式"]) >= 1:
            scores["defense_loop"] += 2
        if _count_matching_cards(deck_names, ["重振精神", "无惧疼痛", "坚定不移", "全身撞击"]) >= 2:
            scores["defense_loop"] += 2

    burn_engine = _count_matching_cards(deck_names, ["天柴", "战鼓", "燃烧契约", "天才", "黑暗之拥", "灰烬打击", "重振精神", "杂耍"])
    if burn_engine >= 3 and _count_matching_cards(deck_names, ["天柴", "战鼓", "灰烬打击"]) >= 1:
        scores["big_burn_exhaust"] += burn_engine
        scores["big_burn_exhaust"] += base_scores.get("exhaust", 0) * 0.7
        if _count_matching_cards(deck_names, ["天柴", "战鼓"]) >= 1:
            scores["big_burn_exhaust"] += 2
        if _count_matching_cards(deck_names, ["灰烬打击"]) >= 1:
            scores["big_burn_exhaust"] += 2

    return scores


def get_snapshot_archetype_match_keys(snapshot: dict[str, Any] | None) -> list[str]:
    if not isinstance(snapshot, dict):
        return ["midrange"]
    keys = list(snapshot.get("archetype_match_keys", []) or [])
    if keys:
        return list(dict.fromkeys(str(item).strip() for item in keys if str(item).strip()))
    return _archetype_match_keys(str(snapshot.get("primary_archetype_key", "midrange")))


def get_snapshot_support_cards(snapshot: dict[str, Any] | None) -> list[str]:
    if not isinstance(snapshot, dict):
        return []
    support_cards = list(snapshot.get("support_cards", []) or [])
    result: list[str] = []
    for card_name in support_cards:
        canonical_name = canonicalize_card_name(card_name) or str(card_name).strip()
        if canonical_name:
            result.append(canonical_name)
    return list(dict.fromkeys(result))


def _infer_secondary_archetype(primary_key: str, scores: Counter) -> str | None:
    primary_score = float(scores.get(primary_key, 0) or 0)
    if primary_score <= 0:
        return None

    for candidate_key, candidate_score in scores.most_common():
        if candidate_key == primary_key or candidate_key not in DETAILED_ARCHETYPE_KEYS:
            continue
        if float(candidate_score) >= max(8.0, primary_score * 0.7):
            return candidate_key
    return None


def infer_primary_archetype(deck_names: list[str]) -> tuple[str, Counter]:
    base_scores = _archetype_score_from_deck(deck_names)
    detailed_scores = _detailed_archetype_score_from_deck(deck_names, base_scores)
    scores = Counter(base_scores)
    scores.update(detailed_scores)
    if not scores:
        return "midrange", scores
    self_harm_score = scores.get("self_harm", 0)
    strength_score = scores.get("strength", 0)
    if self_harm_score >= 3 and self_harm_score == strength_score:
        return "self_harm", scores
    if detailed_scores:
        detailed_key, detailed_score = detailed_scores.most_common(1)[0]
        if detailed_score >= 6:
            return detailed_key, scores
    primary, score = scores.most_common(1)[0]
    midrange_score = float(scores.get("midrange", 0) or 0)
    if primary != "midrange":
        if score < 3:
            return "midrange", scores
        if (float(score) - midrange_score) < 2.0:
            return "midrange", scores
    if score < 2:
        return "midrange", scores
    return primary, scores


def build_strategy_snapshot(
    deck_names: list[str] | None,
    floor: int,
    hp: int = 80,
    max_hp: int = 80,
    gold: int = 99,
) -> dict[str, Any]:
    normalized_deck = [canonicalize_card_name(name) for name in list(deck_names or []) if str(name).strip()]
    phase_key = get_phase_key(floor)
    phase_guide = PHASE_PLAYBOOK[phase_key]
    primary_key, archetype_scores = infer_primary_archetype(normalized_deck)
    archetype_guide = ARCHETYPE_PLAYBOOK[primary_key]
    archetype_match_keys = _archetype_match_keys(primary_key)
    secondary_key = _infer_secondary_archetype(primary_key, archetype_scores)
    secondary_guide = ARCHETYPE_PLAYBOOK.get(secondary_key or "", {})

    hp_ratio = 1.0
    if isinstance(max_hp, (int, float)) and max_hp:
        hp_ratio = max(0.0, min(1.0, float(hp) / float(max_hp)))

    route_priority = list(archetype_guide.get("route_priority_override") or phase_guide["route_priority"])
    if phase_key == "early":
        early_growth_order = ["问号房", "篝火", "商店", "普通战斗", "精英"]
        route_priority = [node for node in early_growth_order if node in route_priority] + [
            node for node in route_priority if node not in early_growth_order
        ]
    if hp_ratio < 0.45:
        route_priority = ["篝火", "商店", "问号房", "普通战斗", "精英"]
    elif primary_key in {"exhaust", "strength", "self_harm", "defense_loop", "big_burn_exhaust"} and hp_ratio > 0.70 and phase_key != "early":
        route_priority = ["问号房", "精英", "篝火", "商店", "普通战斗"]

    if gold >= 190 and "商店" in route_priority:
        route_priority = [node for node in route_priority if node != "商店"]
        route_priority.insert(0, "商店")
    elif gold >= 170 and "商店" in route_priority:
        route_priority = [node for node in route_priority if node != "商店"]
        route_priority.insert(1, "商店")
    elif gold >= 160 and "商店" in route_priority:
        route_priority = [node for node in route_priority if node != "商店"]
        route_priority.insert(1, "商店")

    matched_core_cards = [
        card_name
        for card_name in archetype_guide["core_cards"]
        if (canonicalize_card_name(card_name) or card_name) in normalized_deck
    ]
    matched_support_cards = [
        card_name
        for card_name in list(archetype_guide.get("support_cards", []) or [])
        if (canonicalize_card_name(card_name) or card_name) in normalized_deck
    ]

    advice = phase_guide["advice"]
    if primary_key != "midrange":
        advice += f" 当前主轴更像【{archetype_guide['label']}】。"
    if secondary_key and secondary_guide:
        advice += f" 同时也带有明显的【{secondary_guide['label']}】副轴倾向。"
    if gold >= 190:
        advice += " 当前金币已接近 200，商店节点的即时收益明显上升。"
    elif gold >= 170:
        advice += " 当前金币已经逼近 200，商店节点的即时收益需要明显上调。"
    elif gold >= 150:
        advice += " 当前金币不低，商店价值可以适当前移。"
    focus_points = list(archetype_guide.get("focus_points", []) or [])
    if focus_points:
        advice += " 当前最该优先处理的是：" + "；".join(focus_points[:2]) + "。"
    current_plan = str(archetype_guide.get(f"{phase_key}_plan", "")).strip()
    goals = list(phase_guide["goals"])
    for item in focus_points[:2]:
        if item not in goals:
            goals.append(item)

    return {
        "phase_key": phase_key,
        "phase_label": phase_guide["label"],
        "goals": goals,
        "route_priority": route_priority,
        "advice": advice,
        "remove_targets": list(phase_guide["remove_targets"]),
        "upgrade_targets": list(phase_guide["upgrade_targets"]),
        "primary_archetype_key": primary_key,
        "primary_archetype": archetype_guide["label"],
        "archetype_summary": archetype_guide["summary"],
        "secondary_archetype_key": secondary_key,
        "secondary_archetype": str(secondary_guide.get("label", "")).strip(),
        "secondary_archetype_summary": str(secondary_guide.get("summary", "")).strip(),
        "route_bias": archetype_guide["route_bias"],
        "archetype_match_keys": archetype_match_keys,
        "support_cards": list(archetype_guide.get("support_cards", []) or []),
        "matched_core_cards": matched_core_cards,
        "matched_support_cards": matched_support_cards,
        "focus_points": focus_points,
        "entry_signals": list(archetype_guide.get("entry_signals", []) or []),
        "abort_signals": list(archetype_guide.get("abort_signals", []) or []),
        "weak_points": list(archetype_guide.get("weak_points", []) or []),
        "pivot_paths": list(archetype_guide.get("pivot_paths", []) or []),
        "teaching_point": str(archetype_guide.get("teaching_point", "")).strip(),
        "current_plan": current_plan,
        "archetype_scores": dict(archetype_scores),
        "hp_ratio": round(hp_ratio, 2),
        "floor": floor,
    }


def build_pick_reason(card_name: Any, snapshot: dict[str, Any]) -> list[str]:
    guide = get_card_guide(card_name)
    reasons = [guide["pick_hint"]]

    match_keys = set(get_snapshot_archetype_match_keys(snapshot))
    support_cards = set(get_snapshot_support_cards(snapshot))
    canonical_name = canonicalize_card_name(card_name)
    if match_keys & set(guide.get("archetypes", [])):
        reasons.append(f"它和当前的【{snapshot.get('primary_archetype', '当前方向')}】主轴是同向补强。")
    elif canonical_name in support_cards:
        reasons.append(f"它虽然不是这条主轴的终端，但正是【{snapshot.get('primary_archetype', '当前方向')}】需要的关键支撑件。")
    elif guide.get("tier") == "core":
        reasons.append("这类牌本身就是体系核心，值得优先围绕它构筑。")
    elif guide.get("tier") == "skip":
        reasons.append("它更像应该被精简的低质量牌，不适合主动补进牌库。")

    return reasons[:2]


def build_upgrade_reason(card_name: Any, snapshot: dict[str, Any]) -> str:
    guide = get_card_guide(card_name)
    reason = guide["upgrade_hint"]
    match_keys = set(get_snapshot_archetype_match_keys(snapshot))
    support_cards = set(get_snapshot_support_cards(snapshot))
    canonical_name = canonicalize_card_name(card_name)
    if match_keys & set(guide.get("archetypes", [])):
        reason += f" 它也是当前【{snapshot.get('primary_archetype', '主轴')}】的关键升级位。"
    elif canonical_name in support_cards:
        reason += f" 它承担的是当前【{snapshot.get('primary_archetype', '主轴')}】的运转支撑，升级能直接改善手感和稳定性。"
    return reason


def build_remove_reason(card_name: Any, snapshot: dict[str, Any], duplicate_count: int = 1) -> str:
    guide = get_card_guide(card_name)
    reason = guide["remove_hint"]
    match_keys = set(get_snapshot_archetype_match_keys(snapshot))
    support_cards = set(get_snapshot_support_cards(snapshot))
    canonical_name = canonicalize_card_name(card_name)
    if match_keys & set(guide.get("archetypes", [])) and guide.get("tier") in {"core", "premium"}:
        reason = f"这是【{snapshot.get('primary_archetype', '当前主轴')}】的重要组成，不建议删除。"
    elif canonical_name in support_cards and guide.get("tier") in {"core", "premium", "good"}:
        reason = f"它是【{snapshot.get('primary_archetype', '当前主轴')}】的关键支撑件，通常应晚于离题牌再考虑删除。"
    elif duplicate_count > 1 and guide.get("tier") not in {"core", "premium"}:
        reason += f" 当前已有 {duplicate_count} 张，重复价值下降。"
    return reason
