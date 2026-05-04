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


RELIC_GUIDE: dict[str, dict[str, Any]] = {
    "腌制活雾": {
        "aliases": [],
        "route_bias": {"精英": 1.1, "商店": -0.4},
        "summary": "删 5 的压缩收益极高，前期可以更放心把路线往高质量奖励倾斜。",
    },
    "选择悖论": {
        "aliases": [],
        "route_bias": {"精英": 0.9, "普通战斗": 0.3},
        "summary": "首回合防鬼抽能力很强，能明显提高早踩精英的容错。",
    },
    "卓越斗篷": {
        "aliases": [],
        "route_bias": {"精英": 0.7, "Boss": 0.6},
        "summary": "给了额外的硬抗窗口，精英和 Boss 的高压回合都更容易兜住。",
    },
    "原初之爪": {
        "aliases": [],
        "route_bias": {"商店": 1.8, "问号房": 0.6},
        "summary": "拿了之后必须尽快找删牌或洗诅咒节点，商店价值会明显上升。",
    },
    "低语耳环": {
        "aliases": [],
        "route_bias": {"精英": -1.4, "普通战斗": -0.7, "问号房": 0.5, "篝火": 0.3},
        "summary": "首回合会被强制接管，更适合避开高惩罚战斗，优先走问号或修整路线。",
    },
    "领主阳伞": {
        "aliases": [],
        "route_bias": {"商店": -4.0},
        "summary": "几乎要把商店视为禁区，路线应尽量绕开商店节点。",
    },
    "小提琴": {
        "aliases": [],
        "route_bias": {"精英": 0.3, "普通战斗": 0.4},
        "summary": "更偏笨重大牌路线，打数值战会更舒服，但不该为了它硬改主轴。",
    },
    "音乐盒": {
        "aliases": [],
        "route_bias": {"精英": 0.5},
        "summary": "如果攻击卡质量高，它会提高中期强战斗的抢节奏能力。",
    },
    "血染玫瑰": {
        "aliases": [],
        "route_bias": {"商店": 0.2},
        "summary": "更适合抽牌不快的大卡组；对高频过牌路线不是好消息。",
    },
    "宝石面具": {
        "aliases": [],
        "route_bias": {"精英": 0.4},
        "summary": "高费能力牌越强，它对强战斗前的稳定展开帮助越大。",
    },
    "佩尔之泪": {
        "aliases": [],
        "route_bias": {"精英": 0.6, "Boss": 0.4},
        "summary": "跨回合回费让长线战舒服很多，能适度提高精英接受度。",
    },
    "佩尔之眼": {
        "aliases": [],
        "route_bias": {"精英": 0.5, "普通战斗": 0.2},
        "summary": "明显降低首回合鬼抽带来的翻车率。",
    },
    "佩尔之爪": {
        "aliases": [],
        "route_bias": {"问号房": 0.4, "商店": 0.3},
        "summary": "更愿意寻找删牌或优化防御结构的节点，而不是继续堆普通战斗奖励。",
    },
    "佩尔之牙": {
        "aliases": [],
        "route_bias": {"精英": -0.8, "普通战斗": -0.2, "篝火": 0.4},
        "summary": "它会暂时抽走卡组里的牌去慢慢升级，短期战力被拆薄，路线应少贪高压战斗并给自己留修整空间。",
    },
    "佩尔的士兵": {
        "aliases": ["佩尔士兵"],
        "route_bias": {"精英": 0.5, "Boss": 0.3},
        "summary": "隔回合的高质量防守能明显提高前中期撞精英的容错，尤其适合还在补防线的构筑。",
    },
    "华美手镯": {
        "aliases": [],
        "route_bias": {"精英": 0.8, "普通战斗": 0.4},
        "summary": "显著改善短线启动质量，前中期更能承受高压战斗。",
    },
    "钻石头冠": {
        "aliases": [],
        "route_bias": {"精英": 0.6, "篝火": -0.2},
        "summary": "能帮笨重卡组硬吃高压回合，因此路线可以略微更激进。",
    },
    "图章印章": {
        "aliases": [],
        "route_bias": {"商店": 2.5},
        "summary": "拿到后商店会变成最值钱的路线资源之一。",
    },
    "故事书": {
        "aliases": [],
        "route_bias": {"精英": 0.7, "普通战斗": 0.2},
        "summary": "整体抬高卡组容错和上限，能更主动追求高质量战斗收益。",
    },
}


def _build_alias_index() -> dict[str, str]:
    alias_index: dict[str, str] = {}
    for canonical_name, guide in RELIC_GUIDE.items():
        alias_index[_normalize_text(canonical_name)] = canonical_name
        for alias in guide.get("aliases", []):
            alias_index[_normalize_text(alias)] = canonical_name
    return alias_index


RELIC_ALIAS_INDEX = _build_alias_index()


def _extract_relic_name(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("name", "")).strip()
    return str(value or "").strip()


def get_relic_route_bias(relics: list[Any] | None) -> dict[str, Any]:
    node_bias: dict[str, float] = {}
    notes: list[str] = []
    matched_relics: list[str] = []

    for raw_relic in list(relics or []):
        relic_name = _extract_relic_name(raw_relic)
        if not relic_name:
            continue
        normalized_name = _normalize_text(relic_name)
        canonical_name = RELIC_ALIAS_INDEX.get(normalized_name)
        if not canonical_name:
            continue
        guide = RELIC_GUIDE[canonical_name]
        matched_relics.append(canonical_name)
        for node_label, bonus in guide.get("route_bias", {}).items():
            node_bias[node_label] = round(node_bias.get(node_label, 0.0) + float(bonus), 2)
        notes.append(f"{canonical_name}：{guide.get('summary', '')}")

    return {
        "node_bias": node_bias,
        "notes": notes,
        "matched_relics": matched_relics,
    }
