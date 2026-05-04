from __future__ import annotations


def build_scene_context_exports(env: dict) -> dict[str, object]:
    clip_text = env["_clip_text"]
    describe_enemy_intent = env["_describe_enemy_intent"]
    format_choice_items = env["_format_choice_items"]
    get_action_signatures = env["_get_action_signatures"]
    get_player_rule_state = env["_get_player_rule_state"]
    get_deck_names = env["_get_deck_names"]
    get_route_strategy = env["get_route_strategy"]
    target_candidates_for_card = env["_target_candidates_for_card"]

    def _map_node_type_label(node_type) -> str:
        key = str(node_type or "").strip().lower()
        mapping = {
            "monster": "普通战斗",
            "combat": "普通战斗",
            "normal": "普通战斗",
            "unknown": "未知节点",
            "elite": "精英",
            "boss": "Boss",
            "rest": "篝火",
            "restsite": "篝火",
            "campfire": "篝火",
            "shop": "商店",
            "merchant": "商店",
            "event": "问号房",
            "mystery": "问号房",
            "treasure": "宝箱",
            "chest": "宝箱",
        }
        return mapping.get(key, str(node_type or "未知节点"))

    def _map_position_labels(nodes: list[dict]) -> dict[int, str]:
        positioned = []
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
            labels = ["当前这条"]
        elif len(ordered_indexes) == 2:
            labels = ["左侧", "右侧"]
        elif len(ordered_indexes) == 3:
            labels = ["左侧", "中间", "右侧"]
        else:
            labels = [f"从左到右第{i + 1}条" for i in range(len(ordered_indexes))]

        return {node_index: labels[position] for position, node_index in enumerate(ordered_indexes)}

    def _build_map_node_lookup(state: dict) -> dict[tuple[int, int], dict]:
        map_data = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
        nodes = map_data.get("nodes", []) if isinstance(map_data.get("nodes"), list) else []
        lookup = {}
        for node in nodes:
            if not isinstance(node, dict):
                continue
            row = node.get("row")
            col = node.get("col")
            if isinstance(row, int) and isinstance(col, int):
                lookup[(row, col)] = node
        return lookup

    def _map_node_absolute_floor(node: dict, fallback: int | None = None) -> int | None:
        if not isinstance(node, dict):
            return fallback
        row = node.get("row")
        if isinstance(row, int):
            return row + 1
        return fallback

    def _layer_absolute_floor(layer: list[dict], fallback: int | None = None) -> int | None:
        for item in list(layer or []):
            value = _map_node_absolute_floor(item)
            if isinstance(value, int):
                return value
        return fallback

    def _extract_known_route_monsters(node: dict) -> list[str]:
        if not isinstance(node, dict):
            return []

        names: list[str] = []
        seen = set()
        for key in ("monster_names", "monsters", "enemy_names", "enemies", "monster_name", "enemy_name", "enemy_id"):
            payload = node.get(key)
            if not payload:
                continue
            items = payload if isinstance(payload, list) else [payload]
            for item in items:
                if isinstance(item, dict):
                    text = str(item.get("name") or item.get("enemy_id") or "").strip()
                else:
                    text = str(item or "").strip()
                if not text or text in seen:
                    continue
                seen.add(text)
                names.append(text)
        return names

    def _build_future_map_layers(node: dict, state: dict, max_depth: int = 5) -> list[list[dict]]:
        row = node.get("row")
        col = node.get("col")
        if not isinstance(row, int) or not isinstance(col, int):
            return []

        lookup = _build_map_node_lookup(state)
        current_node = lookup.get((row, col))
        if not current_node:
            return []

        layers: list[list[dict]] = []
        frontier = [current_node]
        for _depth in range(max_depth):
            next_frontier: list[dict] = []
            seen = set()
            for parent in frontier:
                children = parent.get("children", []) if isinstance(parent.get("children"), list) else []
                for child in children:
                    if not isinstance(child, dict):
                        continue
                    child_key = (child.get("row"), child.get("col"))
                    child_node = lookup.get(child_key)
                    if not child_node or child_key in seen:
                        continue
                    seen.add(child_key)
                    next_frontier.append(child_node)
            if not next_frontier:
                break
            layers.append(next_frontier)
            frontier = next_frontier
        return layers

    def _branch_reachable_layers(node: dict, state: dict, max_depth: int = 20) -> list[list[dict]]:
        row = node.get("row")
        col = node.get("col")
        if not isinstance(row, int) or not isinstance(col, int):
            return []

        lookup = _build_map_node_lookup(state)
        current_node = lookup.get((row, col))
        if not current_node:
            return []

        layers: list[list[dict]] = []
        frontier = [current_node]
        seen_global: set[tuple[int, int]] = set()
        for _depth in range(max_depth):
            next_frontier: list[dict] = []
            seen_local: set[tuple[int, int]] = set()
            for parent in frontier:
                children = parent.get("children", []) if isinstance(parent.get("children"), list) else []
                for child in children:
                    if not isinstance(child, dict):
                        continue
                    child_key = (child.get("row"), child.get("col"))
                    child_node = lookup.get(child_key)
                    if (
                        not child_node
                        or not isinstance(child_key[0], int)
                        or not isinstance(child_key[1], int)
                        or child_key in seen_local
                        or child_key in seen_global
                    ):
                        continue
                    seen_local.add(child_key)
                    seen_global.add(child_key)
                    next_frontier.append(child_node)
            if not next_frontier:
                break
            layers.append(next_frontier)
            frontier = next_frontier
        return layers

    def _render_map_future_summary(node: dict, state: dict) -> str:
        max_depth = 8
        layers = _build_future_map_layers(node, state, max_depth=max_depth)
        if not layers:
            return ""

        depth_summaries: list[str] = []
        known_monsters: list[str] = []
        seen_monsters = set()
        for layer in layers:
            labels = []
            for future_node in layer:
                label = _map_node_type_label(future_node.get("node_type"))
                if label not in {"未知节点", "Unknown"} and label not in labels:
                    labels.append(label)
                for monster_name in _extract_known_route_monsters(future_node):
                    if monster_name in seen_monsters:
                        continue
                    seen_monsters.add(monster_name)
                    known_monsters.append(monster_name)
            if labels:
                depth_summaries.append("/".join(labels[:3]))

        parts = []
        if depth_summaries:
            visible_depth = min(len(depth_summaries), max_depth)
            start_floor = _layer_absolute_floor(layers[0], 1)
            fallback_end = start_floor + visible_depth - 1 if isinstance(start_floor, int) else visible_depth
            end_floor = _layer_absolute_floor(layers[visible_depth - 1], fallback_end)
            route_text = " -> ".join(depth_summaries[:visible_depth])
            if isinstance(start_floor, int) and isinstance(end_floor, int):
                if start_floor == end_floor:
                    parts.append(f"后续第{start_floor}层: {route_text}")
                else:
                    parts.append(f"后续第{start_floor}-{end_floor}层: {route_text}")
            else:
                parts.append(f"后续{visible_depth}步: {route_text}")
        if known_monsters:
            parts.append("已知敌人: " + "/".join(known_monsters[:2]))
        return " | ".join(parts)

    def _render_map_full_branch_summary(node: dict, state: dict, max_depth: int = 20) -> str:
        layers = _branch_reachable_layers(node, state, max_depth=max_depth)
        if not layers:
            return ""

        count_order = ["问号房", "篝火", "商店", "精英", "宝箱", "普通战斗", "Boss"]
        earliest_order = ["商店", "篝火", "问号房", "精英", "宝箱", "Boss"]
        counts: dict[str, int] = {}
        earliest: dict[str, int] = {}

        for depth_index, layer in enumerate(layers, start=1):
            for future_node in layer:
                label = _map_node_type_label(future_node.get("node_type"))
                if label in {"未知节点", "Unknown"}:
                    continue
                counts[label] = counts.get(label, 0) + 1
                if label not in earliest:
                    earliest[label] = _map_node_absolute_floor(future_node, depth_index)

        parts: list[str] = []
        count_parts = [f"{label}{counts[label]}" for label in count_order if counts.get(label)]
        earliest_parts = [f"最早{label}第{earliest[label]}层" for label in earliest_order if label in earliest]
        if count_parts:
            parts.append("全图资源: " + "/".join(count_parts[:6]))
        if earliest_parts:
            parts.append("；".join(earliest_parts[:3]))
        return " | ".join(parts)

    def _render_map_route_detail(node: dict, state: dict, max_steps: int = 14) -> str:
        layers = _build_future_map_layers(node, state, max_depth=max_steps)
        if not layers:
            return ""

        lookup = _build_map_node_lookup(state)
        row = node.get("row")
        col = node.get("col")
        current_node = lookup.get((row, col), node) if isinstance(row, int) and isinstance(col, int) else node

        player_state = get_player_rule_state(state if isinstance(state, dict) else {})
        player_state["deck"] = get_deck_names(state if isinstance(state, dict) else {})
        strategy_info = get_route_strategy(player_state)
        priority_order = [str(item).strip() for item in list(strategy_info.get("priority_order", []) or []) if str(item).strip()]
        priority_weights = {
            label: float(max(1.5, 7.0 - index))
            for index, label in enumerate(priority_order)
        }

        labels: list[str] = []
        milestones: list[str] = []
        current_children = current_node.get("children", []) if isinstance(current_node.get("children"), list) else []
        current_nodes = [child for child in current_children if isinstance(child, dict)]

        step = 0
        while current_nodes and step < max_steps:
            step += 1
            ranked = []
            for child in current_nodes:
                row = child.get("row")
                col = child.get("col")
                full_node = lookup.get((row, col), child) if isinstance(row, int) and isinstance(col, int) else child
                label = _map_node_type_label(full_node.get("node_type"))
                weight = priority_weights.get(
                    label,
                    {
                        "问号房": 6.0,
                        "篝火": 5.5,
                        "商店": 5.0,
                        "宝箱": 4.8,
                        "普通战斗": 4.0,
                        "精英": 3.5,
                        "Boss": 7.0,
                    }.get(label, 3.0),
                )
                ranked.append((weight, full_node))
            ranked.sort(key=lambda item: item[0], reverse=True)
            chosen = ranked[0][1]
            label = _map_node_type_label(chosen.get("node_type"))
            if label in {"未知节点", "Unknown"}:
                break
            labels.append(label)
            if label in {"商店", "篝火", "问号房", "精英", "宝箱", "Boss"}:
                milestones.append(f"第{_map_node_absolute_floor(chosen, step)}层{label}")
            next_children = chosen.get("children", []) if isinstance(chosen.get("children"), list) else []
            current_nodes = [child for child in next_children if isinstance(child, dict)]

        parts = []
        if labels:
            parts.append("建议延伸: " + " -> ".join(labels[:max_steps]))
        if milestones:
            parts.append("关键拐点: " + "；".join(milestones[:4]))
        full_branch_summary = _render_map_full_branch_summary(node, state, max_depth=20)
        if full_branch_summary:
            parts.append(full_branch_summary)
        return " | ".join(parts)

    def _build_scene_snapshot(state, include_operational_details=True):
        screen = str(state.get("screen", "UNKNOWN"))
        run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
        lines = [f"Live scene: {screen}"]

        if run:
            deck_count = len(run.get("deck", [])) if isinstance(run.get("deck"), list) else "?"
            relic_count = len(run.get("relics", [])) if isinstance(run.get("relics"), list) else "?"
            lines.append(
                "Run: "
                f"HP {run.get('current_hp', '?')}/{run.get('max_hp', '?')} | "
                f"Gold {run.get('gold', '?')} | Deck {deck_count} | Relics {relic_count}"
            )

        if screen == "COMBAT":
            combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
            player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
            lines.append(
                "Combat: "
                f"Turn {state.get('turn', '?')} | Energy {player.get('energy', '?')} | Block {player.get('block', '?')}"
            )

            enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
            if enemies:
                enemy_bits = []
                for enemy in enemies[:3]:
                    if not isinstance(enemy, dict) or not enemy.get("is_alive", True):
                        continue
                    enemy_prefix = f"{enemy.get('index', '?')}:" if include_operational_details else ""
                    enemy_bits.append(
                        f"{enemy_prefix}{clip_text(enemy.get('name', 'Enemy'), 24)} "
                        f"{enemy.get('current_hp', '?')}/{enemy.get('max_hp', '?')} "
                        f"| {describe_enemy_intent(enemy)}"
                    )
                if enemy_bits:
                    lines.append("Enemies: " + " ; ".join(enemy_bits))

            hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
            if hand:
                card_bits = []
                for card in hand[:6]:
                    if not isinstance(card, dict):
                        continue
                    card_prefix = f"{card.get('index', '?')}:" if include_operational_details else ""
                    card_text = (
                        f"{card_prefix}{clip_text(card.get('name', 'Card'), 24)} "
                        f"cost {card.get('energy_cost', '?')}"
                    )
                    if card.get("requires_target"):
                        if include_operational_details:
                            targets = card.get("valid_target_indices", [])
                            target_text = ",".join(str(item) for item in targets[:3]) if isinstance(targets, list) else "?"
                            card_text += f" -> {target_text or '?'}"
                        else:
                            visible_targets = target_candidates_for_card(card, state)
                            target_names = [
                                clip_text(target.get("name", "target"), 16)
                                for target in visible_targets[:3]
                                if isinstance(target, dict)
                            ]
                            card_text += f" | target {'/'.join(target_names)}" if target_names else " | needs target"
                    if not card.get("playable", True):
                        card_text += f" [{clip_text(card.get('unplayable_reason', 'locked'), 20)}]"
                    card_bits.append(card_text)
                if card_bits:
                    lines.append("Hand: " + " ; ".join(card_bits))

        elif screen == "MAP":
            nodes = state.get("map", {}).get("available_nodes", [])
            if isinstance(nodes, list) and nodes:
                node_bits = []
                detail_bits = []
                position_labels = _map_position_labels(nodes)
                for list_index, node in enumerate(nodes[:6]):
                    if not isinstance(node, dict):
                        continue
                    position_label = position_labels.get(list_index, f"第{list_index + 1}条")
                    node_type_label = _map_node_type_label(node.get("node_type"))
                    future_summary = _render_map_future_summary(node, state)
                    route_detail = _render_map_route_detail(node, state)
                    if include_operational_details:
                        node_prefix = f"{node.get('index', '?')}:"
                        node_text = (
                            f"{node_prefix}{position_label}{node_type_label}"
                            f"@{node.get('row', '?')},{node.get('col', '?')}"
                        )
                        if future_summary:
                            node_text += f" | {clip_text(future_summary, 132)}"
                        node_bits.append(node_text)
                        if route_detail:
                            detail_bits.append(f"{position_label}: {clip_text(route_detail, 280)}")
                    else:
                        node_text = f"{position_label}{node_type_label}"
                        if future_summary:
                            node_text += f" | {clip_text(future_summary, 108)}"
                        node_bits.append(node_text)
                lines.append("Map nodes: " + " ; ".join(node_bits))
                if detail_bits:
                    lines.append("Map route detail: " + " ; ".join(detail_bits))

        elif screen == "REWARD":
            reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
            if reward.get("pending_card_choice"):
                card_options = reward.get("card_options", [])
                if isinstance(card_options, list) and card_options:
                    lines.append("Reward cards: " + format_choice_items(card_options, include_index=include_operational_details))
                alternatives = reward.get("alternatives", [])
                if isinstance(alternatives, list) and alternatives:
                    alt_text = ", ".join(clip_text(item.get("label", "alt"), 24) for item in alternatives if isinstance(item, dict))
                    if alt_text:
                        lines.append(f"Reward alternatives: {alt_text}")
            else:
                rewards = reward.get("rewards", [])
                if isinstance(rewards, list) and rewards:
                    reward_bits = []
                    for item in rewards[:6]:
                        if not isinstance(item, dict):
                            continue
                        reward_prefix = f"{item.get('index', '?')}:" if include_operational_details else ""
                        reward_bits.append(
                            f"{reward_prefix}{item.get('reward_type', '?')} {clip_text(item.get('description', ''), 40)}"
                        )
                    lines.append("Rewards: " + " ; ".join(reward_bits))

        elif screen == "CARD_SELECTION":
            selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
            prompt = clip_text(selection.get("prompt", "Choose a card."), 90)
            lines.append(f"Selection: {prompt}")
            cards = selection.get("cards", [])
            if isinstance(cards, list) and cards:
                lines.append(
                    "Cards: "
                    + format_choice_items(
                        cards,
                        description_key="card_type",
                        limit=8,
                        include_index=include_operational_details,
                    )
                )

        elif screen == "SHOP":
            shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
            if not shop.get("is_open"):
                lines.append(
                    "Shop inventory is closed. Normal next step is open_shop_inventory or proceed."
                    if include_operational_details
                    else "Shop inventory is closed."
                )
            else:
                cards = shop.get("cards", [])
                relics = shop.get("relics", [])
                potions = shop.get("potions", [])
                if isinstance(cards, list) and cards:
                    lines.append(
                        "Shop cards: " + format_choice_items(cards, description_key="price", limit=4, include_index=include_operational_details)
                    )
                if isinstance(relics, list) and relics:
                    lines.append(
                        "Shop relics: " + format_choice_items(relics, description_key="price", limit=3, include_index=include_operational_details)
                    )
                if isinstance(potions, list) and potions:
                    lines.append(
                        "Shop potions: " + format_choice_items(potions, description_key="price", limit=3, include_index=include_operational_details)
                    )
                removal = shop.get("card_removal", {})
                if isinstance(removal, dict) and removal:
                    lines.append(
                        "Card removal: "
                        f"price {removal.get('price', '?')} | "
                        f"{'available' if removal.get('available') else 'unavailable'}"
                    )

        elif screen == "REST":
            rest = state.get("rest", {}) if isinstance(state.get("rest"), dict) else {}
            options = rest.get("options", [])
            if isinstance(options, list) and options:
                option_bits = []
                for option in options[:6]:
                    if not isinstance(option, dict):
                        continue
                    status = "on" if option.get("is_enabled") else "off"
                    option_prefix = f"{option.get('index', '?')}:" if include_operational_details else ""
                    option_bits.append(
                        f"{option_prefix}{option.get('title', option.get('option_id', '?'))} [{status}]"
                    )
                lines.append("Rest options: " + " ; ".join(option_bits))

        elif screen == "EVENT":
            event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
            title = clip_text(event.get("title", "Unknown event"), 50)
            description = clip_text(event.get("description", ""), 120)
            lines.append(f"Event: {title}")
            if description:
                lines.append(f"Event detail: {description}")
            options = event.get("options", [])
            if isinstance(options, list) and options:
                option_bits = []
                for option in options[:6]:
                    if not isinstance(option, dict):
                        continue
                    lock_state = "locked" if option.get("is_locked") else "open"
                    option_prefix = f"{option.get('index', '?')}:" if include_operational_details else ""
                    option_bits.append(
                        f"{option_prefix}{clip_text(option.get('title', 'Option'), 24)} "
                        f"- {clip_text(option.get('description', ''), 50)} [{lock_state}]"
                    )
                lines.append("Options: " + " ; ".join(option_bits))

        elif screen == "CHEST":
            chest = state.get("chest", {}) if isinstance(state.get("chest"), dict) else {}
            if not chest.get("is_opened"):
                lines.append("Chest is closed. Normal next step is open_chest." if include_operational_details else "Chest is closed.")
            else:
                relic_options = chest.get("relic_options", [])
                if isinstance(relic_options, list) and relic_options:
                    lines.append(
                        "Chest relics: " + format_choice_items(relic_options, description_key="rarity", include_index=include_operational_details)
                    )

        selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
        if screen != "CARD_SELECTION" and selection:
            prompt = clip_text(selection.get("prompt", ""), 80)
            if prompt:
                lines.append(f"Pending selection: {prompt}")

        if include_operational_details:
            action_signatures = get_action_signatures(state)
            if action_signatures:
                suffix = "..." if len(state.get("available_actions", [])) > len(action_signatures) else ""
                lines.append("Legal actions: " + ", ".join(action_signatures) + suffix)

        return "\n".join(lines)

    def get_strategic_guidance(state: dict) -> str:
        player_state = get_player_rule_state(state if isinstance(state, dict) else {})
        player_state["deck"] = get_deck_names(state if isinstance(state, dict) else {})
        try:
            strategy_info = get_route_strategy(player_state)
        except Exception as error:
            return f"Strategy extraction failed: {error}"

        lines = [
            "Strategic direction:",
            f"- phase: {strategy_info['strategy']}",
            f"- build: {strategy_info.get('build_direction', 'unknown')}",
            f"- route priority: {' > '.join(strategy_info['priority_order'])}",
        ]
        build_basis = str(strategy_info.get("build_basis", "")).strip()
        if build_basis:
            lines.append(f"- build basis: {build_basis}")
        lines.append(f"- advice: {strategy_info['advice']}")
        goals = strategy_info.get("goals", [])
        if goals:
            lines.append(f"- current goals: {' | '.join(str(item) for item in goals[:2])}")
        return "\n".join(lines)

    screen_playbooks = {
        "COMBAT": "Allowed combat actions are typically play_card, end_turn and use_potion.",
        "CARD_SELECTION": "For card choices, use query_card_pick first and then pick the best option.",
        "REWARD": "If the reward is weak, skipping is acceptable.",
        "MAP": "For route choices, use query_route_planning first and compare visible branches plus future reachable nodes.",
        "SHOP": "If shopping is done, close_shop_inventory is the normal exit path.",
        "EVENT": "For events, analyze the event name before making a choice.",
        "MODAL": "Resolve modal dialogs before any other plan.",
    }

    analysis_screen_playbooks = {
        "COMBAT": "For combat, describe the safest visible line without quoting command names or hidden effects.",
        "CARD_SELECTION": "For card choices, compare the visible options against the current deck direction and explain the best fit.",
        "REWARD": "For rewards, explain which reward best supports the current run and why.",
        "MAP": "For map choices, compare visible branches and reachable future nodes before recommending a route.",
        "SHOP": "For shop screens, compare immediate value against current gold and current deck needs.",
        "EVENT": "For events, focus on the visible event text and explain the safest or highest-value option.",
        "MODAL": "Resolve the current modal choice first, then continue the broader analysis.",
    }

    def _scene_note_for_prompt(screen: str, include_operational_details: bool) -> str:
        playbooks = screen_playbooks if include_operational_details else analysis_screen_playbooks
        return playbooks.get(screen, "")

    return {
        "_build_scene_snapshot": _build_scene_snapshot,
        "get_strategic_guidance": get_strategic_guidance,
        "_scene_note_for_prompt": _scene_note_for_prompt,
    }
