from __future__ import annotations

import json
from pathlib import Path

from wiki_retrieval import search_local_wiki


TEST_CASES = [
    {
        "query": "量子月怎么去",
        "expected_any": ("量子卫星", "量子三大法则"),
    },
    {
        "query": "安康鱼怕什么",
        "expected_any": ("安康鱼", "黑棘星"),
    },
    {
        "query": "Nomai 为什么灭绝",
        "expected_any": ("挪麦人", "幽灵物质"),
    },
    {
        "query": "异星客梦境",
        "expected_any": ("异星客", "鹿人", "梦世界"),
    },
    {
        "query": "文物是干什么的",
        "expected_any": ("文物", "提灯", "入梦"),
    },
    {
        "query": "木筏怎么开",
        "expected_any": ("木筏", "暗河", "区域移动"),
    },
    {
        "query": "他打着灯，我该靠近他吗",
        "expected_any": ("守卫", "警钟", "潜行"),
    },
    {
        "query": "我要怎么下这个井",
        "expected_any": ("星光海湾", "井", "关灯"),
    },
    {
        "query": "河流低地是什么地方",
        "expected_any": ("河流低地", "现实区域"),
    },
    {
        "query": "无尽峡谷是什么地方",
        "expected_any": ("无尽峡谷", "梦境区域"),
    },
    {
        "query": "加布罗是谁",
        "expected_any": ("加布罗", "深巨星", "时间循环"),
    },
    {
        "query": "索拉纳姆是谁",
        "expected_any": ("索拉纳姆", "量子月", "挪麦"),
    },
    {
        "query": "幽禁者是谁",
        "expected_any": ("幽禁者", "DLC", "反叛者"),
    },
    {
        "query": "幻灯片有什么用",
        "expected_any": ("幻灯片", "投影屋", "线索"),
    },
    {
        "query": "档案室是什么",
        "expected_any": ("档案室", "密室", "真相"),
    },
    {
        "query": "熄灯后怎么走",
        "expected_any": ("熄灯后", "路线变化", "黑暗路径"),
    },
    {
        "query": "为什么死了还能在梦里",
        "expected_any": ("死亡入梦", "警钟失效", "梦境"),
    },
    {
        "query": "放下文物会怎样",
        "expected_any": ("放下文物", "观察方式", "隐藏结构"),
    },
    {
        "query": "太阳站是干什么的",
        "expected_any": ("太阳站", "挪麦", "不是引爆太阳"),
    },
    {
        "query": "量子月第六个位置怎么去",
        "expected_any": ("第六位置", "北极祭坛", "量子月"),
    },
    {
        "query": "Vessel 怎么去",
        "expected_any": ("Vessel", "黑棘星", "逃生舱"),
    },
    {
        "query": "信号望远镜有什么用",
        "expected_any": ("信号望远镜", "旅行者", "乐器"),
    },
    {
        "query": "黄金哈斯人雕像",
        "expected_any": ("黄金哈斯人雕像",),
    },
]


def _hit_keys(report: dict) -> list[str]:
    return [str(item.get("key", "")).strip() for item in report.get("rag_hits", [])]


def run_smoke_test() -> dict:
    results: list[dict] = []
    for case in TEST_CASES:
        query = case["query"]
        expected_any = tuple(case["expected_any"])
        keyword_report = search_local_wiki(query, mode="keyword", top_k=2)
        rag_report = search_local_wiki(query, mode="rag", top_k=2)
        keyword_keys = [str(item.get("key", "")).strip() for item in keyword_report.get("keyword_hits", [])]
        rag_keys = _hit_keys(rag_report)
        rag_success = any(any(expected in key for expected in expected_any) for key in rag_keys)
        results.append(
            {
                "query": query,
                "expected_any": list(expected_any),
                "keyword_hit_count": len(keyword_keys),
                "keyword_top_keys": keyword_keys,
                "rag_hit_count": len(rag_keys),
                "rag_top_keys": rag_keys,
                "rag_success": rag_success,
            }
        )

    passed = sum(1 for item in results if item["rag_success"])
    return {
        "total_cases": len(results),
        "passed_cases": passed,
        "results": results,
    }


if __name__ == "__main__":
    report = run_smoke_test()
    print(json.dumps(report, ensure_ascii=False, indent=2))
