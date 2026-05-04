from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any


CURRENT_DIR = Path(__file__).resolve().parent
ADAPTER_DIR = CURRENT_DIR.parent
RUNTIME_DIRNAME = "runtime"
LIBRARY_DIRNAME = "library"
STATE_FILENAME = "knowledge_state.json"
MAX_OBSERVATIONS = 72
BASE_WEIGHT = 100

SPACE_RE = re.compile(r"\s+")
QUESTION_RE = re.compile(r"([^。！？\n]{2,96}[?？])")
SUPPORTED_TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".json",
    ".csv",
    ".py",
    ".html",
    ".htm",
    ".yaml",
    ".yml",
}

CATEGORY_TREE: list[dict[str, Any]] = [
    {
        "id": "humanities",
        "label": "人文",
        "color": "#F97316",
        "keywords": ["人文", "文化", "意义", "叙事", "culture", "meaning"],
        "children": [
            {"id": "philosophy", "label": "哲学", "keywords": ["哲学", "存在", "真理", "philosophy"]},
            {"id": "ethics", "label": "伦理", "keywords": ["伦理", "道德", "电车难题", "ethics", "moral"]},
            {"id": "literature", "label": "文学", "keywords": ["文学", "小说", "诗", "fiction", "poem"]},
        ],
    },
    {
        "id": "history",
        "label": "历史",
        "color": "#F59E0B",
        "keywords": ["历史", "王朝", "文明", "history", "dynasty"],
        "children": [
            {"id": "ancient", "label": "古代史", "keywords": ["古代", "罗马", "帝国", "ancient", "rome"]},
            {"id": "modern", "label": "近现代史", "keywords": ["工业革命", "冷战", "modern", "industrial"]},
            {"id": "china", "label": "中国史", "keywords": ["中国史", "秦", "汉", "唐", "宋", "明", "清"]},
        ],
    },
    {
        "id": "math",
        "label": "数学",
        "color": "#10B981",
        "keywords": ["数学", "证明", "定理", "方程", "math", "theorem"],
        "children": [
            {"id": "algebra", "label": "代数", "keywords": ["代数", "矩阵", "群", "algebra", "matrix"]},
            {"id": "calculus", "label": "分析", "keywords": ["极限", "导数", "积分", "calculus"]},
            {"id": "logic", "label": "逻辑与概率", "keywords": ["逻辑", "概率", "贝叶斯", "logic", "bayes"]},
        ],
    },
    {
        "id": "chemistry",
        "label": "化学",
        "color": "#06B6D4",
        "keywords": ["化学", "分子", "元素", "反应", "chemistry", "molecule"],
        "children": [
            {"id": "structure", "label": "结构", "keywords": ["结构", "键", "轨道", "bond", "orbital"]},
            {"id": "reaction", "label": "反应", "keywords": ["反应", "平衡", "酸碱", "reaction"]},
            {"id": "organic", "label": "有机与材料", "keywords": ["有机", "高分子", "材料", "organic", "polymer"]},
        ],
    },
    {
        "id": "physics",
        "label": "物理",
        "color": "#3B82F6",
        "keywords": ["物理", "力", "能量", "量子", "physics", "energy"],
        "children": [
            {"id": "mechanics", "label": "力学", "keywords": ["力学", "摩擦", "速度", "mechanics", "friction"]},
            {"id": "electromagnetism", "label": "电磁", "keywords": ["电磁", "电场", "磁场", "electromagnetic"]},
            {"id": "modern", "label": "现代物理", "keywords": ["量子", "相对论", "quantum", "relativity"]},
        ],
    },
    {
        "id": "psychology",
        "label": "心理",
        "color": "#EC4899",
        "keywords": ["心理", "情绪", "记忆", "人格", "psychology", "memory"],
        "children": [
            {"id": "cognition", "label": "认知", "keywords": ["认知", "记忆", "偏差", "cognition", "bias"]},
            {"id": "personality", "label": "人格", "keywords": ["人格", "性格", "personality", "trait"]},
            {"id": "social", "label": "社会心理", "keywords": ["社会心理", "从众", "群体", "social psychology"]},
        ],
    },
    {
        "id": "society",
        "label": "社会",
        "color": "#8B5CF6",
        "keywords": ["社会", "制度", "政治", "经济", "法律", "society"],
        "children": [
            {"id": "economics", "label": "经济", "keywords": ["经济", "通胀", "市场", "economics", "inflation"]},
            {"id": "politics", "label": "政治", "keywords": ["政治", "国家", "治理", "politics", "state"]},
            {"id": "law", "label": "法律", "keywords": ["法律", "法治", "权利", "law", "rights"]},
        ],
    },
    {
        "id": "technology",
        "label": "技术",
        "color": "#14B8A6",
        "keywords": ["技术", "算法", "系统", "产品", "AI", "technology"],
        "children": [
            {"id": "computing", "label": "计算", "keywords": ["编程", "代码", "架构", "computing", "software"]},
            {"id": "ai", "label": "AI", "keywords": ["人工智能", "大模型", "agent", "prompt", "rag", "AI"]},
            {"id": "product", "label": "产品与系统", "keywords": ["产品", "交互", "工作流", "product", "workflow"]},
        ],
    },
]

QUESTION_BANK = [
    {"id": "ethics_trolley", "text": "你怎么看待电车难题？你会拉杆吗？", "node_ids": ["humanities.ethics", "humanities.philosophy", "psychology.social"]},
    {"id": "philosophy_truth", "text": "如果必须删掉一种确定性，你更愿意放弃“绝对真理”还是“绝对自由”？为什么？", "node_ids": ["humanities.philosophy", "humanities.ethics"]},
    {"id": "history_industrial", "text": "你觉得工业革命最先改变的，是生产力，还是人的时间观？", "node_ids": ["history.modern", "society.economics"]},
    {"id": "history_china", "text": "如果让你用一个词概括中国古代王朝更替的底层逻辑，你会选什么？", "node_ids": ["history.china", "society.politics"]},
    {"id": "math_discover", "text": "你觉得数学更像发明，还是发现？", "node_ids": ["math.logic", "humanities.philosophy"]},
    {"id": "math_limit", "text": "如果让你向一个中学生解释什么是极限，你会怎么讲？", "node_ids": ["math.calculus", "math.logic"]},
    {"id": "chemistry_cooking", "text": "为什么做菜有时比做题更能让人直觉地理解化学反应？", "node_ids": ["chemistry.reaction", "chemistry.organic"]},
    {"id": "physics_friction", "text": "如果世界突然没有摩擦力，一天之内最先失控的会是什么？", "node_ids": ["physics.mechanics", "physics.modern"]},
    {"id": "psychology_personality", "text": "你觉得性格更像天生的，还是被经历塑造的？", "node_ids": ["psychology.personality", "psychology.cognition"]},
    {"id": "psychology_memory", "text": "记忆更像录像机，还是会被每次回忆重写的故事？", "node_ids": ["psychology.cognition", "humanities.literature"]},
    {"id": "society_law", "text": "法律更应该追求稳定，还是追求及时回应新的现实？", "node_ids": ["society.law", "society.politics", "humanities.ethics"]},
    {"id": "technology_ai", "text": "你觉得 AI 最先替代的会是技能，还是决策过程里的一部分判断？", "node_ids": ["technology.ai", "technology.product", "society.economics"]},
]

#
# Taxonomy override (2026-04): reorganized by user request.
# We keep legacy constants above untouched for compatibility with old file encodings.
#
CATEGORY_TREE = [
    {
        "id": "liberal_sensibility",
        "label": "感性文科",
        "color": "#F97316",
        "keywords": ["感性文科", "教育学", "心理学", "文学", "艺术", "传播", "education", "psychology", "literature"],
        "children": [
            {"id": "education", "label": "教育学", "keywords": ["教育", "教学", "学习科学", "pedagogy", "education"]},
            {"id": "psychology", "label": "心理学", "keywords": ["心理学", "认知", "情绪", "人格", "psychology"]},
            {"id": "literature", "label": "文学与写作", "keywords": ["文学", "写作", "叙事", "小说", "诗歌", "literature"]},
            {"id": "arts_media", "label": "艺术与传播", "keywords": ["艺术", "影视", "媒体", "传播", "art", "media"]},
        ],
    },
    {
        "id": "liberal_rational",
        "label": "理性文科",
        "color": "#F59E0B",
        "keywords": ["理性文科", "哲学", "历史", "神学", "宗教", "地理", "philosophy", "history", "religion", "geography"],
        "children": [
            {"id": "philosophy", "label": "哲学", "keywords": ["哲学", "本体论", "认识论", "形而上学", "philosophy"]},
            {"id": "history", "label": "历史", "keywords": ["历史", "文明", "王朝", "近代史", "world history"]},
            {"id": "religion_theology", "label": "神学与宗教", "keywords": ["神学", "宗教", "信仰", "教义", "theology", "religion"]},
            {"id": "geography", "label": "地理", "keywords": ["地理", "地缘", "区域研究", "人文地理", "geography"]},
        ],
    },
    {
        "id": "social_science",
        "label": "社会科学",
        "color": "#8B5CF6",
        "keywords": ["社会科学", "经济", "政治", "法律", "社会学", "管理学", "economics", "politics", "law", "sociology"],
        "children": [
            {"id": "economics", "label": "经济学", "keywords": ["经济", "市场", "通胀", "宏观", "微观", "economics"]},
            {"id": "politics_law", "label": "政治与法律", "keywords": ["政治", "法律", "制度", "治理", "politics", "law"]},
            {"id": "sociology", "label": "社会学", "keywords": ["社会学", "群体", "结构", "阶层", "sociology"]},
            {"id": "management", "label": "管理学", "keywords": ["管理", "组织", "决策", "项目", "management"]},
        ],
    },
    {
        "id": "science",
        "label": "理科",
        "color": "#06B6D4",
        "keywords": ["理科", "数学", "物理", "化学", "生命科学", "math", "physics", "chemistry", "science"],
        "children": [
            {"id": "mathematics", "label": "数学", "keywords": ["数学", "代数", "几何", "微积分", "概率", "math"]},
            {"id": "physics", "label": "物理", "keywords": ["物理", "力学", "电磁", "量子", "physics"]},
            {"id": "chemistry", "label": "化学", "keywords": ["化学", "分子", "反应", "有机", "chemistry"]},
            {"id": "life_science", "label": "生命科学", "keywords": ["生命科学", "生物", "细胞", "遗传", "biology"]},
        ],
    },
    {
        "id": "engineering",
        "label": "工科",
        "color": "#3B82F6",
        "keywords": ["工科", "计算机", "软件工程", "传统工科", "生物工程", "AI工程", "engineering", "computer science"],
        "children": [
            {"id": "computer_science", "label": "计算机", "keywords": ["计算机", "编程", "算法", "系统", "software", "computer"]},
            {"id": "ai_data", "label": "AI与数据工程", "keywords": ["AI", "机器学习", "大模型", "数据工程", "data engineering"]},
            {"id": "bioengineering", "label": "生物工程", "keywords": ["生物工程", "生物制造", "合成生物", "bioengineering"]},
            {"id": "traditional_engineering", "label": "传统工科", "keywords": ["机械", "电气", "土木", "材料", "化工", "engineering"]},
        ],
    },
    {
        "id": "applied_life",
        "label": "应用与生活",
        "color": "#EC4899",
        "keywords": ["应用", "实践", "健康", "职业", "沟通", "生活", "applied", "life"],
        "children": [
            {"id": "health", "label": "健康与身心", "keywords": ["健康", "运动", "饮食", "睡眠", "health"]},
            {"id": "career", "label": "职业与成长", "keywords": ["职业", "成长", "效率", "复盘", "career"]},
            {"id": "communication", "label": "沟通与关系", "keywords": ["沟通", "关系", "表达", "谈判", "communication"]},
        ],
    },
]

QUESTION_BANK = [
    {"id": "education_goal", "text": "你觉得教育最重要的目标是培养能力、塑造人格，还是传递知识？", "node_ids": ["liberal_sensibility.education", "liberal_sensibility.psychology"]},
    {"id": "philosophy_truth", "text": "在现实决策里，你更重视“真理一致性”还是“结果可用性”？", "node_ids": ["liberal_rational.philosophy", "social_science.management"]},
    {"id": "history_geography", "text": "历史进程里，你认为地理约束和制度设计哪个影响更大？", "node_ids": ["liberal_rational.history", "liberal_rational.geography"]},
    {"id": "math_physics", "text": "你学习理科时，更容易从数学抽象入手，还是从物理直觉入手？", "node_ids": ["science.mathematics", "science.physics"]},
    {"id": "engineering_tradeoff", "text": "做工程决策时，你会优先性能、稳定性还是开发效率？", "node_ids": ["engineering.computer_science", "engineering.traditional_engineering"]},
    {"id": "bioengineering_ethics", "text": "生物工程进展很快时，你会先看技术可行性还是伦理边界？", "node_ids": ["engineering.bioengineering", "liberal_rational.religion_theology"]},
    {"id": "economy_policy", "text": "你判断一项政策效果时，更看短期数据还是长期结构变化？", "node_ids": ["social_science.economics", "social_science.politics_law"]},
    {"id": "life_growth", "text": "在个人成长上，你更相信长期习惯，还是关键节点的选择？", "node_ids": ["applied_life.career", "applied_life.health"]},
]

TOP_LEVELS = {item["id"]: item for item in CATEGORY_TREE}
SUBTOPICS: dict[str, dict[str, Any]] = {}
SUBTOPIC_TOP: dict[str, str] = {}
for top in CATEGORY_TREE:
    for child in top["children"]:
        full_id = f"{top['id']}.{child['id']}"
        SUBTOPICS[full_id] = {
            "label": child["label"],
            "color": top["color"],
            "top_id": top["id"],
        }
        SUBTOPIC_TOP[full_id] = top["id"]


LEGACY_NODE_TO_NEW_NODE: dict[str, str] = {
    "humanities.philosophy": "liberal_rational.philosophy",
    "humanities.ethics": "liberal_rational.philosophy",
    "humanities.literature": "liberal_sensibility.literature",
    "history.ancient": "liberal_rational.history",
    "history.modern": "liberal_rational.history",
    "history.china": "liberal_rational.history",
    "math.algebra": "science.mathematics",
    "math.calculus": "science.mathematics",
    "math.logic": "science.mathematics",
    "chemistry.structure": "science.chemistry",
    "chemistry.reaction": "science.chemistry",
    "chemistry.organic": "science.chemistry",
    "physics.mechanics": "science.physics",
    "physics.electromagnetism": "science.physics",
    "physics.modern": "science.physics",
    "psychology.cognition": "liberal_sensibility.psychology",
    "psychology.personality": "liberal_sensibility.psychology",
    "psychology.social": "liberal_sensibility.psychology",
    "society.economics": "social_science.economics",
    "society.politics": "social_science.politics_law",
    "society.law": "social_science.politics_law",
    "technology.computing": "engineering.computer_science",
    "technology.ai": "engineering.ai_data",
    "technology.product": "engineering.computer_science",
}

LEGACY_TOP_DEFAULT_NODE: dict[str, str] = {
    "humanities": "liberal_rational.philosophy",
    "history": "liberal_rational.history",
    "math": "science.mathematics",
    "chemistry": "science.chemistry",
    "physics": "science.physics",
    "psychology": "liberal_sensibility.psychology",
    "society": "social_science.sociology",
    "technology": "engineering.computer_science",
}

LEGACY_TOP_IDS = tuple(LEGACY_TOP_DEFAULT_NODE.keys())
TAXONOMY_MIGRATION_MARKER = ".taxonomy_migration_v20260430.json"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def _clean(text: str) -> str:
    return SPACE_RE.sub(" ", str(text or "").replace("\r", " ").replace("\n", " ")).strip()


def _clip(text: str, limit: int = 96) -> str:
    clean = _clean(text)
    if len(clean) <= limit:
        return clean
    return clean[: max(limit - 1, 0)].rstrip() + "…"


def _runtime_dir(adapter_dir: str = "") -> Path:
    base = Path(adapter_dir).resolve() if adapter_dir else ADAPTER_DIR
    return base / RUNTIME_DIRNAME


def _library_dir(adapter_dir: str = "") -> Path:
    base = Path(adapter_dir).resolve() if adapter_dir else ADAPTER_DIR
    return base / LIBRARY_DIRNAME


def get_state_path(adapter_dir: str = "") -> Path:
    return _runtime_dir(adapter_dir) / STATE_FILENAME


def get_library_root(adapter_dir: str = "") -> Path:
    return _library_dir(adapter_dir)


def _split_node_id(node_id: str) -> tuple[str, str]:
    if "." not in node_id:
        return "", ""
    top_id, child_id = node_id.split(".", 1)
    return top_id.strip(), child_id.strip()


def _child_index_for_top(top_id: str) -> dict[str, dict[str, Any]]:
    top = TOP_LEVELS.get(top_id)
    if not isinstance(top, dict):
        return {}
    return {
        str(child.get("id", "")).strip(): child
        for child in top.get("children", [])
        if isinstance(child, dict) and str(child.get("id", "")).strip()
    }


def _resolve_legacy_target(legacy_top_id: str, legacy_subtopic_id: str = "") -> tuple[str, str]:
    legacy_top_id = str(legacy_top_id or "").strip()
    legacy_subtopic_id = str(legacy_subtopic_id or "").strip()

    mapped = ""
    if legacy_subtopic_id:
        mapped = LEGACY_NODE_TO_NEW_NODE.get(f"{legacy_top_id}.{legacy_subtopic_id}", "")
    if not mapped:
        mapped = LEGACY_TOP_DEFAULT_NODE.get(legacy_top_id, "engineering.computer_science")

    top_id, child_id = _split_node_id(mapped)
    if top_id in TOP_LEVELS and child_id in _child_index_for_top(top_id):
        return top_id, child_id

    if top_id in TOP_LEVELS:
        first_child = TOP_LEVELS[top_id]["children"][0]["id"]
        return top_id, str(first_child)

    default_top = CATEGORY_TREE[0]["id"]
    default_child = CATEGORY_TREE[0]["children"][0]["id"]
    return str(default_top), str(default_child)


def _unique_destination(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    index = 1
    while True:
        candidate = parent / f"{stem}__legacy_{index}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def _cleanup_if_empty(path: Path) -> None:
    if not path.exists() or not path.is_dir():
        return
    for child in list(path.iterdir()):
        if child.is_dir():
            _cleanup_if_empty(child)
    if not any(path.iterdir()):
        path.rmdir()


def migrate_legacy_library_layout(adapter_dir: str = "") -> dict[str, Any]:
    library_root = get_library_root(adapter_dir)
    marker_path = library_root / TAXONOMY_MIGRATION_MARKER
    if marker_path.exists():
        return {"migrated": False, "reason": "already_migrated", "moved_files": 0}

    moved_files = 0
    scanned_legacy_dirs = 0
    legacy_found = False
    migration_log: list[dict[str, str]] = []

    for legacy_top_id in LEGACY_TOP_IDS:
        legacy_top_dir = library_root / legacy_top_id
        if not legacy_top_dir.exists() or not legacy_top_dir.is_dir():
            continue

        legacy_found = True
        scanned_legacy_dirs += 1
        for file_path in legacy_top_dir.rglob("*"):
            if not file_path.is_file():
                continue

            rel = file_path.relative_to(legacy_top_dir)
            parts = list(rel.parts)
            legacy_subtopic_id = parts[0] if len(parts) >= 2 else ""
            tail_parts = parts[1:] if legacy_subtopic_id else parts

            target_top_id, target_child_id = _resolve_legacy_target(legacy_top_id, legacy_subtopic_id)
            target_dir = library_root / target_top_id / target_child_id
            target_dir.mkdir(parents=True, exist_ok=True)

            if not tail_parts:
                tail_parts = [file_path.name]
            destination = _unique_destination(target_dir.joinpath(*tail_parts))
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(file_path), str(destination))
            moved_files += 1
            if len(migration_log) < 24:
                migration_log.append({"from": str(file_path), "to": str(destination)})

        _cleanup_if_empty(legacy_top_dir)

    marker_path.parent.mkdir(parents=True, exist_ok=True)
    marker_payload = {
        "migrated_at": _now(),
        "legacy_found": legacy_found,
        "scanned_legacy_dirs": scanned_legacy_dirs,
        "moved_files": moved_files,
        "sample": migration_log,
    }
    marker_path.write_text(json.dumps(marker_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"migrated": True, **marker_payload}


def ensure_library_layout(adapter_dir: str = "") -> None:
    library_root = get_library_root(adapter_dir)
    library_root.mkdir(parents=True, exist_ok=True)
    for top in CATEGORY_TREE:
        top_dir = library_root / top["id"]
        top_dir.mkdir(parents=True, exist_ok=True)
        for child in top["children"]:
            (top_dir / child["id"]).mkdir(parents=True, exist_ok=True)
    migrate_legacy_library_layout(adapter_dir)


def _question_payload(data: dict[str, Any] | None) -> dict[str, Any]:
    data = data if isinstance(data, dict) else {}
    text = _clean(str(data.get("text", ""))) or QUESTION_BANK[0]["text"]
    node_ids = [node_id for node_id in data.get("node_ids", []) if node_id in SUBTOPICS] or list(QUESTION_BANK[0]["node_ids"])
    top_ids: list[str] = []
    for node_id in node_ids:
        top_id = SUBTOPIC_TOP[node_id]
        if top_id not in top_ids:
            top_ids.append(top_id)
    question_id = str(data.get("id", "")).strip() or hashlib.md5(text.encode("utf-8")).hexdigest()[:10]
    return {
        "id": question_id,
        "text": text,
        "node_ids": node_ids,
        "top_level_ids": top_ids,
        "updated_at": _now(),
    }


def _base_state() -> dict[str, Any]:
    question = _question_payload(QUESTION_BANK[0])
    return {
        "schema_version": 1,
        "created_at": _now(),
        "updated_at": _now(),
        "turn_count": 0,
        "top_level_scores": {top_id: 0.0 for top_id in TOP_LEVELS},
        "subtopic_scores": {node_id: 0.0 for node_id in SUBTOPICS},
        "recent_observations": [],
        "used_question_ids": [],
        "active_focus_question": question,
        "next_focus_question": question,
        "current_focus_node_ids": list(question["node_ids"]),
    }


def _normalize_state(payload: dict[str, Any] | None) -> dict[str, Any]:
    state = _base_state()
    if not isinstance(payload, dict):
        return state

    state["created_at"] = str(payload.get("created_at", state["created_at"])) or state["created_at"]
    state["updated_at"] = str(payload.get("updated_at", state["updated_at"])) or state["updated_at"]
    try:
        state["turn_count"] = max(int(payload.get("turn_count", 0) or 0), 0)
    except (TypeError, ValueError):
        state["turn_count"] = 0

    if isinstance(payload.get("top_level_scores"), dict):
        for top_id in state["top_level_scores"]:
            try:
                state["top_level_scores"][top_id] = max(float(payload["top_level_scores"].get(top_id, 0.0) or 0.0), 0.0)
            except (TypeError, ValueError):
                state["top_level_scores"][top_id] = 0.0

    if isinstance(payload.get("subtopic_scores"), dict):
        for node_id in state["subtopic_scores"]:
            try:
                state["subtopic_scores"][node_id] = max(float(payload["subtopic_scores"].get(node_id, 0.0) or 0.0), 0.0)
            except (TypeError, ValueError):
                state["subtopic_scores"][node_id] = 0.0

    if isinstance(payload.get("recent_observations"), list):
        state["recent_observations"] = [item for item in payload["recent_observations"][-MAX_OBSERVATIONS:] if isinstance(item, dict)]

    if isinstance(payload.get("used_question_ids"), list):
        state["used_question_ids"] = [str(item).strip() for item in payload["used_question_ids"] if str(item).strip()]

    state["active_focus_question"] = _question_payload(payload.get("active_focus_question"))
    state["next_focus_question"] = _question_payload(payload.get("next_focus_question"))

    if isinstance(payload.get("current_focus_node_ids"), list):
        state["current_focus_node_ids"] = [node_id for node_id in payload["current_focus_node_ids"] if node_id in SUBTOPICS]
    if not state["current_focus_node_ids"]:
        state["current_focus_node_ids"] = list(state["active_focus_question"]["node_ids"])

    return state


def load_state(adapter_dir: str = "") -> dict[str, Any]:
    ensure_library_layout(adapter_dir)
    path = get_state_path(adapter_dir)
    if not path.exists():
        state = _base_state()
        save_state(state, adapter_dir=adapter_dir)
        return state

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        payload = {}

    state = _normalize_state(payload if isinstance(payload, dict) else {})
    if state != payload:
        save_state(state, adapter_dir=adapter_dir)
    return state


def save_state(state: dict[str, Any], adapter_dir: str = "") -> None:
    path = get_state_path(adapter_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = _normalize_state(copy.deepcopy(state))
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, path)


def _read_text_with_fallbacks(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "utf-16"):
        try:
            return path.read_text(encoding=encoding)
        except Exception:
            continue
    return ""


def _count_visible_chars(text: str) -> int:
    return sum(1 for char in str(text or "") if not char.isspace())


def _scan_directory_metrics(path: Path) -> tuple[int, int]:
    total_chars = 0
    total_files = 0
    if not path.exists():
        return total_chars, total_files

    for file_path in path.rglob("*"):
        if not file_path.is_file():
            continue
        if file_path.suffix.lower() not in SUPPORTED_TEXT_EXTENSIONS:
            continue
        text = _read_text_with_fallbacks(file_path)
        if not text:
            continue
        total_chars += _count_visible_chars(text)
        total_files += 1

    return total_chars, total_files


def scan_library_metrics(adapter_dir: str = "") -> dict[str, Any]:
    ensure_library_layout(adapter_dir)
    library_root = get_library_root(adapter_dir)

    top_level_entries: list[dict[str, Any]] = []
    total_chars = 0
    total_files = 0

    for top in CATEGORY_TREE:
        top_dir = library_root / top["id"]
        top_chars, top_files = _scan_directory_metrics(top_dir)
        child_entries: list[dict[str, Any]] = []
        for child in top["children"]:
            child_dir = top_dir / child["id"]
            child_chars, child_files = _scan_directory_metrics(child_dir)
            child_entries.append(
                {
                    "id": f"{top['id']}.{child['id']}",
                    "label": child["label"],
                    "char_count": child_chars,
                    "file_count": child_files,
                    "weight": BASE_WEIGHT + child_chars,
                }
            )

        top_level_entries.append(
            {
                "id": top["id"],
                "label": top["label"],
                "color": top["color"],
                "char_count": top_chars,
                "file_count": top_files,
                "weight": BASE_WEIGHT + top_chars,
                "children": child_entries,
            }
        )
        total_chars += top_chars
        total_files += top_files

    total_weight = sum(item["weight"] for item in top_level_entries) or 1
    for item in top_level_entries:
        item["share"] = item["weight"] / total_weight
        child_total_weight = sum(child["weight"] for child in item["children"]) or 1
        for child in item["children"]:
            child["share_in_parent"] = child["weight"] / child_total_weight

    return {
        "library_root": str(library_root),
        "total_chars": total_chars,
        "total_files": total_files,
        "top_levels": top_level_entries,
    }


def _topic_strength(text: str) -> float:
    clean = _clean(text)
    if not clean:
        return 0.0
    strength = 0.9 + min(len(clean) / 120.0, 1.25)
    lowered = clean.lower()
    if any(token in lowered for token in ("为什么", "如何", "怎么", "本质", "区别", "联系", "if", "why", "how")):
        strength += 0.25
    if any(token in lowered for token in ("因为", "所以", "但是", "however", "therefore", "一方面", "另一方面")):
        strength += 0.15
    return min(strength, 2.4)


def _is_control_turn(text: str) -> bool:
    clean = _clean(text).lower()
    if not clean:
        return False
    phrases = ("开始", "来吧", "继续", "下一个", "换个问题", "换一个问题", "再问一个", "你问", "next question", "ask me")
    return clean in {"开始", "继续", "来吧"} or any(phrase in clean for phrase in phrases)


def _infer_matches(text: str, fallback_node_ids: list[str] | None = None, fallback_top_ids: list[str] | None = None) -> dict[str, dict[str, float]]:
    lowered = _clean(text).lower()
    node_scores: dict[str, float] = {}
    top_scores: dict[str, float] = {}

    for top in CATEGORY_TREE:
        top_id = top["id"]
        for keyword in top.get("keywords", []):
            keyword_text = str(keyword).lower().strip()
            if keyword_text and keyword_text in lowered:
                top_scores[top_id] = top_scores.get(top_id, 0.0) + 0.9

        for child in top["children"]:
            node_id = f"{top_id}.{child['id']}"
            for keyword in child.get("keywords", []):
                keyword_text = str(keyword).lower().strip()
                if keyword_text and keyword_text in lowered:
                    node_scores[node_id] = node_scores.get(node_id, 0.0) + (1.3 if len(keyword_text) >= 3 else 0.9)
                    top_scores[top_id] = top_scores.get(top_id, 0.0) + 0.6

    if not node_scores:
        for node_id in fallback_node_ids or []:
            if node_id in SUBTOPICS:
                node_scores[node_id] = node_scores.get(node_id, 0.0) + 0.95

    if not top_scores:
        for top_id in fallback_top_ids or []:
            if top_id in TOP_LEVELS:
                top_scores[top_id] = top_scores.get(top_id, 0.0) + 0.9

    if top_scores and not node_scores:
        for top_id in list(top_scores):
            anchor_child_id = TOP_LEVELS[top_id]["children"][0]["id"]
            anchor_node_id = f"{top_id}.{anchor_child_id}"
            node_scores[anchor_node_id] = node_scores.get(anchor_node_id, 0.0) + 0.55

    return {"node_scores": node_scores, "top_scores": top_scores}


def _append_observation(
    state: dict[str, Any],
    source: str,
    text: str,
    node_ids: list[str],
    top_ids: list[str],
    strength: float,
) -> None:
    summary = _clip(text, 120)
    if not summary:
        return
    state["recent_observations"].append(
        {
            "timestamp": _now(),
            "source": source,
            "summary": summary,
            "node_ids": list(node_ids),
            "top_level_ids": list(top_ids),
            "strength": round(strength, 3),
        }
    )
    state["recent_observations"] = state["recent_observations"][-MAX_OBSERVATIONS:]


def _record_text(
    state: dict[str, Any],
    text: str,
    source: str,
    fallback_node_ids: list[str] | None = None,
    fallback_top_ids: list[str] | None = None,
) -> dict[str, Any]:
    strength = _topic_strength(text)
    if strength <= 0:
        return {"node_ids": [], "top_level_ids": [], "strength": 0.0}

    multiplier = 1.0 if source == "user" else 0.58
    effective_strength = strength * multiplier
    matches = _infer_matches(text, fallback_node_ids=fallback_node_ids, fallback_top_ids=fallback_top_ids)

    node_ids = list(matches["node_scores"])
    top_ids = list(matches["top_scores"])
    for top_id, score in matches["top_scores"].items():
        state["top_level_scores"][top_id] = round(state["top_level_scores"].get(top_id, 0.0) + score * effective_strength, 4)
    for node_id, score in matches["node_scores"].items():
        state["subtopic_scores"][node_id] = round(state["subtopic_scores"].get(node_id, 0.0) + score * effective_strength, 4)

    _append_observation(state, source, text, node_ids, top_ids, effective_strength)
    return {"node_ids": node_ids, "top_level_ids": top_ids, "strength": effective_strength}


def _share_map(scores: dict[str, float]) -> dict[str, float]:
    total = sum(max(value, 0.0) for value in scores.values())
    if total <= 0:
        unit = 1.0 / max(len(scores), 1)
        return {key: unit for key in scores}
    return {key: max(value, 0.0) / total for key, value in scores.items()}


def _dialog_top_scores(state: dict[str, Any]) -> dict[str, float]:
    return {top_id: float(state["top_level_scores"].get(top_id, 0.0) or 0.0) + 1.8 for top_id in TOP_LEVELS}


def _dialog_top_ranking(state: dict[str, Any]) -> list[dict[str, Any]]:
    shares = _share_map(_dialog_top_scores(state))
    ranking = [
        {"id": top["id"], "label": top["label"], "share": shares.get(top["id"], 0.0), "color": top["color"]}
        for top in CATEGORY_TREE
    ]
    ranking.sort(key=lambda item: item["share"], reverse=True)
    return ranking


def select_next_question(
    state: dict[str, Any],
    preferred_node_ids: list[str] | None = None,
    preferred_top_ids: list[str] | None = None,
    adapter_dir: str = "",
) -> dict[str, Any]:
    preferred_node_ids = [node_id for node_id in (preferred_node_ids or []) if node_id in SUBTOPICS]
    preferred_top_ids = [top_id for top_id in (preferred_top_ids or []) if top_id in TOP_LEVELS]

    library_stats = scan_library_metrics(adapter_dir)
    weakest_library_top_ids = [
        item["id"] for item in sorted(library_stats["top_levels"], key=lambda item: (item["char_count"], item["label"]))[:3]
    ]

    recent_used = set(state.get("used_question_ids", [])[-8:])
    all_used = set(state.get("used_question_ids", []))
    dialog_weak_top_ids = [item["id"] for item in sorted(_dialog_top_ranking(state), key=lambda item: item["share"])[:3]]
    active_id = str(_question_payload(state.get("active_focus_question")).get("id", ""))

    best_question = QUESTION_BANK[0]
    best_score = -10_000.0
    for index, question in enumerate(QUESTION_BANK):
        question_top_ids: list[str] = []
        for node_id in question["node_ids"]:
            top_id = SUBTOPIC_TOP.get(node_id)
            if top_id and top_id not in question_top_ids:
                question_top_ids.append(top_id)

        score = 0.0
        if any(node_id in preferred_node_ids for node_id in question["node_ids"]):
            score += 5.0
        if any(top_id in preferred_top_ids for top_id in question_top_ids):
            score += 2.6
        if any(top_id in weakest_library_top_ids for top_id in question_top_ids):
            score += 2.2
        if any(top_id in dialog_weak_top_ids for top_id in question_top_ids):
            score += 1.3
        if question["id"] in recent_used:
            score -= 6.0
        elif question["id"] in all_used:
            score -= 1.4
        if question["id"] == active_id:
            score -= 2.5
        score -= index * 0.01

        if score > best_score:
            best_question = question
            best_score = score

    return _question_payload(best_question)


def update_state_from_user_message(state: dict[str, Any], user_text: str, adapter_dir: str = "") -> dict[str, Any]:
    active = _question_payload(state.get("active_focus_question"))
    if _is_control_turn(user_text):
        state["next_focus_question"] = select_next_question(state, adapter_dir=adapter_dir)
        state["updated_at"] = _now()
        return {
            "node_ids": list(active["node_ids"]),
            "top_level_ids": list(active["top_level_ids"]),
            "control_turn": True,
        }

    result = _record_text(state, user_text, "user", list(active["node_ids"]), list(active["top_level_ids"]))
    state["turn_count"] = max(int(state.get("turn_count", 0) or 0) + 1, 0)
    if result["node_ids"]:
        state["current_focus_node_ids"] = list(result["node_ids"])
    state["next_focus_question"] = select_next_question(
        state,
        preferred_node_ids=result["node_ids"],
        preferred_top_ids=result["top_level_ids"],
        adapter_dir=adapter_dir,
    )
    state["updated_at"] = _now()
    return result


def _last_question(text: str) -> str:
    matches = QUESTION_RE.findall(str(text or ""))
    return _clean(matches[-1]) if matches else ""


def infer_question_from_text(text: str, preferred_question: dict[str, Any] | None = None) -> dict[str, Any]:
    preferred = _question_payload(preferred_question)
    clean = _clean(text)
    matches = _infer_matches(clean, list(preferred["node_ids"]), list(preferred["top_level_ids"]))
    node_ids = list(matches["node_scores"]) or list(preferred["node_ids"])
    question_id = hashlib.md5((clean or preferred["text"]).encode("utf-8")).hexdigest()[:10]
    return _question_payload({"id": question_id, "text": clean or preferred["text"], "node_ids": node_ids})


def update_state_from_assistant_reply(state: dict[str, Any], assistant_reply: str, adapter_dir: str = "") -> dict[str, Any]:
    preferred = _question_payload(state.get("next_focus_question"))
    _record_text(state, assistant_reply, "assistant", list(preferred["node_ids"]), list(preferred["top_level_ids"]))

    question_text = _last_question(assistant_reply)
    active = infer_question_from_text(question_text, preferred_question=preferred) if question_text else preferred
    state["active_focus_question"] = active
    state["next_focus_question"] = select_next_question(state, preferred_node_ids=active["node_ids"], preferred_top_ids=active["top_level_ids"], adapter_dir=adapter_dir)
    state["current_focus_node_ids"] = list(active["node_ids"])
    state["used_question_ids"] = [item for item in state.get("used_question_ids", []) if str(item).strip()][-31:] + [active["id"]]
    state["updated_at"] = _now()
    return {"active_focus_question": active}


def ensure_follow_up_question(reply: str, question: dict[str, Any] | None) -> str:
    clean = str(reply or "").strip()
    question_text = str(_question_payload(question).get("text", "")).strip()
    if not question_text:
        return clean
    if _last_question(clean):
        return clean
    if not clean:
        return question_text
    return f"{clean}\n\n继续追问：{question_text}"


def _mix(primary: str, secondary: str, ratio: float) -> str:
    ratio = max(0.0, min(1.0, ratio))
    primary = primary.lstrip("#")
    secondary = secondary.lstrip("#")
    pr, pg, pb = int(primary[0:2], 16), int(primary[2:4], 16), int(primary[4:6], 16)
    sr, sg, sb = int(secondary[0:2], 16), int(secondary[2:4], 16), int(secondary[4:6], 16)
    rr = round(pr * (1.0 - ratio) + sr * ratio)
    rg = round(pg * (1.0 - ratio) + sg * ratio)
    rb = round(pb * (1.0 - ratio) + sb * ratio)
    return f"#{rr:02X}{rg:02X}{rb:02X}"


def _format_count(char_count: int) -> str:
    return "" if char_count <= 0 else f"{char_count}字"


def _build_segment_label(label: str, char_count: int) -> str:
    count_text = _format_count(char_count)
    return f"{label}\n{count_text}".strip() if count_text else str(label).strip()


def _format_share(value: float) -> str:
    return f"{round(value * 100):.0f}%"


def _format_total_chars(char_count: int) -> str:
    return f"{char_count}字"


def build_dashboard_payload(state: dict[str, Any], adapter_dir: str = "") -> dict[str, Any]:
    state = _normalize_state(state)
    library_stats = scan_library_metrics(adapter_dir)
    segments: list[dict[str, Any]] = []
    start = 90.0

    for top in library_stats["top_levels"]:
        share = float(top.get("share", 0.0) or 0.0)
        extent = -360.0 * share
        char_count = int(top.get("char_count", 0) or 0)
        display_text = _format_count(char_count)
        segments.append(
            {
                "id": top["id"],
                "label": top["label"],
                "start": round(start, 3),
                "extent": round(extent, 3),
                "share": share,
                "color": top["color"],
                "label_text": _build_segment_label(str(top["label"]), char_count),
                "value_text": display_text,
                "share_text": _format_share(share),
                "char_count": char_count,
                "weight": int(top.get("weight", BASE_WEIGHT) or BASE_WEIGHT),
            }
        )
        start += extent

    sorted_by_chars = sorted(library_stats["top_levels"], key=lambda item: (-item["char_count"], item["label"]))
    strongest = " / ".join(item["label"] for item in sorted_by_chars[:3])
    empties = [item["label"] for item in library_stats["top_levels"] if int(item["char_count"] or 0) <= 0]
    empty_text = " / ".join(empties[:4]) if empties else "暂无"
    focus = _question_payload(state.get("active_focus_question"))
    recent = _clip(str(state["recent_observations"][-1].get("summary", "")), 72) if state["recent_observations"] else ""

    summary_lines = [
        "圆盘比例按 (100 + 字数) 计算。",
        f"字数最厚：{strongest or '暂无'}",
        f"空白类目：{empty_text}",
    ]
    if recent:
        summary_lines.append(f"最近对话沉淀：{recent}")

    return {
        "title": "Knowledge Atlas",
        "subtitle": "按你已上传知识库的字数厚度生成，不再按聊天热度分配扇区。",
        "center_title": "知识库",
        "center_value": _format_total_chars(int(library_stats["total_chars"])),
        "center_subtitle": f"{library_stats['total_files']} 份材料",
        "segments": segments,
        "summary_lines": summary_lines,
        "focus_badge": "当前追问",
        "focus_prompt": focus["text"],
        "welcome_message": (
            "我会一边和你聊，一边把你的判断方式沉淀下来；上面的圆盘则直接反映你已经上传的知识库厚度。\n\n"
            "先从这个问题开始：" + focus["text"]
        ),
        "library_root": str(get_library_root(adapter_dir)),
    }


def format_state_brief(state: dict[str, Any], adapter_dir: str = "") -> str:
    state = _normalize_state(state)
    library_stats = scan_library_metrics(adapter_dir)
    strongest = "、".join(
        f"{item['label']} {item['char_count']}字"
        for item in sorted(library_stats["top_levels"], key=lambda entry: (-entry["char_count"], entry["label"]))[:3]
    ) or "暂无"
    empties = "、".join(item["label"] for item in library_stats["top_levels"] if int(item["char_count"] or 0) <= 0) or "暂无"
    lines = [
        "圆盘比例严格基于本地知识库字数，而不是聊天轮次。",
        f"厚内容类目：{strongest}",
        f"空白类目：{empties}",
        f"当前追问：{_question_payload(state.get('active_focus_question'))['text']}",
    ]
    for item in state["recent_observations"][-3:]:
        source = "用户" if item.get("source") == "user" else "AI"
        lines.append(f"- {source}: {_clip(str(item.get('summary', '')), 72)}")
    return "\n".join(lines)


def state_snapshot(adapter_dir: str = "") -> dict[str, Any]:
    state = load_state(adapter_dir=adapter_dir)
    snapshot = copy.deepcopy(state)
    snapshot["library_metrics"] = scan_library_metrics(adapter_dir)
    snapshot["dashboard"] = build_dashboard_payload(state, adapter_dir=adapter_dir)
    snapshot["prompt_summary"] = format_state_brief(state, adapter_dir=adapter_dir)
    return snapshot
