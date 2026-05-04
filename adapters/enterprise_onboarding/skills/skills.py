from __future__ import annotations

import os
import re
import sys
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ADAPTER_DIR = os.path.dirname(CURRENT_DIR)
PROJECT_DIR = os.path.dirname(os.path.dirname(ADAPTER_DIR))

for path in (CURRENT_DIR, ADAPTER_DIR, PROJECT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from adapters.shared.retrieval_pipeline import clean_inline_text, clip_text, run_rag_pipeline


WINDOW_TITLE = "Enterprise Onboarding"
TRAINING_DOC_XML_PATH = os.path.join(PROJECT_DIR, "assets", "docx_extract", "word", "document.xml")
WORD_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}

MAJOR_HEADING_RE = re.compile(r"^[一二三四五六七八九十]+、")
SUB_HEADING_RE = re.compile(r"^\d+[、.)）]")
INTERVIEW_SECTION_RE = re.compile(r"^\d+(?:\.\d+)?\s*[.、]?\s*(.+)$")
INTERVIEW_QUESTION_RE = re.compile(r"^问题\s*(\d+)\s*[：:]\s*(.+)$")

PROJECT_TECH_PROFILE = [
    {
        "id": "runtime_launcher",
        "title": "本地运行时与 launcher 架构",
        "summary": "项目是本地 Windows AI companion runtime，包含 launcher、配置管理、自检、按 adapter 切换场景。",
        "keywords": ["launcher", "runtime", "架构", "本地部署", "产品定义", "技术实现"],
    },
    {
        "id": "prompt_controls",
        "title": "Prompt 与产品控制分层",
        "summary": "项目把 role_card、interaction_mode、spoiler_level、action_permission 做成产品层控制，而不是把所有规则硬编码进 prompt。",
        "keywords": ["prompt", "提示词", "交互设计", "容错", "产品设计"],
    },
    {
        "id": "tools_and_actions",
        "title": "工具调用与动作权限",
        "summary": "运行时支持 tool calling，并通过 analysis_only / suggest_only / auto_action 控制风险边界。",
        "keywords": ["tool", "plugin", "action", "安全", "权限", "合规"],
    },
    {
        "id": "memory_context",
        "title": "上下文裁剪与 session summary",
        "summary": "项目不是无限堆历史，而是 recent window + session summary + tool output summarize 的混合上下文策略。",
        "keywords": ["上下文窗口", "性能", "成本", "记忆", "LLM"],
    },
    {
        "id": "rag_like_retrieval",
        "title": "本地知识检索与检索增强",
        "summary": "不同 adapter 会读取本地知识、案例、进度、状态，再把检索结果交给模型生成，属于典型 RAG 模式。",
        "keywords": ["rag", "知识库", "向量检索", "rerank", "重排序", "召回", "bad case"],
    },
    {
        "id": "multimodal_io",
        "title": "可选语音与视觉能力",
        "summary": "项目支持截图分析、语音输入、TTS 输出，但这些能力按需延迟加载，不是强依赖。",
        "keywords": ["多模态", "图片输入", "语音", "效果评估", "隐私"],
    },
    {
        "id": "diagnostics_quality",
        "title": "自检、诊断与工程质量",
        "summary": "launcher 中内置 self-check，检查脚本、adapter、模块、资源和 API 健康状态，强调稳定性和可运维性。",
        "keywords": ["测试", "监控", "告警", "故障恢复", "灰度发布", "工程实践"],
    },
]

PROJECT_FOCUS_BUCKETS = {
    "all": {
        "label": "项目全景重点题",
        "query_terms": ["prompt", "rag", "知识库", "产品设计", "技术实现", "测试", "合规", "监控", "成本", "项目"],
    },
    "llm": {
        "label": "LLM 与上下文重点题",
        "query_terms": ["llm", "上下文窗口", "幻觉", "评估", "随机性"],
    },
    "prompt": {
        "label": "Prompt 与交互重点题",
        "query_terms": ["prompt", "few-shot", "cot", "prompt注入", "交互设计", "容错机制"],
    },
    "rag": {
        "label": "RAG 与知识检索重点题",
        "query_terms": ["rag", "向量检索", "rerank", "重排序", "知识库", "召回", "bad case"],
    },
    "product": {
        "label": "AI 产品定义重点题",
        "query_terms": ["需求分析", "prd", "成功指标", "技术选型", "冷启动", "商业价值"],
    },
    "enterprise": {
        "label": "企业落地重点题",
        "query_terms": ["数据治理", "合规", "隐私", "roi", "监控", "ab测试", "故障恢复"],
    },
}


def _resolve_interview_doc_path() -> str:
    matches = [path for path in Path(PROJECT_DIR).glob("*需求*.txt") if path.name != "requirements.txt"]
    if matches:
        return str(matches[0])
    return str(Path(PROJECT_DIR) / "企业需求.txt")


INTERVIEW_DOC_PATH = _resolve_interview_doc_path()


@lru_cache(maxsize=1)
def _load_training_paragraphs() -> list[str]:
    if not os.path.exists(TRAINING_DOC_XML_PATH):
        return []

    root = ET.parse(TRAINING_DOC_XML_PATH).getroot()
    paragraphs: list[str] = []
    for node in root.findall(".//w:body/w:p", WORD_NS):
        text = "".join(item.text or "" for item in node.findall(".//w:t", WORD_NS))
        text = clean_inline_text(text)
        if text:
            paragraphs.append(text)
    return paragraphs


@lru_cache(maxsize=1)
def _load_training_sections() -> list[dict]:
    paragraphs = _load_training_paragraphs()
    if not paragraphs:
        return []

    sections: list[dict] = []
    current_major = "总览"
    current_title = "总览"
    buffer: list[str] = []
    seen_pairs: set[tuple[str, str]] = set()

    def flush() -> None:
        nonlocal buffer, current_title
        body = " ".join(buffer).strip()
        key = (current_major, current_title)
        if body and key not in seen_pairs:
            seen_pairs.add(key)
            sections.append(
                {
                    "source": "training",
                    "major": current_major,
                    "title": current_title,
                    "body": body,
                }
            )
        buffer = []

    for paragraph in paragraphs:
        if MAJOR_HEADING_RE.match(paragraph):
            flush()
            current_major = paragraph
            current_title = paragraph
            continue
        if SUB_HEADING_RE.match(paragraph):
            flush()
            current_title = f"{current_major} / {paragraph}"
            continue
        buffer.append(paragraph)

    flush()
    return sections


def _normalize_interview_text(text: str) -> str:
    clean = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    replacements = {
        "．": ".",
        "：": ":",
        "（": "(",
        "）": ")",
        "“": "\"",
        "”": "\"",
        "‘": "'",
        "’": "'",
        "•": "-",
        "·": ".",
        "\u2028": "\n",
        "\u2029": "\n",
        "\u0000": "",
    }
    for source, target in replacements.items():
        clean = clean.replace(source, target)
    return clean


@lru_cache(maxsize=1)
def _load_interview_questions() -> list[dict]:
    if not os.path.exists(INTERVIEW_DOC_PATH):
        return []

    raw_text = _normalize_interview_text(Path(INTERVIEW_DOC_PATH).read_text(encoding="utf-8"))
    lines = [clean_inline_text(line) for line in raw_text.split("\n")]
    lines = [line for line in lines if line]

    questions: list[dict] = []
    current_section = "未分类"
    current_subsection = ""

    for line in lines:
        if line.startswith("问题"):
            match = INTERVIEW_QUESTION_RE.match(line)
            if match:
                number = match.group(1)
                question = match.group(2).strip()
            else:
                number = ""
                question = line.replace("问题", "", 1).strip(" :")
            questions.append(
                {
                    "source": "interview",
                    "section": current_section,
                    "subsection": current_subsection,
                    "number": number,
                    "question": question,
                }
            )
            continue

        if "篇" in line or "阶段" in line or "专项" in line or "场景" in line:
            current_section = line.lstrip(".").strip()
            current_subsection = ""
            continue

        section_match = INTERVIEW_SECTION_RE.match(line)
        if section_match and any(
            tag in line
            for tag in ("LLM", "向量", "Prompt", "RAG", "企业", "数据治理", "安全合规", "成本优化", "工程实践", "多模态", "面试", "压力测试", "业务深挖")
        ):
            current_subsection = line
            continue

        if line.startswith("第") and "阶段" in line:
            current_subsection = line

    return questions


def _build_training_outline_lines() -> list[str]:
    lines = []
    current_major = ""
    for section in _load_training_sections():
        major = str(section.get("major", "")).strip()
        title = str(section.get("title", "")).strip()
        if major and major != current_major:
            current_major = major
            lines.append(major)
        if title and title != major and "/" in title:
            lines.append(f"- {title.split('/', 1)[1].strip()}")
    return lines


def _build_interview_outline_lines() -> list[str]:
    seen: set[str] = set()
    lines: list[str] = []
    for item in _load_interview_questions():
        section = str(item.get("section", "")).strip()
        subsection = str(item.get("subsection", "")).strip()
        if section and section not in seen:
            seen.add(section)
            lines.append(section)
        key = f"{section}::{subsection}"
        if subsection and key not in seen:
            seen.add(key)
            lines.append(f"- {subsection}")
    return lines


def _run_training_search(query: str, top_k: int, recall_k: int) -> dict:
    return run_rag_pipeline(
        _load_training_sections(),
        query,
        top_k=top_k,
        recall_k=recall_k,
        title_key="title",
        body_key="body",
    )


def _run_interview_search(query: str, top_k: int, recall_k: int) -> dict:
    records = []
    for item in _load_interview_questions():
        enriched = dict(item)
        enriched["_search_title"] = f"{item.get('section', '')} {item.get('subsection', '')} 问题{item.get('number', '')}"
        enriched["_search_body"] = str(item.get("question", ""))
        records.append(enriched)
    return run_rag_pipeline(
        records,
        query,
        top_k=top_k,
        recall_k=recall_k,
        title_key="_search_title",
        body_key="_search_body",
    )


def _find_training_sections(query: str, top_k: int = 3, recall_k: int = 8) -> list[dict]:
    return [entry["record"] for entry in _run_training_search(query, top_k, recall_k)["ranked"]]


def _find_interview_questions(query: str, top_k: int = 5, recall_k: int = 12) -> list[dict]:
    return [entry["record"] for entry in _run_interview_search(query, top_k, recall_k)["ranked"]]


def _collect_project_relevant_questions(bucket: str = "all", top_k: int = 10) -> list[dict]:
    config = PROJECT_FOCUS_BUCKETS.get(bucket, PROJECT_FOCUS_BUCKETS["all"])
    scored: dict[tuple[str, str], dict] = {}

    for term in config["query_terms"]:
        for rank, item in enumerate(_find_interview_questions(term, top_k=top_k), 1):
            key = (str(item.get("number", "")), str(item.get("question", "")))
            entry = scored.setdefault(key, {"item": item, "score": 0, "matched_terms": []})
            entry["score"] += max(top_k - rank + 1, 1)
            if term not in entry["matched_terms"]:
                entry["matched_terms"].append(term)

    ordered = sorted(scored.values(), key=lambda entry: entry["score"], reverse=True)
    return ordered[: max(top_k, 1)]


def _build_stage_plan(stage: str) -> str:
    normalized = str(stage or "").strip().lower()
    if normalized in {"", "day1", "day-1", "d1", "first_day"}:
        return (
            "Day 1 培训建议：\n"
            "1. 完成平台登录与权限确认，先区分个人测试和团队空间。\n"
            "2. 先通读提示词、工作流、插件、知识库四个核心模块。\n"
            "3. 选 1 个真实业务场景，写出目标用户、输入、输出、约束。\n"
            "4. 阅读合规条款，尤其是隐私、授权、知识库内容边界。\n"
            "5. 用 5-8 道基础题检验理解：LLM、Prompt、RAG、知识库建设。"
        )
    if normalized in {"week1", "week-1", "w1", "first_week"}:
        return (
            "Week 1 培训建议：\n"
            "1. 建立技术基础：LLM、向量检索、Prompt、RAG 四个模块先过一遍。\n"
            "2. 建立产品视角：需求分析、成功指标、技术选型、容错设计。\n"
            "3. 建立企业落地意识：数据治理、安全合规、成本优化、监控告警。\n"
            "4. 做一次模拟面试，重点练项目讲述、技术选型、Bad Case、商业价值。\n"
            "5. 最后输出一份自己的 AI 产品学习地图和 30 天计划。"
        )
    if normalized in {"interview", "mock_interview", "面试"}:
        return (
            "模拟面试训练建议：\n"
            "1. 先按四组训练：基础原理、RAG/Prompt、企业落地、真实面试题。\n"
            "2. 每题先用“结论-原理-例子-边界”四段式作答。\n"
            "3. 项目题统一补充指标、取舍、风险、复盘。\n"
            "4. 对不会的问题练“承认未知 + 给分析框架 + 给验证方法”。\n"
            "5. 每轮结束后记录 3 个薄弱点，持续回炉。"
        )
    return (
        "Project-start 建议：\n"
        "1. 先判断场景是否真的适合 AI，而不是默认上模型。\n"
        "2. 明确是靠 Prompt、RAG、Workflow、Plugin 还是微调解决问题。\n"
        "3. 先设计评估指标、回退策略、监控和成本边界，再进开发。\n"
        "4. 上线前补齐隐私、授权、审核、灰度和故障恢复方案。\n"
        "5. 项目结束后沉淀 Bad Case、问答集和数据飞轮。"
    )


def _answer_framework_for_question(question: str) -> str:
    text = clean_inline_text(question)
    if not text:
        return "请先提供一个问题。"

    if any(token in text for token in ("项目", "最成功", "成功", "失败", "重新做", "商业价值")):
        return (
            "推荐回答框架：\n"
            "1. 业务背景：场景、目标用户、核心痛点。\n"
            "2. 目标指标：效率、准确率、转化、满意度、成本等。\n"
            "3. 方案选择：为什么选 Prompt / RAG / Workflow / Plugin / 微调。\n"
            "4. 落地过程：关键取舍、难点、Bad Case、协作方式。\n"
            "5. 结果复盘：最终指标、业务价值、经验教训、如果重做会改什么。"
        )
    if any(token in text for token in ("技术选型", "方案选择", "什么时候用", "区别")):
        return (
            "推荐回答框架：\n"
            "1. 先讲问题类型和约束条件。\n"
            "2. 给出方案候选：Prompt、RAG、Workflow、Plugin、微调等。\n"
            "3. 说明取舍依据：效果、成本、时效、可控性、工程复杂度。\n"
            "4. 给最终选择和不选其他方案的原因。\n"
            "5. 最后补上线后的验证指标。"
        )
    if any(token in text for token in ("不知道", "不会", "不清楚")):
        return (
            "推荐回答框架：\n"
            "1. 先诚实承认当前没有确定答案。\n"
            "2. 说明你会怎么拆问题、补信息、验证结论。\n"
            "3. 给一个你当前最可能的判断方向。\n"
            "4. 补一句风险控制或验证路径，体现思考能力。"
        )
    if any(token in text for token in ("协作", "团队", "跨部门")):
        return (
            "推荐回答框架：\n"
            "1. 先讲目标对齐：业务目标、技术目标、上线边界。\n"
            "2. 再讲分工机制：产品、算法、工程、运营、合规分别负责什么。\n"
            "3. 说明如何用评估指标和 Bad Case 统一语言。\n"
            "4. 最后讲冲突如何决策、风险如何升级。"
        )
    if any(token in text for token in ("评估", "指标", "效果", "测试")):
        return (
            "推荐回答框架：\n"
            "1. 明确评估对象：模型、检索、系统、业务结果。\n"
            "2. 区分离线指标、在线指标和人工评测。\n"
            "3. 补充 Bad Case、分层样本和回归机制。\n"
            "4. 说明评估结果如何反哺优化。"
        )
    return (
        "推荐回答框架：\n"
        "1. 结论。\n"
        "2. 原理或方法。\n"
        "3. 业务/工程例子。\n"
        "4. 风险与边界。\n"
        "5. 如果是面试题，再补你自己的实践或判断。"
    )


def read_training_outline(view: str = "summary", **_kwargs) -> str:
    sections = _load_training_sections()
    if not sections:
        return "未找到培训手册，预期文件为 assets/docx_extract/word/document.xml"
    if view == "all":
        return "\n\n".join(f"{section['title']}\n{section['body']}" for section in sections)
    outline = _build_training_outline_lines()
    return "\n".join(
        [
            "平台培训手册目录：",
            *outline[:24],
            "",
            "主题覆盖：准备工作、合规承诺、HiAgent 基础、知识库建设、智能体搭建。",
        ]
    )


def run_training_rag_search(keyword: str = "", top_k: int = 3, recall_k: int = 8, user_text: str = "", **_kwargs) -> str:
    query = clean_inline_text(keyword or user_text)
    if not query:
        return "请提供关键词或问题，我再执行培训手册 RAG 检索。"
    result = _run_training_search(query, top_k, recall_k)
    if not result["ranked"]:
        return f"培训手册 RAG 未召回到有效内容：{query}"
    lines = [
        f"培训手册 RAG 检索：{query}",
        f"召回候选数：{result['recall_candidates']}，进入重排序：{result['recall_pool_size']}，最终返回：{len(result['ranked'])}",
    ]
    for index, entry in enumerate(result["ranked"], 1):
        item = entry["record"]
        lines.append(f"{index}. {item['title']} (recall={entry['recall_score']}, rerank={entry['rerank_score']})")
        lines.append(f"   {clip_text(item['body'], 280)}")
    return "\n".join(lines)


def search_training_manual(keyword: str = "", top_k: int = 3, user_text: str = "", **_kwargs) -> str:
    return run_training_rag_search(keyword=keyword, top_k=top_k, user_text=user_text)


def read_compliance_commitments(**_kwargs) -> str:
    sections = _find_training_sections("校内智能体 建设者 承诺 合规 隐私 授权", top_k=8)
    if not sections:
        return "本地培训手册中未检索到合规承诺相关内容。"
    lines = ["合规承诺摘要："]
    seen: set[str] = set()
    for section in sections:
        short_title = section["title"].split("/", 1)[-1].strip()
        if short_title in {"二、校内智能体建设者必须履行的相关承诺", "总览"} or short_title in seen:
            continue
        seen.add(short_title)
        lines.append(f"- {short_title}：{clip_text(section['body'], 180)}")
    return "\n".join(lines)


def read_interview_outline(view: str = "summary", **_kwargs) -> str:
    questions = _load_interview_questions()
    if not questions:
        return f"未找到面试题库，预期文件为 {os.path.basename(INTERVIEW_DOC_PATH)}"
    if view == "all":
        lines = []
        for item in questions:
            prefix = f"{item['section']} / {item['subsection']}".strip(" /")
            lines.append(f"{prefix} / 问题{item['number']}：{item['question']}")
        return "\n".join(lines)
    outline = _build_interview_outline_lines()
    return "\n".join(["面试题库目录：", *outline[:40], "", f"总题量：{len(questions)} 题。"])


def run_interview_rag_search(keyword: str = "", top_k: int = 5, recall_k: int = 12, user_text: str = "", **_kwargs) -> str:
    query = clean_inline_text(keyword or user_text)
    if not query:
        return "请提供关键词或问题，我再执行面试题库 RAG 检索。"
    result = _run_interview_search(query, top_k, recall_k)
    if not result["ranked"]:
        return f"面试题库 RAG 未召回到有效题目：{query}"
    lines = [
        f"面试题库 RAG 检索：{query}",
        f"召回候选数：{result['recall_candidates']}，进入重排序：{result['recall_pool_size']}，最终返回：{len(result['ranked'])}",
    ]
    for index, entry in enumerate(result["ranked"], 1):
        item = entry["record"]
        prefix = f"{item['section']} / {item['subsection']}".strip(" /")
        lines.append(
            f"{index}. {prefix} / 问题{item['number']}：{item['question']} (recall={entry['recall_score']}, rerank={entry['rerank_score']})"
        )
    return "\n".join(lines)


def search_interview_bank(keyword: str = "", top_k: int = 5, user_text: str = "", **_kwargs) -> str:
    return run_interview_rag_search(keyword=keyword, top_k=top_k, user_text=user_text)


def build_mock_interview_set(topic: str = "企业落地", count: int = 5, **_kwargs) -> str:
    query = clean_inline_text(topic or "企业落地")
    matches = _find_interview_questions(query, top_k=max(count, 1))
    if not matches and any(token in query for token in ("企业", "落地", "治理", "合规", "成本", "监控", "roi", "ab")):
        matches = [
            item
            for item in _load_interview_questions()
            if "企业落地篇" in str(item.get("section", "")) or str(item.get("subsection", "")).startswith("3.")
        ][: max(count, 1)]
    if not matches:
        matches = _load_interview_questions()[: max(count, 1)]
    lines = [f"模拟面试题单：{query}"]
    for index, item in enumerate(matches[: max(count, 1)], 1):
        lines.append(f"{index}. 问题{item['number']}：{item['question']}")
    lines.append("")
    lines.append("建议答题顺序：先给结论，再讲方法，接着举例，最后补风险和边界。")
    return "\n".join(lines)


def read_project_focus_map(**_kwargs) -> str:
    lines = ["项目技术画像与面试重点映射："]
    for index, item in enumerate(PROJECT_TECH_PROFILE, 1):
        lines.append(f"{index}. {item['title']}：{item['summary']}")
        lines.append(f"   对应高频题方向：{'、'.join(item['keywords'])}")
    return "\n".join(lines)


def build_project_priority_set(focus: str = "all", top_k: int = 10, **_kwargs) -> str:
    bucket = PROJECT_FOCUS_BUCKETS.get(focus, PROJECT_FOCUS_BUCKETS["all"])
    matches = _collect_project_relevant_questions(focus, top_k=top_k)
    if not matches:
        return f"未能基于当前项目画像生成重点题单：{focus}"
    lines = [f"{bucket['label']}："]
    for index, entry in enumerate(matches, 1):
        item = entry["item"]
        prefix = f"{item['section']} / {item['subsection']}".strip(" /")
        lines.append(f"{index}. {prefix} / 问题{item['number']}：{item['question']}")
        lines.append(f"   为什么重要：和当前项目的 {' / '.join(entry['matched_terms'][:3])} 能力直接相关。")
    return "\n".join(lines)


def explain_project_question_relevance(question: str = "", user_text: str = "", **_kwargs) -> str:
    query = clean_inline_text(question or user_text)
    if not query:
        return "请提供一个问题，我再解释它和当前项目的关联。"
    related_profiles = []
    lowered = query.lower()
    for item in PROJECT_TECH_PROFILE:
        if any(keyword.lower() in lowered for keyword in item["keywords"]):
            related_profiles.append(item)
    if not related_profiles:
        related_profiles = PROJECT_TECH_PROFILE[:3]
    lines = [f"题目与当前项目的关联：{query}"]
    for item in related_profiles[:3]:
        lines.append(f"- {item['title']}：{item['summary']}")
    lines.append("建议答题时把项目里的真实机制讲出来，而不是只讲概念。")
    return "\n".join(lines)


def build_answer_framework(question: str = "", user_text: str = "", **_kwargs) -> str:
    return _answer_framework_for_question(question or user_text)


def build_onboarding_plan(stage: str = "day1", **_kwargs) -> str:
    return _build_stage_plan(stage)


def get_dynamic_context(save_dir: str = "", adapter_dir: str = "", user_text: str = "", **_kwargs) -> str:
    latest_user_text = clean_inline_text(user_text)
    return "\n".join(
        [
            "你是企业 AI 新人培训与面试训练助手。",
            "- 回答时优先使用本地资料，不要硬猜。",
            "- 当前有两类本地知识：平台培训手册、AI 产品经理面试题库。",
            "- 还维护了一份项目技术画像，用于从 76 道题里挑出和本项目最相关的重点题。",
            "- 当前项目技术路线默认应该体现 RAG：文档切分、召回、重排序、结果压缩、再生成。",
            "- 如果是培训问题，优先给出下一步行动建议。",
            "- 如果是面试问题，优先给出回答框架，再补核心观点。",
            "- 如果用户问哪些题和项目最相关，优先从项目技术画像映射到重点题单。",
            "- 合规、隐私、授权、数据安全问题默认保守回答。",
            "- 如果本地资料不足以支持一个确定结论，要明确说明“本地资料未覆盖”。",
            "",
            read_training_outline(),
            "",
            read_interview_outline(),
            "",
            f"最近用户问题：{latest_user_text or '<empty>'}",
        ]
    )


def get_request_settings(**_kwargs) -> dict[str, object]:
    return {
        "max_context_visible_messages": 4,
        "max_persisted_visible_messages": 4,
        "restored_visible_messages": 2,
        "include_latest_user_image": False,
    }


def get_active_tools(all_tools: list[dict], user_text: str = "", **_kwargs) -> list[str]:
    text = clean_inline_text(user_text).lower()
    if not text:
        return ["read_training_outline", "read_interview_outline", "build_onboarding_plan"]

    selected = []
    if any(token in text for token in ("合规", "隐私", "授权", "数据安全", "安全")):
        selected.append("read_compliance_commitments")
    if any(token in text for token in ("手册", "知识库", "工作流", "插件", "提示词", "模型", "培训", "入职", "召回", "重排序", "rerank")):
        selected.append("search_training_manual")
    if any(token in text for token in ("面试", "题库", "mock", "模拟", "回答", "项目", "llm", "rag", "prompt", "向量检索", "召回", "重排序", "rerank", "数据治理", "roi", "ab测试", "监控")):
        selected.append("search_interview_bank")
    if any(token in text for token in ("项目相关", "重点题", "高频题", "哪些题", "项目技术", "最相关")):
        selected.append("build_project_priority_set")
    if any(token in text for token in ("为什么重要", "有什么关系", "怎么关联", "和项目的关系")):
        selected.append("explain_project_question_relevance")
    if any(token in text for token in ("怎么回答", "回答框架", "怎么讲", "如何回答")):
        selected.append("build_answer_framework")
    if any(token in text for token in ("题单", "抽题", "模拟面试", "出题")):
        selected.append("build_mock_interview_set")
    if any(token in text for token in ("学习计划", "培训计划", "第一周", "day1", "week1")):
        selected.append("build_onboarding_plan")
    if any(token in text for token in ("目录", "大纲", "章节", "有哪些")):
        selected.extend(["read_training_outline", "read_interview_outline"])
    if not selected:
        selected = ["build_project_priority_set", "search_interview_bank", "build_answer_framework"]

    deduped = []
    for name in selected:
        if name not in deduped:
            deduped.append(name)
    return deduped


def try_fast_response(user_text: str = "", **_kwargs) -> dict | None:
    text = clean_inline_text(user_text)
    lowered = text.lower()
    if not text:
        return {
            "reply": (
                "这套助手现在不只是新人培训，还能做 AI 产品经理面试训练。"
                "你可以让我按主题抽题、生成模拟面试题单、给某一道题的回答框架，"
                "也可以继续问平台手册、知识库、工作流、合规，以及结合项目的 RAG 重点题。"
            ),
            "meta": {"path": "default_intro"},
        }
    if any(token in lowered for token in ("怎么开始准备面试", "模拟面试", "我要面试", "面试怎么准备")):
        return {"reply": _build_stage_plan("interview"), "meta": {"path": "interview_fast_path"}}
    if any(token in lowered for token in ("我是新人", "刚入职", "怎么开始", "从哪开始")):
        return {"reply": _build_stage_plan("day1"), "meta": {"path": "day1_fast_path"}}
    if any(token in lowered for token in ("哪些题和项目最相关", "我们项目重点题", "项目相关重点题")):
        return {"reply": build_project_priority_set("all", 8), "meta": {"path": "project_priority_fast_path"}}
    return None


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_training_outline",
            "description": "读取本地平台培训手册目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {"type": "string", "enum": ["summary", "all"], "description": "summary 返回目录摘要，all 返回完整解析结果。"}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_training_manual",
            "description": "对本地平台培训手册执行 RAG 检索，包含召回与重排序。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "检索关键词或问题。"},
                    "top_k": {"type": "integer", "description": "返回命中条数，默认 3。"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_training_rag_search",
            "description": "显式执行培训手册 RAG 检索，返回召回候选数、重排序池和最终结果。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "检索关键词或问题。"},
                    "top_k": {"type": "integer", "description": "最终返回条数。"},
                    "recall_k": {"type": "integer", "description": "召回池大小。"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_compliance_commitments",
            "description": "汇总培训手册中的合规、授权、隐私和责任要求。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_interview_outline",
            "description": "读取本地 AI 产品经理面试题库目录。",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {"type": "string", "enum": ["summary", "all"], "description": "summary 返回目录摘要，all 返回全部题目。"}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_interview_bank",
            "description": "对 AI 产品经理面试题库执行 RAG 检索，包含召回与重排序。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "检索关键词或问题。"},
                    "top_k": {"type": "integer", "description": "返回题目数量，默认 5。"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_interview_rag_search",
            "description": "显式执行面试题库 RAG 检索，返回召回候选数、重排序池和最终结果。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "检索关键词或问题。"},
                    "top_k": {"type": "integer", "description": "最终返回条数。"},
                    "recall_k": {"type": "integer", "description": "召回池大小。"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_mock_interview_set",
            "description": "按主题生成一组模拟面试题。",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "例如 企业落地、RAG、Prompt、项目复盘。"},
                    "count": {"type": "integer", "description": "题目数量。"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_project_focus_map",
            "description": "读取当前项目的技术画像，以及它映射到哪些面试重点方向。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_project_priority_set",
            "description": "基于当前项目技术画像，从 76 道题中挑出最该重点训练的题。",
            "parameters": {
                "type": "object",
                "properties": {
                    "focus": {"type": "string", "enum": ["all", "llm", "prompt", "rag", "product", "enterprise"], "description": "按能力方向筛选重点题。"},
                    "top_k": {"type": "integer", "description": "返回题目数量。"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "explain_project_question_relevance",
            "description": "解释某一道题为什么和当前项目高度相关，答题时应该结合哪些项目事实。",
            "parameters": {
                "type": "object",
                "properties": {"question": {"type": "string", "description": "题目或主题。"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_answer_framework",
            "description": "给某个面试题或培训题生成推荐回答框架。",
            "parameters": {
                "type": "object",
                "properties": {"question": {"type": "string", "description": "原始问题。"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_onboarding_plan",
            "description": "生成新人培训计划或模拟面试训练计划。",
            "parameters": {
                "type": "object",
                "properties": {
                    "stage": {"type": "string", "enum": ["day1", "week1", "project_start", "interview"], "description": "计划阶段。"}
                },
            },
        },
    },
]


SKILL_GROUPS = [
    {
        "id": "enterprise_training_manual",
        "label": "Training Manual Retrieval",
        "scope": "adapter",
        "description": "Training-outline, compliance, and manual-retrieval tools for internal onboarding content.",
        "tools": [
            "read_training_outline",
            "search_training_manual",
            "run_training_rag_search",
            "read_compliance_commitments",
        ],
    },
    {
        "id": "enterprise_interview_prep",
        "label": "Interview Preparation",
        "scope": "adapter",
        "description": "Interview-bank search and answer-structure tools for enterprise onboarding preparation.",
        "tools": [
            "read_interview_outline",
            "search_interview_bank",
            "run_interview_rag_search",
            "build_mock_interview_set",
            "build_answer_framework",
        ],
    },
    {
        "id": "enterprise_project_alignment",
        "label": "Project Alignment",
        "scope": "adapter",
        "description": "Project-focus and onboarding-planning tools tied to this enterprise onboarding adapter.",
        "tools": [
            "read_project_focus_map",
            "build_project_priority_set",
            "explain_project_question_relevance",
            "build_onboarding_plan",
        ],
    },
]
