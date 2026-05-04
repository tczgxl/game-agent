from __future__ import annotations

from map_support import (
    build_visible_map_nodes,
    map_node_label as _map_node_label,
    map_position_labels as _map_position_labels,
    normalize_map_node_type as _normalize_map_node_type,
)


FAST_ROUTE_MIN_GAP = 0.9
FAST_ROUTE_MIN_CONFIDENCE = 0.55
FAST_ROUTE_HIGH_GAP_OVERRIDE = 3.0


def build_map_decision_exports(env: dict) -> dict[str, object]:
    get_route_strategy = env["get_route_strategy"]
    recommend_route = env["recommend_route"]
    get_player_rule_state = env["_get_player_rule_state"]
    get_available_action_names = env["_get_available_action_names"]

    def _get_strategy_priority_order(player_state: dict) -> list[str]:
        try:
            strategy = get_route_strategy(player_state)
        except Exception:
            return []

        raw_order = strategy.get("priority_order", []) if isinstance(strategy, dict) else []
        normalized_order = []
        for item in raw_order:
            category = _normalize_map_node_type(item)
            if category and category not in normalized_order:
                normalized_order.append(category)
        return normalized_order

    def _build_route_reason_list(recommended: dict) -> list[str]:
        reason = str(recommended.get("reason", "")).strip()
        if reason:
            return [reason]

        fallback_label = str(recommended.get("display_label", "")).strip() or _map_node_label(recommended.get("type"))
        return [f"这条路线对当前牌组更合适：{fallback_label}。"]

    def _to_float(value) -> float | None:
        try:
            return round(float(value), 2)
        except Exception:
            return None

    ROUTE_FACTOR_LABELS = {
        "archetype_adjustment": "主轴方向",
        "port_adjustment": "端口补短",
        "threat_adjustment": "威胁规避",
        "monster_adjustment": "怪物信息",
        "branch_adjustment": "后续分支",
        "relic_adjustment": "遗物联动",
        "node_adjustment": "节点即时价值",
        "base": "节点基础分",
    }
    ROUTE_FACTOR_ORDER = [
        "archetype_adjustment",
        "port_adjustment",
        "threat_adjustment",
        "monster_adjustment",
        "branch_adjustment",
        "relic_adjustment",
        "node_adjustment",
        "base",
    ]
    ROUTE_FACTOR_LABELS.update(
        {
            "constraint_score": "\u7ea6\u675f\u53ef\u884c",
            "growth_score": "\u6210\u957f\u6536\u76ca",
            "next_step_margin_norm": "\u773c\u524d\u4f59\u91cf",
            "boss_margin_norm": "Boss \u4f59\u91cf",
            "path_margin_norm": "\u5168\u7ebf\u4f59\u91cf",
        }
    )
    ROUTE_FACTOR_ORDER = [
        "constraint_score",
        "growth_score",
        "next_step_margin_norm",
        "boss_margin_norm",
        "path_margin_norm",
        "archetype_adjustment",
        "port_adjustment",
        "threat_adjustment",
        "monster_adjustment",
        "branch_adjustment",
        "relic_adjustment",
        "node_adjustment",
        "base",
    ]

    def _build_route_ranked_preview(options, limit: int = 3) -> list[dict]:
        preview: list[dict] = []
        for item in list(options or [])[:limit]:
            if not isinstance(item, dict):
                continue
            label = str(item.get("display_label", "")).strip() or _map_node_label(item.get("type"))
            score = _to_float(item.get("priority"))
            if not label:
                continue
            entry = {"label": label}
            if isinstance(score, float):
                entry["score"] = score
            preview.append(entry)
        return preview

    def _build_route_factor_preview(recommended: dict, limit: int = 3) -> list[dict]:
        breakdown = recommended.get("score_breakdown", {}) if isinstance(recommended, dict) else {}
        if not isinstance(breakdown, dict):
            return []
        preview: list[dict] = []
        for key in ROUTE_FACTOR_ORDER:
            value = _to_float(breakdown.get(key))
            if value is None or abs(value) < 0.15:
                continue
            preview.append({"label": ROUTE_FACTOR_LABELS.get(key, key), "value": value})
            if len(preview) >= limit:
                break
        return preview

    def _build_route_debug_summary(route_result: dict) -> dict | None:
        if not isinstance(route_result, dict):
            return None

        recommended = route_result.get("recommended")
        if not isinstance(recommended, dict):
            return None

        summary = {
            "decision_kind": "route_planning",
            "recommended": str(recommended.get("display_label", "")).strip() or _map_node_label(recommended.get("type")),
            "final_score": _to_float(recommended.get("priority")),
            "confidence": _to_float(route_result.get("confidence")),
            "top_gap": _to_float(route_result.get("top_gap")),
            "reason": str(recommended.get("reason", "")).strip(),
            "top_options": _build_route_ranked_preview(route_result.get("all_options", []), limit=2),
        }
        return summary

    def _build_map_fast_decision(state: dict) -> dict | None:
        if "choose_map_node" not in set(get_available_action_names(state)):
            return None

        analysis_nodes = build_visible_map_nodes(state)
        if not analysis_nodes:
            return None

        player_state = get_player_rule_state(state)
        route_result = recommend_route(analysis_nodes, player_state)
        if not isinstance(route_result, dict):
            return None

        recommended = route_result.get("recommended")
        if not isinstance(recommended, dict):
            return None

        option_index = recommended.get("option_index")
        if not isinstance(option_index, int):
            return None

        top_gap = float(route_result.get("top_gap", 0.0) or 0.0)
        confidence = float(route_result.get("confidence", 0.0) or 0.0)
        high_gap_override = (
            len(analysis_nodes) > 1
            and top_gap >= FAST_ROUTE_HIGH_GAP_OVERRIDE
            and bool(recommended.get("next_step_feasible"))
        )
        if len(analysis_nodes) > 1 and top_gap < FAST_ROUTE_MIN_GAP:
            return None
        if confidence < FAST_ROUTE_MIN_CONFIDENCE and not high_gap_override:
            return None

        label = str(recommended.get("display_label", "")).strip() or _map_node_label(recommended.get("type"))
        all_options = [item for item in list(route_result.get("all_options", []) or []) if isinstance(item, dict)]
        secondary = next(
            (item for item in all_options if str(item.get("display_label", "")).strip() != label),
            None,
        )
        primary_reason = _build_route_reason_list(recommended)[0]
        secondary_label = str(secondary.get("display_label", "")).strip() if isinstance(secondary, dict) else ""
        secondary_reason = _build_route_reason_list(secondary)[0] if isinstance(secondary, dict) else ""
        reply_lines = [f"推荐：{label}", f"理由：{primary_reason}"]
        if secondary_label:
            reply_lines.extend([f"备选：{secondary_label}", f"理由：{secondary_reason}"])

        reported_confidence = max(confidence, 0.9) if high_gap_override else confidence
        return {
            "type": "map_route",
            "label": label,
            "action_name": "choose_map_node",
            "option_index": option_index,
            "confidence": round(reported_confidence, 2),
            "source": "route_priority_fast_path_gap_override" if high_gap_override else "route_priority_fast_path",
            "reasons": [primary_reason] + ([secondary_reason] if secondary_reason else []),
            "reply_text": "\n".join(reply_lines),
            "debug_summary": _build_route_debug_summary(route_result),
        }

    return {
        "_normalize_map_node_type": _normalize_map_node_type,
        "_map_node_label": _map_node_label,
        "_map_position_labels": _map_position_labels,
        "_get_strategy_priority_order": _get_strategy_priority_order,
        "_build_map_fast_decision": _build_map_fast_decision,
    }
