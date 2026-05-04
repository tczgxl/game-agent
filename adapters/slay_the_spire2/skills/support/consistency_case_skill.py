from __future__ import annotations

import json
import os
import time

from case_memory_store import promote_detector_case
import project_config


def build_consistency_case_exports(env: dict) -> dict[str, object]:
    normalize_text = env["_normalize_text"]
    clip_text = env["_clip_text"]
    extract_card_names = env["_extract_card_names"]
    get_player_rule_state = env["_get_player_rule_state"]
    build_scene_snapshot = env["_build_scene_snapshot"]
    build_reward_fast_decision = env["_build_reward_fast_decision"]
    build_selection_fast_decision = env["_build_selection_fast_decision"]
    build_event_fast_decision = env["_build_event_fast_decision"]
    build_map_fast_decision = env["_build_map_fast_decision"]
    build_combat_fast_decision = env["_build_combat_fast_decision"]
    map_position_labels = env["_map_position_labels"]
    map_node_label = env["_map_node_label"]

    def _case_log_path(adapter_dir: str = "", save_dir: str = "") -> str:
        if str(adapter_dir or "").strip():
            return project_config.get_adapter_runtime_file(adapter_dir, "consistency_cases.json")
        if str(save_dir or "").strip():
            return os.path.join(save_dir, "consistency_cases.json")
        return str((project_config.PROJECT_PATH / "runtime_data" / "consistency_cases.json").resolve())

    def _visible_event_labels(state: dict) -> list[str]:
        event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
        options = event.get("options", []) if isinstance(event.get("options"), list) else []
        labels: list[str] = []
        for option in options:
            if not isinstance(option, dict):
                continue
            for key in ("title", "label", "description", "name"):
                value = str(option.get(key, "")).strip()
                if value and value not in labels:
                    labels.append(value)
        return labels

    def _selection_cards(state: dict) -> list[dict]:
        selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
        cards = selection.get("cards", []) if isinstance(selection.get("cards"), list) else []
        return [item for item in cards if isinstance(item, dict)]

    def _reward_cards(state: dict) -> list[dict]:
        reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
        cards = reward.get("card_options", []) if isinstance(reward.get("card_options"), list) else []
        return [item for item in cards if isinstance(item, dict)]

    def _combat_hand_cards(state: dict) -> list[dict]:
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
        return [item for item in hand if isinstance(item, dict)]

    def _combat_enemies(state: dict) -> list[dict]:
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
        return [item for item in enemies if isinstance(item, dict)]

    def _find_item_by_index(items: list[dict], index_value) -> dict | None:
        if not isinstance(index_value, int):
            return None
        for fallback_index, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            item_index = item.get("index", fallback_index)
            if isinstance(item_index, int) and item_index == index_value:
                return item
        return None

    def _map_aliases(state: dict, option_index) -> list[str]:
        map_data = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
        nodes = map_data.get("available_nodes", []) if isinstance(map_data.get("available_nodes"), list) else []
        if not isinstance(option_index, int) or not nodes:
            return []

        labels = map_position_labels(nodes)
        aliases: list[str] = []
        for list_index, node in enumerate(nodes):
            if not isinstance(node, dict):
                continue
            node_index = node.get("index", list_index)
            if not isinstance(node_index, int) or node_index != option_index:
                continue
            position = str(labels.get(list_index, "")).strip()
            node_type = map_node_label(node.get("node_type"))
            display_label = f"{position}{node_type}" if position else node_type
            for item in (
                display_label,
                position,
                position.replace("侧", "边"),
                node_type,
            ):
                value = str(item or "").strip()
                if value and value not in aliases:
                    aliases.append(value)
            break
        return aliases

    def _strip_selection_prefix(label: str) -> str:
        value = str(label or "").strip()
        for prefix in ("移除 ", "升级 ", "变换 ", "删除 "):
            if value.startswith(prefix):
                return value[len(prefix) :].strip()
        return value

    def _tool_screen_expectation(screen: str) -> set[str]:
        mapping = {
            "EVENT": {"query_event_decision"},
            "REWARD": {"query_card_pick"},
            "CARD_SELECTION": {"query_card_pick", "query_card_remove"},
            "MAP": {"query_route_planning"},
            "SHOP": {"query_shop_analysis"},
            "GAME_OVER": {"query_run_postmortem"},
            "COMBAT": {"query_monster_guide", "query_combat_action_preview", "query_combat_turn_plan"},
        }
        return mapping.get(screen, set())

    def _assistant_mentions(reply: str, aliases: list[str]) -> bool:
        normalized_reply = normalize_text(reply)
        if not normalized_reply:
            return False
        for alias in aliases:
            normalized_alias = normalize_text(alias)
            if normalized_alias and normalized_alias in normalized_reply:
                return True
        return False

    def _normalize_alias_set(aliases: list[str]) -> set[str]:
        return {normalize_text(alias) for alias in aliases if normalize_text(alias)}

    def _labels_materially_conflict(left_aliases: list[str], right_aliases: list[str]) -> bool:
        left = _normalize_alias_set(left_aliases)
        right = _normalize_alias_set(right_aliases)
        if not left or not right:
            return False
        return left.isdisjoint(right)

    def _looks_like_map_route_request(user_text: str) -> bool:
        text = str(user_text or "").strip().lower()
        if not text:
            return False

        route_words = (
            "选什么",
            "选哪个",
            "怎么选",
            "推荐",
            "走哪",
            "去哪",
            "选路",
            "哪条路",
            "路线",
            "路径",
            "分支",
            "地图怎么走",
            "路线怎么选",
            "路怎么走",
            "左边",
            "中间",
            "右边",
            "route",
            "path",
            "branch",
            "node",
        )
        if any(word in text for word in route_words):
            return True

        short_route_words = ("走", "去", "左", "中", "右")
        return len(text) <= 8 and any(word in text for word in short_route_words) and any(mark in text for mark in ("?", "？"))

    def _looks_like_ambiguous_map_prompt(user_text: str) -> bool:
        text = str(user_text or "").strip().lower()
        if not text:
            return False
        if _looks_like_map_route_request(text):
            return False

        normalized = normalize_text(text)
        simple_map_prompts = {
            normalize_text("地图"),
            normalize_text("map"),
            normalize_text("看地图"),
            normalize_text("当前地图"),
            normalize_text("地图界面"),
        }
        return normalized in simple_map_prompts

    def _extract_reply_lock(tool_name: str, result) -> dict | None:
        if isinstance(result, dict):
            reply_lock = result.get("reply_lock")
            if isinstance(reply_lock, dict):
                payload = dict(reply_lock)
                payload["_tool_name"] = tool_name
                return payload

            sys_msg = str(result.get("sys_msg", "")).strip()
        else:
            sys_msg = str(result or "").strip()

        if not sys_msg:
            return None

        prefix_map = {
            "query_event_decision": "推荐：",
            "query_card_remove": "推荐删除：",
        }
        prefix = prefix_map.get(tool_name)
        if not prefix:
            return None

        for raw_line in sys_msg.splitlines():
            line = str(raw_line).strip()
            if not line.startswith(prefix):
                continue
            label = line[len(prefix) :].strip()
            if not label:
                continue
            return {
                "_tool_name": tool_name,
                "decision_kind": tool_name.removeprefix("query_"),
                "recommended_label": label,
            }
        return None

    def _build_aliases(
        screen: str,
        state: dict,
        *,
        label: str = "",
        action_name: str = "",
        option_index=None,
        card_index=None,
        target_index=None,
    ) -> list[str]:
        aliases: list[str] = []

        def _push(value) -> None:
            text = str(value or "").strip()
            if text and text not in aliases:
                aliases.append(text)

        _push(label)
        _push(_strip_selection_prefix(label))

        if screen == "MAP":
            for alias in _map_aliases(state, option_index):
                _push(alias)
        elif screen == "REWARD":
            if action_name == "skip_reward_cards" or "跳过" in str(label):
                _push("跳过")
                _push("skip")
            card = _find_item_by_index(_reward_cards(state), option_index)
            if card:
                _push(card.get("name"))
        elif screen == "CARD_SELECTION":
            card = _find_item_by_index(_selection_cards(state), option_index)
            if card:
                _push(card.get("name"))
        elif screen == "EVENT":
            options = _visible_event_labels(state)
            if isinstance(option_index, int):
                event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
                raw_options = event.get("options", []) if isinstance(event.get("options"), list) else []
                option = _find_item_by_index([item for item in raw_options if isinstance(item, dict)], option_index)
                if option:
                    for key in ("title", "label", "description", "name"):
                        _push(option.get(key))
            for option_label in options[:4]:
                if len(options) == 1:
                    _push(option_label)
        elif screen == "COMBAT":
            if action_name == "end_turn":
                _push("结束回合")
                _push("过回合")
            card = _find_item_by_index(_combat_hand_cards(state), card_index)
            if card:
                _push(card.get("name"))
            target = _find_item_by_index(_combat_enemies(state), target_index)
            if target:
                _push(target.get("name"))

        return aliases

    def _local_baseline_decision(state: dict) -> dict | None:
        screen = str(state.get("screen", "UNKNOWN")).upper()
        try:
            if screen == "EVENT":
                return build_event_fast_decision(state)
            if screen == "REWARD":
                return build_reward_fast_decision(state)
            if screen == "CARD_SELECTION":
                return build_selection_fast_decision(state)
            if screen == "MAP":
                return build_map_fast_decision(state)
            if screen == "COMBAT":
                return build_combat_fast_decision(state)
        except Exception:
            return None
        return None

    def _baseline_summary(state: dict, decision: dict | None) -> dict | None:
        if not isinstance(decision, dict):
            return None
        screen = str(state.get("screen", "UNKNOWN")).upper()
        aliases = _build_aliases(
            screen,
            state,
            label=str(decision.get("label", "")).strip(),
            action_name=str(decision.get("action_name", "")).strip(),
            option_index=decision.get("option_index"),
            card_index=decision.get("card_index"),
            target_index=decision.get("target_index"),
        )
        return {
            "type": str(decision.get("type", "")).strip(),
            "label": str(decision.get("label", "")).strip(),
            "confidence": float(decision.get("confidence", 0.0) or 0.0),
            "source": str(decision.get("source", "")).strip(),
            "action_name": str(decision.get("action_name", "")).strip(),
            "option_index": decision.get("option_index"),
            "card_index": decision.get("card_index"),
            "target_index": decision.get("target_index"),
            "aliases": aliases,
            "reasons": [str(item).strip() for item in list(decision.get("reasons", []) or []) if str(item).strip()][:3],
        }

    def _tool_lock_summaries(state: dict, tool_raw_outputs: list[dict]) -> list[dict]:
        screen = str(state.get("screen", "UNKNOWN")).upper()
        summaries: list[dict] = []
        for item in tool_raw_outputs:
            if not isinstance(item, dict):
                continue
            tool_name = str(item.get("name", "")).strip()
            if not tool_name:
                continue
            reply_lock = _extract_reply_lock(tool_name, item.get("result"))
            if not isinstance(reply_lock, dict):
                continue
            aliases = _build_aliases(
                screen,
                state,
                label=str(reply_lock.get("recommended_label", "")).strip(),
                action_name=str(reply_lock.get("action_name", "")).strip(),
                option_index=reply_lock.get("option_index"),
                card_index=reply_lock.get("card_index"),
                target_index=reply_lock.get("target_index"),
            )
            summaries.append(
                {
                    "tool_name": tool_name,
                    "decision_kind": str(reply_lock.get("decision_kind", "")).strip(),
                    "recommended_label": str(reply_lock.get("recommended_label", "")).strip(),
                    "reason_summary": str(reply_lock.get("reason_summary", "")).strip(),
                    "action_name": str(reply_lock.get("action_name", "")).strip(),
                    "option_index": reply_lock.get("option_index"),
                    "card_index": reply_lock.get("card_index"),
                    "target_index": reply_lock.get("target_index"),
                    "aliases": aliases,
                }
            )
        return summaries

    def _scene_summary(state: dict) -> str:
        try:
            return clip_text(build_scene_snapshot(state, include_operational_details=True), 280)
        except Exception:
            return ""

    def _compact_tool_results(tool_results: list[dict]) -> list[dict]:
        compact: list[dict] = []
        for item in list(tool_results or [])[:4]:
            if not isinstance(item, dict):
                continue
            compact.append(
                {
                    "name": str(item.get("name", "")).strip(),
                    "status": str(item.get("status", "")).strip(),
                    "args_preview": clip_text(item.get("args_preview", ""), 80),
                    "output_preview": clip_text(item.get("output_preview", ""), 120),
                }
            )
        return compact

    def _compact_runtime_metrics(runtime_metrics: dict | None) -> dict:
        metrics = dict(runtime_metrics or {})
        compact = {}
        for key in (
            "fast_path",
            "response_path",
            "tool_execution_mode",
            "second_pass_reason",
            "used_second_pass",
            "first_model_ms",
            "tool_total_ms",
            "second_model_ms",
            "total_ms",
        ):
            value = metrics.get(key)
            if value not in (None, "", [], {}):
                compact[key] = value
        for key in ("selected_tool_names", "successful_tool_names", "tool_calls"):
            value = metrics.get(key)
            if isinstance(value, list) and value:
                compact[key] = [str(item).strip() for item in value[:6] if str(item).strip()]
        scene_meta = metrics.get("scene_meta")
        if isinstance(scene_meta, dict) and scene_meta:
            compact["scene_meta"] = {
                key: scene_meta.get(key)
                for key in ("screen", "floor", "hp", "max_hp", "gold", "deck_size", "relic_count")
                if scene_meta.get(key) not in (None, "", [], {})
            }
        tool_timings = metrics.get("tool_timings")
        if isinstance(tool_timings, list) and tool_timings:
            compact["tool_timings"] = [
                {
                    "name": str(item.get("name", "")).strip(),
                    "ms": item.get("ms"),
                    "status": str(item.get("status", "")).strip(),
                }
                for item in tool_timings[:6]
                if isinstance(item, dict)
            ]
        tool_results = metrics.get("tool_results")
        if isinstance(tool_results, list) and tool_results:
            compact["tool_results"] = _compact_tool_results(tool_results)
        return compact

    def _conflict_severity(conflict_items: list[dict]) -> str:
        if any(item.get("kind") in {"screen_tool_mismatch", "local_vs_tool_mismatch"} for item in conflict_items):
            return "high"
        if any(
            item.get("kind") in {"tool_vs_reply_mismatch", "local_vs_reply_mismatch", "model_vs_local_prompt_disagreement"}
            for item in conflict_items
        ):
            return "medium"
        return "low"

    def _conflict_kind_title(kind: str) -> str:
        mapping = {
            "screen_tool_mismatch": "工具选择与画面不匹配",
            "local_vs_tool_mismatch": "本地结论与工具结论不一致",
            "tool_vs_reply_mismatch": "工具推荐没有进入最终回复",
            "local_vs_reply_mismatch": "本地高置信结论没有进入最终回复",
            "model_vs_local_prompt_disagreement": "AI 显式改判了本地高置信结论",
            "map_overeager_route_action": "地图意图过度触发",
        }
        return mapping.get(str(kind or "").strip(), str(kind or "").strip() or "未知冲突")

    def _conflict_followup(kind: str) -> str:
        mapping = {
            "screen_tool_mismatch": "检查工具筛选逻辑和当前 screen 对应关系。",
            "local_vs_tool_mismatch": "对比本地快判与工具知识层，确认谁的依据过时或口径不一致。",
            "tool_vs_reply_mismatch": "检查二次总结是否漏掉了工具明确推荐。",
            "local_vs_reply_mismatch": "检查 fast_path 或最终回复生成时是否把本地结论改写丢失。",
            "model_vs_local_prompt_disagreement": "AI 已读到本地高置信提示却仍改判，检查这次改判是否应沉淀为新 case 或回灌本地规则。",
            "map_overeager_route_action": "地图场景应区分“只是提到地图”和“明确请求路线/选点”，避免模糊输入直接触发路线规划或自动执行。",
        }
        return mapping.get(str(kind or "").strip(), "检查该 case 的输入状态与最终回复。")

    def _conflict_display_items(conflict_items: list[dict]) -> list[dict]:
        display_items: list[dict] = []
        for item in conflict_items:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind", "")).strip()
            title = _conflict_kind_title(kind)
            summary = str(item.get("summary", "")).strip() or title
            display = dict(item)
            display["title"] = title
            display["summary"] = summary
            display["followup"] = _conflict_followup(kind)
            display_items.append(display)
        return display_items

    def _case_summary(screen: str, severity: str, conflict_items: list[dict]) -> str:
        titles = []
        for item in conflict_items:
            title = str(item.get("title", "")).strip() or _conflict_kind_title(item.get("kind", ""))
            if title and title not in titles:
                titles.append(title)
        if not titles:
            return f"{screen} 无冲突"
        return f"{screen} {severity} 冲突：{'；'.join(titles[:3])}"

    def maybe_record_consistency_case(
        request_id: str = "",
        request_state: dict | None = None,
        user_text: str = "",
        assistant_reply: str = "",
        fast_path_meta: dict | None = None,
        selected_tool_names: list[str] | None = None,
        successful_tool_names: list[str] | None = None,
        tool_results: list[dict] | None = None,
        tool_raw_outputs: list[dict] | None = None,
        forced_tool_plan: dict | None = None,
        response_path: str = "",
        tool_execution_mode: str = "",
        second_pass_reason: str = "",
        used_second_pass: bool = False,
        runtime_metrics: dict | None = None,
        save_dir: str = "",
        adapter_dir: str = "",
        **_kwargs,
    ) -> dict:
        state = request_state if isinstance(request_state, dict) else {}
        screen = str(state.get("screen", "UNKNOWN")).upper()
        selected_tool_names = [str(item).strip() for item in list(selected_tool_names or []) if str(item).strip()]
        successful_tool_names = [str(item).strip() for item in list(successful_tool_names or []) if str(item).strip()]
        tool_results = [item for item in list(tool_results or []) if isinstance(item, dict)]
        tool_raw_outputs = [item for item in list(tool_raw_outputs or []) if isinstance(item, dict)]
        fast_path_meta = dict(fast_path_meta or {})
        runtime_metrics = dict(runtime_metrics or {})
        local_prompt_hints = (
            runtime_metrics.get("local_prompt_hints", {})
            if isinstance(runtime_metrics.get("local_prompt_hints"), dict)
            else {}
        )
        local_prompt_reply_lock = (
            local_prompt_hints.get("reply_lock")
            if isinstance(local_prompt_hints.get("reply_lock"), dict)
            else {}
        )

        conflict_items: list[dict] = []
        expected_tools = _tool_screen_expectation(screen)
        unexpected_tools = [
            name for name in selected_tool_names if name not in expected_tools and name != "execute_action"
        ]
        if expected_tools and unexpected_tools:
            conflict_items.append(
                {
                    "kind": "screen_tool_mismatch",
                    "summary": f"{screen} 画面选择了不匹配的工具：{', '.join(unexpected_tools)}",
                    "expected_tools": sorted(expected_tools),
                    "actual_tools": unexpected_tools,
                }
            )

        baseline = _baseline_summary(state, _local_baseline_decision(state))
        tool_locks = _tool_lock_summaries(state, tool_raw_outputs)

        if baseline and tool_locks and baseline.get("confidence", 0.0) >= 0.9:
            primary_tool_lock = tool_locks[0]
            if _labels_materially_conflict(baseline.get("aliases", []), primary_tool_lock.get("aliases", [])):
                conflict_items.append(
                    {
                        "kind": "local_vs_tool_mismatch",
                        "summary": "本地高置信结论和工具结论不一致。",
                        "local_label": baseline.get("label", ""),
                        "tool_label": primary_tool_lock.get("recommended_label", ""),
                        "tool_name": primary_tool_lock.get("tool_name", ""),
                    }
                )

        reply_text = str(assistant_reply or "").strip()
        reply_text_normalized = normalize_text(reply_text)
        visible_event_count = len(_visible_event_labels(state))
        if (
            local_prompt_reply_lock
            and normalize_text("本地快判分歧") in reply_text_normalized
        ):
            conflict_items.append(
                {
                    "kind": "model_vs_local_prompt_disagreement",
                    "summary": "AI 在最终回复里显式表示与本地高置信结论不一致。",
                    "local_label": str(local_prompt_reply_lock.get("recommended_label", "")).strip(),
                    "local_confidence": float(local_prompt_reply_lock.get("confidence", 0.0) or 0.0),
                }
            )
        for tool_lock in tool_locks:
            aliases = list(tool_lock.get("aliases", []) or [])
            if not aliases:
                continue
            if screen == "EVENT" and visible_event_count <= 1:
                continue
            if not _assistant_mentions(reply_text, aliases):
                conflict_items.append(
                    {
                        "kind": "tool_vs_reply_mismatch",
                        "summary": "工具给出的明确推荐没有出现在最终回复里。",
                        "tool_name": tool_lock.get("tool_name", ""),
                        "tool_label": tool_lock.get("recommended_label", ""),
                    }
                )
                break

        if baseline and baseline.get("confidence", 0.0) >= 0.93:
            baseline_aliases = list(baseline.get("aliases", []) or [])
            if baseline_aliases and not _assistant_mentions(reply_text, baseline_aliases):
                if not (screen == "EVENT" and visible_event_count <= 1):
                    conflict_items.append(
                        {
                            "kind": "local_vs_reply_mismatch",
                            "summary": "本地高置信结论没有体现在最终回复里。",
                            "local_label": baseline.get("label", ""),
                            "local_confidence": baseline.get("confidence", 0.0),
                        }
                    )

        if screen == "MAP" and _looks_like_ambiguous_map_prompt(user_text):
            selected_tools_set = set(selected_tool_names) | set(successful_tool_names)
            route_tool_used = "query_route_planning" in selected_tools_set
            map_auto_action = bool(fast_path_meta.get("action_name") == "choose_map_node") or (
                str(response_path or "").strip() == "fast_path_auto_action"
            )
            if route_tool_used or map_auto_action:
                conflict_items.append(
                    {
                        "kind": "map_overeager_route_action",
                        "summary": "用户只是模糊提到地图，但系统直接触发了路线规划或自动选点。",
                        "user_text": str(user_text or "").strip(),
                        "route_tool_used": route_tool_used,
                        "map_auto_action": map_auto_action,
                        "response_path": str(response_path or "").strip(),
                    }
                )

        display_conflicts = _conflict_display_items(conflict_items)
        severity = _conflict_severity(display_conflicts)
        summary_text = _case_summary(screen, severity, display_conflicts)
        followups = [str(item.get("followup", "")).strip() for item in display_conflicts if str(item.get("followup", "")).strip()]
        conflict_titles = [clip_text(item.get("title", ""), 60) for item in display_conflicts if str(item.get("title", "")).strip()]
        conflict_summaries = [clip_text(item.get("summary", ""), 100) for item in display_conflicts if str(item.get("summary", "")).strip()]

        if not conflict_items:
            return {
                "recorded": False,
                "checked": True,
                "screen": screen,
                "request_id": request_id,
                "conflict_count": 0,
                "summary": f"{screen} 无冲突",
            }

        log_path = _case_log_path(adapter_dir=adapter_dir, save_dir=save_dir)
        os.makedirs(os.path.dirname(log_path), exist_ok=True)

        player_state = get_player_rule_state(state)
        case_entry = {
            "case_id": f"case-{int(time.time() * 1000)}",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            "request_id": request_id,
            "screen": screen,
            "request_path": "fast_path" if fast_path_meta else "llm",
            "response_path": str(response_path or "").strip(),
            "tool_execution_mode": str(tool_execution_mode or "").strip(),
            "second_pass_reason": str(second_pass_reason or "").strip(),
            "used_second_pass": bool(used_second_pass),
            "severity": severity,
            "summary": summary_text,
            "conflict_count": len(display_conflicts),
            "conflict_kinds": [item.get("kind", "") for item in display_conflicts],
            "conflict_titles": conflict_titles,
            "conflict_summaries": conflict_summaries,
            "suggested_followup": followups[:3],
            "conflicts": display_conflicts,
            "user_text": clip_text(user_text, 80),
            "assistant_reply_preview": clip_text(reply_text, 180),
            "scene_snapshot": _scene_summary(state),
            "player_state": {
                "floor": player_state.get("floor"),
                "hp": player_state.get("hp"),
                "max_hp": player_state.get("max_hp"),
                "gold": player_state.get("gold"),
                "deck_size": len(extract_card_names((state.get("run", {}) if isinstance(state.get("run"), dict) else {}).get("deck", []))),
            },
            "baseline": baseline,
            "local_prompt_hints": local_prompt_hints,
            "local_prompt_hint_shown": bool(local_prompt_reply_lock),
            "tool_reply_locks": tool_locks,
            "fast_path_meta": fast_path_meta,
            "selected_tool_names": selected_tool_names,
            "successful_tool_names": successful_tool_names,
            "forced_tool_plan": forced_tool_plan if isinstance(forced_tool_plan, dict) else None,
            "tool_results": _compact_tool_results(tool_results),
            "runtime_metrics": _compact_runtime_metrics(runtime_metrics),
        }

        try:
            existing: list[dict] = []
            if os.path.exists(log_path) and os.path.getsize(log_path) > 5:
                with open(log_path, "r", encoding="utf-8") as file:
                    raw = json.load(file)
                if isinstance(raw, list):
                    existing = raw
            existing.append(case_entry)
            with open(log_path, "w", encoding="utf-8") as file:
                json.dump(existing[-200:], file, ensure_ascii=False, indent=2)
        except Exception as error:
            return {
                "recorded": False,
                "screen": screen,
                "request_id": request_id,
                "error": str(error),
                "log_path": log_path,
            }

        try:
            promote_detector_case(case_entry)
        except Exception:
            pass

        return {
            "recorded": True,
            "screen": screen,
            "request_id": request_id,
            "case_id": case_entry["case_id"],
            "log_path": log_path,
            "severity": severity,
            "summary": summary_text,
            "conflict_count": len(display_conflicts),
            "conflict_kinds": case_entry["conflict_kinds"],
            "conflict_titles": conflict_titles,
            "conflict_summaries": conflict_summaries,
            "suggested_followup": followups[:3],
        }

    return {
        "maybe_record_consistency_case": maybe_record_consistency_case,
    }
