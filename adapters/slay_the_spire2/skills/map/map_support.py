from __future__ import annotations

from typing import Any


UNKNOWN_NODE_TYPE = "unknown"

NODE_TYPE_CATEGORY_MAP = {
    "monster": "monster",
    "combat": "monster",
    "normal": "monster",
    "\u666e\u901a\u6218\u6597": "monster",
    "\u6218\u6597": "monster",
    "event": "event",
    "mystery": "event",
    "\u95ee\u53f7\u623f": "event",
    "\u95ee\u53f7": "event",
    "shop": "shop",
    "merchant": "shop",
    "\u5546\u5e97": "shop",
    "rest": "rest",
    "restsite": "rest",
    "campfire": "rest",
    "\u7be4\u706b": "rest",
    "\u4f11\u606f\u70b9": "rest",
    "elite": "elite",
    "\u7cbe\u82f1": "elite",
    "boss": "boss",
    "\u5b9d\u7bb1": "treasure",
    "\u5b9d\u7bb1\u623f": "treasure",
    "treasure": "treasure",
    "chest": "treasure",
    "unknown": UNKNOWN_NODE_TYPE,
    "\u672a\u77e5\u8282\u70b9": UNKNOWN_NODE_TYPE,
}

NODE_TYPE_LABELS = {
    "monster": "\u666e\u901a\u6218\u6597",
    "event": "\u95ee\u53f7\u623f",
    "shop": "\u5546\u5e97",
    "rest": "\u7be4\u706b",
    "elite": "\u7cbe\u82f1",
    "boss": "Boss",
    "treasure": "\u5b9d\u7bb1",
    UNKNOWN_NODE_TYPE: "\u672a\u77e5\u8282\u70b9",
}

SINGLE_PATH_LABEL = "\u5f53\u524d\u8fd9\u6761"
LEFT_PATH_LABEL = "\u5de6\u4fa7"
MIDDLE_PATH_LABEL = "\u4e2d\u95f4"
RIGHT_PATH_LABEL = "\u53f3\u4fa7"


def normalize_map_node_type(node_type: Any) -> str:
    normalized = str(node_type or "").strip().lower()
    return NODE_TYPE_CATEGORY_MAP.get(normalized, normalized or UNKNOWN_NODE_TYPE)


def map_node_label(node_type: Any) -> str:
    category = normalize_map_node_type(node_type)
    return NODE_TYPE_LABELS.get(category, str(node_type or "").strip() or NODE_TYPE_LABELS[UNKNOWN_NODE_TYPE])


def map_position_labels(nodes: list[dict[str, Any]]) -> dict[int, str]:
    positioned: list[tuple[int, int]] = []
    for list_index, node in enumerate(nodes):
        if not isinstance(node, dict):
            continue
        col = node.get("col")
        if isinstance(col, int):
            positioned.append((list_index, col))

    if not positioned:
        return {}

    ordered_indexes = [item[0] for item in sorted(positioned, key=lambda item: (item[1], item[0]))]
    if len(ordered_indexes) == 1:
        labels = [SINGLE_PATH_LABEL]
    elif len(ordered_indexes) == 2:
        labels = [LEFT_PATH_LABEL, RIGHT_PATH_LABEL]
    elif len(ordered_indexes) == 3:
        labels = [LEFT_PATH_LABEL, MIDDLE_PATH_LABEL, RIGHT_PATH_LABEL]
    else:
        labels = [f"\u4ece\u5de6\u5230\u53f3\u7b2c{i + 1}\u6761" for i in range(len(ordered_indexes))]
    return {node_index: labels[position] for position, node_index in enumerate(ordered_indexes)}


def build_map_node_lookup(state: dict[str, Any]) -> dict[tuple[int, int], dict[str, Any]]:
    map_data = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
    nodes = map_data.get("nodes", []) if isinstance(map_data.get("nodes"), list) else []
    lookup: dict[tuple[int, int], dict[str, Any]] = {}
    for node in nodes:
        if not isinstance(node, dict):
            continue
        row = node.get("row")
        col = node.get("col")
        if isinstance(row, int) and isinstance(col, int):
            lookup[(row, col)] = node
    return lookup


def expand_map_node(
    node: dict[str, Any],
    node_lookup: dict[tuple[int, int], dict[str, Any]],
    memo: dict[tuple[int, int], dict[str, Any]],
    trail: set[tuple[int, int]] | None = None,
) -> dict[str, Any]:
    row = node.get("row")
    col = node.get("col")
    node_key = (row, col) if isinstance(row, int) and isinstance(col, int) else None
    if node_key and node_key in memo:
        return dict(memo[node_key])

    trail = set(trail or set())
    if node_key:
        if node_key in trail:
            return dict(node)
        trail.add(node_key)

    merged = dict(node_lookup.get(node_key, {})) if node_key in node_lookup else {}
    merged.update(node)
    merged["node_type"] = normalize_map_node_type(merged.get("node_type", merged.get("type")))

    children: list[dict[str, Any]] = []
    for child in list(merged.get("children", []) or []):
        if not isinstance(child, dict):
            continue
        children.append(expand_map_node(child, node_lookup, memo, set(trail)))
    merged["children"] = children

    if node_key:
        memo[node_key] = dict(merged)
    return merged


def build_analysis_map_nodes(state: dict[str, Any]) -> list[dict[str, Any]]:
    map_data = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
    available_nodes = map_data.get("available_nodes", []) if isinstance(map_data.get("available_nodes"), list) else []
    node_lookup = build_map_node_lookup(state)
    labels = map_position_labels(available_nodes)
    memo: dict[tuple[int, int], dict[str, Any]] = {}
    expanded_nodes: list[dict[str, Any]] = []
    for list_index, node in enumerate(available_nodes):
        if not isinstance(node, dict):
            continue
        expanded = expand_map_node(node, node_lookup, memo, set())
        expanded["position"] = list_index
        position_label = labels.get(list_index)
        if position_label:
            expanded["position_label"] = position_label
        expanded_nodes.append(expanded)
    return expanded_nodes


def build_visible_map_nodes(state: dict[str, Any]) -> list[dict[str, Any]]:
    return build_analysis_map_nodes(state)


def build_future_map_layers(node: dict[str, Any], max_depth: int = 3) -> list[list[dict[str, Any]]]:
    if not isinstance(node, dict):
        return []

    layers: list[list[dict[str, Any]]] = []
    frontier = [node]
    for depth in range(max_depth):
        next_frontier: list[dict[str, Any]] = []
        seen: set[tuple[Any, Any] | tuple[int, int, str]] = set()
        for parent in frontier:
            children = parent.get("children", []) if isinstance(parent.get("children"), list) else []
            for child in children:
                if not isinstance(child, dict):
                    continue
                row = child.get("row")
                col = child.get("col")
                category = normalize_map_node_type(child.get("node_type", child.get("type")))
                key = (row, col) if isinstance(row, int) and isinstance(col, int) else (depth, len(next_frontier), category)
                if key in seen:
                    continue
                seen.add(key)
                next_frontier.append(child)
        if not next_frontier:
            break
        layers.append(next_frontier)
        frontier = next_frontier
    return layers
