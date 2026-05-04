from __future__ import annotations

import json
from pathlib import Path
from typing import Any


SAVE_FILE_NAME = "data.owsave"
TRAVELER_FLAGS = (
    "SayHiToEsker",
    "ChertFirstContact",
    "MET_RIEBECK",
    "TALKED_TO_GABBRO",
    "MetFeldspar",
)
WARP_FACT_PATTERNS = (
    "TT_TIME_LOOP_DEVICE",
    "BH_WARP_RECEIVER",
    "CT_HIGH_ENERGY_LAB",
    "CT_WARP_TOWER_MAP",
    "S_SUNSTATION",
    "ASH_TWIN_PROJECT",
    "ATP_",
)
QUANTUM_FACT_PATTERNS = (
    "QUANTUM",
    "QM_",
)
EYE_FACT_PATTERNS = (
    "TM_EYE_LOCATOR",
    "OPC_EYE_COORDINATES",
)
VESSEL_FACT_PATTERNS = (
    "DB_VESSEL",
)
DLC_FACT_PATTERNS = (
    "IP_",
)
BASE_KEY_NODE_ORDER = (
    "time_loop_started",
    "translator_online",
    "signal_network_built",
    "quantum_rules_started",
    "solanum_met",
    "ash_twin_project_thread",
    "vessel_found",
    "eye_coordinates_found",
)
BASE_KEY_NODE_META = {
    "time_loop_started": {
        "label": "时间循环启动",
        "summary": "玩家已经经历过循环死亡与重置，可以默认知道基础回环机制。",
    },
    "translator_online": {
        "label": "翻译器已启用",
        "summary": "玩家已经使用过翻译器，提示可引用诺麦文字与遗迹观察。",
    },
    "signal_network_built": {
        "label": "信号与旅行者网络建立",
        "summary": "玩家已能通过信号与旅行者线索串联探索方向。",
    },
    "quantum_rules_started": {
        "label": "量子规则链启动",
        "summary": "玩家已进入量子线，可直接结合量子规则、相关场景和地点给出解释。",
    },
    "solanum_met": {
        "label": "索拉纳姆接触",
        "summary": "玩家已触达量子月深层阶段，可直接讨论索拉纳姆、量子月和相关结论。",
    },
    "ash_twin_project_thread": {
        "label": "灰烬双星计划链启动",
        "summary": "玩家已接触跃迁塔、高能实验室、太阳站或时间循环装置相关真相。",
    },
    "vessel_found": {
        "label": "Vessel 线索已触达",
        "summary": "玩家已进入 Vessel 相关阶段，适合给短链路地点连接提示。",
    },
    "eye_coordinates_found": {
        "label": "眼之坐标已获取",
        "summary": "玩家已经拿到终局关键前置，可直接讨论终局路线、前置条件和执行步骤。",
    },
}


def _candidate_save_paths(save_dir: str) -> list[Path]:
    base = Path(save_dir).expanduser()
    if not base.exists():
        return []

    candidates: list[Path] = []
    if base.is_file() and base.name == SAVE_FILE_NAME:
        candidates.append(base)
    else:
        patterns = (
            SAVE_FILE_NAME,
            f"SteamSaves/*/{SAVE_FILE_NAME}",
            f"Backup/*/{SAVE_FILE_NAME}",
        )
        for pattern in patterns:
            candidates.extend(path for path in base.glob(pattern) if path.is_file())

    unique_candidates = sorted(set(candidates), key=lambda path: path.stat().st_mtime, reverse=True)
    return unique_candidates


def find_latest_save_file(save_dir: str) -> str:
    candidates = _candidate_save_paths(save_dir)
    return str(candidates[0]) if candidates else ""


def _load_json_file(path: str) -> dict[str, Any]:
    if not path:
        return {}
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _revealed_facts(save_data: dict[str, Any]) -> set[str]:
    raw_facts = save_data.get("shipLogFactSaves", {})
    if not isinstance(raw_facts, dict):
        return set()

    revealed: set[str] = set()
    for fact_id, payload in raw_facts.items():
        if not isinstance(fact_id, str) or not isinstance(payload, dict):
            continue
        reveal_order = int(payload.get("revealOrder", -1) or -1)
        if reveal_order >= 0 or bool(payload.get("read")) or bool(payload.get("newlyRevealed")):
            revealed.add(fact_id)
    return revealed


def _count_matching_facts(facts: set[str], patterns: tuple[str, ...]) -> int:
    count = 0
    for fact_id in facts:
        upper_fact = fact_id.upper()
        if any(pattern in upper_fact for pattern in patterns):
            count += 1
    return count


def _build_base_key_nodes(
    *,
    conditions: dict[str, Any],
    loop_count: int,
    revealed_facts: set[str],
    known_signal_count: int,
    traveler_contact_count: int,
    quantum_fact_count: int,
    warp_fact_count: int,
    vessel_fact_count: int,
) -> dict[str, dict[str, Any]]:
    node_hits = {
        "time_loop_started": loop_count > 0,
        "translator_online": bool(conditions.get("HAS_USED_TRANSLATOR")),
        "signal_network_built": traveler_contact_count >= 2 or known_signal_count >= 10,
        "quantum_rules_started": quantum_fact_count >= 3 or bool(conditions.get("MET_SOLANUM")),
        "solanum_met": bool(conditions.get("MET_SOLANUM")),
        "ash_twin_project_thread": warp_fact_count >= 3,
        "vessel_found": vessel_fact_count >= 1,
        "eye_coordinates_found": any(fact_id.startswith("OPC_EYE_COORDINATES") for fact_id in revealed_facts),
    }

    key_nodes: dict[str, dict[str, Any]] = {}
    for key in BASE_KEY_NODE_ORDER:
        meta = BASE_KEY_NODE_META[key]
        key_nodes[key] = {
            "hit": bool(node_hits[key]),
            "label": meta["label"],
            "summary": meta["summary"],
        }
    return key_nodes


def _active_key_node_keys(key_nodes: dict[str, dict[str, Any]]) -> list[str]:
    return [key for key in BASE_KEY_NODE_ORDER if key_nodes.get(key, {}).get("hit")]


def _select_main_segment(
    key_nodes: dict[str, dict[str, Any]],
    loop_count: int,
    revealed_fact_count: int,
) -> tuple[str, str]:
    node = lambda key: bool(key_nodes.get(key, {}).get("hit"))

    if not node("time_loop_started"):
        return "prelaunch", "还没真正进入时间循环，先偏向起飞、生存和方向确认。"
    if loop_count <= 2 and revealed_fact_count < 12:
        return "first_loops", "刚经历前几轮循环，先用低压引导帮助玩家建立基本认知。"
    if node("eye_coordinates_found") and node("vessel_found") and node("ash_twin_project_thread"):
        return "final_route_ready", "终局关键节点已经齐备，可直接讨论终局路线、前置条件和执行步骤。"
    if node("eye_coordinates_found"):
        return "coordinates_recovered", "已经拿到眼之坐标，可直接衔接终局路线或补充前置理解。"
    if node("vessel_found"):
        return "vessel_route", "玩家已进入 Vessel 阶段，适合给短链路地点连接提示。"
    if node("ash_twin_project_thread"):
        return "ash_twin_project", "玩家已接触灰烬双星计划链，可直接串联相关地点、装置和因果关系。"
    if node("solanum_met"):
        return "quantum_moon_breakthrough", "玩家已接触索拉纳姆，量子线提示可以更明确。"
    if node("quantum_rules_started"):
        return "quantum_rules", "玩家正在量子线中，可直接给出规则、线索和推进方向。"
    if node("signal_network_built"):
        return "signals_and_travelers", "玩家已建立基础探索网络，适合用信号和旅行者线索引导。"
    if node("translator_online"):
        return "nomai_literacy", "玩家已开始阅读诺麦文字，提示可以围绕遗迹与文本线索组织。"
    return "early_exploration", "玩家仍在广泛探索阶段，优先帮助定位问题和下一步可去的地方。"


def _select_dlc_segment(dlc_fact_count: int, revealed_facts: set[str]) -> tuple[str, str]:
    if dlc_fact_count <= 0:
        return "dlc_unseen", "尚未发现明显 DLC 线索。"

    dream_zone_count = sum(1 for fact_id in revealed_facts if "DREAM_ZONE" in fact_id or "DREAM_LAKE" in fact_id)
    archive_count = sum(1 for fact_id in revealed_facts if "LIBRARY" in fact_id or "_RULE_" in fact_id)
    if archive_count >= 3:
        return "dlc_archives_opened", "已进入梦境档案/规则解释阶段，可直接讨论规则、区域目标和推进步骤。"
    if dream_zone_count >= 2:
        return "dlc_dream_entry", "已进入 DLC 梦境区域，提示可以偏向潜入、观察与规则确认。"
    if dlc_fact_count >= 10:
        return "dlc_dream_investigation", "已深入异星客梦境链，可做更具体的区域与规则提示。"
    return "dlc_contact", "已接触 DLC 线索，可结合当前问题直接说明区域目标或机制。"


def get_progress_snapshot(save_dir: str = "") -> dict[str, Any]:
    save_path = find_latest_save_file(save_dir)
    if not save_path:
        return {
            "available": False,
            "error": "No readable Outer Wilds save file was found.",
            "save_path": "",
        }

    save_data = _load_json_file(save_path)
    if not isinstance(save_data, dict) or not save_data:
        return {
            "available": False,
            "error": f"Failed to parse save file: {save_path}",
            "save_path": save_path,
        }

    conditions = save_data.get("dictConditions", {})
    if not isinstance(conditions, dict):
        conditions = {}

    revealed_facts = _revealed_facts(save_data)
    loop_count = int(save_data.get("loopCount", 0) or 0)
    known_signals = save_data.get("knownSignals", {})
    if not isinstance(known_signals, dict):
        known_signals = {}
    known_signal_count = sum(1 for value in known_signals.values() if bool(value))

    traveler_contact_count = sum(1 for flag in TRAVELER_FLAGS if bool(conditions.get(flag)))
    quantum_fact_count = _count_matching_facts(revealed_facts, QUANTUM_FACT_PATTERNS)
    warp_fact_count = _count_matching_facts(revealed_facts, WARP_FACT_PATTERNS)
    vessel_fact_count = _count_matching_facts(revealed_facts, VESSEL_FACT_PATTERNS)
    eye_fact_count = _count_matching_facts(revealed_facts, EYE_FACT_PATTERNS)
    dlc_fact_count = _count_matching_facts(revealed_facts, DLC_FACT_PATTERNS)

    key_nodes = _build_base_key_nodes(
        conditions=conditions,
        loop_count=loop_count,
        revealed_facts=revealed_facts,
        known_signal_count=known_signal_count,
        traveler_contact_count=traveler_contact_count,
        quantum_fact_count=quantum_fact_count,
        warp_fact_count=warp_fact_count,
        vessel_fact_count=vessel_fact_count,
    )
    active_key_nodes = _active_key_node_keys(key_nodes)

    milestones = {
        "loop_awakened": loop_count > 0,
        "ship_log_started": bool(conditions.get("HAS_USED_SHIPLOG")) or len(revealed_facts) >= 8,
        "translator_used": key_nodes["translator_online"]["hit"],
        "traveler_network_started": key_nodes["signal_network_built"]["hit"],
        "quantum_thread_started": key_nodes["quantum_rules_started"]["hit"],
        "solanum_contact": key_nodes["solanum_met"]["hit"],
        "warp_thread_started": key_nodes["ash_twin_project_thread"]["hit"],
        "vessel_thread_started": key_nodes["vessel_found"]["hit"],
        "eye_coordinates_found": key_nodes["eye_coordinates_found"]["hit"],
        "dlc_thread_started": dlc_fact_count >= 1,
    }
    milestones["endgame_ready"] = (
        milestones["warp_thread_started"]
        and milestones["vessel_thread_started"]
        and milestones["eye_coordinates_found"]
    )

    primary_segment_key, primary_segment_summary = _select_main_segment(
        key_nodes,
        loop_count,
        len(revealed_facts),
    )
    dlc_segment_key, dlc_segment_summary = _select_dlc_segment(dlc_fact_count, revealed_facts)

    return {
        "available": True,
        "save_path": save_path,
        "save_modified_at": Path(save_path).stat().st_mtime,
        "loop_count": loop_count,
        "revealed_fact_count": len(revealed_facts),
        "known_signal_count": known_signal_count,
        "traveler_contact_count": traveler_contact_count,
        "quantum_fact_count": quantum_fact_count,
        "warp_fact_count": warp_fact_count,
        "vessel_fact_count": vessel_fact_count,
        "eye_fact_count": eye_fact_count,
        "dlc_fact_count": dlc_fact_count,
        "active_key_node_count": len(active_key_nodes),
        "active_key_nodes": active_key_nodes,
        "key_nodes": key_nodes,
        "milestones": milestones,
        "primary_segment": {
            "key": primary_segment_key,
            "summary": primary_segment_summary,
        },
        "dlc_segment": {
            "key": dlc_segment_key,
            "summary": dlc_segment_summary,
        },
    }


def format_progress_snapshot(snapshot: dict[str, Any]) -> str:
    if not snapshot.get("available"):
        return "Progress snapshot unavailable."

    milestone_labels = {
        "loop_awakened": "时间循环已触发",
        "ship_log_started": "已开始使用船日志",
        "translator_used": "已使用翻译器",
        "traveler_network_started": "已进入旅行者/信号网探索",
        "quantum_thread_started": "已接触量子线",
        "solanum_contact": "已接触索拉纳姆",
        "warp_thread_started": "已接触跃迁/灰烬双星计划线",
        "vessel_thread_started": "已接触 Vessel 线",
        "eye_coordinates_found": "已获得眼之坐标",
        "dlc_thread_started": "已接触 DLC 线",
        "endgame_ready": "主线终局条件基本齐备",
    }
    active_milestones = [
        label for key, label in milestone_labels.items() if snapshot.get("milestones", {}).get(key)
    ]
    active_milestones_text = " / ".join(active_milestones[:6]) if active_milestones else "暂无关键里程碑"
    active_key_nodes = [
        snapshot.get("key_nodes", {}).get(key, {}).get("label", key)
        for key in snapshot.get("active_key_nodes", [])
        if snapshot.get("key_nodes", {}).get(key, {}).get("label", key)
    ]
    active_key_nodes_text = " / ".join(active_key_nodes) if active_key_nodes else "暂无关键节点"

    lines = [
        "Progress snapshot:",
        (
            f"- loops={snapshot.get('loop_count', 0)} | revealed_facts={snapshot.get('revealed_fact_count', 0)} "
            f"| known_signals={snapshot.get('known_signal_count', 0)}"
        ),
        f"- key_nodes={active_key_nodes_text}",
        (
            f"- main_segment={snapshot.get('primary_segment', {}).get('key', 'unknown')}: "
            f"{snapshot.get('primary_segment', {}).get('summary', '')}"
        ),
        (
            f"- dlc_segment={snapshot.get('dlc_segment', {}).get('key', 'unknown')}: "
            f"{snapshot.get('dlc_segment', {}).get('summary', '')}"
        ),
        f"- active_milestones={active_milestones_text}",
    ]
    return "\n".join(lines)
