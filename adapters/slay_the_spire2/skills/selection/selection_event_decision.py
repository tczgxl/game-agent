from __future__ import annotations


def build_selection_event_decision_exports(env: dict) -> dict[str, object]:
    analyze_card_pick = env["analyze_card_pick"]
    analyze_card_remove = env["analyze_card_remove"]
    analyze_card_upgrade = env["analyze_card_upgrade"]
    get_event_priority = env["get_event_priority"]
    get_route_strategy = env["get_route_strategy"]
    extract_card_names = env["_extract_card_names"]
    get_deck_names = env["_get_deck_names"]
    get_player_rule_state = env["_get_player_rule_state"]
    get_rule_remove_budget = env["_get_rule_remove_budget"]
    clip_text = env["_clip_text"]
    is_low_info_card_pick = env["_is_low_info_card_pick"]
    normalize_text = env["_normalize_text"]
    get_available_action_names = env["_get_available_action_names"]

    ROLE_LABELS = {
        "draw": "过牌",
        "energy": "能量",
        "consistency": "过牌和稳定性",
        "premium_block": "高质量防御",
        "block_scaling": "长线防御",
        "vulnerable": "易伤覆盖",
        "aoe": "群伤",
        "scaling": "成长收益",
        "attack": "输出",
        "block": "防御",
        "exhaust": "消耗联动",
        "exhaust_core": "消耗核心",
        "exhaust_payoff": "消耗回报",
        "finisher": "终结手段",
        "burst": "爆发",
        "power": "能力牌成长",
        "upgrade": "升级收益",
        "combo": "连段联动",
    }
    PORT_LABELS = {
        "offense_transition": "短线输出",
        "defense_transition": "短线防御",
        "engine_startup": "启动质量",
        "offense_terminal": "长线输出",
        "defense_terminal": "长线防御",
        "engine_terminal": "循环终端",
    }
    THREAT_LABELS = {
        "survival": "近期保血",
        "damage_race": "前台输出",
        "startup": "启动稳定",
        "aoe": "群怪解",
        "elite_window": "精英窗口",
        "boss_window": "Boss窗口",
        "cleanup": "牌组修整",
    }

    def _selection_prompt(state: dict) -> str:
        selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
        return str(selection.get("prompt", "")).strip()

    def _is_remove_selection(state: dict) -> bool:
        prompt = _selection_prompt(state)
        remove_keywords = ("移除", "删除", "删牌", "remove", "purge")
        return any(keyword in prompt for keyword in remove_keywords)

    def _is_upgrade_selection(state: dict) -> bool:
        prompt = _selection_prompt(state).lower()
        upgrade_keywords = ("升级", "强化", "smith", "upgrade", "enchant")
        return any(keyword in prompt for keyword in upgrade_keywords)

    def _is_transform_selection(state: dict) -> bool:
        prompt = _selection_prompt(state).lower()
        transform_keywords = ("变化", "变形", "转换", "transform")
        return any(keyword in prompt for keyword in transform_keywords)

    def _contains_any(text: str, keywords) -> bool:
        normalized = normalize_text(text)
        return any(normalize_text(keyword) in normalized for keyword in keywords)

    def _is_discard_selection(state: dict) -> bool:
        prompt = _selection_prompt(state)
        discard_keywords = ("discard", "弃牌", "丢牌", "chooseadiscard", "selectacardtodiscard")
        return _contains_any(prompt, discard_keywords)

    def _int_or_none(value) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        try:
            text = str(value or "").strip()
            return int(text) if text else None
        except Exception:
            return None

    def _selection_card_text(card: dict) -> str:
        parts = [
            str(card.get("name", "")).strip(),
            str(card.get("description", "")).strip(),
            str(card.get("card_type", "")).strip(),
            str(card.get("target_type", "")).strip(),
        ]
        keywords = card.get("keywords", [])
        if isinstance(keywords, list):
            parts.extend(str(item).strip() for item in keywords if str(item).strip())
        return " ".join(part for part in parts if part)

    def _selection_card_cost(card: dict) -> int | None:
        return _int_or_none(card.get("cost", card.get("energy_cost")))

    def _combat_energy(state: dict) -> int:
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        return max(0, _int_or_none(player.get("energy", combat.get("energy", 0))) or 0)

    def _combat_incoming(state: dict) -> int:
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        incoming = _int_or_none(combat.get("incoming_damage", state.get("incoming_damage", 0)))
        return max(0, incoming or 0)

    def _score_discard_card(state: dict, card: dict) -> dict:
        name = str(card.get("name", card.get("label", "")) or "").strip()
        text = normalize_text(_selection_card_text(card))
        card_type = normalize_text(card.get("card_type", ""))
        cost = _selection_card_cost(card)
        energy = _combat_energy(state)
        incoming = _combat_incoming(state)
        playable = bool(card.get("playable", True))
        score = 0.0
        reasons: list[str] = []

        def add(points: float, reason: str) -> None:
            nonlocal score
            score += points
            if reason:
                reasons.append(reason)

        if any(token in text for token in ("curse", "status", "诅咒", "状态")):
            add(12.0, "这张牌本身更像负担，战斗内优先把它丢掉最稳。")
        if not playable:
            add(5.0, "当前这张牌本回合打不出去，先丢它的机会成本最低。")
        if isinstance(cost, int) and cost > energy and cost >= 2:
            add(3.2, "这张牌费用偏高，当前能量不够，留着也很难立刻转成收益。")
        if "power" in card_type and incoming > 0:
            add(2.4, "当前回合有伤害压力，慢启动能力牌更适合作为弃牌对象。")
        if any(token in text for token in ("strike", "打击")):
            add(2.2, "基础打击通常是战斗内较容易丢掉的低优先级牌。")
        if any(token in text for token in ("defend", "防御")):
            if incoming <= 0:
                add(2.0, "这回合没有明显伤害压力，基础防御可以优先丢。")
            elif playable:
                add(-4.5, "当前有伤害压力，可打出的防御牌不该优先丢。")
        if any(token in text for token in ("block", "格挡")) and incoming > 0 and playable:
            add(-3.0, "当前需要保留可用防御来对冲这回合的伤害。")
        if any(token in text for token in ("draw", "抽牌", "energy", "能量")) and playable:
            add(-2.0, "当前可用的过牌或能量牌通常更值得保留。")
        if any(token in text for token in ("exhaust", "消耗")) and playable:
            add(-0.8, "这类功能牌往往能主动换节奏，不应轻易丢掉。")
        if isinstance(cost, int) and cost == 0 and playable:
            add(-1.0, "0费可打牌通常更灵活，默认不优先丢。")

        if not reasons:
            reasons.append("这张牌在当前可见信息下边际价值最低。")
        return {
            "card": name,
            "priority": round(score, 2),
            "reason": reasons[0],
            "reasons": reasons,
        }

    def _resolve_visible_discard_choice(state: dict, visible_cards) -> tuple[str, int | None, dict]:
        ranked = []
        for card in visible_cards:
            if not isinstance(card, dict):
                continue
            option_index = _int_or_none(card.get("index"))
            if option_index is None:
                continue
            ranked.append((card, option_index, _score_discard_card(state, card)))

        if not ranked:
            return "", None, {"all_candidates": []}

        ranked.sort(
            key=lambda item: (
                float(item[2].get("priority", 0.0) or 0.0),
                0 if not bool(item[0].get("playable", True)) else 1,
                _selection_card_cost(item[0]) if isinstance(_selection_card_cost(item[0]), int) else -1,
            ),
            reverse=True,
        )
        chosen_card, option_index, _scored = ranked[0]
        recommended = str(chosen_card.get("name", chosen_card.get("label", "弃牌"))).strip() or "弃牌"
        top_gap = None
        if len(ranked) > 1:
            top_gap = round(
                float(ranked[0][2].get("priority", 0.0) or 0.0) - float(ranked[1][2].get("priority", 0.0) or 0.0),
                2,
            )
        confidence = 0.88 if top_gap is not None and top_gap >= 2.0 else 0.8 if top_gap is not None and top_gap >= 1.0 else 0.72
        return recommended, option_index, {
            "recommended": recommended,
            "confidence": confidence,
            "top_gap": top_gap,
            "all_candidates": [entry[2] for entry in ranked[:5]],
        }

    def _render_role_label(role: str) -> str:
        key = str(role or "").strip()
        if not key:
            return ""
        return ROLE_LABELS.get(key, key)

    def _compress_role_labels(labels: list[str]) -> list[str]:
        compressed = []
        for label in labels:
            text = str(label).strip()
            if text and text not in compressed:
                compressed.append(text)
        if "过牌和稳定性" in compressed:
            compressed = [label for label in compressed if label != "过牌"]
        if "高质量防御" in compressed:
            compressed = [label for label in compressed if label != "防御"]
        if "消耗核心" in compressed:
            compressed = [label for label in compressed if label != "消耗联动"]
        return compressed

    def _render_port_label(port: str) -> str:
        key = str(port or "").strip()
        if not key:
            return ""
        return PORT_LABELS.get(key, key)

    def _compress_port_labels(labels: list[str]) -> list[str]:
        compressed = []
        for label in labels:
            text = str(label).strip()
            if text and text not in compressed:
                compressed.append(text)
        return compressed

    def _render_threat_label(threat: str) -> str:
        key = str(threat or "").strip()
        if not key:
            return ""
        return THREAT_LABELS.get(key, key)

    def _analyze_pick_with_player_state(state: dict, visible_cards) -> dict:
        player_state = get_player_rule_state(state)
        return analyze_card_pick(
            visible_cards,
            get_deck_names(state),
            player_state.get("floor", 1),
            hp=player_state.get("hp", 80),
            max_hp=player_state.get("max_hp", 80),
            gold=player_state.get("gold", 99),
        )

    def _build_pick_teaching_reasons(result: dict, max_items: int = 2) -> list[str]:
        if not isinstance(result, dict):
            return []

        snapshot = result.get("strategy_snapshot") if isinstance(result.get("strategy_snapshot"), dict) else {}
        primary_label = str(snapshot.get("primary_archetype", "")).strip()
        current_plan = str(snapshot.get("current_plan", "")).strip()
        goals = [str(item).strip() for item in list(snapshot.get("goals", []) or []) if str(item).strip()]
        recommended = str(result.get("recommended", "")).strip()
        all_options = list(result.get("all_options", []) or [])
        best_option = None
        for item in all_options:
            if isinstance(item, dict) and str(item.get("card", "")).strip() == recommended:
                best_option = item
                break
        if best_option is None and all_options and isinstance(all_options[0], dict):
            best_option = all_options[0]

        reasons: list[str] = []
        base_reason = str(result.get("reason", "")).strip()
        if isinstance(best_option, dict):
            matched_roles = [
                str(role).strip()
                for role in list(best_option.get("matched_role_labels", []) or [])
                if str(role).strip()
            ]
            if not matched_roles:
                matched_roles = [
                    _render_role_label(role)
                    for role in list(best_option.get("matched_roles", []) or [])
                    if _render_role_label(role)
                ]
            matched_roles = _compress_role_labels(matched_roles)
            matched_ports = _compress_port_labels(
                [_render_port_label(port) for port in list(best_option.get("matched_ports", []) or []) if _render_port_label(port)]
            )
            matched_threats = _compress_port_labels(
                [_render_threat_label(threat) for threat in list(best_option.get("matched_threats", []) or []) if _render_threat_label(threat)]
            )
            breakdown = dict(best_option.get("score_breakdown", {}) or {})
            archetype_bonus = float(breakdown.get("archetype_bonus", 0.0) or 0.0)
            support_bonus = float(breakdown.get("support_bonus", 0.0) or 0.0)
            combo_bonus = float(breakdown.get("combo_bonus", 0.0) or 0.0)

            if primary_label and archetype_bonus > 0:
                reasons.append(f"它和当前【{primary_label}】是同向补强，拿完后主轴会更顺。")
            elif primary_label and support_bonus > 0:
                reasons.append(f"它虽然不一定是终端，但正好补到了【{primary_label}】现在缺的支撑件。")
            elif matched_roles:
                reasons.append(f"它补的是当前阶段最缺的{ '、'.join(matched_roles[:2]) }。")

            if result.get("triple_score_agreement"):
                reasons.append("主轴、端口、威胁三层都同时支持它，这次本地排序很硬。")
            elif matched_threats:
                reasons.append(f"从近期战损看，它最能缓解的是{ '、'.join(matched_threats[:2]) }。")

            if result.get("dual_score_agreement") and not result.get("triple_score_agreement"):
                reasons.append("主轴评分和端口评分都同时指向它，这个排序更稳。")
            elif matched_ports:
                reasons.append(f"端口补短板这边，它最直接补的是{ '、'.join(matched_ports[:2]) }。")

            if combo_bonus > 0.6:
                reasons.append("它和你现有牌组已经有明显联动，不是单看面板在强。")

        if current_plan:
            reasons.append(f"也符合当前计划：{current_plan}")
        elif goals:
            reasons.append(f"也贴合当前要务：{goals[0]}")

        if base_reason:
            reasons.append(base_reason)

        if result.get("skip_recommended"):
            reasons = [
                "这组三选都没真正补到当前主轴，强行拿牌只会让牌库变厚。"
            ]
            if goals:
                reasons.append(f"当前更重要的是先处理：{goals[0]}")

        deduped: list[str] = []
        seen = set()
        for reason in reasons:
            normalized = normalize_text(reason)
            if not reason or normalized in seen:
                continue
            seen.add(normalized)
            deduped.append(reason)
        return deduped[:max_items]

    def _pick_fast_path_confidence(result: dict) -> float:
        if not isinstance(result, dict):
            return 0.0

        try:
            confidence = float(result.get("confidence", 0.0) or 0.0)
        except Exception:
            confidence = 0.0

        try:
            top_gap = float(result.get("top_gap", 0.0) or 0.0)
        except Exception:
            top_gap = 0.0

        if result.get("skip_recommended"):
            if confidence >= 0.76 and top_gap >= 0.5:
                return 0.91
            if confidence >= 0.68 and top_gap >= 1.0:
                return 0.90
            return 0.0

        if confidence >= 0.92 and top_gap >= 1.2:
            return 0.95
        if confidence >= 0.86 and top_gap >= 0.8:
            return 0.92
        if confidence >= 0.76 and top_gap >= 1.5:
            return 0.90
        return 0.0

    def _to_float(value) -> float | None:
        try:
            return round(float(value), 2)
        except Exception:
            return None

    def _build_ranked_preview(items, *, label_key: str, score_key: str, limit: int = 3) -> list[dict]:
        preview: list[dict] = []
        for item in list(items or [])[:limit]:
            if not isinstance(item, dict):
                continue
            label = str(item.get(label_key, "")).strip()
            score = _to_float(item.get(score_key))
            if not label:
                continue
            entry = {"label": label}
            if isinstance(score, float):
                entry["score"] = score
            preview.append(entry)
        return preview

    PICK_FACTOR_LABELS = {
        "archetype_bonus": "主轴同向",
        "support_bonus": "补当前缺口",
        "role_bonus": "阶段角色匹配",
        "combo_bonus": "现有联动",
        "context_adjustment": "局面修正",
        "port_score": "端口补短",
        "threat_score": "威胁覆盖",
        "stage_bonus": "阶段适配",
        "tier_bonus": "单卡质量",
        "cost_penalty": "费用拖慢",
    }
    PICK_FACTOR_ORDER = [
        "archetype_bonus",
        "support_bonus",
        "role_bonus",
        "combo_bonus",
        "context_adjustment",
        "port_score",
        "threat_score",
        "stage_bonus",
        "tier_bonus",
        "cost_penalty",
    ]
    UPGRADE_FACTOR_LABELS = {
        "archetype_bonus": "主轴同向",
        "support_bonus": "补支撑件",
        "tier_bonus": "核心卡质量",
    }
    UPGRADE_FACTOR_ORDER = ["archetype_bonus", "support_bonus", "tier_bonus"]

    def _build_factor_preview(
        breakdown: dict | None,
        *,
        label_map: dict[str, str],
        ordered_keys: list[str],
        limit: int = 3,
        min_abs_value: float = 0.15,
    ) -> list[dict]:
        data = breakdown if isinstance(breakdown, dict) else {}
        preview: list[dict] = []
        for key in ordered_keys:
            value = _to_float(data.get(key))
            if value is None or abs(value) < min_abs_value:
                continue
            preview.append({"label": label_map.get(key, key), "value": value})
            if len(preview) >= limit:
                break
        return preview

    def _find_best_pick_option(result: dict) -> dict:
        if not isinstance(result, dict):
            return {}
        recommended = str(result.get("recommended", "")).strip()
        all_options = list(result.get("all_options", []) or [])
        for item in all_options:
            if isinstance(item, dict) and str(item.get("card", "")).strip() == recommended:
                return item
        if all_options and isinstance(all_options[0], dict):
            return all_options[0]
        return {}

    def _build_pick_debug_summary(result: dict) -> dict | None:
        if not isinstance(result, dict):
            return None

        best_option = _find_best_pick_option(result)
        summary = {
            "decision_kind": "card_pick",
            "recommended": str(result.get("recommended", "")).strip(),
            "final_score": _to_float(result.get("score")),
            "confidence": _to_float(result.get("confidence")),
            "top_gap": _to_float(result.get("top_gap")),
            "reason": str(result.get("reason", "")).strip(),
            "top_options": _build_ranked_preview(result.get("all_options", []), label_key="card", score_key="score"),
        }
        if result.get("skip_recommended"):
            summary["mode"] = "skip_recommended"

        score_axes: list[dict] = []
        score_summary = result.get("score_summary") if isinstance(result.get("score_summary"), dict) else {}
        for label, key in (("主轴Top", "build_top"), ("端口Top", "port_top"), ("威胁Top", "threat_top")):
            value = str(score_summary.get(key, "")).strip()
            if value:
                score_axes.append({"label": label, "value": value})
        if result.get("triple_score_agreement"):
            score_axes.append({"label": "三轴一致", "value": "是"})
        elif result.get("dual_score_agreement"):
            score_axes.append({"label": "双轴一致", "value": "是"})
        if score_axes:
            summary["score_axes"] = score_axes[:4]

        rerank_process = _build_factor_preview(
            best_option.get("score_breakdown", {}) if isinstance(best_option, dict) else {},
            label_map=PICK_FACTOR_LABELS,
            ordered_keys=PICK_FACTOR_ORDER,
        )
        if rerank_process:
            summary["rerank_process"] = rerank_process
        return summary

    def _build_remove_debug_summary(result: dict) -> dict | None:
        if not isinstance(result, dict):
            return None

        candidates = list(result.get("all_candidates", []) or [])
        best = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
        return {
            "decision_kind": "card_remove",
            "recommended": str(result.get("recommended", "")).strip(),
            "final_score": _to_float(best.get("priority")) if isinstance(best, dict) else None,
            "confidence": _to_float(result.get("confidence")),
            "top_gap": _to_float(result.get("top_gap")),
            "reason": str(best.get("reason", "")).strip() if isinstance(best, dict) else "",
            "top_options": _build_ranked_preview(candidates, label_key="card", score_key="priority"),
        }

    def _build_upgrade_debug_summary(result: dict) -> dict | None:
        if not isinstance(result, dict):
            return None

        candidates = list(result.get("all_candidates", []) or [])
        best = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
        summary = {
            "decision_kind": "card_upgrade",
            "recommended": str(result.get("recommended", "")).strip(),
            "final_score": _to_float(best.get("priority")) if isinstance(best, dict) else None,
            "confidence": _to_float(result.get("confidence")),
            "top_gap": _to_float(result.get("top_gap")),
            "reason": str(best.get("reason", "")).strip() if isinstance(best, dict) else "",
            "top_options": _build_ranked_preview(candidates, label_key="card", score_key="priority"),
        }
        rerank_process = _build_factor_preview(
            best.get("priority_breakdown", {}) if isinstance(best, dict) else {},
            label_map=UPGRADE_FACTOR_LABELS,
            ordered_keys=UPGRADE_FACTOR_ORDER,
            min_abs_value=0.25,
        )
        if rerank_process:
            summary["rerank_process"] = rerank_process
        return summary

    def _find_option_index_by_name(items, target_name: str) -> int | None:
        target = normalize_text(target_name)
        if not target:
            return None

        for key in ("name", "title", "label"):
            for item in items:
                if not isinstance(item, dict):
                    continue
                if normalize_text(item.get(key, "")) == target:
                    index = item.get("index")
                    return index if isinstance(index, int) else None

        for key in ("name", "title", "label", "description"):
            for item in items:
                if not isinstance(item, dict):
                    continue
                current = normalize_text(item.get(key, ""))
                if current and (target in current or current in target):
                    index = item.get("index")
                    return index if isinstance(index, int) else None

        return None

    def _resolve_visible_remove_choice(visible_cards, deck_names, remove_budget: int) -> tuple[str, int | None, dict]:
        result = analyze_card_remove(deck_names, remove_budget)
        if "error" in result:
            return "", None, result

        recommended = str(result.get("recommended", "")).strip()
        option_index = _find_option_index_by_name(visible_cards, recommended)
        if isinstance(option_index, int):
            return recommended, option_index, result

        visible_only_result = analyze_card_remove(visible_cards, remove_budget)
        visible_only_recommended = str(visible_only_result.get("recommended", "")).strip()
        visible_only_index = _find_option_index_by_name(visible_cards, visible_only_recommended)
        if isinstance(visible_only_index, int):
            return visible_only_recommended, visible_only_index, visible_only_result

        for card in visible_cards:
            if not isinstance(card, dict):
                continue
            fallback_index = card.get("index")
            if isinstance(fallback_index, int):
                fallback_name = str(card.get("name", card.get("label", "可见卡牌"))).strip() or "可见卡牌"
                fallback_result = {
                    "recommended": fallback_name,
                    "confidence": 0.0,
                    "top_gap": None,
                    "all_candidates": [
                        {
                            "card": fallback_name,
                            "priority": 0.0,
                            "reason": "原本推荐的删牌目标已经不在当前可见候选里，先取当前剩余可选牌里的第一张，避免多删牌流程卡住。",
                        }
                    ],
                }
                return fallback_name, fallback_index, fallback_result
        return "", None, result

    def _get_visible_pick_items(state: dict, screen: str) -> list:
        if screen == "REWARD":
            reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
            items = reward.get("card_options", [])
            return items if isinstance(items, list) else []

        if screen == "CARD_SELECTION":
            selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
            items = selection.get("cards", [])
            return items if isinstance(items, list) else []

        return []

    def _event_option_text(option: dict) -> str:
        if not isinstance(option, dict):
            return ""

        parts = [str(option.get(key, "")).strip() for key in ("title", "description", "label", "name", "option_id")]
        metadata = option.get("metadata", {})
        if isinstance(metadata, dict):
            parts.extend(str(metadata.get(key, "")).strip() for key in ("title", "description", "label", "name"))
        return " ".join(part for part in parts if part)

    def _extract_event_tags(text: str) -> set[str]:
        tags = set()
        mapping = {
            "remove": ("移除", "删除", "remove", "purge"),
            "transform": ("变化", "变形", "transform"),
            "upgrade": ("升级", "smith", "upgrade"),
            "relic": ("遗物", "relic"),
            "max_hp": ("最大生命", "max hp", "maxhp"),
            "heal": ("恢复", "治疗", "heal"),
            "gold": ("金币", "gold"),
            "potion": ("药水", "potion"),
            "card_reward": ("卡牌奖励", "卡牌包", "卡包", "card reward", "card pack", "pack"),
            "curse": ("诅咒", "curse"),
            "lose_hp": ("失去生命", "lose hp", "damage"),
            "lose_gold": ("失去所有金币", "lose all gold", "lose gold"),
            "leave": ("离开", "跳过", "拒绝", "leave", "skip"),
            "strike": ("打击", "strike"),
            "defend": ("防御", "defend"),
            "random": ("随机", "random"),
        }
        for tag, keywords in mapping.items():
            if _contains_any(text, keywords):
                tags.add(tag)
        return tags

    def _match_event_option_from_rule(options, best_text: str):
        best_tags = _extract_event_tags(best_text)
        normalized_best = normalize_text(best_text)

        for option in options:
            if not isinstance(option, dict) or option.get("is_locked"):
                continue
            merged = _event_option_text(option)
            option_tags = _extract_event_tags(merged)
            if best_tags and option_tags and best_tags == option_tags:
                return option
            if normalized_best and normalized_best in normalize_text(merged):
                return option

        return None

    def _score_event_option(option: dict, player_state: dict, strategy_info: dict | None = None) -> dict:
        if option.get("is_locked"):
            return {"score": -999.0, "reasons": ["该选项当前不可用。"]}

        merged = _event_option_text(option)
        tags = _extract_event_tags(merged)
        hp = player_state.get("hp", 50)
        max_hp = max(1, player_state.get("max_hp", 80))
        hp_ratio = hp / max_hp
        floor = player_state.get("floor", 1)
        gold = player_state.get("gold", 0)
        build_direction = ""
        priority_order: list[str] = []
        goals: list[str] = []
        if isinstance(strategy_info, dict):
            build_direction = str(strategy_info.get("build_direction", "")).strip()
            priority_order = [str(item).strip() for item in list(strategy_info.get("priority_order", []) or []) if str(item).strip()]
            goals = [str(item).strip() for item in list(strategy_info.get("goals", []) or []) if str(item).strip()]
        score = 0.0
        reasons: list[str] = []

        def add(points: float, reason: str):
            nonlocal score
            score += points
            if reason:
                reasons.append(reason)

        if "remove" in tags:
            add(9.0, "直接精简牌库，前期收益很高。")
            if build_direction:
                add(0.6, f"当前【{build_direction}】本来就很吃牌库精简。")
        if "transform" in tags:
            add(8.0, "把基础牌变成更有用的牌，通常很赚。")
            if build_direction:
                add(0.5, f"这能更快把【{build_direction}】里不想要的低质量牌换掉。")
        if "upgrade" in tags:
            add(6.8 if floor <= 12 else 5.2, "稳定提升强牌质量，前中期都不错。")
            if build_direction:
                add(0.5, f"当前【{build_direction}】也很看重关键升级位。")
            if floor <= 5:
                add(-1.0, "开局纯升级事件默认要降权，除非它明显强于删牌、变牌或遗物收益。")
        if "relic" in tags:
            add(7.2, "遗物属于长期收益，整体价值高。")
            if build_direction:
                add(0.3, f"只要路线没有崩，遗物通常都能被【{build_direction}】长期兑现。")
        if "max_hp" in tags:
            add(6.2 if hp_ratio < 0.55 else 4.2, "补最大生命在状态偏低时更稳。")
        if "heal" in tags:
            add(6.0 if hp_ratio < 0.45 else 2.5, "当前血量偏低时，回血能明显提高容错。")
        if "gold" in tags:
            add(3.2, "金币可以转化成后续商店收益。")
            if "商店" in priority_order[:3]:
                add(0.3, "当前路线并不排斥商店，所以金币的后续价值不低。")
        if "card_reward" in tags:
            add(2.6, "额外卡牌有收益，但不如直接精简牌库稳定。")
        if "potion" in tags:
            add(1.4, "药水是即时收益，但长期价值有限。")
        if "leave" in tags:
            add(2.2 if hp_ratio < 0.3 else 0.8, "保守离开能避免高风险亏损。")
            if goals:
                add(0.2, f"如果这个事件不补当前要务，保守离开也不算亏：{goals[0]}")

        if "lose_hp" in tags:
            add(-5.0 if hp_ratio < 0.45 else -2.5, "会直接损失生命，当前不够舒服。")
        if "lose_gold" in tags:
            if floor <= 1 and gold <= 99:
                add(-0.8, "这是开局金币，损失没有掉血那么痛，但还是会压缩后续商店弹性。")
            else:
                add(-1.8, "直接清空金币会让后续商店弹性变差，要用更强的长期收益才值得换。")
        if "max_hp" in tags and _contains_any(merged, ("失去", "lose")):
            add(-4.0, "损失最大生命会压低后续容错。")
        if "curse" in tags:
            add(-6.0, "诅咒会污染牌组，不值得轻易承受。")
        if "strike" in tags and "card_reward" in tags:
            add(-1.6, "额外塞基础打击会拖慢牌组。")
        if "defend" in tags and "card_reward" in tags:
            add(-1.2, "额外基础防御的质量通常不高。")
        if "random" in tags:
            add(-0.8, "随机性偏高，稳定性一般。")

        return {"score": score, "reasons": reasons}

    def _build_fast_hint(state: dict) -> str:
        screen = str(state.get("screen", "UNKNOWN"))
        player_state = get_player_rule_state(state)

        if screen == "EVENT":
            live_decision = _build_event_fast_decision(state)
            if isinstance(live_decision, dict):
                label = clip_text(live_decision.get("label", "unknown"), 40)
                reasons = [
                    clip_text(item, 80)
                    for item in list(live_decision.get("reasons", []) or [])
                    if str(item).strip()
                ]
                reason = reasons[0] if reasons else "it is the strongest visible option."
                return f"Fast expert note: choose {label} because {reason}"

            event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
            event_name = str(event.get("title", "")).strip()
            if not event_name:
                return ""
            result = get_event_priority(event_name, player_state)
            best = result.get("recommended") if isinstance(result, dict) else None
            if not best or best.get("text") == "未知选项":
                return ""
            reason = clip_text(best.get("reason", ""), 80)
            return (
                "Fast expert note: "
                f"{best.get('text', 'unknown')} is the strongest local-rule option "
                f"({best.get('priority', '?')}/10) because {reason}"
            )

        if screen == "REWARD":
            visible_cards = _get_visible_pick_items(state, "REWARD")
            if not visible_cards:
                return ""
            result = _analyze_pick_with_player_state(state, visible_cards)
            if "error" in result:
                return ""
            teaching_reasons = _build_pick_teaching_reasons(result, max_items=2)
            reason = clip_text(" ".join(teaching_reasons) or str(result.get("reason", "")).strip(), 120)
            return f"Fast expert note: prefer {result.get('recommended', 'unknown')} because {reason}"

        if screen == "CARD_SELECTION":
            visible_cards = _get_visible_pick_items(state, "CARD_SELECTION")
            if not visible_cards:
                return ""
            if _is_discard_selection(state):
                recommended, _option_index, result = _resolve_visible_discard_choice(state, visible_cards)
                candidates = result.get("all_candidates", [])
                reason = ""
                if candidates and isinstance(candidates[0], dict):
                    reason = clip_text(candidates[0].get("reason", ""), 80)
                return f"Fast expert note: discard {recommended or 'unknown'} because {reason}"
            if _is_remove_selection(state):
                result = analyze_card_remove(get_deck_names(state), get_rule_remove_budget(state))
                if "error" in result:
                    return ""
                candidates = result.get("all_candidates", [])
                reason = ""
                if candidates and isinstance(candidates[0], dict):
                    reason = clip_text(candidates[0].get("reason", ""), 80)
                return f"Fast expert note: remove {result.get('recommended', 'unknown')} because {reason}"

            result = _analyze_pick_with_player_state(state, visible_cards)
            if "error" in result:
                return ""
            teaching_reasons = _build_pick_teaching_reasons(result, max_items=2)
            reason = clip_text(" ".join(teaching_reasons) or str(result.get("reason", "")).strip(), 120)
            return f"Fast expert note: prefer {result.get('recommended', 'unknown')} because {reason}"

        return ""

    def _build_reward_fast_decision(state: dict) -> dict | None:
        reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
        card_options = reward.get("card_options", []) if isinstance(reward.get("card_options"), list) else []
        if not card_options:
            return None

        result = _analyze_pick_with_player_state(state, card_options)
        if "error" in result:
            return None

        available_actions = set(get_available_action_names(state))
        recommended = str(result.get("recommended", "")).strip()
        score = float(result.get("score", 0) or 0)
        all_scores = result.get("all_scores", []) if isinstance(result.get("all_scores"), list) else []
        second_score = 0.0
        if len(all_scores) > 1 and isinstance(all_scores[1], dict):
            second_score = float(all_scores[1].get("score", 0) or 0)

        if is_low_info_card_pick(result, extract_card_names(card_options)):
            return None
        fast_confidence = _pick_fast_path_confidence(result)

        if recommended in {"跳过", "skip"} and "skip_reward_cards" in available_actions:
            if fast_confidence < 0.9:
                return None
            teaching_reasons = _build_pick_teaching_reasons(result, max_items=2)
            return {
                "type": "reward_skip",
                "label": "跳过这组三选一",
                "action_name": "skip_reward_cards",
                "option_index": None,
                "confidence": fast_confidence,
                "source": "local_card_rules",
                "reasons": [clip_text(item, 64) for item in teaching_reasons[:2]],
                "debug_summary": _build_pick_debug_summary(result),
            }

        option_index = _find_option_index_by_name(card_options, recommended)
        if option_index is None:
            return None

        if fast_confidence < 0.9:
            return None
        return {
            "type": "reward_card",
            "label": recommended,
            "action_name": "choose_reward_card",
            "option_index": option_index,
            "confidence": fast_confidence,
            "source": "local_card_rules",
            "reasons": [
                clip_text(item, 64) for item in _build_pick_teaching_reasons(result, max_items=2)
            ] or [
                clip_text(result.get("reason", ""), 60),
                f"当前推荐分 {score:.1f}，明显高于其他选项。" if score - second_score >= 1.2 else "它和当前牌组的契合度最好。",
            ],
            "debug_summary": _build_pick_debug_summary(result),
        }

    def _build_selection_fast_decision(state: dict) -> dict | None:
        selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
        visible_cards = selection.get("cards", []) if isinstance(selection.get("cards"), list) else []
        if not visible_cards or "select_deck_card" not in set(get_available_action_names(state)):
            return None

        deck_names = get_deck_names(state)
        floor = get_player_rule_state(state).get("floor", 1)
        remove_budget = get_rule_remove_budget(state)

        if _is_remove_selection(state) or _is_transform_selection(state):
            recommended, option_index, result = _resolve_visible_remove_choice(
                visible_cards,
                deck_names,
                remove_budget,
            )
            if "error" in result or not recommended:
                return None
            if option_index is None:
                return None
            candidates = result.get("all_candidates", [])
            top_reason = candidates[0].get("reason", "") if candidates and isinstance(candidates[0], dict) else ""
            action_type = "transform_card" if _is_transform_selection(state) else "remove_card"
            label_prefix = "变换" if _is_transform_selection(state) else "移除"
            return {
                "type": action_type,
                "label": f"{label_prefix} {recommended}",
                "action_name": "select_deck_card",
                "option_index": option_index,
                "confidence": 0.93,
                "source": "local_deck_rules",
                "reasons": [
                    clip_text(top_reason, 60),
                    "优先处理基础低质量牌，能直接提升后续抽牌质量。",
                ],
                "debug_summary": _build_remove_debug_summary(result),
            }

        if _is_discard_selection(state):
            recommended, option_index, result = _resolve_visible_discard_choice(state, visible_cards)
            if not recommended or option_index is None:
                return None
            candidates = result.get("all_candidates", [])
            top_reason = candidates[0].get("reason", "") if candidates and isinstance(candidates[0], dict) else ""
            confidence = float(result.get("confidence", 0.8) or 0.8)
            return {
                "type": "discard_card",
                "label": f"弃掉 {recommended}",
                "action_name": "select_deck_card",
                "option_index": option_index,
                "confidence": confidence,
                "source": "local_combat_discard_rules",
                "reasons": [
                    clip_text(top_reason, 64),
                    "这是战斗内弃牌选择，先丢当前回合边际价值最低的牌更稳。",
                ],
                "debug_summary": {
                    "decision_kind": "combat_discard",
                    "recommended": recommended,
                    "confidence": result.get("confidence"),
                    "top_gap": result.get("top_gap"),
                    "top_options": [
                        {
                            "label": str(item.get("card", "")).strip(),
                            "score": item.get("priority"),
                        }
                        for item in candidates[:3]
                        if isinstance(item, dict)
                    ],
                },
            }

        if _is_upgrade_selection(state):
            result = analyze_card_upgrade(deck_names, extract_card_names(visible_cards))
            recommended = result.get("recommended") if isinstance(result, dict) else None
            if not recommended:
                return None
            option_index = _find_option_index_by_name(visible_cards, recommended)
            if option_index is None:
                return None
            candidates = result.get("all_candidates", [])
            top_reason = candidates[0].get("reason", "") if candidates and isinstance(candidates[0], dict) else ""
            return {
                "type": "upgrade_card",
                "label": f"升级 {recommended}",
                "action_name": "select_deck_card",
                "option_index": option_index,
                "confidence": 0.9,
                "source": "local_upgrade_rules",
                "reasons": [
                    clip_text(top_reason, 60),
                    "升级核心牌的即时收益通常最稳定。",
                ],
                "debug_summary": _build_upgrade_debug_summary(result),
            }

        player_state = get_player_rule_state(state)
        result = analyze_card_pick(
            visible_cards,
            deck_names,
            floor,
            hp=player_state.get("hp", 80),
            max_hp=player_state.get("max_hp", 80),
            gold=player_state.get("gold", 99),
        )
        if "error" in result:
            return None
        if is_low_info_card_pick(result, extract_card_names(visible_cards)):
            return None
        fast_confidence = _pick_fast_path_confidence(result)
        if fast_confidence < 0.9:
            return None
        recommended = result.get("recommended")
        option_index = _find_option_index_by_name(visible_cards, recommended)
        if option_index is None:
            return None
        return {
            "type": "pick_card",
            "label": recommended,
            "action_name": "select_deck_card",
            "option_index": option_index,
            "confidence": fast_confidence,
            "source": "local_card_rules",
            "reasons": [
                clip_text(item, 64) for item in _build_pick_teaching_reasons(result, max_items=2)
            ] or [
                clip_text(result.get("reason", ""), 60),
                "它和当前牌组阶段最匹配。",
            ],
            "debug_summary": _build_pick_debug_summary(result),
        }

    def _build_event_fast_decision(state: dict) -> dict | None:
        event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
        options = event.get("options", []) if isinstance(event.get("options"), list) else []
        if not options or "choose_event_option" not in set(get_available_action_names(state)):
            return None

        player_state = get_player_rule_state(state)
        strategy_info = get_route_strategy(player_state)
        event_name = str(event.get("title", "")).strip()
        result = get_event_priority(event_name, player_state) if event_name else {}
        best = result.get("recommended") if isinstance(result, dict) else None
        if best and best.get("text") != "未知选项":
            matched = _match_event_option_from_rule(options, str(best.get("text", "")))
            if matched:
                option_index = matched.get("index")
                if isinstance(option_index, int):
                    label = clip_text(matched.get("title", matched.get("description", f"选项 {option_index}")), 36)
                    return {
                        "type": "event_choice",
                        "label": label,
                        "action_name": "choose_event_option",
                        "option_index": option_index,
                        "confidence": 0.96,
                        "source": "event_priority_table",
                        "reasons": [
                            clip_text(best.get("reason", ""), 60),
                            "这和当前事件知识库的高优先级结论一致。",
                        ],
                    }

        ranked_options = []
        for option in options:
            if not isinstance(option, dict) or option.get("is_locked"):
                continue
            ranked_options.append((option, _score_event_option(option, player_state, strategy_info)))

        if not ranked_options:
            return None

        ranked_options.sort(key=lambda item: item[1].get("score", -999.0), reverse=True)
        best_option, best_scored = ranked_options[0]
        second_score = ranked_options[1][1].get("score", -999.0) if len(ranked_options) > 1 else -999.0
        best_score = best_scored.get("score", -999.0)
        if best_score < 1.5 or best_score - second_score < 0.8:
            return None

        option_index = best_option.get("index")
        if not isinstance(option_index, int):
            return None

        label = clip_text(best_option.get("title", best_option.get("description", f"选项 {option_index}")), 36)
        confidence = 0.9 if best_score - second_score >= 1.8 else 0.8
        return {
            "type": "event_choice",
            "label": label,
            "action_name": "choose_event_option",
            "option_index": option_index,
            "confidence": confidence,
            "source": "visible_event_heuristic",
            "reasons": best_scored.get("reasons", [])[:2],
        }

    return {
        "_selection_prompt": _selection_prompt,
        "_build_fast_hint": _build_fast_hint,
        "_is_remove_selection": _is_remove_selection,
        "_is_upgrade_selection": _is_upgrade_selection,
        "_is_transform_selection": _is_transform_selection,
        "_is_discard_selection": _is_discard_selection,
        "_contains_any": _contains_any,
        "_find_option_index_by_name": _find_option_index_by_name,
        "_match_event_option_from_rule": _match_event_option_from_rule,
        "_score_event_option": _score_event_option,
        "_build_reward_fast_decision": _build_reward_fast_decision,
        "_build_selection_fast_decision": _build_selection_fast_decision,
        "_build_event_fast_decision": _build_event_fast_decision,
    }
