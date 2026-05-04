from __future__ import annotations

from typing import Any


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


MONSTER_GUIDE: dict[str, dict[str, Any]] = {
    "四条花园幽灵": {
        "aliases": ["花园幽灵"],
        "threat_level": 8,
        "priority": "唯一目标",
        "key_mechanics": "首次承伤会补格挡，且会持续涨力量。",
        "counter_strategy": "优先用单发高伤牌破盾并灌伤，不要用零散多段小伤害帮它叠盾。",
        "damage_pattern": "中压起手，拖长后会越来越痛。",
        "warnings": "低费刮痧流会被明显克制。",
        "cards_up": "痛殴、全身撞击、单发高数值伤害牌。",
        "cards_down": "飞剑、连续拳等多段低伤牌。",
        "route_impact": "前期直伤不足时不建议硬踩这只精英。",
    },
    "hi man": {
        "aliases": ["活力怪"],
        "threat_level": 9,
        "priority": "唯一目标",
        "key_mechanics": "会预载巨额下次攻击，压到阈值后进入短暂击晕窗口。",
        "counter_strategy": "核心是控制血线阈值，凑齐爆发后一回合把它压进击晕期，再抢节奏斩杀。",
        "damage_pattern": "前几轮威胁迅速攀升，爆发很重。",
        "warnings": "慢速防杀或输出起手太慢时容易直接翻车。",
        "cards_up": "自残爆杀组件、痛殴、斩杀牌。",
        "cards_down": "拖回合的小护甲牌。",
        "route_impact": "要求你具备高爆发或极强单回合抗压能力。",
    },
    "鬼碎珊瑚群": {
        "aliases": ["珊瑚群"],
        "threat_level": 8,
        "priority": "唯一目标",
        "key_mechanics": "每回合伤害上限被锁，战斗会被强行拖长，还会塞晕眩污染。",
        "counter_strategy": "稳扎稳打保防线，主动处理污染牌，不要赌一回合秒杀。",
        "damage_pattern": "初期可控，拖长后因力量成长而失控。",
        "warnings": "克制极速爆发秒杀思路。",
        "cards_up": "战鼓、重振精神、坚毅。",
        "cards_down": "依赖极限单回合伤害的底牌。",
        "route_impact": "去打前应确认自己有 5-6 回合持续防御能力。",
    },
    "瀑布巨兽": {
        "aliases": [],
        "threat_level": 8,
        "priority": "唯一目标",
        "key_mechanics": "有回血和虚弱，击杀后还会按真气值自爆。",
        "counter_strategy": "击杀回合必须预留费用叠出足够护甲，不能裸奔斩杀。",
        "damage_pattern": "中压长线，尾声有极高单回合伤害。",
        "warnings": "纯自残流若没有绝对护甲，很容易同归于尽判负。",
        "cards_up": "铁壁、小金人、坚定不移等厚防牌。",
        "cards_down": "只会卖血不补防的过渡牌。",
        "route_impact": "进 Boss 前要确认自己有扛自爆的办法。",
    },
    "灵魂一隅": {
        "aliases": [],
        "threat_level": 8,
        "priority": "唯一目标",
        "key_mechanics": "会塞需付费处理的垃圾牌，还有无实体，重锤型单发伤害会被明显压制。",
        "counter_strategy": "优先依靠多段攻击或低费连打拆无实体，必要时可以硬吃 6 血保关键回合。",
        "damage_pattern": "中压但会持续收能量税。",
        "warnings": "极度缺费或只靠单发大伤害的牌组会很难受。",
        "cards_up": "多段攻击、0费回费牌。",
        "cards_down": "痛殴、重锤类单发高费牌。",
        "route_impact": "缺乏费用遗物时会明显提高 Boss 战战损。",
    },
    "乐加维林祖母": {
        "aliases": ["祖母"],
        "threat_level": 7,
        "priority": "唯一目标",
        "key_mechanics": "前几回合沉睡，苏醒后会抽离你的力量与敏捷。",
        "counter_strategy": "绝对不要提前用小伤害惊醒她，利用沉睡回合铺能力、叠力量、做足准备。",
        "damage_pattern": "准备期安全，苏醒后中高压。",
        "warnings": "快攻流若憋不住手，容易白送起手机会。",
        "cards_up": "恶魔形态、燃烧、各类高费能力牌。",
        "cards_down": "提前惊醒她的低伤打点。",
        "route_impact": "若牌组有高质量能力牌，这只 Boss 反而很好打。",
    },
    "易蛙寄生虫": {
        "aliases": ["寄生虫"],
        "threat_level": 8,
        "priority": "高",
        "key_mechanics": "击杀本体后会爆出虫群，还会塞感染牌。",
        "counter_strategy": "最好在自己回合前段击杀本体，让小虫群以眩晕状态进入回合，白赚一轮节奏。",
        "damage_pattern": "本体一般，爆虫后多段压力很高。",
        "warnings": "极缺群伤时很容易被虫群围殴。",
        "cards_up": "旋风斩、突破、浴火、顺劈斩。",
        "cards_down": "缓慢单体输出牌。",
        "route_impact": "走密林前最好先确认自己有群伤。",
    },
    "旧日雕像": {
        "aliases": ["雕像"],
        "threat_level": 7,
        "priority": "唯一目标",
        "key_mechanics": "起手给你安全窗口，且自带缓慢，适合一回合内打出很多牌放大伤害。",
        "counter_strategy": "前两回合安心叠力量、挂易伤、整理手牌，爆发回合尽量一口气打很多牌吃满缓慢收益。",
        "damage_pattern": "起手低压，拖长后因成长变危险。",
        "warnings": "笨重高费单发卡组利用不好它给的窗口。",
        "cards_up": "剑柄打击、0费牌、低费连打件。",
        "cards_down": "高费重击牌。",
        "route_impact": "更偏向奖励已经有点运转基础的牌组。",
    },
    "多尼斯翼鸟": {
        "aliases": ["翼鸟"],
        "threat_level": 6,
        "priority": "唯一目标",
        "key_mechanics": "稳定每回合涨力量，没有花活但会越来越疼。",
        "counter_strategy": "把它当数值质检员，尽快平推，不要让它舒服成长。",
        "damage_pattern": "稳定递增。",
        "warnings": "纯防空壳会被时间战拖死。",
        "route_impact": "没有明确机制陷阱，但考验你是否有正常终端。",
    },
    "同族小队": {
        "aliases": ["大神官及小弟"],
        "threat_level": 8,
        "priority": "高",
        "key_mechanics": "多目标压力，首领会常驻施加脆弱，小弟还会交替成长。",
        "counter_strategy": "优先靠群伤清小怪，削掉总轮次攻击频率，再处理首领。",
        "damage_pattern": "中高压多段围攻。",
        "warnings": "缺少 AOE 会让这场战斗极其拖泥带水。",
        "cards_up": "旋风斩、强效群伤、抵挡负面的药水。",
        "cards_down": "拖沓的单体功能牌。",
        "route_impact": "见到它时，强群伤或负面抵抗会明显提高胜率。",
    },
    "仪式兽": {
        "aliases": [],
        "threat_level": 9,
        "priority": "唯一目标",
        "key_mechanics": "一阶段会疯狂涨力量，二阶段会限制你每回合出牌数。",
        "counter_strategy": "尽快压进二阶段清掉前期力量，再靠高质量单发防御/伤害牌度过限制回合。",
        "damage_pattern": "阶段转换前后都很高压。",
        "warnings": "极其克制高频低质出牌的无限和小循环。",
        "cards_up": "痛殴、小金人、高质量大终端。",
        "cards_down": "放血、战斗专注这类需铺垫的小组件。",
        "route_impact": "如果主轴太依赖一回合打很多张牌，遇到它会很难受。",
    },
    "末影幻灵": {
        "aliases": [],
        "threat_level": 8,
        "priority": "唯一目标",
        "key_mechanics": "前 9 次承伤都会被大幅压低，还会定式循环高压回合并塞伤口。",
        "counter_strategy": "前两回合优先用低费多段攻击破滑流甲，第三回合前留好极厚防线或处理伤口的手段。",
        "damage_pattern": "定式循环，高压回合很清晰。",
        "warnings": "单发大伤害打在滑流甲上会非常亏。",
        "cards_up": "多段攻击、战鼓、重振精神。",
        "cards_down": "重锤、痛殴这类单发大牌。",
        "route_impact": "考验拆甲频次和高压回合的防御储备。",
    },
    "感染棱柱": {
        "aliases": ["棱柱"],
        "threat_level": 6,
        "priority": "唯一目标",
        "key_mechanics": "首伤会反哺你能量，本身是相对友好的精英。",
        "counter_strategy": "先用小牌碰一下白嫖能量，再把高价值输出砸上去。",
        "damage_pattern": "中压但可控。",
        "warnings": "手牌太少时不好吃满它送的能量。",
        "cards_up": "X 费牌、高价值厚输出牌。",
        "route_impact": "是少数可被当充电宝利用的精英。",
    },
    "蜂群术士": {
        "aliases": [],
        "threat_level": 9,
        "priority": "唯一目标",
        "key_mechanics": "每次受击都可能往你牌组塞晕眩，多段攻击越多越惨。",
        "counter_strategy": "尽量减少无意义的出牌次数，每次出手都要确保换来高额有效数值。",
        "damage_pattern": "中高压，拖长后被污染压死。",
        "warnings": "极度克制多段低费过牌流。",
        "cards_up": "痛殴、壁垒撞击等单发重牌。",
        "cards_down": "飞剑、连续拳、0费刮痧牌。",
        "route_impact": "二层若主轴是多段流，巢穴精英路线风险极高。",
    },
    "残杀千足虫": {
        "aliases": ["千足虫"],
        "threat_level": 8,
        "priority": "高",
        "key_mechanics": "多个部位会复生，考验同时控血和收割。",
        "counter_strategy": "不要先单点打死某个部位，先把整体压低后再用群伤一口气收掉。",
        "damage_pattern": "中压群体战。",
        "warnings": "缺群伤会被复活机制拖得很痛苦。",
        "cards_up": "旋风斩、突破、群伤斩杀手段。",
        "cards_down": "纯单体笨重起手牌。",
        "route_impact": "需要提前预留群伤或算好 2 回合内的击杀窗口。",
    },
    "知识恶魔": {
        "aliases": [],
        "threat_level": 8,
        "priority": "唯一目标",
        "key_mechanics": "会强迫你在多种全局负面之间做选择，专门惩罚构筑短板。",
        "counter_strategy": "永远选当前最不痛不痒的那个负面，把损害控制在自己最富余的维度。",
        "damage_pattern": "偏机制压制，不只是纯伤害。",
        "warnings": "单线孤注型卡组会被它放大短板。",
        "route_impact": "构筑越均衡，打它越舒服。",
    },
    "帝皇蟹": {
        "aliases": [],
        "threat_level": 9,
        "priority": "唯一目标",
        "key_mechanics": "右钳有极高爆发，部位死亡后还会触发狂暴与高额护甲。",
        "counter_strategy": "优先处理右钳，必要时靠无实体、缓冲或极厚防线硬吃关键回合。",
        "damage_pattern": "单回合爆发很高。",
        "warnings": "站位和转火都很重要，错误处理会被瞬间带走。",
        "cards_up": "无实体、缓冲、小金人。",
        "route_impact": "打它前最好准备药水或极防手段。",
    },
    "无眼杀虫": {
        "aliases": [],
        "threat_level": 9,
        "priority": "唯一目标",
        "key_mechanics": "本质是能量和过牌考试，倒计时前必须凑出足够逃跑卡并支付费用。",
        "counter_strategy": "优先准备放血、祭品等大加费件，战斗中把一切资源都用来找关键逃跑卡。",
        "damage_pattern": "机制处决型。",
        "warnings": "高费但缺乏加费和过牌的卡组会直接被判死刑。",
        "cards_up": "放血、祭品、地狱狂徒等辅费件。",
        "cards_down": "重锤类纯耗费大牌。",
        "route_impact": "看到它就该尽早补强能量和检索能力。",
    },
    "骑士三人组": {
        "aliases": ["骑士怪组合", "廉价骑士幽灵骑士魔法骑士", "三骑士"],
        "threat_level": 8,
        "priority": "高",
        "key_mechanics": "三体各自负责成长、爆手牌和拆升级，团战里击杀顺位比单纯 AOE 更重要。",
        "counter_strategy": "优先秒幽灵骑士止损手牌，再处理魔法骑士保护升级结构，最后收掉只会继续成长的廉价骑士。",
        "damage_pattern": "多目标中高压，拖长后结构性惩罚越来越重。",
        "warnings": "过于依赖保留牌、升级联动或慢速铺垫的卡组会被连续拆解。",
        "cards_up": "单点爆发牌、转火灵活的高伤终端。",
        "cards_down": "纯群伤、需要跨回合保留才能发力的组件。",
        "route_impact": "三层若主轴仍靠慢速成型，看到这组精英应谨慎评估爆发与转火能力。",
    },
    "灵魂枢纽": {
        "aliases": [],
        "threat_level": 8,
        "priority": "唯一目标",
        "key_mechanics": "没有复杂花样，核心就是高数值进攻并稳定挂易伤和脆弱。",
        "counter_strategy": "把它当三层硬门槛，提前准备极厚防线、人工制品或足够快的斩杀节奏，不要指望花活拖过去。",
        "damage_pattern": "稳定高压。",
        "warnings": "防线不够厚的慢热流会被它直接平推。",
        "cards_up": "铁壁、人工制品、强效护甲牌。",
        "cards_down": "无意义的拖回合小防御。",
        "route_impact": "它单纯检验基础数值，路线前最好先补足防御质量和单回合上限。",
    },
    "机甲骑士": {
        "aliases": [],
        "threat_level": 9,
        "priority": "唯一目标",
        "key_mechanics": "开场多层人工制品，拆完前几乎吃不进 Debuff；同时会塞灼伤并准备高伤收割回合。",
        "counter_strategy": "先用廉价负面效果把人工制品剥干净，再上关键易伤/减攻；高压回合前一定要预留极厚防线。",
        "damage_pattern": "中压铺垫后接单回合爆发。",
        "warnings": "只靠一张关键 Debuff 启动的牌组会被它天然克制。",
        "cards_up": "震荡波、连发 Debuff、极厚防御牌。",
        "cards_down": "需要精准上单次易伤才能启动的牌。",
        "route_impact": "如果当前构筑的控制资源很少，三层精英中它会是最容易把你硬惩罚的一只。",
    },
    "实验体C8": {
        "aliases": ["实验体 c8", "c8"],
        "threat_level": 9,
        "priority": "唯一目标",
        "key_mechanics": "三阶段拉长战斗，一阶段惩罚技能牌，二阶段惩罚未格挡伤害，三阶段会周期性进入无实体。",
        "counter_strategy": "一阶段少用零碎技能牌喂力量；二阶段必须把防线拉满避免被伤口污染；三阶段把爆发卡留到它没无实体的窗口再砸。",
        "damage_pattern": "长线高压，阶段切换后惩罚点不同。",
        "warnings": "铺垫型技能流和缺绝对护甲的卡组都会被它连续针对。",
        "cards_up": "大护甲牌、可控爆发牌、多段稳定输出。",
        "cards_down": "依赖大量技能连打的启动组件。",
        "route_impact": "它要求牌组既能打长线又能识别阶段节奏，缺一边都会被放大问题。",
    },
    "门非缔造者": {
        "aliases": ["石门boss"],
        "threat_level": 9,
        "priority": "唯一目标",
        "key_mechanics": "平时躲在石门后，只有破门击晕后的短窗口能真正灌到本体，没按死就会重开循环。",
        "counter_strategy": "把过牌、加费和爆发全部攒到破门回合，一旦窗口打开就尽可能一回合灌死，不要把资源浪费在门后慢磨。",
        "damage_pattern": "窗口期爆发博弈型。",
        "warnings": "稳定平推但没有瞬时爆发的卡组会被它反复拖进长线消耗。",
        "cards_up": "放血、留存牌、加费爆发终端。",
        "cards_down": "前几回合只能小打小闹的慢速组件。",
        "route_impact": "路线进入尾王前，要确认自己不是只有平均输出，而是真的有一波资源倾泻能力。",
    },
    "女王": {
        "aliases": ["火炬头聚合体", "女王火炬头"],
        "threat_level": 10,
        "priority": "唯一目标",
        "key_mechanics": "起手连续多回合限制出牌数，还会叠极重负面和高力量，专门克制需要多张小牌铺垫的体系。",
        "counter_strategy": "靠人工制品、绝对厚防或单卡质量极高的大终端度过前几回合；每一张牌都要能独立解决问题。",
        "damage_pattern": "开局极高压，后续仍保持终局级威胁。",
        "warnings": "小循环、低费连打和慢速多组件启动基本都会被正面掐死。",
        "cards_up": "人工制品、铁壁、痛殴等单兵质量很高的牌。",
        "cards_down": "剑柄打击、战斗专注等需要多张牌串起来的低质组件。",
        "route_impact": "终局前如果还没有能单卡撑住回合的大件，这只 Boss 会直接暴露构筑上限不足。",
    },
}


def _build_alias_index() -> dict[str, str]:
    alias_index: dict[str, str] = {}
    for canonical_name, guide in MONSTER_GUIDE.items():
        alias_index[_normalize_text(canonical_name)] = canonical_name
        for alias in guide.get("aliases", []):
            alias_index[_normalize_text(alias)] = canonical_name
    return alias_index


MONSTER_ALIAS_INDEX = _build_alias_index()


def _extract_monster_payload(monster_name: Any) -> dict[str, str]:
    if isinstance(monster_name, dict):
        return {
            "name": str(monster_name.get("name", "")).strip(),
            "enemy_id": str(monster_name.get("enemy_id", "")).strip(),
        }
    return {
        "name": str(monster_name or "").strip(),
        "enemy_id": "",
    }


def _default_monster_strategy() -> dict[str, Any]:
    return {
        "threat_level": 5,
        "priority": "中",
        "key_mechanics": "未知",
        "counter_strategy": "优先观察当前 intent 和己方启动速度，不要只凭名字做满额推演。",
        "damage_pattern": "未知",
        "warnings": "本地还没有这只怪的完整打法表，先以实时状态为准。",
    }


def _match_monster_name(display_name: str) -> str | None:
    normalized_name = _normalize_text(display_name)
    if not normalized_name:
        return None
    if normalized_name in MONSTER_ALIAS_INDEX:
        return MONSTER_ALIAS_INDEX[normalized_name]
    for key in MONSTER_GUIDE.keys():
        normalized_key = _normalize_text(key)
        if normalized_name in normalized_key or normalized_key in normalized_name:
            return key
    return None


def get_monster_strategy(monster_name: Any) -> dict[str, Any]:
    from .reference_knowledge import lookup_monster_reference

    payload = _extract_monster_payload(monster_name)
    display_name = payload.get("name", "")
    enemy_id = payload.get("enemy_id", "")

    matched_name = _match_monster_name(display_name or enemy_id)
    if matched_name:
        return MONSTER_GUIDE[matched_name]

    reference = lookup_monster_reference(enemy_id or display_name)
    if reference:
        min_hp = str(reference.get("min_hp", "")).strip()
        max_hp = str(reference.get("max_hp", "")).strip()
        hp_range = f"{min_hp}-{max_hp}" if min_hp and max_hp and min_hp != max_hp else (min_hp or max_hp or "未知")
        return {
            "threat_level": 5,
            "priority": "中",
            "key_mechanics": f"离线图鉴识别为 {reference.get('name', display_name or enemy_id)}，生命范围约为 {hp_range}。",
            "counter_strategy": "完整招式轴未入本地表时，优先看实时 intent 和场面压力。",
            "damage_pattern": "以当前回合 intent 为准",
            "warnings": "该敌人的完整对策仍待补完。",
        }

    return _default_monster_strategy()


def _build_player_snapshot(player_state: Any) -> dict[str, Any] | None:
    if not isinstance(player_state, dict):
        return None

    from .strategy_playbook import build_strategy_snapshot

    return build_strategy_snapshot(
        deck_names=list(player_state.get("deck", []) or []),
        floor=int(player_state.get("floor", 1) or 1),
        hp=int(player_state.get("hp", 80) or 80),
        max_hp=int(player_state.get("max_hp", 80) or 80),
        gold=int(player_state.get("gold", 99) or 99),
    )


def _matched_build_cards(snapshot: dict[str, Any] | None) -> list[str]:
    if not isinstance(snapshot, dict):
        return []
    cards = list(snapshot.get("matched_core_cards", []) or []) + list(snapshot.get("matched_support_cards", []) or [])
    return [str(card).strip() for card in cards if str(card).strip()]


def _generic_matchup_assessment(snapshot: dict[str, Any], monster_data: dict[str, Any]) -> tuple[list[str], list[str]]:
    primary_key = str(snapshot.get("primary_archetype_key", "midrange"))
    primary_label = str(snapshot.get("primary_archetype", "当前主轴")).strip() or "当前主轴"
    hp_ratio = float(snapshot.get("hp_ratio", 1.0) or 1.0)
    damage_pattern = str(monster_data.get("damage_pattern", "") or "")
    key_mechanics = str(monster_data.get("key_mechanics", "") or "")
    warnings = str(monster_data.get("warnings", "") or "")
    route_impact = str(monster_data.get("route_impact", "") or "")

    assessments: list[str] = []
    teaching_notes: list[str] = []

    if primary_key == "self_harm":
        if "爆发" in damage_pattern or "极高单回合伤害" in damage_pattern or "自爆" in key_mechanics:
            assessments.append(f"这场战斗会放大【{primary_label}】拿血换节奏的风险。")
            teaching_notes.append("别把血当成无限资源，关键回合前要预留能硬吃对面爆发的防线。")
        elif "准备期" in damage_pattern or "安全窗口" in key_mechanics:
            assessments.append(f"这场对局给了【{primary_label}】把卖血转换成爆发的准备窗口。")
            teaching_notes.append("前几回合优先铺收益件和爆发件，别太早把血线白送掉。")

    if primary_key == "pain_core":
        if "无实体" in key_mechanics or "单发大伤害" in warnings or "首次承伤会补格挡" in key_mechanics:
            assessments.append(f"这场对局会压低【{primary_label}】单发重击的兑现率。")
            teaching_notes.append("不要只盯着一张大牌，先想办法拆机制或把输出拆到正确窗口。")
        elif "窗口" in key_mechanics or "沉睡" in key_mechanics:
            assessments.append(f"这场对局允许【{primary_label}】把终端留到最值钱的爆发窗口。")
            teaching_notes.append("尽量把头槌、回捞和终端留给真正能灌伤的那一轮。")

    if primary_key == "defense_loop":
        if "高频低质出牌" in warnings or "每回合出牌数" in key_mechanics or "多段低费" in warnings:
            assessments.append(f"这场对局会直接惩罚【{primary_label}】的高频出牌节奏。")
            teaching_notes.append("不要为了转循环而转循环，每一张牌都要换到明确的有效数值。")
        elif "拖长" in damage_pattern or "持续防御" in route_impact or "长线" in damage_pattern:
            assessments.append(f"这场长线对局更考验【{primary_label}】的稳定运转能力。")
            teaching_notes.append("优先维持抽牌、回收和防线不断，不要急着把所有资源一口气打空。")

    if primary_key == "big_burn_exhaust":
        if "伤害上限被锁" in key_mechanics or "强行拖长" in key_mechanics or "无实体" in key_mechanics:
            assessments.append(f"这场对局会压低【{primary_label}】一波烧穿的终端效率。")
            teaching_notes.append("别过早把关键终端烧掉，先保证回收和防线，再等真正能结算的窗口。")
        elif "安全窗口" in key_mechanics or "准备期" in damage_pattern:
            assessments.append(f"这场对局给了【{primary_label}】整理手牌和保留终端的空间。")
            teaching_notes.append("先把杂牌和状态牌当燃料处理掉，等窗口打开再砸高质量终端。")

    if primary_key == "vulnerable_engine":
        if "人工制品" in key_mechanics or "吃不进 Debuff" in key_mechanics:
            assessments.append(f"这场对局会卡住【{primary_label}】的易伤启动。")
            teaching_notes.append("先用低成本负面去剥人工制品，再上真正关键的易伤或减攻。")
        elif "安全窗口" in key_mechanics or "沉睡" in key_mechanics:
            assessments.append(f"这场对局允许【{primary_label}】先把易伤覆盖率铺稳。")
            teaching_notes.append("前几回合先补挂易伤和过牌，别急着在覆盖不稳时硬交终端。")

    if hp_ratio < 0.45 and ("高压" in damage_pattern or "爆发" in damage_pattern):
        assessments.append("你当前血线不高，这场战斗的高压回合需要被提前规划。")
        teaching_notes.append("看到高压回合时要先保命，不要默认下一轮还能靠抽牌补回来。")

    return list(dict.fromkeys(assessments)), list(dict.fromkeys(teaching_notes))


def _build_monster_matchup(monster_name: Any, player_state: Any = None) -> dict[str, Any]:
    base_data = dict(get_monster_strategy(monster_name) or {})
    snapshot = _build_player_snapshot(player_state)
    if not snapshot:
        return {**base_data, "snapshot": None, "matchup_assessment": [], "teaching_notes": []}

    cards_up = str(base_data.get("cards_up", "") or "")
    cards_down = str(base_data.get("cards_down", "") or "")
    matched_cards = _matched_build_cards(snapshot)

    highlighted_up = [card for card in matched_cards if card in cards_up]
    highlighted_down = [card for card in matched_cards if card in cards_down]
    matchup_assessment: list[str] = []
    teaching_notes: list[str] = []

    if highlighted_up:
        matchup_assessment.append("这场对局会放大你现有的" + "、".join(highlighted_up[:3]) + "。")
    if highlighted_down:
        matchup_assessment.append("这场对局会压低你当前依赖的" + "、".join(highlighted_down[:3]) + "。")

    generic_assessment, generic_teaching = _generic_matchup_assessment(snapshot, base_data)
    matchup_assessment.extend(generic_assessment)
    teaching_notes.extend(generic_teaching)

    current_plan = str(snapshot.get("current_plan", "")).strip()
    if current_plan:
        teaching_notes.append("把这场对局放回主轴里看：" + current_plan)

    return {
        **base_data,
        "snapshot": snapshot,
        "matchup_assessment": list(dict.fromkeys(text for text in matchup_assessment if text)),
        "teaching_notes": list(dict.fromkeys(text for text in teaching_notes if text)),
    }


def query_monster_strategy(monster_names: Any, player_state: Any = None) -> str:
    if not monster_names:
        return "未提供怪物名称。"

    if isinstance(monster_names, (str, dict)):
        monster_names = [monster_names]

    report = ["【怪物打法图鉴】", ""]
    monsters_data = []
    for item in monster_names:
        payload = _extract_monster_payload(item)
        label = payload.get("name") or payload.get("enemy_id") or "未知敌人"
        monsters_data.append((label, _build_monster_matchup(item, player_state)))

    monsters_data.sort(key=lambda item: item[1].get("threat_level", 5), reverse=True)

    snapshot = monsters_data[0][1].get("snapshot") if monsters_data else None
    if isinstance(snapshot, dict):
        report.append("【当前构筑判断】")
        report.append(f"阶段：{snapshot.get('phase_label', '未知')}")
        report.append(f"主轴：{snapshot.get('primary_archetype', '未知')}")
        report.append(f"主轴说明：{snapshot.get('archetype_summary', '暂无')}")
        secondary_archetype = str(snapshot.get("secondary_archetype", "")).strip()
        if secondary_archetype:
            report.append(f"副轴：{secondary_archetype}")
        goals = list(snapshot.get("goals", []) or [])
        if goals:
            report.append("当前要务：" + "；".join(str(item) for item in goals[:2]))
        current_plan = str(snapshot.get("current_plan", "")).strip()
        if current_plan:
            report.append("当前计划：" + current_plan)
        matched_core_cards = list(snapshot.get("matched_core_cards", []) or [])
        if matched_core_cards:
            report.append("已有核心：" + "、".join(str(card) for card in matched_core_cards[:3]))
        teaching_point = str(snapshot.get("teaching_point", "")).strip()
        if teaching_point:
            report.append("教学点：" + teaching_point)
        report.append("")

    for name, data in monsters_data:
        report.append(f"【{name}】")
        report.append(f"威胁等级：{data.get('threat_level', 5)}/10")
        report.append(f"击杀优先级：{data.get('priority', '中')}")
        report.append(f"核心机制：{data.get('key_mechanics', '未知')}")
        report.append(f"针对性打法：{data.get('counter_strategy', '暂无')}")
        matchup_assessment = list(data.get("matchup_assessment", []) or [])
        if matchup_assessment:
            report.append("对局判断：" + " ".join(str(item) for item in matchup_assessment[:2]))
        teaching_notes = list(data.get("teaching_notes", []) or [])
        if teaching_notes:
            report.append("教学提醒：" + " ".join(str(item) for item in teaching_notes[:2]))
        if data.get("cards_up"):
            report.append(f"抓位上升：{data['cards_up']}")
        if data.get("cards_down"):
            report.append(f"抓位下降：{data['cards_down']}")
        if data.get("route_impact"):
            report.append(f"路线提醒：{data['route_impact']}")
        report.append(f"注意：{data.get('warnings', '暂无')}")
        report.append("")

    return "\n".join(report).strip()


def get_all_monsters() -> list[str]:
    return list(MONSTER_GUIDE.keys())
