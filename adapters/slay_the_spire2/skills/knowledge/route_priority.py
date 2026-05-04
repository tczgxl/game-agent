from __future__ import annotations

from collections import Counter
import math
from typing import Any

from map_support import map_node_label as _normalize_node_label
from map_support import normalize_map_node_type

from .monster_guide import get_monster_strategy
from .port_score import build_route_port_bias
from .relic_guide import get_relic_route_bias
from .strategy_playbook import build_strategy_snapshot
from .threat_score import build_route_threat_bias


def _route_option_label(node_label: str, node: dict[str, Any]) -> str:
    position_label = str(node.get("position_label", "")).strip()
    if position_label:
        return f"{position_label}{node_label}"
    return node_label


def _absolute_floor(node: dict[str, Any], fallback: int | None = None) -> int | None:
    if not isinstance(node, dict):
        return fallback
    row = node.get("row")
    if isinstance(row, int):
        return row + 1
    return fallback


def _layer_floor(layer: list[dict[str, Any]], fallback: int | None = None) -> int | None:
    for node in list(layer or []):
        value = _absolute_floor(node)
        if isinstance(value, int):
            return value
    return fallback


def _future_route_summary(node: dict[str, Any], max_depth: int = 8) -> str:
    if not isinstance(node, dict):
        return ""

    layers: list[list[dict[str, Any]]] = []
    frontier = [node]
    for _depth in range(max_depth):
        next_frontier: list[dict[str, Any]] = []
        seen: set[tuple[Any, Any] | tuple[int, int, str]] = set()
        for parent in frontier:
            children = parent.get("children", []) if isinstance(parent.get("children"), list) else []
            for child in children:
                if not isinstance(child, dict):
                    continue
                row = child.get("row")
                col = child.get("col")
                node_type = str(child.get("node_type", "")).strip()
                key = (row, col) if isinstance(row, int) and isinstance(col, int) else (len(next_frontier), _depth, node_type)
                if key in seen:
                    continue
                seen.add(key)
                next_frontier.append(child)
        if not next_frontier:
            break
        layers.append(next_frontier)
        frontier = next_frontier

    if not layers:
        return ""

    summaries: list[str] = []
    for layer in layers:
        labels = []
        for future_node in layer:
            label = _normalize_node_label(future_node.get("node_type") or future_node.get("type"))
            if label and label not in {"未知节点", "Unknown"} and label not in labels:
                labels.append(label)
        if labels:
            summaries.append("/".join(labels[:3]))

    if not summaries:
        return ""
    visible_depth = min(len(summaries), max_depth)
    start_floor = _layer_floor(layers[0], 1)
    fallback_end = start_floor + visible_depth - 1 if isinstance(start_floor, int) else visible_depth
    end_floor = _layer_floor(layers[visible_depth - 1], fallback_end)
    route_text = " -> ".join(summaries[:visible_depth])
    if isinstance(start_floor, int) and isinstance(end_floor, int):
        if start_floor == end_floor:
            return f"后续第{start_floor}层: {route_text}"
        return f"后续第{start_floor}-{end_floor}层: {route_text}"
    return f"后续{visible_depth}步: {route_text}"


def _branch_reachable_layers(node: dict[str, Any], max_depth: int = 20) -> list[list[dict[str, Any]]]:
    if not isinstance(node, dict):
        return []

    layers: list[list[dict[str, Any]]] = []
    frontier = [node]
    seen_global: set[tuple[Any, Any] | tuple[int, int, str]] = set()
    for depth in range(max_depth):
        next_frontier: list[dict[str, Any]] = []
        seen_local: set[tuple[Any, Any] | tuple[int, int, str]] = set()
        for parent in frontier:
            children = parent.get("children", []) if isinstance(parent.get("children"), list) else []
            for child in children:
                if not isinstance(child, dict):
                    continue
                row = child.get("row")
                col = child.get("col")
                node_type = str(child.get("node_type", "")).strip()
                key = (row, col) if isinstance(row, int) and isinstance(col, int) else (depth, len(next_frontier), node_type)
                if key in seen_local or key in seen_global:
                    continue
                seen_local.add(key)
                seen_global.add(key)
                next_frontier.append(child)
        if not next_frontier:
            break
        layers.append(next_frontier)
        frontier = next_frontier
    return layers


def _branch_metrics(node: dict[str, Any], max_depth: int = 20) -> tuple[Counter, dict[str, int]]:
    layers = _branch_reachable_layers(node, max_depth=max_depth)
    counts: Counter = Counter()
    earliest: dict[str, int] = {}
    for depth_index, layer in enumerate(layers, start=1):
        for future_node in layer:
            label = _normalize_node_label(future_node.get("node_type") or future_node.get("type"))
            if not label or label in {"未知节点", "Unknown"}:
                continue
            counts[label] += 1
            earliest.setdefault(label, _absolute_floor(future_node, depth_index))
    return counts, earliest


def _full_branch_summary(node: dict[str, Any], max_depth: int = 20) -> str:
    counts, earliest = _branch_metrics(node, max_depth=max_depth)
    if not counts:
        return ""

    count_order = ["问号房", "篝火", "商店", "精英", "宝箱", "普通战斗", "Boss"]
    count_parts = [f"{label}{counts[label]}" for label in count_order if counts.get(label)]
    earliest_order = ["商店", "篝火", "问号房", "精英", "宝箱", "Boss"]
    earliest_parts = [f"最早{label}第{earliest[label]}层" for label in earliest_order if label in earliest]

    parts = []
    if count_parts:
        parts.append("全图资源: " + "/".join(count_parts[:6]))
    if earliest_parts:
        parts.append("；".join(earliest_parts[:3]))
    return " | ".join(parts)


def _branch_long_term_adjustment(node: dict[str, Any], strategy_snapshot: dict[str, Any]) -> tuple[float, str, str]:
    counts, earliest = _branch_metrics(node, max_depth=20)
    if not counts:
        return 0.0, "", ""

    priority_order = [str(item).strip() for item in list(strategy_snapshot.get("route_priority", []) or []) if str(item).strip()]
    adjustment = 0.0
    reasons: list[str] = []
    for rank, label in enumerate(priority_order[:4]):
        depth = earliest.get(label)
        if depth is None:
            continue
        weight = 1.2 - rank * 0.2
        adjustment += max(0.15, 1.6 - depth * 0.22) * max(weight, 0.4)
        if rank <= 1:
            reasons.append(f"这条线更早接到{label}。")

    if counts.get("商店", 0) >= 2:
        adjustment += 0.3
    if counts.get("篝火", 0) >= 2:
        adjustment += 0.3
    if counts.get("问号房", 0) >= 3:
        adjustment += 0.25
    if counts.get("精英", 0) >= 2 and str(strategy_snapshot.get("phase_key", "early")) != "early":
        adjustment += 0.25

    return round(adjustment, 2), " ".join(reasons[:2]).strip(), _full_branch_summary(node, max_depth=20)


def _continuation_choice_score(node: dict[str, Any], strategy_snapshot: dict[str, Any]) -> float:
    node_label = _normalize_node_label(node.get("type") or node.get("node_type"))
    base_score = _route_base_scores(strategy_snapshot).get(node_label, 5.0)
    branch_adjustment, _, _ = _branch_long_term_adjustment(node, strategy_snapshot)
    return float(base_score) + float(branch_adjustment)


def _recommend_continuation_path(node: dict[str, Any], strategy_snapshot: dict[str, Any], max_steps: int = 14) -> tuple[list[str], list[str]]:
    if not isinstance(node, dict):
        return [], []

    labels: list[str] = []
    milestones: list[str] = []
    current = node
    for step in range(1, max_steps + 1):
        children = [child for child in list(current.get("children", []) or []) if isinstance(child, dict)]
        if not children:
            break

        ranked_children = sorted(
            children,
            key=lambda child: (
                _continuation_choice_score(child, strategy_snapshot),
                -int(child.get("row", 0) or 0),
                -int(child.get("col", 0) or 0),
            ),
            reverse=True,
        )
        chosen = ranked_children[0]
        label = _normalize_node_label(chosen.get("type") or chosen.get("node_type"))
        if not label or label in {"未知节点", "Unknown"}:
            break
        labels.append(label)
        if label in {"商店", "篝火", "问号房", "精英", "宝箱", "Boss"}:
            milestones.append(f"第{_absolute_floor(chosen, step)}层{label}")
        current = chosen

    return labels, milestones


def _continuation_summary(node: dict[str, Any], strategy_snapshot: dict[str, Any], max_steps: int = 14) -> tuple[str, str]:
    labels, milestones = _recommend_continuation_path(node, strategy_snapshot, max_steps=max_steps)
    continuation = ""
    milestone_text = ""
    if labels:
        continuation = "延伸路线: " + " -> ".join(labels[:max_steps])
    if milestones:
        milestone_text = "关键拐点: " + "；".join(milestones[:5])
    return continuation, milestone_text


def _route_base_scores(strategy_snapshot: dict[str, Any]) -> dict[str, float]:
    order = list(strategy_snapshot.get("route_priority", []))
    base_scores: dict[str, float] = {}
    for index, label in enumerate(order):
        base_scores[label] = 10.0 - index * 1.4
    if "Boss" not in base_scores:
        base_scores["Boss"] = 12.0
    if "宝箱" not in base_scores:
        base_scores["宝箱"] = 8.2
    return base_scores


def _top_route_gap(scored_nodes: list[dict[str, Any]]) -> float:
    if len(scored_nodes) < 2:
        return 99.0 if scored_nodes else 0.0
    return round(float(scored_nodes[0]["priority"]) - float(scored_nodes[1]["priority"]), 2)


def _route_confidence(scored_nodes: list[dict[str, Any]], top_gap: float) -> float:
    if not scored_nodes:
        return 0.0
    if len(scored_nodes) == 1:
        return 0.97
    if top_gap >= 2.4:
        return 0.95
    if top_gap >= 1.6:
        return 0.92
    if top_gap >= 1.1:
        return 0.89
    if top_gap >= 0.9:
        return 0.86
    return 0.74


def _node_signature(node: dict[str, Any], fallback_index: int | None = None) -> tuple[Any, ...]:
    if not isinstance(node, dict):
        return ("invalid", fallback_index)

    row = node.get("row")
    col = node.get("col")
    if isinstance(row, int) and isinstance(col, int):
        return (row, col)

    position = node.get("position")
    if isinstance(position, int):
        return ("position", position)

    if fallback_index is not None:
        return ("fallback", fallback_index)

    return ("identity", id(node))


def _enumerate_route_paths(node: dict[str, Any], max_depth: int = 20) -> list[list[dict[str, Any]]]:
    if not isinstance(node, dict):
        return []

    routes: list[list[dict[str, Any]]] = []

    def _dfs(current: dict[str, Any], path: list[dict[str, Any]], seen: set[tuple[Any, ...]]) -> None:
        path.append(current)
        current_label = _normalize_node_label(current.get("type") or current.get("node_type"))
        children = [child for child in list(current.get("children", []) or []) if isinstance(child, dict)]
        if len(path) >= max_depth or not children or current_label == "Boss":
            routes.append(list(path))
            path.pop()
            return

        ordered_children = sorted(
            enumerate(children),
            key=lambda item: (
                int(item[1].get("row", 0) or 0),
                int(item[1].get("col", 0) or 0),
                item[0],
            ),
        )
        deduped: list[dict[str, Any]] = []
        seen_local: set[tuple[Any, ...]] = set()
        for child_index, child in ordered_children:
            key = _node_signature(child, child_index)
            if key in seen or key in seen_local:
                continue
            seen_local.add(key)
            deduped.append(child)

        if not deduped:
            routes.append(list(path))
            path.pop()
            return

        for child in deduped:
            key = _node_signature(child)
            if key in seen:
                continue
            seen.add(key)
            _dfs(child, path, seen)
            seen.remove(key)

        path.pop()

    _dfs(node, [], {_node_signature(node)})
    return routes


def _path_metrics(path: list[dict[str, Any]]) -> tuple[Counter, dict[str, int], list[str], list[str]]:
    counts: Counter = Counter()
    earliest: dict[str, int] = {}
    labels: list[str] = []
    categories: list[str] = []

    for depth_index, future_node in enumerate(list(path or []), start=1):
        category = normalize_map_node_type(future_node.get("type") or future_node.get("node_type"))
        label = _normalize_node_label(category)
        if not label or label in {"未知节点", "Unknown"}:
            continue
        categories.append(category)
        labels.append(label)
        counts[label] += 1
        earliest.setdefault(label, _absolute_floor(future_node, depth_index))

    return counts, earliest, labels, categories


def _path_branch_summary(counts: Counter, earliest: dict[str, int]) -> str:
    if not counts:
        return ""

    count_order = ["问号房", "篝火", "商店", "精英", "宝箱", "普通战斗", "Boss"]
    count_parts = [f"{label}{counts[label]}" for label in count_order if counts.get(label)]
    earliest_order = ["商店", "篝火", "问号房", "精英", "宝箱", "Boss"]
    earliest_parts = [f"最早{label}第{earliest[label]}层" for label in earliest_order if label in earliest]

    parts = []
    if count_parts:
        parts.append("全图资源: " + "/".join(count_parts[:6]))
    if earliest_parts:
        parts.append("；".join(earliest_parts[:3]))
    return " | ".join(parts)


def _path_summary(path: list[dict[str, Any]], max_steps: int = 8) -> str:
    _, _, labels, _ = _path_metrics(path)
    if not labels:
        return ""

    visible_labels = labels[:max_steps]
    start_floor = _absolute_floor(path[0], 1)
    end_floor = _absolute_floor(path[min(len(path), max_steps) - 1], len(visible_labels))
    route_text = " -> ".join(visible_labels)
    if isinstance(start_floor, int) and isinstance(end_floor, int):
        if start_floor == end_floor:
            return f"后续第{start_floor}层: {route_text}"
        return f"后续第{start_floor}-{end_floor}层: {route_text}"
    return f"后续{len(visible_labels)}步: {route_text}"


def _path_milestone_summary(path: list[dict[str, Any]]) -> str:
    counts, earliest, _, _ = _path_metrics(path)
    if not counts:
        return ""

    milestone_order = ["商店", "篝火", "问号房", "精英", "宝箱", "Boss"]
    milestones = [f"第{earliest[label]}层{label}" for label in milestone_order if label in earliest]
    if not milestones:
        return ""
    return "关键拐点: " + "；".join(milestones[:5])


def _estimate_effective_shop_removal_cost(player_state: dict[str, Any]) -> float:
    removals_used = 0
    for key in ("shop_removals_used", "CardShopRemovalsUsed", "card_shop_removals_used"):
        value = player_state.get(key)
        if isinstance(value, int):
            removals_used = value
            break
    extra_fields = player_state.get("extra_fields", {})
    if isinstance(extra_fields, dict):
        for key in ("shop_removals_used", "CardShopRemovalsUsed", "card_shop_removals_used"):
            value = extra_fields.get(key)
            if isinstance(value, int):
                removals_used = value
                break

    cost = 75.0 + 25.0 * float(max(0, removals_used))
    relic_names = {
        "membership card",
        "会员卡",
        "the courier",
        "courier",
        "快递员",
        "信使",
    }
    normalized_relics = {
        str(relic.get("name", "")).strip().lower() if isinstance(relic, dict) else str(relic or "").strip().lower()
        for relic in list(player_state.get("relics", []) or [])
    }
    if normalized_relics & relic_names:
        if "membership card" in normalized_relics or "会员卡" in normalized_relics:
            cost *= 0.5
        if "the courier" in normalized_relics or "courier" in normalized_relics or "快递员" in normalized_relics or "信使" in normalized_relics:
            cost *= 0.8
    return round(cost, 2)


def _has_shop_discount_relic(player_state: dict[str, Any]) -> bool:
    normalized_relics = {
        str(relic.get("name", "")).strip().lower() if isinstance(relic, dict) else str(relic or "").strip().lower()
        for relic in list(player_state.get("relics", []) or [])
    }
    return bool(
        normalized_relics
        & {
            "membership card",
            "会员卡",
            "the courier",
            "courier",
            "快递员",
            "信使",
        }
    )


def _count_smith_targets(player_state: dict[str, Any], strategy_snapshot: dict[str, Any]) -> int:
    upgrade_targets = list(strategy_snapshot.get("upgrade_targets", []) or [])
    if upgrade_targets:
        return len(upgrade_targets)
    deck = list(player_state.get("deck", []) or [])
    return max(0, len(deck) // 6)


def _path_priority_adjustment(counts: Counter, earliest: dict[str, int], strategy_snapshot: dict[str, Any]) -> tuple[float, str]:
    priority_order = [str(item).strip() for item in list(strategy_snapshot.get("route_priority", []) or []) if str(item).strip()]
    adjustment = 0.0
    reasons: list[str] = []
    for rank, label in enumerate(priority_order[:4]):
        depth = earliest.get(label)
        if depth is None:
            continue
        weight = 1.2 - rank * 0.2
        adjustment += max(0.15, 1.6 - depth * 0.22) * max(weight, 0.4)
        if rank <= 1:
            reasons.append(f"这条线更早接到{label}。")

    if counts.get("商店", 0) >= 2:
        adjustment += 0.3
    if counts.get("篝火", 0) >= 2:
        adjustment += 0.3
    if counts.get("问号房", 0) >= 3:
        adjustment += 0.25
    if counts.get("精英", 0) >= 2 and str(strategy_snapshot.get("phase_key", "early")) != "early":
        adjustment += 0.25

    return round(adjustment, 2), " ".join(reasons[:2]).strip()


def _path_special_adjustments(
    path: list[dict[str, Any]],
    player_state: dict[str, Any],
    strategy_snapshot: dict[str, Any],
    constraint_profile: dict[str, float],
) -> tuple[dict[str, float], list[str]]:
    counts, earliest, labels, categories = _path_metrics(path)
    phase_key = str(strategy_snapshot.get("phase_key", "early"))
    hp = int(player_state.get("hp", 80) or 80)
    max_hp = max(int(player_state.get("max_hp", 80) or 80), 1)
    hp_ratio = hp / max_hp
    gold = int(player_state.get("gold", 99) or 99)
    upgrade_target_count = _count_smith_targets(player_state, strategy_snapshot)
    shop_count = counts.get("商店", 0)
    elite_count = counts.get("精英", 0)
    rest_count = counts.get("篝火", 0)
    unknown_count = counts.get("问号房", 0)
    monster_count = counts.get("普通战斗", 0)
    treasure_count = counts.get("宝箱", 0)

    monster_weight = 3.0
    if phase_key == "early":
        monster_weight += 2.0
    elif phase_key == "late":
        monster_weight -= 1.0

    scores = {
        "monster": round(monster_count * monster_weight, 2),
        "elite": round(elite_count * 6.0, 2),
        "rest": round(rest_count * 3.0, 2),
        "unknown": round(unknown_count * 2.0, 2),
        "treasure": round(treasure_count * 6.0, 2),
        "shop": round(shop_count * 3.0, 2),
    }

    notes: list[str] = []
    if shop_count > 0:
        shop_index = next((idx for idx, label in enumerate(labels) if label == "商店"), None)
        path_span = max(len(path) - 1, 1)
        shop_ratio = 0.0 if shop_index is None else shop_index / path_span
        timing_window = 0.42
        timing_weight = 6.0
        scores["shop_timing"] = round(max(0.0, 1.0 - abs(shop_ratio - 0.62) / max(0.001, timing_window)) * timing_weight, 2)
        if shop_ratio >= 0.45:
            notes.append("商店时机偏后，保留了更稳定的发育窗口。")
        if shop_ratio < 0.5:
            affordability_scale = 1.0 + (1.0 - min(gold / max(_estimate_effective_shop_removal_cost(player_state), 1.0), 1.0)) * 0.8
            early_factor = 1.0 if shop_ratio < 0.18 else max(0.0, (0.5 - shop_ratio) / 0.32)
            early_penalty = max(6.0 if shop_ratio >= 0.22 else 10.0, 5.0 + affordability_scale * 3.0)
            scores["shop_early"] = round(-early_factor * early_penalty, 2)
            notes.append("商店来得过早，除非金币很够，否则会压低短期节奏。")
        if gold >= _estimate_effective_shop_removal_cost(player_state):
            scores["shop_affordable"] = round(5.0 + (1.0 if shop_count == 1 else 0.0), 2)
            notes.append("当前金币足够支撑删牌或强补件。")
        if _has_shop_discount_relic(player_state):
            scores["shop_discount"] = 2.0
            notes.append("遗物让商店删牌或买入更划算。")
        if shop_count > 1:
            scores["shop_extra"] = round((shop_count - 1) * -3.0, 2)
    else:
        scores["shop_no"] = -10.0

    if elite_count > 0:
        if phase_key == "early":
            scores["elite_act1"] = round(elite_count * -2.0, 2)
        if hp_ratio < 0.45:
            scores["elite_hp"] = round(elite_count * -8.0, 2)
            notes.append("血量偏低，精英风险会被放大。")
        elif hp_ratio > 0.7:
            scores["elite_hp"] = round(elite_count * 3.0, 2)
            notes.append("血量健康，精英收益更容易兑现。")

        elite_positions = [idx for idx, label in enumerate(labels) if label == "精英"]
        rest_positions = [idx for idx, label in enumerate(labels) if label == "篝火"]
        has_consecutive_elites = any(
            elite_positions[i] - elite_positions[i - 1] <= 1 for i in range(1, len(elite_positions))
        )
        has_rest_near_elite = any(abs(rest - elite) <= 1 for rest in rest_positions for elite in elite_positions)
        if has_consecutive_elites and not has_rest_near_elite:
            scores["elite_rest"] = -10.0
            notes.append("连续精英之间没有休息点兜底。")
        elif has_rest_near_elite:
            scores["elite_rest"] = 5.0
            notes.append("精英前后留了休息点，容错更高。")

    if rest_count > 0:
        low_hp_rest_steps = 0 if hp_ratio >= 0.6 else max(1, int(math.ceil((0.6 - hp_ratio) / 0.1)))
        scores["rest_hp"] = round(rest_count * low_hp_rest_steps * 1.0, 2)
        scores["rest_upgrade"] = round(rest_count * min(upgrade_target_count, 6) * 1.5, 2)
        if hp_ratio < 0.6:
            notes.append("低血线时篝火会明显抬高容错和升级收益。")
    elif hp_ratio < 0.45:
        scores["no_rest_low_hp"] = -8.0

    if treasure_count > 0:
        notes.append("路线里有宝箱，稳定上限还不错。")

    if unknown_count > 0:
        notes.append("问号房保留了更高的弹性收益。")

    if monster_count > 0 and phase_key == "early":
        notes.append("前期普通战斗的基础收益会被抬高，但不应压过关键节点。")
    elif monster_count > 0 and phase_key == "late":
        notes.append("后期普通战斗的边际收益开始下降。")

    return scores, notes


def _append_node_bias(
    node_bias: dict[str, float],
    node_reasons: dict[str, str],
    node_label: str,
    delta: float,
    reason: str,
) -> None:
    if not delta:
        return
    node_bias[node_label] = float(node_bias.get(node_label, 0.0) or 0.0) + float(delta)
    if reason and node_label not in node_reasons:
        node_reasons[node_label] = reason


def _extract_known_route_monsters(node: Any) -> list[Any]:
    if not isinstance(node, dict):
        return []

    raw_items: list[Any] = []
    for key in (
        "monster_names",
        "monsters",
        "enemy_names",
        "enemies",
        "monster_name",
        "enemy_name",
        "enemy_id",
    ):
        payload = node.get(key)
        if not payload:
            continue
        if isinstance(payload, list):
            raw_items.extend(payload)
        else:
            raw_items.append(payload)

    normalized_items: list[Any] = []
    seen: set[tuple[str, str] | str] = set()
    for item in raw_items:
        if isinstance(item, dict):
            payload = {
                "name": str(item.get("name", "")).strip(),
                "enemy_id": str(item.get("enemy_id", "")).strip(),
            }
            unique_key = (payload["name"], payload["enemy_id"])
            if unique_key in seen or not any(unique_key):
                continue
            seen.add(unique_key)
            normalized_items.append(payload)
            continue

        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        normalized_items.append(text)

    return normalized_items


def _archetype_pressure_profile(strategy_snapshot: dict[str, Any], player_state: dict[str, Any]) -> dict[str, Any]:
    hp = int(player_state.get("hp", 80) or 80)
    max_hp = int(player_state.get("max_hp", 80) or 80)
    hp_ratio = hp / max_hp if max_hp else float(strategy_snapshot.get("hp_ratio", 1.0) or 1.0)
    floor = int(player_state.get("floor", 1) or 1)
    phase_key = str(strategy_snapshot.get("phase_key", "early"))
    primary_key = str(strategy_snapshot.get("primary_archetype_key", "midrange"))
    primary_label = str(strategy_snapshot.get("primary_archetype", "当前主轴")).strip() or "当前主轴"
    secondary_label = str(strategy_snapshot.get("secondary_archetype", "")).strip()
    matched_core_cards = [str(item).strip() for item in list(strategy_snapshot.get("matched_core_cards", []) or []) if str(item).strip()]
    matched_support_cards = [
        str(item).strip() for item in list(strategy_snapshot.get("matched_support_cards", []) or []) if str(item).strip()
    ]

    node_bias: dict[str, float] = {}
    node_reasons: dict[str, str] = {}
    notes: list[str] = []

    if primary_key == "self_harm":
        stable = hp_ratio >= 0.68 and len(matched_core_cards) >= 2
        if stable:
            _append_node_bias(node_bias, node_reasons, "精英", 1.0, "自残收益件已经开始兑现，当前可以把一部分血量换成精英遗物和高质量奖励。")
            _append_node_bias(node_bias, node_reasons, "问号房", 0.5, "自残流在问号里更容易拿到删牌、变牌和高弹性收益。")
            notes.append("自残收益件已经成型一些时，可以把血量当资源，但前提仍是别把自己压进危险线。")
        else:
            _append_node_bias(node_bias, node_reasons, "篝火", 1.8, "自残流还在拿血换节奏，当前先补血或升级，比硬顶高压战更值。")
            _append_node_bias(node_bias, node_reasons, "商店", 1.0, "商店能承担删牌、补核心和缓解卖血副作用，当前价值偏高。")
            _append_node_bias(node_bias, node_reasons, "精英", -2.4, "自残流还没把卖血稳定转成收益，现在连续踩精英容易把容错直接耗穿。")
            notes.append("这套牌还在用血量换回合质量，血线或收益件不到位时要先保容错，不要连续踩高压战。")
    elif primary_key == "pain_core":
        stable = "痛殴" in matched_core_cards and len(matched_core_cards) >= 2 and phase_key != "early"
        _append_node_bias(node_bias, node_reasons, "篝火", 1.8, "痛殴单核很吃关键升级，篝火能直接提高抽到终端后的兑现率。")
        _append_node_bias(node_bias, node_reasons, "商店", 1.5, "痛殴流很依赖删牌和少数高质量补强，商店价值明显更高。")
        _append_node_bias(node_bias, node_reasons, "普通战斗", -0.5, "痛殴单核不想继续把牌组打厚，普通战斗的边际收益偏低。")
        if stable:
            _append_node_bias(node_bias, node_reasons, "精英", -0.4, "即便单核开始运转，痛殴流也更希望先修整到稳定抽到终端。")
            notes.append("痛殴单核即使有雏形，路线也更偏向薄牌、升级和回捞稳定性，而不是无脑贪战。")
        else:
            _append_node_bias(node_bias, node_reasons, "精英", -2.8, "痛殴单核还没完成薄牌和回捞闭环，现在打精英很容易抽不到终端直接崩。")
            notes.append("痛殴单核还没闭环前，更需要删牌、升级和稳定摸到核心，而不是赌高压节点。")
    elif primary_key == "defense_loop":
        stable = len(matched_core_cards) >= 3 and len(matched_support_cards) >= 1
        _append_node_bias(node_bias, node_reasons, "篝火", 1.2, "循环体系很吃升级位，篝火能更快把过牌、加费和回收件提上来。")
        _append_node_bias(node_bias, node_reasons, "商店", 0.9, "循环牌组很看重删牌和精准补件，商店对成型速度帮助很大。")
        _append_node_bias(node_bias, node_reasons, "问号房", 0.6, "问号房更容易拿到删牌和结构性收益，适合循环体系收束牌组。")
        if stable:
            _append_node_bias(node_bias, node_reasons, "精英", 0.9, "循环壳已经基本在线，当前可以开始把路线转向遗物和高质量奖励。")
            notes.append("循环件基本在线后，可以适度贪精英，但核心仍是维持启动速度和稳定性。")
        else:
            _append_node_bias(node_bias, node_reasons, "精英", -1.9, "循环壳还没闭合前，先找删牌、升级和启动件，比多打一场高压战更值。")
            _append_node_bias(node_bias, node_reasons, "普通战斗", -0.4, "循环体系暂时不想继续稀释关键启动件。")
            notes.append("小循环还没转起来时，路线重点应该是修整结构，而不是提早承受连续高压。")
    elif primary_key == "big_burn_exhaust":
        stable = len(matched_core_cards) >= 2 and len(matched_support_cards) >= 1
        _append_node_bias(node_bias, node_reasons, "篝火", 1.1, "大烧流很吃关键升级和容错，篝火能帮助保护终端与启动质量。")
        _append_node_bias(node_bias, node_reasons, "商店", 1.0, "大烧流很需要删牌与精准补件，商店能显著改善烧牌后的剩余质量。")
        _append_node_bias(node_bias, node_reasons, "问号房", 0.5, "问号房有机会补删牌和结构收益，适合大烧流继续收束。")
        if stable:
            _append_node_bias(node_bias, node_reasons, "精英", 0.8, "终端和回收都开始到位后，精英奖励更容易被你转化成上限。")
            notes.append("大烧流在终端与回收稳定后，可以转向高质量奖励，但仍要避免把关键终端暴露在低容错战斗里。")
        else:
            _append_node_bias(node_bias, node_reasons, "精英", -1.7, "大烧流的终端和回收还没站稳，现在不适合靠连续高压战硬凹。")
            _append_node_bias(node_bias, node_reasons, "普通战斗", -0.6, "此时多打普通战斗容易继续稀释关键回收与终端。")
            notes.append("大烧流还在搭壳时，先保护关键牌与整体结构，比贪额外战斗更重要。")
    elif primary_key == "vulnerable_engine":
        vulnerable_count = len(
            {
                card
                for card in matched_core_cards + matched_support_cards
                if card in {"凶恶", "闪电霹雳", "挑衅", "上勾拳", "巨象", "Shockwave", "Uppercut", "Thunderclap"}
            }
        )
        stable = vulnerable_count >= 2
        _append_node_bias(node_bias, node_reasons, "问号房", 0.8, "易伤流在问号里更容易补到关键挂易伤件或结构收益。")
        _append_node_bias(node_bias, node_reasons, "篝火", 0.7, "关键易伤牌和过牌件的升级，对这套牌的覆盖率提升很直接。")
        if stable:
            _append_node_bias(node_bias, node_reasons, "精英", 1.0, "易伤覆盖已经比较稳定，当前更容易把精英奖励兑现成滚雪球。")
            notes.append("易伤链路已经基本连上时，可以主动争取精英和高质量奖励。")
        else:
            _append_node_bias(node_bias, node_reasons, "商店", 0.9, "当前更需要精准补挂易伤和过牌，商店能提高成型效率。")
            _append_node_bias(node_bias, node_reasons, "精英", -1.6, "易伤覆盖还不够稳前，先补密度和回合质量，再考虑连续精英。")
            notes.append("这套牌真正吃的是易伤覆盖率和回合质量，覆盖没稳前不该太早承担连续高压。")

    if hp_ratio < 0.45:
        notes.append("当前血线已经明显压低，路线需要优先保证容错。")
    elif hp_ratio > 0.75 and floor > 10 and primary_key in {"self_harm", "defense_loop", "big_burn_exhaust", "vulnerable_engine"}:
        notes.append(f"当前【{primary_label}】已有一定余量，可以把一部分路线价值转向更高上限的奖励。")

    if secondary_label and secondary_label != primary_label:
        notes.append(f"副轴【{secondary_label}】也已经有存在感，路线别只盯单一终端，还要给副轴留补强空间。")

    return {
        "node_bias": node_bias,
        "node_reasons": node_reasons,
        "notes": list(dict.fromkeys(note for note in notes if note)),
    }


def _archetype_pressure_adjustment(
    node_label: str,
    player_state: dict[str, Any],
    strategy_snapshot: dict[str, Any],
    profile: dict[str, Any] | None = None,
) -> tuple[float, str]:
    profile = profile or _archetype_pressure_profile(strategy_snapshot, player_state)
    node_bias = dict(profile.get("node_bias", {}) or {})
    node_reasons = dict(profile.get("node_reasons", {}) or {})
    delta = float(node_bias.get(node_label, 0.0) or 0.0)
    return delta, str(node_reasons.get(node_label, "")).strip()


def _monster_pressure_adjustment(
    node_label: str,
    node: dict[str, Any],
    player_state: dict[str, Any],
    strategy_snapshot: dict[str, Any],
) -> tuple[float, str, list[str]]:
    if node_label not in {"普通战斗", "精英", "Boss"}:
        return 0.0, "", []

    monster_payloads = _extract_known_route_monsters(node)
    if not monster_payloads:
        return 0.0, "", []

    hp = int(player_state.get("hp", 80) or 80)
    max_hp = int(player_state.get("max_hp", 80) or 80)
    hp_ratio = hp / max_hp if max_hp else 1.0
    primary_key = str(strategy_snapshot.get("primary_archetype_key", "midrange"))
    matched_cards = {
        str(item).strip()
        for item in list(strategy_snapshot.get("matched_core_cards", []) or []) + list(strategy_snapshot.get("matched_support_cards", []) or [])
        if str(item).strip()
    }

    monster_labels: list[str] = []
    positive_hits: list[str] = []
    negative_hits: list[str] = []
    threat_levels: list[int] = []
    adjustment = 0.0

    for payload in monster_payloads:
        label = str(payload.get("name") or payload.get("enemy_id") or "未知敌人").strip() if isinstance(payload, dict) else str(payload).strip()
        if label:
            monster_labels.append(label)
        guide = get_monster_strategy(payload)
        threat_level = int(guide.get("threat_level", 5) or 5)
        threat_levels.append(threat_level)
        cards_up = str(guide.get("cards_up", "") or "")
        cards_down = str(guide.get("cards_down", "") or "")
        damage_pattern = str(guide.get("damage_pattern", "") or "")
        route_impact = str(guide.get("route_impact", "") or "")
        warnings = str(guide.get("warnings", "") or "")
        key_mechanics = str(guide.get("key_mechanics", "") or "")
        counter_strategy = str(guide.get("counter_strategy", "") or "")

        for card_name in matched_cards:
            if card_name in cards_up and card_name not in positive_hits:
                positive_hits.append(card_name)
            if card_name in cards_down and card_name not in negative_hits:
                negative_hits.append(card_name)

        if primary_key in {"defense_loop", "big_burn_exhaust"} and ("拖长" in damage_pattern or "持续防御" in route_impact):
            adjustment += 0.3
        if primary_key == "self_harm" and ("爆发" in damage_pattern or "高爆发" in route_impact):
            adjustment += 0.3
        if primary_key in {"pain_core", "vulnerable_engine"} and "单发" in cards_down:
            adjustment -= 0.2
        if primary_key in {"defense_loop", "vulnerable_engine"} and (
            "多段低费" in warnings or "高频低质出牌" in warnings or "每回合出牌数" in key_mechanics
        ):
            adjustment -= 0.8
        if primary_key == "big_burn_exhaust" and ("强行拖长" in key_mechanics or "伤害上限被锁" in key_mechanics):
            adjustment -= 0.7
        if primary_key == "pain_core" and ("无实体" in key_mechanics or "单发大伤害" in warnings):
            adjustment -= 0.8
        if primary_key == "self_harm" and ("自爆" in key_mechanics or "极高单回合伤害" in damage_pattern):
            adjustment -= 0.6
        if "友好的精英" in route_impact or "充电宝" in route_impact or "充电宝" in counter_strategy:
            adjustment += 0.6

    if positive_hits:
        adjustment += min(1.2, 0.5 * len(positive_hits))
    if negative_hits:
        adjustment -= min(1.5, 0.7 * len(negative_hits))

    average_threat = (sum(threat_levels) / len(threat_levels)) if threat_levels else 5.0
    if average_threat >= 8.5 and hp_ratio < 0.60 and node_label in {"精英", "Boss"}:
        adjustment -= 0.8
    elif average_threat >= 8 and hp_ratio < 0.52:
        adjustment -= 0.5

    node_name = "、".join(monster_labels[:2]) if monster_labels else "已知敌人"
    reasons: list[str] = []
    if positive_hits:
        reasons.append(f"{node_name}的对局会放大你现有的{'、'.join(positive_hits[:2])}。")
    if negative_hits:
        reasons.append(f"{node_name}会明显克制你当前依赖的{'、'.join(negative_hits[:2])}。")
    if primary_key in {"defense_loop", "vulnerable_engine"} and adjustment < 0 and not negative_hits and (
        "多段低费" in warnings or "高频低质出牌" in warnings or "每回合出牌数" in key_mechanics
    ):
        reasons.append(f"{node_name}会专门惩罚高频出牌节奏，对当前主轴并不友好。")
    if primary_key == "big_burn_exhaust" and adjustment < 0 and "强行拖长" in key_mechanics:
        reasons.append(f"{node_name}会把战斗强行拉长，这会压低大烧终端的兑现效率。")
    if "友好的精英" in route_impact or "充电宝" in route_impact or "充电宝" in counter_strategy:
        reasons.append(f"{node_name}属于相对友好的已知对局，这条线的风险没有看上去那么高。")
    if average_threat >= 8.5 and hp_ratio < 0.60:
        reasons.append(f"{node_name}威胁偏高，当前血线会放大这条路的翻车率。")

    return round(adjustment, 2), " ".join(reasons[:2]).strip(), monster_labels


def _build_pressure_summary(strategy_snapshot: dict[str, Any], player_state: dict[str, Any]) -> list[str]:
    profile = _archetype_pressure_profile(strategy_snapshot, player_state)
    notes = [str(note).strip() for note in list(profile.get("notes", []) or []) if str(note).strip()]
    return notes


def _node_adjustment(node_label: str, player_state: dict[str, Any], strategy_snapshot: dict[str, Any]) -> tuple[float, str]:
    hp = int(player_state.get("hp", 80) or 80)
    max_hp = int(player_state.get("max_hp", 80) or 80)
    gold = int(player_state.get("gold", 99) or 99)
    hp_ratio = hp / max_hp if max_hp else 1.0
    phase_key = str(strategy_snapshot.get("phase_key", "early"))
    primary_key = str(strategy_snapshot.get("primary_archetype_key", "midrange"))

    if node_label == "篝火":
        if hp_ratio < 0.45:
            return 3.0, "血线偏低，篝火能直接提高容错。"
        if phase_key == "early":
            return 1.6, "前期篝火能同时承担关键升级和保血，发育收益通常高于普通战斗。"
        return 1.2, "篝火能修关键升级或补血。"

    if node_label == "商店":
        if gold >= 190:
            return 2.8, "金币已接近 200，商店节点的即时收益要明显上调。"
        if gold >= 170:
            return 2.2, "金币已经逼近 200，商店价值显著上升。"
        if gold >= 150:
            return 1.2, "金币充足，商店价值开始前移。"
        if gold < 90:
            return -1.3, "金币偏少，商店收益有限。"
        return 0.6, "商店可以承担删牌和补强。"

    if node_label == "精英":
        if hp_ratio < 0.55:
            return -3.2, "当前血线不适合主动打精英。"
        if primary_key in {"exhaust", "strength", "defense_loop", "big_burn_exhaust", "vulnerable_engine"} and phase_key != "early":
            return 1.4, "当前构筑愿意为遗物和高质量奖励承担风险。"
        return 0.4, "血量允许时可以适度考虑精英。"

    if node_label == "问号房":
        if phase_key == "early":
            return 1.5, "前期问号常常能带来删牌、变牌或高价值事件，发育收益通常高于普通战斗。"
        return 0.8, "问号仍然是高弹性收益点。"

    if node_label == "普通战斗":
        if phase_key == "early":
            return 0.25, "前期普通战斗虽然稳定，但发育收益通常不如问号房和篝火。"
        return -0.2, "中后期普通战斗的边际收益通常下降。"

    if node_label == "宝箱":
        return 1.0, "宝箱通常是低风险的稳定收益。"

    if node_label == "Boss":
        return 5.0, "必经节点。"

    return 0.0, "按当前主线节奏处理。"


def recommend_route(available_nodes, player_state):
    player_state = dict(player_state or {})
    deck = list(player_state.get("deck", []) or [])
    snapshot = build_strategy_snapshot(
        deck_names=deck,
        floor=int(player_state.get("floor", 1) or 1),
        hp=int(player_state.get("hp", 80) or 80),
        max_hp=int(player_state.get("max_hp", 80) or 80),
        gold=int(player_state.get("gold", 99) or 99),
    )
    base_scores = _route_base_scores(snapshot)
    pressure_profile = _archetype_pressure_profile(snapshot, player_state)
    port_bias = build_route_port_bias(player_state, strategy_snapshot=snapshot)
    threat_bias = build_route_threat_bias(
        player_state,
        strategy_snapshot=snapshot,
        deck_gap_profile=port_bias.get("deck_gap_profile"),
    )
    port_node_bias = dict(port_bias.get("category_bias", {}) or {})
    port_node_reasons = dict(port_bias.get("category_reasons", {}) or {})
    threat_node_bias = dict(threat_bias.get("category_bias", {}) or {})
    threat_node_reasons = dict(threat_bias.get("category_reasons", {}) or {})
    relic_bias = get_relic_route_bias(player_state.get("relics", []))
    relic_node_bias = dict(relic_bias.get("node_bias", {}) or {})
    constraint_profile = _build_route_constraint_profile(player_state, port_bias.get("deck_gap_profile"))

    scored_nodes: list[dict[str, Any]] = []
    for node in list(available_nodes or []):
        if not isinstance(node, dict):
            continue

        node_category = normalize_map_node_type(node.get("type") or node.get("node_type"))
        node_label = _normalize_node_label(node_category)
        base_score = base_scores.get(node_label, 5.0)
        adjustment, reason = _node_adjustment(node_label, player_state, snapshot)
        archetype_adjustment, archetype_reason = _archetype_pressure_adjustment(node_label, player_state, snapshot, pressure_profile)
        monster_adjustment, monster_reason, monster_labels = _monster_pressure_adjustment(node_label, node, player_state, snapshot)
        port_adjustment = float(port_node_bias.get(node_category, 0.0) or 0.0)
        port_reason = str(port_node_reasons.get(node_category, "")).strip()
        threat_adjustment = float(threat_node_bias.get(node_category, 0.0) or 0.0)
        threat_reason = str(threat_node_reasons.get(node_category, "")).strip()
        relic_adjustment = float(relic_node_bias.get(node_label, 0.0) or 0.0)
        relic_reason = ""
        if relic_adjustment > 0:
            relic_reason = "当前遗物让这类节点收益更高。"
        elif relic_adjustment < 0:
            relic_reason = "当前遗物会明显压低这类节点的期望收益。"

        path_candidates = _enumerate_route_paths(node, max_depth=20)
        if not path_candidates:
            path_candidates = [[node]]

        best_candidate: dict[str, Any] | None = None
        for path in path_candidates:
            counts, earliest_nodes, labels, categories = _path_metrics(path)
            if not labels:
                continue

            first_label = labels[0]
            future_counts = Counter(counts)
            if future_counts.get(first_label, 0) > 0:
                future_counts[first_label] -= 1
                if future_counts[first_label] <= 0:
                    del future_counts[first_label]

            phase_key = str(snapshot.get("phase_key", "early"))
            monster_weight = 3.0
            if phase_key == "early":
                monster_weight += 2.0
            elif phase_key == "late":
                monster_weight -= 1.0

            path_count_score = round(
                future_counts.get("普通战斗", 0) * monster_weight
                + future_counts.get("精英", 0) * 6.0
                + future_counts.get("篝火", 0) * 3.0
                + future_counts.get("问号房", 0) * 2.0
                + future_counts.get("宝箱", 0) * 6.0
                + future_counts.get("商店", 0) * 3.0,
                2,
            )

            special_scores, special_notes = _path_special_adjustments(path, player_state, snapshot, constraint_profile)
            special_score = round(sum(float(value) for value in special_scores.values()), 2)
            path_adjustment, path_reason = _path_priority_adjustment(counts, earliest_nodes, snapshot)
            continuation_categories = categories[1:8]
            constraint_metrics = _evaluate_route_constraints(node_category, continuation_categories, constraint_profile)
            constraint_score = float(constraint_metrics.get("constraint_score", 0.0) or 0.0)
            constraint_reason = _route_constraint_reason(constraint_metrics)

            branch_summary = _path_branch_summary(counts, earliest_nodes)
            future_summary = _path_summary(path[1:] if len(path) > 1 else path, max_steps=8)
            continuation_summary = _path_summary(path[1:] if len(path) > 1 else path, max_steps=8)
            milestone_summary = _path_milestone_summary(path[1:] if len(path) > 1 else path)

            growth_score = round(
                base_score
                + path_count_score
                + special_score
                + adjustment
                + archetype_adjustment
                + monster_adjustment
                + path_adjustment
                + port_adjustment
                + threat_adjustment
                + relic_adjustment,
                2,
            )
            priority = round(growth_score + constraint_score, 2)

            path_reason_parts = [
                reason,
                constraint_reason,
                path_reason,
                archetype_reason,
                monster_reason,
                port_reason,
                threat_reason,
                relic_reason,
            ]
            if special_notes:
                path_reason_parts.extend(special_notes[:2])

            candidate = {
                "type": first_label,
                "category": node_category,
                "display_label": _route_option_label(first_label, node),
                "priority": priority,
                "total_score": priority,
                "growth_score": growth_score,
                "constraint_score": round(constraint_score, 2),
                "next_step_feasible": bool(constraint_metrics.get("next_step_feasible")),
                "boss_feasible": bool(constraint_metrics.get("boss_feasible")),
                "path_feasible": bool(constraint_metrics.get("path_feasible")),
                "next_step_requirement": float(constraint_metrics.get("next_step_requirement", 0.0) or 0.0),
                "boss_requirement": float(constraint_metrics.get("boss_requirement", 0.0) or 0.0),
                "next_step_margin": float(constraint_metrics.get("next_step_margin", 0.0) or 0.0),
                "boss_margin": float(constraint_metrics.get("boss_margin", 0.0) or 0.0),
                "path_margin": float(constraint_metrics.get("path_margin", 0.0) or 0.0),
                "reason": " ".join(part for part in path_reason_parts if part).strip(),
                "position": node.get("position"),
                "position_label": node.get("position_label"),
                "option_index": node.get("index"),
                "known_monsters": monster_labels,
                "future_summary": future_summary,
                "branch_summary": branch_summary,
                "continuation_summary": continuation_summary,
                "milestone_summary": milestone_summary,
                "branch_counts": dict(counts),
                "earliest_nodes": dict(earliest_nodes),
                "route_path": labels,
                "route_categories": categories,
                "path_length": len(path),
                "score_breakdown": {
                    "total_score": round(priority, 2),
                    "constraint_score": round(constraint_score, 2),
                    "growth_score": round(growth_score, 2),
                    "path_count_score": round(path_count_score, 2),
                    "special_score": round(special_score, 2),
                    "next_step_margin": round(float(constraint_metrics.get("next_step_margin", 0.0) or 0.0), 3),
                    "boss_margin": round(float(constraint_metrics.get("boss_margin", 0.0) or 0.0), 3),
                    "path_margin": round(float(constraint_metrics.get("path_margin", 0.0) or 0.0), 3),
                    "next_step_margin_norm": round(float(constraint_metrics.get("next_step_margin_norm", 0.0) or 0.0), 3),
                    "boss_margin_norm": round(float(constraint_metrics.get("boss_margin_norm", 0.0) or 0.0), 3),
                    "path_margin_norm": round(float(constraint_metrics.get("path_margin_norm", 0.0) or 0.0), 3),
                    "base": round(base_score, 2),
                    "node_adjustment": round(adjustment, 2),
                    "archetype_adjustment": round(archetype_adjustment, 2),
                    "monster_adjustment": round(monster_adjustment, 2),
                    "branch_adjustment": round(path_adjustment, 2),
                    "port_adjustment": round(port_adjustment, 2),
                    "threat_adjustment": round(threat_adjustment, 2),
                    "relic_adjustment": round(relic_adjustment, 2),
                    "shop_timing": round(float(special_scores.get("shop_timing", 0.0) or 0.0), 2),
                    "shop_early": round(float(special_scores.get("shop_early", 0.0) or 0.0), 2),
                    "shop_affordable": round(float(special_scores.get("shop_affordable", 0.0) or 0.0), 2),
                    "shop_discount": round(float(special_scores.get("shop_discount", 0.0) or 0.0), 2),
                    "shop_extra": round(float(special_scores.get("shop_extra", 0.0) or 0.0), 2),
                    "shop_no": round(float(special_scores.get("shop_no", 0.0) or 0.0), 2),
                    "elite_act1": round(float(special_scores.get("elite_act1", 0.0) or 0.0), 2),
                    "elite_hp": round(float(special_scores.get("elite_hp", 0.0) or 0.0), 2),
                    "elite_rest": round(float(special_scores.get("elite_rest", 0.0) or 0.0), 2),
                    "rest_hp": round(float(special_scores.get("rest_hp", 0.0) or 0.0), 2),
                    "rest_upgrade": round(float(special_scores.get("rest_upgrade", 0.0) or 0.0), 2),
                    "no_rest_low_hp": round(float(special_scores.get("no_rest_low_hp", 0.0) or 0.0), 2),
                },
            }

            if best_candidate is None or candidate["priority"] > best_candidate["priority"]:
                best_candidate = candidate

        if best_candidate is not None:
            scored_nodes.append(best_candidate)

    scored_nodes.sort(key=lambda item: item["priority"], reverse=True)
    top_gap = _top_route_gap(scored_nodes)
    confidence = _route_confidence(scored_nodes, top_gap)
    if scored_nodes:
        recommended = scored_nodes[0]
        if not bool(recommended.get("next_step_feasible", True)):
            confidence = min(confidence, 0.58)
        elif not bool(recommended.get("path_feasible", True)):
            confidence = min(confidence, 0.66)
        elif not bool(recommended.get("boss_feasible", True)):
            confidence = min(confidence, 0.72)
        elif float(recommended.get("constraint_score", 0.0) or 0.0) >= 1.6:
            confidence = min(0.97, confidence + 0.02)
    confidence = round(confidence, 2)
    return {
        "recommended": scored_nodes[0] if scored_nodes else None,
        "all_options": scored_nodes,
        "strategy_snapshot": snapshot,
        "top_gap": top_gap,
        "confidence": confidence,
        "decision_ready": bool(scored_nodes) and bool(scored_nodes[0].get("path_feasible")) and confidence >= 0.85 and (len(scored_nodes) == 1 or top_gap >= 0.9),
        "threat_profile": threat_bias.get("threat_profile", {}),
        "threat_notes": list(threat_bias.get("notes", []) or []),
        "port_profile": port_bias.get("port_profile", {}),
        "port_notes": list(port_bias.get("notes", []) or []),
        "constraint_profile": constraint_profile,
    }

def _clamp_float(value: Any, lower: float, upper: float) -> float:
    try:
        numeric = float(value)
    except Exception:
        numeric = lower
    return max(lower, min(upper, numeric))


def _build_route_constraint_profile(
    player_state: dict[str, Any],
    deck_gap_profile: dict[str, Any] | None,
) -> dict[str, float]:
    profile = deck_gap_profile if isinstance(deck_gap_profile, dict) else {}
    hp = int(player_state.get("hp", 80) or 80)
    max_hp = max(int(player_state.get("max_hp", 80) or 80), 1)
    hp_ratio = _clamp_float(profile.get("hp_ratio", hp / max_hp), 0.0, 1.0)
    transition_ready = _clamp_float(profile.get("transition_ready", 0.0), 0.0, 1.2)
    terminal_ready = _clamp_float(profile.get("terminal_ready", 0.0), 0.0, 1.2)
    elite_readiness = _clamp_float(profile.get("elite_readiness", 0.0), 0.0, 1.0)
    boss_readiness = _clamp_float(profile.get("boss_readiness", 0.0), 0.0, 1.0)
    survival_pressure = max(0.0, float(profile.get("survival_pressure", 0.0) or 0.0))
    damage_pressure = max(0.0, float(profile.get("damage_pressure", 0.0) or 0.0))
    consistency_pressure = max(0.0, float(profile.get("consistency_pressure", 0.0) or 0.0))
    aoe_need = max(0.0, float(profile.get("aoe_need", 0.0) or 0.0))
    frontload_need = max(0.0, float(profile.get("frontload_need", 0.0) or 0.0))
    shop_need = max(0.0, float(profile.get("shop_need", 0.0) or 0.0))
    remove_need = max(0.0, float(profile.get("remove_need", 0.0) or 0.0))
    upgrade_need = max(0.0, float(profile.get("upgrade_need", 0.0) or 0.0))
    floor = int(player_state.get("floor", 1) or 1)

    survival_buffer = 1.0 - min(survival_pressure / 2.2, 1.0)
    damage_buffer = 1.0 - min(damage_pressure / 2.0, 1.0)
    startup_buffer = 1.0 - min(consistency_pressure / 2.0, 1.0)
    deck_hp_strength = _clamp_float(
        0.24 * min(transition_ready, 1.0)
        + 0.16 * min(terminal_ready, 1.0)
        + 0.18 * elite_readiness
        + 0.18 * boss_readiness
        + 0.18 * hp_ratio
        + 0.06 * survival_buffer
        + 0.04 * damage_buffer
        + 0.04 * startup_buffer,
        0.0,
        1.2,
    )

    return {
        "deck_hp_strength": round(deck_hp_strength, 3),
        "hp_ratio": round(hp_ratio, 3),
        "transition_ready": round(transition_ready, 3),
        "terminal_ready": round(terminal_ready, 3),
        "elite_readiness": round(elite_readiness, 3),
        "boss_readiness": round(boss_readiness, 3),
        "survival_pressure": round(survival_pressure, 3),
        "damage_pressure": round(damage_pressure, 3),
        "consistency_pressure": round(consistency_pressure, 3),
        "aoe_need": round(aoe_need, 3),
        "frontload_need": round(frontload_need, 3),
        "shop_need": round(shop_need, 3),
        "remove_need": round(remove_need, 3),
        "upgrade_need": round(upgrade_need, 3),
        "floor": float(floor),
    }


def _route_step_requirement(node_category: str, constraint_profile: dict[str, float]) -> float:
    category = str(node_category or "").strip()
    hp_ratio = float(constraint_profile.get("hp_ratio", 1.0) or 1.0)
    survival_pressure = float(constraint_profile.get("survival_pressure", 0.0) or 0.0)
    damage_pressure = float(constraint_profile.get("damage_pressure", 0.0) or 0.0)
    consistency_pressure = float(constraint_profile.get("consistency_pressure", 0.0) or 0.0)
    aoe_need = float(constraint_profile.get("aoe_need", 0.0) or 0.0)
    frontload_need = float(constraint_profile.get("frontload_need", 0.0) or 0.0)
    elite_readiness = float(constraint_profile.get("elite_readiness", 0.0) or 0.0)
    boss_readiness = float(constraint_profile.get("boss_readiness", 0.0) or 0.0)

    base = {
        "rest": 0.22,
        "shop": 0.24,
        "event": 0.30,
        "treasure": 0.26,
        "monster": 0.52,
        "elite": 0.78,
        "boss": 0.92,
    }.get(category, 0.42)

    if category == "monster":
        base += 0.05 * min(survival_pressure, 1.4)
        base += 0.05 * min(frontload_need, 1.2)
        base += 0.03 * max(0.0, aoe_need - 0.4)
        base += 0.03 * min(damage_pressure, 1.0)
    elif category == "elite":
        base += 0.18 * max(0.0, 0.72 - elite_readiness)
        base += 0.07 * min(survival_pressure, 1.5)
        base += 0.05 * min(frontload_need, 1.0)
        base += 0.10 * max(0.0, 0.62 - hp_ratio)
    elif category == "boss":
        base += 0.22 * max(0.0, 0.72 - boss_readiness)
        base += 0.08 * min(consistency_pressure, 1.2)
        base += 0.10 * max(0.0, 0.60 - hp_ratio)
    elif category == "event":
        base += 0.03 * max(0.0, 0.50 - hp_ratio)
    elif category == "shop":
        base += 0.02 * max(0.0, 0.45 - hp_ratio)
    elif category == "rest":
        base -= 0.04 * max(0.0, 0.55 - hp_ratio)

    return round(_clamp_float(base, 0.12, 1.15), 3)


def _route_growth_delta(node_category: str, constraint_profile: dict[str, float]) -> float:
    category = str(node_category or "").strip()
    damage_pressure = float(constraint_profile.get("damage_pressure", 0.0) or 0.0)
    survival_pressure = float(constraint_profile.get("survival_pressure", 0.0) or 0.0)
    elite_readiness = float(constraint_profile.get("elite_readiness", 0.0) or 0.0)
    terminal_ready = float(constraint_profile.get("terminal_ready", 0.0) or 0.0)
    shop_need = float(constraint_profile.get("shop_need", 0.0) or 0.0)
    remove_need = float(constraint_profile.get("remove_need", 0.0) or 0.0)
    upgrade_need = float(constraint_profile.get("upgrade_need", 0.0) or 0.0)
    aoe_need = float(constraint_profile.get("aoe_need", 0.0) or 0.0)

    base = {
        "rest": 0.10,
        "shop": 0.12,
        "event": 0.11,
        "treasure": 0.13,
        "monster": 0.08,
        "elite": 0.17,
        "boss": 0.0,
    }.get(category, 0.07)

    if category == "event":
        base += 0.03 * min(remove_need, 1.0)
        base += 0.02 * min(upgrade_need, 1.0)
    elif category == "shop":
        base += 0.04 * min(shop_need, 1.2)
        base += 0.02 * min(remove_need, 1.0)
    elif category == "rest":
        base += 0.05 * min(survival_pressure, 1.2)
        base += 0.03 * min(upgrade_need, 1.0)
    elif category == "monster":
        base += 0.03 * min(damage_pressure, 1.0)
        base += 0.02 * min(aoe_need, 1.0)
    elif category == "elite":
        base += 0.06 * max(0.0, elite_readiness - 0.55)
        base += 0.03 * min(terminal_ready, 1.0)
    elif category == "treasure":
        base += 0.03 * min(terminal_ready, 1.0)

    return round(_clamp_float(base, -0.05, 0.32), 3)


def _route_attrition_delta(node_category: str, constraint_profile: dict[str, float]) -> float:
    category = str(node_category or "").strip()
    hp_ratio = float(constraint_profile.get("hp_ratio", 1.0) or 1.0)
    survival_pressure = float(constraint_profile.get("survival_pressure", 0.0) or 0.0)
    consistency_pressure = float(constraint_profile.get("consistency_pressure", 0.0) or 0.0)

    base = {
        "rest": -0.05,
        "shop": 0.01,
        "event": 0.02,
        "treasure": 0.0,
        "monster": 0.07,
        "elite": 0.17,
        "boss": 0.24,
    }.get(category, 0.03)

    if category == "rest":
        base -= 0.05 * max(0.0, 0.58 - hp_ratio)
    elif category == "monster":
        base += 0.03 * min(survival_pressure, 1.5)
        base += 0.02 * max(0.0, 0.55 - hp_ratio)
    elif category == "elite":
        base += 0.05 * min(survival_pressure, 1.5)
        base += 0.03 * max(0.0, 0.62 - hp_ratio)
    elif category == "boss":
        base += 0.06 * min(consistency_pressure, 1.2)
        base += 0.04 * max(0.0, 0.60 - hp_ratio)

    return round(_clamp_float(base, -0.16, 0.4), 3)


def _route_normalize_margin(margin: float, requirement: float) -> float:
    scale = max(0.18, float(requirement or 0.0))
    return round(_clamp_float(float(margin or 0.0) / scale, -1.5, 1.5), 3)


def _recommend_continuation_categories(
    node: dict[str, Any],
    strategy_snapshot: dict[str, Any],
    max_steps: int = 8,
) -> list[str]:
    if not isinstance(node, dict):
        return []

    categories: list[str] = []
    current = node
    for _step in range(max_steps):
        children = [child for child in list(current.get("children", []) or []) if isinstance(child, dict)]
        if not children:
            break
        ranked_children = sorted(
            children,
            key=lambda child: (
                _continuation_choice_score(child, strategy_snapshot),
                -int(child.get("row", 0) or 0),
                -int(child.get("col", 0) or 0),
            ),
            reverse=True,
        )
        chosen = ranked_children[0]
        category = normalize_map_node_type(chosen.get("type") or chosen.get("node_type"))
        if not category:
            break
        categories.append(category)
        current = chosen
    return categories


def _evaluate_route_constraints(
    node_category: str,
    continuation_categories: list[str],
    constraint_profile: dict[str, float],
) -> dict[str, Any]:
    current_strength = float(constraint_profile.get("deck_hp_strength", 0.0) or 0.0)
    next_step_requirement = _route_step_requirement(node_category, constraint_profile)
    next_step_margin = round(current_strength - next_step_requirement, 3)

    projected_strength = current_strength
    projected_strength += _route_growth_delta(node_category, constraint_profile)
    projected_strength -= _route_attrition_delta(node_category, constraint_profile)

    path_margin = next_step_margin
    boss_requirement = _route_step_requirement("boss", constraint_profile)
    boss_margin: float | None = None
    evaluated_depth = 1

    for depth, future_category in enumerate(list(continuation_categories or [])[:6], start=2):
        evaluated_depth = depth
        requirement = _route_step_requirement(future_category, constraint_profile) + min(0.08, 0.015 * (depth - 1))
        future_margin = round(projected_strength - requirement, 3)
        path_margin = min(path_margin, future_margin)
        if future_category == "boss":
            boss_requirement = round(requirement, 3)
            boss_margin = future_margin
            break
        depth_scale = max(0.55, 1.0 - 0.08 * (depth - 1))
        projected_strength += (_route_growth_delta(future_category, constraint_profile) - _route_attrition_delta(future_category, constraint_profile)) * depth_scale

    if boss_margin is None:
        boss_requirement = round(
            _route_step_requirement("boss", constraint_profile) + min(0.1, 0.012 * max(evaluated_depth - 1, 0)),
            3,
        )
        boss_margin = round(projected_strength - boss_requirement, 3)

    path_margin = round(min(path_margin, boss_margin), 3)
    next_step_margin_norm = _route_normalize_margin(next_step_margin, next_step_requirement)
    boss_margin_norm = _route_normalize_margin(boss_margin, boss_requirement)
    path_margin_norm = _route_normalize_margin(path_margin, max(next_step_requirement, boss_requirement))
    next_step_feasible = next_step_margin >= -0.02
    boss_feasible = boss_margin >= -0.03
    path_feasible = next_step_feasible and boss_feasible and path_margin >= -0.05
    constraint_score = round(
        next_step_margin_norm * 0.6
        + boss_margin_norm * 0.45
        + path_margin_norm * 0.35
        + (0.25 if next_step_feasible else -5.2)
        + (0.2 if boss_feasible else -3.4)
        + (0.2 if path_feasible else -2.6),
        2,
    )

    return {
        "next_step_requirement": round(next_step_requirement, 3),
        "boss_requirement": round(boss_requirement, 3),
        "next_step_margin": round(next_step_margin, 3),
        "boss_margin": round(boss_margin, 3),
        "path_margin": round(path_margin, 3),
        "next_step_margin_norm": round(next_step_margin_norm, 3),
        "boss_margin_norm": round(boss_margin_norm, 3),
        "path_margin_norm": round(path_margin_norm, 3),
        "next_step_feasible": next_step_feasible,
        "boss_feasible": boss_feasible,
        "path_feasible": path_feasible,
        "constraint_score": constraint_score,
        "projected_boss_strength": round(projected_strength, 3),
        "continuation_depth": evaluated_depth,
    }


def _route_constraint_reason(constraint_metrics: dict[str, Any]) -> str:
    if not isinstance(constraint_metrics, dict):
        return ""
    if not bool(constraint_metrics.get("next_step_feasible")):
        return "\u8fd9\u6761\u7ebf\u773c\u524d\u98ce\u9669\u5df2\u7ecf\u8d85\u51fa\u5f53\u524d\u4f59\u91cf\u3002"
    if not bool(constraint_metrics.get("boss_feasible")):
        return "\u8fd9\u6761\u7ebf\u80fd\u8fc7\u773c\u524d\uff0c\u4f46\u5230 Boss \u524d\u7684\u4f59\u91cf\u504f\u7d27\u3002"
    if not bool(constraint_metrics.get("path_feasible")):
        return "\u8fd9\u6761\u7ebf\u4e2d\u6bb5\u5bb9\u9519\u504f\u8584\uff0c\u4e0d\u9002\u5408\u8fde\u7eed\u63a5\u9ad8\u538b\u70b9\u3002"
    if float(constraint_metrics.get("next_step_margin_norm", 0.0) or 0.0) >= 0.2 and float(constraint_metrics.get("boss_margin_norm", 0.0) or 0.0) >= 0.1:
        return "\u8fd9\u6761\u7ebf\u5f53\u524d\u53ef\u8fc7\uff0c\u800c\u4e14\u5bf9 Boss \u7a97\u53e3\u4e5f\u7559\u4e0b\u4e86\u4f59\u91cf\u3002"
    if float(constraint_metrics.get("next_step_margin_norm", 0.0) or 0.0) >= 0.1:
        return "\u8fd9\u6761\u7ebf\u5148\u624b\u80fd\u7ad9\u4f4f\uff0c\u540e\u7eed\u9700\u8981\u7ee7\u7eed\u8865\u6210\u957f\u3002"
    return ""


def _legacy_recommend_route(available_nodes, player_state):
    player_state = dict(player_state or {})
    deck = list(player_state.get("deck", []) or [])
    snapshot = build_strategy_snapshot(
        deck_names=deck,
        floor=int(player_state.get("floor", 1) or 1),
        hp=int(player_state.get("hp", 80) or 80),
        max_hp=int(player_state.get("max_hp", 80) or 80),
        gold=int(player_state.get("gold", 99) or 99),
    )
    base_scores = _route_base_scores(snapshot)
    pressure_profile = _archetype_pressure_profile(snapshot, player_state)
    port_bias = build_route_port_bias(player_state, strategy_snapshot=snapshot)
    threat_bias = build_route_threat_bias(
        player_state,
        strategy_snapshot=snapshot,
        deck_gap_profile=port_bias.get("deck_gap_profile"),
    )
    constraint_profile = _build_route_constraint_profile(player_state, port_bias.get("deck_gap_profile"))
    port_node_bias = dict(port_bias.get("category_bias", {}) or {})
    port_node_reasons = dict(port_bias.get("category_reasons", {}) or {})
    threat_node_bias = dict(threat_bias.get("category_bias", {}) or {})
    threat_node_reasons = dict(threat_bias.get("category_reasons", {}) or {})
    relic_bias = get_relic_route_bias(player_state.get("relics", []))
    relic_node_bias = dict(relic_bias.get("node_bias", {}) or {})

    scored_nodes = []
    for node in list(available_nodes or []):
        node_category = normalize_map_node_type(node.get("type") or node.get("node_type"))
        node_label = _normalize_node_label(node_category)
        base_score = base_scores.get(node_label, 5.0)
        branch_counts, earliest_nodes = _branch_metrics(node, max_depth=20)
        adjustment, reason = _node_adjustment(node_label, player_state, snapshot)
        archetype_adjustment, archetype_reason = _archetype_pressure_adjustment(node_label, player_state, snapshot, pressure_profile)
        monster_adjustment, monster_reason, monster_labels = _monster_pressure_adjustment(node_label, node, player_state, snapshot)
        branch_adjustment, branch_reason, branch_summary = _branch_long_term_adjustment(node, snapshot)
        continuation_summary, milestone_summary = _continuation_summary(node, snapshot)
        continuation_categories = _recommend_continuation_categories(node, snapshot, max_steps=8)
        port_adjustment = float(port_node_bias.get(node_category, 0.0) or 0.0)
        port_reason = str(port_node_reasons.get(node_category, "")).strip()
        threat_adjustment = float(threat_node_bias.get(node_category, 0.0) or 0.0)
        threat_reason = str(threat_node_reasons.get(node_category, "")).strip()
        relic_adjustment = float(relic_node_bias.get(node_label, 0.0) or 0.0)
        growth_score = round(
            base_score
            + adjustment
            + archetype_adjustment
            + monster_adjustment
            + branch_adjustment
            + port_adjustment
            + threat_adjustment
            + relic_adjustment,
            2,
        )
        constraint_metrics = _evaluate_route_constraints(node_category, continuation_categories, constraint_profile)
        constraint_score = float(constraint_metrics.get("constraint_score", 0.0) or 0.0)
        priority = round(growth_score + constraint_score, 2)
        constraint_reason = _route_constraint_reason(constraint_metrics)
        relic_reason = ""
        if relic_adjustment > 0:
            relic_reason = "\u5f53\u524d\u9057\u7269\u8ba9\u8fd9\u7c7b\u8282\u70b9\u7684\u6536\u76ca\u66f4\u9ad8\u3002"
        elif relic_adjustment < 0:
            relic_reason = "\u5f53\u524d\u9057\u7269\u4f1a\u538b\u4f4e\u8fd9\u7c7b\u8282\u70b9\u7684\u671f\u671b\u6536\u76ca\u3002"
        scored_nodes.append(
            {
                "type": node_label,
                "category": node_category,
                "display_label": _route_option_label(node_label, node),
                "priority": priority,
                "total_score": priority,
                "growth_score": growth_score,
                "constraint_score": round(constraint_score, 2),
                "next_step_feasible": bool(constraint_metrics.get("next_step_feasible")),
                "boss_feasible": bool(constraint_metrics.get("boss_feasible")),
                "path_feasible": bool(constraint_metrics.get("path_feasible")),
                "next_step_requirement": float(constraint_metrics.get("next_step_requirement", 0.0) or 0.0),
                "boss_requirement": float(constraint_metrics.get("boss_requirement", 0.0) or 0.0),
                "next_step_margin": float(constraint_metrics.get("next_step_margin", 0.0) or 0.0),
                "boss_margin": float(constraint_metrics.get("boss_margin", 0.0) or 0.0),
                "path_margin": float(constraint_metrics.get("path_margin", 0.0) or 0.0),
                "reason": " ".join(
                    part
                    for part in (
                        constraint_reason,
                        reason,
                        archetype_reason,
                        monster_reason,
                        branch_reason,
                        port_reason,
                        threat_reason,
                        relic_reason,
                    )
                    if part
                ).strip(),
                "position": node.get("position"),
                "position_label": node.get("position_label"),
                "option_index": node.get("index"),
                "known_monsters": monster_labels,
                "future_summary": _future_route_summary(node),
                "branch_summary": branch_summary,
                "continuation_summary": continuation_summary,
                "milestone_summary": milestone_summary,
                "branch_counts": dict(branch_counts),
                "earliest_nodes": dict(earliest_nodes),
                "score_breakdown": {
                    "total_score": round(priority, 2),
                    "constraint_score": round(constraint_score, 2),
                    "growth_score": round(growth_score, 2),
                    "next_step_margin": round(float(constraint_metrics.get("next_step_margin", 0.0) or 0.0), 3),
                    "boss_margin": round(float(constraint_metrics.get("boss_margin", 0.0) or 0.0), 3),
                    "path_margin": round(float(constraint_metrics.get("path_margin", 0.0) or 0.0), 3),
                    "next_step_margin_norm": round(float(constraint_metrics.get("next_step_margin_norm", 0.0) or 0.0), 3),
                    "boss_margin_norm": round(float(constraint_metrics.get("boss_margin_norm", 0.0) or 0.0), 3),
                    "path_margin_norm": round(float(constraint_metrics.get("path_margin_norm", 0.0) or 0.0), 3),
                    "base": round(base_score, 2),
                    "node_adjustment": round(adjustment, 2),
                    "archetype_adjustment": round(archetype_adjustment, 2),
                    "monster_adjustment": round(monster_adjustment, 2),
                    "branch_adjustment": round(branch_adjustment, 2),
                    "port_adjustment": round(port_adjustment, 2),
                    "threat_adjustment": round(threat_adjustment, 2),
                    "relic_adjustment": round(relic_adjustment, 2),
                },
            }
        )

    scored_nodes.sort(key=lambda item: item["priority"], reverse=True)
    top_gap = _top_route_gap(scored_nodes)
    confidence = _route_confidence(scored_nodes, top_gap)
    if scored_nodes:
        recommended = scored_nodes[0]
        if not bool(recommended.get("next_step_feasible", True)):
            confidence = min(confidence, 0.58)
        elif not bool(recommended.get("path_feasible", True)):
            confidence = min(confidence, 0.66)
        elif not bool(recommended.get("boss_feasible", True)):
            confidence = min(confidence, 0.72)
        elif float(recommended.get("constraint_score", 0.0) or 0.0) >= 1.6:
            confidence = min(0.97, confidence + 0.02)
    confidence = round(confidence, 2)
    return {
        "recommended": scored_nodes[0] if scored_nodes else None,
        "all_options": scored_nodes,
        "strategy_snapshot": snapshot,
        "top_gap": top_gap,
        "confidence": confidence,
        "decision_ready": bool(scored_nodes) and bool(scored_nodes[0].get("path_feasible")) and confidence >= 0.85 and (len(scored_nodes) == 1 or top_gap >= 0.9),
        "threat_profile": threat_bias.get("threat_profile", {}),
        "threat_notes": list(threat_bias.get("notes", []) or []),
        "port_profile": port_bias.get("port_profile", {}),
        "port_notes": list(port_bias.get("notes", []) or []),
        "constraint_profile": constraint_profile,
    }


def _build_archetype_basis(snapshot: dict[str, Any]) -> str:
    primary_label = str(snapshot.get("primary_archetype", "当前方向")).strip() or "当前方向"
    matched_core_cards = [
        str(card).strip()
        for card in list(snapshot.get("matched_core_cards", []) or [])
        if str(card).strip()
    ]
    matched_support_cards = [
        str(card).strip()
        for card in list(snapshot.get("matched_support_cards", []) or [])
        if str(card).strip()
    ]
    primary_key = str(snapshot.get("primary_archetype_key", "midrange"))
    score_map = snapshot.get("archetype_scores", {})
    primary_score = 0
    if isinstance(score_map, dict):
        raw_score = score_map.get(primary_key, 0)
        if isinstance(raw_score, (int, float)):
            primary_score = raw_score

    if matched_core_cards:
        return f"本地按牌组里的同向牌判断，更接近【{primary_label}】；当前已匹配到：{'、'.join(matched_core_cards[:3])}。"
    if matched_support_cards:
        return f"本地按牌组里的运转支撑判断，更接近【{primary_label}】；当前已匹配支持件：{'、'.join(matched_support_cards[:3])}。"
    if primary_score >= 2:
        return f"本地按整副牌的标签计分判断，更接近【{primary_label}】。"
    return f"当前牌组还没有完全定型，暂按【{primary_label}】作为过渡方向。"


def get_route_strategy(player_state):
    player_state = dict(player_state or {})
    snapshot = build_strategy_snapshot(
        deck_names=list(player_state.get("deck", []) or []),
        floor=int(player_state.get("floor", 1) or 1),
        hp=int(player_state.get("hp", 80) or 80),
        max_hp=int(player_state.get("max_hp", 80) or 80),
        gold=int(player_state.get("gold", 99) or 99),
    )
    port_bias = build_route_port_bias(player_state, strategy_snapshot=snapshot)
    threat_bias = build_route_threat_bias(
        player_state,
        strategy_snapshot=snapshot,
        deck_gap_profile=port_bias.get("deck_gap_profile"),
    )
    relic_bias = get_relic_route_bias(player_state.get("relics", []))

    build_basis = _build_archetype_basis(snapshot)
    advice = snapshot["advice"]
    pressure_notes = _build_pressure_summary(snapshot, player_state)
    port_notes = [str(item).strip() for item in list(port_bias.get("notes", []) or []) if str(item).strip()]
    threat_notes = [str(item).strip() for item in list(threat_bias.get("notes", []) or []) if str(item).strip()]
    if pressure_notes:
        advice += " 路线压力上，" + " ".join(pressure_notes[:2])
    if port_notes:
        advice += " 端口侧看，" + " ".join(port_notes[:2])
    if threat_notes:
        advice += " 威胁侧看，" + " ".join(threat_notes[:2])
    relic_notes = list(relic_bias.get("notes", []) or [])
    if relic_notes:
        advice += " 当前遗物也在改变路线价值。"

    return {
        "strategy": snapshot["phase_label"],
        "priority_order": snapshot["route_priority"],
        "advice": advice,
        "build_direction": snapshot["primary_archetype"],
        "build_basis": build_basis,
        "build_summary": snapshot["archetype_summary"],
        "goals": snapshot["goals"],
        "remove_targets": snapshot["remove_targets"],
        "upgrade_targets": snapshot["upgrade_targets"],
        "secondary_build_direction": snapshot.get("secondary_archetype", ""),
        "pressure_notes": pressure_notes,
        "port_notes": port_notes,
        "threat_notes": threat_notes,
        "relic_notes": relic_notes,
        "strategy_snapshot": snapshot,
    }
