from __future__ import annotations

import math
import re


def build_combat_decision_exports(env: dict) -> dict[str, object]:
    normalize_text = env["_normalize_text"]
    clip_text = env["_clip_text"]
    get_available_action_names = env["_get_available_action_names"]
    get_combat_action_preview = env["get_combat_action_preview"]
    get_combat_explanation_summary = env["get_combat_explanation_summary"]
    get_combat_turn_plan = env["get_combat_turn_plan"]
    choose_combat_rl_step = env.get("choose_combat_rl_step")

    def _living_enemies(state: dict) -> list[dict]:
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
        return [
            enemy
            for enemy in enemies
            if isinstance(enemy, dict) and enemy.get("is_alive", True) and enemy.get("is_hittable", True)
        ]

    def _playable_cards(state: dict) -> list[dict]:
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
        return [card for card in hand if isinstance(card, dict) and card.get("playable", False)]

    def _incoming_damage(state: dict) -> int:
        total = 0
        for enemy in _living_enemies(state):
            intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
            for intent in intents:
                if not isinstance(intent, dict):
                    continue
                damage = intent.get("total_damage")
                if isinstance(damage, int):
                    total += damage
        return total

    def _player_energy(state: dict):
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        return player.get("energy", "?")

    def _player_block(state: dict) -> int:
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        value = player.get("block", 0)
        return value if isinstance(value, int) else 0

    def _player_hp_tuple(state: dict) -> tuple[int | None, int | None]:
        run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
        current_hp = run.get("current_hp")
        max_hp = run.get("max_hp")
        return (
            current_hp if isinstance(current_hp, int) else None,
            max_hp if isinstance(max_hp, int) else None,
        )

    def _visible_attacker_count(state: dict) -> int:
        total = 0
        for enemy in _living_enemies(state):
            intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
            if any(isinstance(intent, dict) and isinstance(intent.get("total_damage"), int) and intent.get("total_damage") > 0 for intent in intents):
                total += 1
        return total

    def _enemy_front_line(state: dict) -> str:
        enemies = _living_enemies(state)
        if not enemies:
            return ""

        if len(enemies) == 1:
            enemy = enemies[0]
            name = clip_text(enemy.get("name", "敌人"), 16)
            hp = enemy.get("current_hp", "?")
            return f"当前场上：{name}，剩余血量 {hp}。"

        attacker_count = _visible_attacker_count(state)
        pieces = []
        for enemy in enemies[:3]:
            name = clip_text(enemy.get("name", "敌人"), 12)
            hp = enemy.get("current_hp", "?")
            pieces.append(f"{name}{hp}血")
        summary = "，".join(pieces)
        extra = "；这是多目标回合" if len(enemies) > 1 else ""
        if attacker_count > 0:
            extra += f"，其中 {attacker_count} 个敌人本回合有可见伤害"
        return f"当前场上：{summary}{extra}。"

    def _enemy_intent_damage(enemy: dict) -> int:
        intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
        total = 0
        for intent in intents:
            if not isinstance(intent, dict):
                continue
            damage = intent.get("total_damage")
            if isinstance(damage, int) and damage > 0:
                total += damage
        return total

    def _enemy_intent_type(enemy: dict) -> str:
        intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
        for intent in intents:
            if not isinstance(intent, dict):
                continue
            value = str(intent.get("intent_type", "")).strip().upper()
            if value:
                return value
        return ""

    def _normalized_enemy_names(state: dict) -> list[str]:
        names: list[str] = []
        for enemy in _living_enemies(state):
            normalized = normalize_text(enemy.get("name", ""))
            if normalized:
                names.append(normalized)
        return names

    def _enemy_has_skill_tax(state: dict) -> bool:
        names = _normalized_enemy_names(state)
        tokens = {
            normalize_text("Gremlin Nob"),
            normalize_text("Nob"),
            normalize_text("地精大块头"),
        }
        return any(name in tokens or any(token and token in name for token in tokens) for name in names)

    def _enemy_has_card_count_tax(state: dict) -> bool:
        names = _normalized_enemy_names(state)
        tokens = {
            normalize_text("Time Eater"),
            normalize_text("时间吞噬者"),
        }
        return any(name in tokens or any(token and token in name for token in tokens) for name in names)

    def _target_candidates_for_card(card: dict, state: dict) -> list[dict]:
        if not card.get("requires_target"):
            return []

        enemies = _living_enemies(state)
        target_lookup = {
            enemy.get("index"): enemy
            for enemy in enemies
            if isinstance(enemy.get("index"), int)
        }

        valid_targets = card.get("valid_target_indices", [])
        if isinstance(valid_targets, list) and valid_targets:
            matched = [target_lookup.get(item) for item in valid_targets if item in target_lookup]
            return [enemy for enemy in matched if enemy]

        if len(enemies) == 1:
            return enemies[:1]
        return []

    def _is_defensive_card_name(card_name) -> bool:
        normalized = normalize_text(card_name)
        keywords = (
            normalize_text("防御"),
            normalize_text("格挡"),
            "defend",
            "block",
        )
        return any(keyword and keyword in normalized for keyword in keywords)

    def _is_basic_attack_card_name(card_name) -> bool:
        normalized = normalize_text(card_name)
        keywords = (
            normalize_text("打击"),
            "strike",
        )
        return any(keyword and keyword in normalized for keyword in keywords)

    def _card_visible_text(card: dict) -> str:
        parts = [
            str(card.get("name", "")).strip(),
            str(card.get("description", "")).strip(),
            str(card.get("card_type", "")).strip(),
        ]
        keywords = card.get("keywords", [])
        if isinstance(keywords, list):
            parts.extend(str(item).strip() for item in keywords if str(item).strip())
        return " ".join(part for part in parts if part)

    def _has_visible_risk_marker(card: dict) -> bool:
        normalized = normalize_text(_card_visible_text(card))
        if not normalized:
            return False

        # Demo 阶段先保守处理明显副作用牌，避免本地快判把“可打出”误当成“适合现在打”。
        risk_markers = (
            normalize_text("消耗"),
            normalize_text("弃牌"),
            normalize_text("失去生命"),
            normalize_text("扣血"),
            normalize_text("随机"),
            "exhaust",
            "discard",
            "losehp",
            "selfdamage",
            "random",
            # 当前已知误导案例，先显式拉黑。
            normalize_text("痛击"),
            normalize_text("痛殴"),
        )
        return any(marker and marker in normalized for marker in risk_markers)

    def _extract_visible_attack_damage(card: dict) -> int | None:
        text = _card_visible_text(card)
        if not text:
            return None

        english_match = re.search(r"deal\s+(\d+)\s+damage", text, flags=re.IGNORECASE)
        chinese_match = re.search(r"造成\s*(\d+)\s*点伤害", text)
        match = english_match or chinese_match
        if not match:
            return None

        try:
            damage = int(match.group(1))
        except Exception:
            return None

        lowered = text.lower()
        if re.search(r"\btwice\b", lowered) or re.search(r"2\s+times", lowered) or "两次" in text:
            damage *= 2
        elif re.search(r"three\s+times", lowered) or re.search(r"3\s+times", lowered) or "三次" in text:
            damage *= 3
        return damage if damage > 0 else None

    def _extract_visible_block_amount(card: dict) -> int | None:
        text = _card_visible_text(card)
        if not text:
            return None

        english_match = re.search(r"gain\s+(\d+)\s+block", text, flags=re.IGNORECASE)
        chinese_match = re.search(r"获得\s*(\d+)\s*点格挡", text)
        match = english_match or chinese_match
        if not match:
            return None

        try:
            amount = int(match.group(1))
        except Exception:
            return None
        return amount if amount > 0 else None

    def _is_aoe_attack_card(card: dict) -> bool:
        text = _card_visible_text(card).lower()
        if not text:
            return False
        return "all enemies" in text or "所有敌人" in text or "全体敌人" in text

    def _is_attack_card(card: dict) -> bool:
        card_type = normalize_text(card.get("card_type", ""))
        return card_type in {"attack", normalize_text("攻击")}

    def _is_skill_card(card: dict) -> bool:
        card_type = normalize_text(card.get("card_type", ""))
        return card_type in {"skill", normalize_text("技能")}

    def _is_power_card(card: dict) -> bool:
        card_type = normalize_text(card.get("card_type", ""))
        return card_type in {"power", normalize_text("能力")}

    def _has_visible_block_value(card: dict) -> bool:
        normalized = normalize_text(_card_visible_text(card))
        markers = (
            normalize_text("获得格挡"),
            normalize_text("格挡"),
            "gainblock",
            "block",
        )
        return any(marker and marker in normalized for marker in markers)

    def _is_safe_attack_card(card: dict) -> bool:
        if _has_visible_risk_marker(card):
            return False
        if _is_basic_attack_card_name(card.get("name", "")):
            return True
        return _is_attack_card(card)

    def _is_safe_defense_card(card: dict) -> bool:
        if _has_visible_risk_marker(card):
            return False
        if _is_defensive_card_name(card.get("name", "")):
            return True
        return _is_skill_card(card) and _has_visible_block_value(card)

    def _is_blocking_attack_card(card: dict) -> bool:
        return _is_safe_attack_card(card) and _extract_visible_block_amount(card) is not None

    def _is_local_safe_card(card: dict) -> bool:
        if _is_safe_defense_card(card):
            return True
        if _is_safe_attack_card(card):
            return True
        if isinstance(card.get("energy_cost"), int) and card.get("energy_cost") == 0:
            return True
        return False

    def _classify_playable_cards(playable_cards: list[dict]) -> dict[str, list[dict]]:
        safe_cards: list[dict] = []
        defensive_cards: list[dict] = []
        attack_cards: list[dict] = []
        blocking_attack_cards: list[dict] = []
        zero_cost_cards: list[dict] = []
        risk_marked_cards: list[dict] = []
        unclassified_cards: list[dict] = []

        for card in playable_cards:
            if _has_visible_risk_marker(card):
                risk_marked_cards.append(card)
                continue

            is_defensive = _is_safe_defense_card(card)
            is_attack = _is_safe_attack_card(card)
            is_zero_cost = isinstance(card.get("energy_cost"), int) and card.get("energy_cost") == 0

            if is_defensive or is_attack or is_zero_cost:
                safe_cards.append(card)
                if is_defensive:
                    defensive_cards.append(card)
                if is_attack:
                    attack_cards.append(card)
                    if _is_blocking_attack_card(card):
                        blocking_attack_cards.append(card)
                if is_zero_cost:
                    zero_cost_cards.append(card)
                continue

            unclassified_cards.append(card)

        return {
            "safe_cards": safe_cards,
            "defensive_cards": defensive_cards,
            "attack_cards": attack_cards,
            "blocking_attack_cards": blocking_attack_cards,
            "zero_cost_cards": zero_cost_cards,
            "risk_marked_cards": risk_marked_cards,
            "unclassified_cards": unclassified_cards,
        }

    def _combat_posture(state: dict, playable_cards: list[dict]) -> dict[str, str]:
        incoming = _incoming_damage(state)
        block = _player_block(state)
        hp_now, hp_max = _player_hp_tuple(state)
        unblocked = max(0, incoming - block)
        enemy_count = len(_living_enemies(state))
        classified = _classify_playable_cards(playable_cards)
        has_visible_defense = bool(classified["defensive_cards"])

        hp_ratio = 1.0
        if isinstance(hp_now, int) and isinstance(hp_max, int) and hp_max > 0:
            hp_ratio = hp_now / hp_max

        if incoming <= 0:
            headline = "局面判断：当前是可见的输出窗口。敌方本回合没有可见伤害。"
            teaching = "教学重点：这种回合更适合先拿稳定输出或铺垫，不必为了赶节奏硬交高风险牌。"
            tag = "output_window"
        elif isinstance(hp_now, int) and unblocked >= hp_now:
            headline = (
                f"局面判断：保命线告急。敌方可见伤害 {incoming}，当前格挡 {block}，"
                f"如果不补防线会直吃 {unblocked}，已经接近或超过当前血量 {hp_now}。"
            )
            teaching = "教学重点：这类回合先保证能活过这一轮，不要默认下一抽一定能救回来。"
            tag = "survival_critical"
        elif unblocked > 0 and (unblocked >= 10 or hp_ratio <= 0.45):
            headline = (
                f"局面判断：当前是高压回合。敌方可见伤害 {incoming}，当前格挡 {block}，"
                f"还有 {unblocked} 点缺口。"
            )
            teaching = (
                "教学重点：这手优先补直伤缺口。"
                if has_visible_defense
                else "教学重点：当前伤害压力已经很实，但手里没有本地能安全确认的稳定防牌。"
            )
            tag = "high_pressure"
        elif unblocked > 0:
            headline = (
                f"局面判断：当前有伤害压力。敌方可见伤害 {incoming}，当前格挡 {block}，"
                f"还差 {unblocked} 点。"
            )
            teaching = (
                "教学重点：如果手里有稳定防牌，先把最危险的缺口补上。"
                if has_visible_defense
                else "教学重点：这类回合需要平衡防线和输出，本地只敢先给最稳的一步。"
            )
            tag = "pressure"
        else:
            headline = (
                f"局面判断：当前伤害压力可控。敌方可见伤害 {incoming}，现有格挡 {block} 已经覆盖。"
            )
            teaching = "教学重点：可控回合里优先打不会引入额外副作用的稳牌。"
            tag = "stable"

        finish_window = _visible_finish_window_line(playable_cards, state)
        if finish_window:
            if incoming > block:
                teaching = "教学重点：虽然当前有伤害压力，但这手存在可见收头，直接结束战斗或收掉关键目标更值。"
            else:
                teaching = "教学重点：这是明确的收头窗口，优先把战斗或关键目标直接收掉。"

        greed_window = _visible_greed_window_line(playable_cards, state)
        if greed_window and not finish_window:
            teaching = "教学重点：当前伤害缺口不大，而且这手能把对面压进下回合的稳定收头线，可以接受先贪输出。"

        if enemy_count > 1:
            teaching += " 这又是多目标回合，目标优先级往往要结合整回合资源分配。"

        if finish_window:
            teaching += " " + finish_window
        elif greed_window:
            teaching += " " + greed_window

        return {"headline": headline, "teaching": teaching, "tag": tag}

    def _uncertain_reason_lines(playable_cards: list[dict], state: dict) -> list[str]:
        classified = _classify_playable_cards(playable_cards)
        notes: list[str] = []

        risk_names = [
            clip_text(card.get("name", "未知牌"), 12)
            for card in classified["risk_marked_cards"][:3]
        ]
        if risk_names:
            notes.append("这些牌带有可见副作用或风险标记：" + "、".join(risk_names) + "。")

        unclassified_names = [
            clip_text(card.get("name", "未知牌"), 12)
            for card in classified["unclassified_cards"][:3]
        ]
        if unclassified_names:
            notes.append("这些牌需要结合整回合才能安全判断：" + "、".join(unclassified_names) + "。")

        incoming = _incoming_damage(state)
        block = _player_block(state)
        if incoming > block and not classified["defensive_cards"]:
            notes.append("当前有直伤缺口，但手里没有本地白名单内的稳定防牌。")

        enemies = _living_enemies(state)
        if len(enemies) > 1:
            notes.append("当前是多目标回合，目标优先级和资源分配不适合由本地单步快判硬定。")

        return notes[:3]

    def _attack_target_damage(card: dict, target: dict | None) -> int | None:
        damage = _extract_visible_attack_damage(card)
        if damage is None:
            return None
        if not isinstance(target, dict):
            return damage
        return damage

    def _attack_total_damage(card: dict, state: dict, target: dict | None) -> int | None:
        damage = _attack_target_damage(card, target)
        if damage is None:
            return None
        if _is_aoe_attack_card(card):
            return damage * max(1, len(_living_enemies(state)))
        return damage

    def _find_visible_finisher(playable_cards: list[dict], state: dict) -> dict | None:
        enemies = _living_enemies(state)
        if not enemies:
            return None

        finishers: list[dict] = []
        for card in playable_cards:
            if not _is_safe_attack_card(card):
                continue

            damage = _extract_visible_attack_damage(card)
            if damage is None:
                continue

            energy_cost = card.get("energy_cost", 99)
            energy_score = -energy_cost if isinstance(energy_cost, int) else -99

            if _is_aoe_attack_card(card):
                if all(isinstance(enemy.get("current_hp"), int) and damage >= enemy.get("current_hp") for enemy in enemies):
                    finishers.append(
                        {
                            "card": card,
                            "target": None,
                            "kills_all": True,
                            "damage": damage,
                            "score": (3, damage, energy_score),
                        }
                    )
                continue

            for target in _target_candidates_for_card(card, state):
                hp = target.get("current_hp")
                if isinstance(hp, int) and damage >= hp:
                    threat = _enemy_intent_damage(target)
                    finishers.append(
                        {
                            "card": card,
                            "target": target,
                            "kills_all": len(enemies) == 1,
                            "damage": damage,
                            "score": (2 if len(enemies) == 1 else 1, threat, damage - hp, energy_score),
                        }
                    )

        if not finishers:
            return None
        return sorted(finishers, key=lambda item: item["score"], reverse=True)[0]

    def _find_visible_near_finisher(playable_cards: list[dict], state: dict) -> dict | None:
        enemies = _living_enemies(state)
        if not enemies:
            return None

        candidates: list[dict] = []
        for card in playable_cards:
            if not _is_safe_attack_card(card):
                continue

            damage = _extract_visible_attack_damage(card)
            if damage is None:
                continue

            energy_cost = card.get("energy_cost", 99)
            energy_score = -energy_cost if isinstance(energy_cost, int) else -99

            if _is_aoe_attack_card(card):
                remaining = []
                for enemy in enemies:
                    hp = enemy.get("current_hp")
                    if not isinstance(hp, int):
                        remaining = []
                        break
                    left = hp - damage
                    if 0 < left <= 3:
                        remaining.append(left)
                if remaining and len(remaining) == len(enemies):
                    candidates.append(
                        {
                            "card": card,
                            "target": None,
                            "score": (2, -max(remaining), energy_score),
                            "remaining_hp": max(remaining),
                        }
                    )
                continue

            for target in _target_candidates_for_card(card, state):
                hp = target.get("current_hp")
                if not isinstance(hp, int):
                    continue
                left = hp - damage
                if 0 < left <= 3:
                    threat = _enemy_intent_damage(target)
                    candidates.append(
                        {
                            "card": card,
                            "target": target,
                            "score": (1, threat, -left, energy_score),
                            "remaining_hp": left,
                        }
                    )

        if not candidates:
            return None
        return sorted(candidates, key=lambda item: item["score"], reverse=True)[0]

    def _can_greed_near_finish(state: dict, near_finisher: dict | None) -> bool:
        if not isinstance(near_finisher, dict):
            return False

        incoming = _incoming_damage(state)
        block = _player_block(state)
        unblocked = max(0, incoming - block)
        hp_now, _ = _player_hp_tuple(state)

        if unblocked > 4:
            return False
        if not isinstance(hp_now, int):
            return False
        if hp_now - unblocked < 15:
            return False
        return True

    def _best_blocking_attack_choice(playable_cards: list[dict], state: dict) -> dict | None:
        choices: list[dict] = []
        for card in playable_cards:
            if not _is_blocking_attack_card(card):
                continue

            block_amount = _extract_visible_block_amount(card)
            damage = _extract_visible_attack_damage(card) or 0
            target = None if _is_aoe_attack_card(card) else _choose_target_enemy(card, state)
            energy_cost = card.get("energy_cost", 99)
            energy_score = -energy_cost if isinstance(energy_cost, int) else -99
            if block_amount is None:
                continue
            reason = "这张牌能边挡边打，适合在中低压回合一边补防线一边推进击杀节奏。"
            if _enemy_has_card_count_tax(state):
                reason = "这类 Boss 会惩罚高频出牌，这张牌单卡同时提供防守和输出，价值更集中。"
            choices.append(
                {
                    "card": card,
                    "target": target,
                    "block_amount": block_amount,
                    "score": (block_amount, damage, energy_score),
                    "reason": reason,
                }
            )

        if not choices:
            return None
        return sorted(choices, key=lambda item: item["score"], reverse=True)[0]

    def _best_safe_attack_choice(playable_cards: list[dict], state: dict) -> dict | None:
        finisher = _find_visible_finisher(playable_cards, state)
        if finisher:
            reason = "这张牌有可见斩杀。能直接收掉关键目标时，优先把场面压力砍掉。"
            if finisher.get("kills_all"):
                reason = "这张牌有可见收头线，能直接结束这场战斗。"
            return {
                "card": finisher["card"],
                "target": finisher.get("target"),
                "reason": reason,
                "finisher_note": True,
            }

        near_finisher = _find_visible_near_finisher(playable_cards, state)
        if near_finisher and _can_greed_near_finish(state, near_finisher):
            return {
                "card": near_finisher["card"],
                "target": near_finisher.get("target"),
                "reason": "这张牌虽然不能当场斩杀，但能把敌人压到很低血，且当前可见伤害缺口不大，可以接受这手先贪输出。",
                "near_finisher_note": True,
            }

        candidates: list[dict] = []
        enemy_count = len(_living_enemies(state))
        for card in playable_cards:
            if not _is_safe_attack_card(card):
                continue

            energy_cost = card.get("energy_cost", 99)
            energy_score = -energy_cost if isinstance(energy_cost, int) else -99

            if _is_aoe_attack_card(card):
                total = _attack_total_damage(card, state, None)
                if total is None:
                    continue
                candidates.append(
                    {
                        "card": card,
                        "target": None,
                        "score": (2 if enemy_count > 1 else 0, total, energy_score),
                        "reason": "这张牌能同时压多个目标，适合用来先稳住多目标场面。",
                    }
                )
                continue

            target = _choose_target_enemy(card, state)
            total = _attack_total_damage(card, state, target) or 0
            reason = "当前没有必须立刻补的防线缺口，先打一张可见效果直白的攻击牌，后续再逐手重算。"
            if _enemy_has_card_count_tax(state):
                reason = "这类 Boss 更看重单卡价值，先打一张单步收益更高的攻击牌，避免低质量连打。"
            elif len(_living_enemies(state)) > 1:
                reason = "当前是多目标回合，先用这张牌压最危险的目标，优先减轻下一轮场面压力。"
            candidates.append(
                {
                    "card": card,
                    "target": target,
                    "score": (1, total, energy_score),
                    "reason": reason,
                }
            )

        if not candidates:
            return None
        return sorted(candidates, key=lambda item: item["score"], reverse=True)[0]

    def _visible_finish_window_line(playable_cards: list[dict], state: dict) -> str:
        finisher = _find_visible_finisher(playable_cards, state)
        if not finisher:
            return ""

        card = finisher.get("card", {})
        card_name = clip_text(card.get("name", "这张牌"), 16)
        target = finisher.get("target")
        if finisher.get("kills_all"):
            return f"可见收头窗口：{card_name} 这手有机会直接结束战斗。"
        if isinstance(target, dict):
            target_name = clip_text(target.get("name", "目标"), 16)
            return f"可见收头窗口：{card_name} 这手可以直接收掉【{target_name}】。"
        return ""

    def _visible_greed_window_line(playable_cards: list[dict], state: dict) -> str:
        near_finisher = _find_visible_near_finisher(playable_cards, state)
        if not near_finisher or not _can_greed_near_finish(state, near_finisher):
            return ""

        card = near_finisher.get("card", {})
        card_name = clip_text(card.get("name", "这张牌"), 16)
        target = near_finisher.get("target")
        if isinstance(target, dict):
            target_name = clip_text(target.get("name", "目标"), 16)
            remaining_hp = near_finisher.get("remaining_hp", "?")
            return f"可见贪伤窗口：{card_name} 这手能把【{target_name}】压到 {remaining_hp} 血，当前可以接受先抢节奏。"
        return ""

    def _high_pressure_matchup_note(state: dict) -> str:
        enemies = _living_enemies(state)
        incoming = _incoming_damage(state)
        hp_now, hp_max = _player_hp_tuple(state)
        hp_ratio = 1.0
        if isinstance(hp_now, int) and isinstance(hp_max, int) and hp_max > 0:
            hp_ratio = hp_now / hp_max

        if _enemy_has_skill_tax(state):
            return "对局提醒：这类精英会惩罚技能牌；不是必须保命时，尽量别用纯技能牌空过节奏。"

        if _enemy_has_card_count_tax(state):
            return "对局提醒：这类 Boss 会惩罚高频出牌，优先选择单卡价值更高的那一步。"

        if len(enemies) == 1:
            enemy = enemies[0]
            enemy_hp = enemy.get("current_hp", 0) if isinstance(enemy.get("current_hp", 0), int) else 0
            enemy_max_hp = enemy.get("max_hp", 0) if isinstance(enemy.get("max_hp", 0), int) else 0
            if incoming >= 15 or enemy_hp >= 90 or enemy_max_hp >= 120 or hp_ratio <= 0.35:
                return "对局提醒：这是高威胁单体战，先保证能活过关键回合，不要为了慢收益或华丽连段白送血线。"

        if len(enemies) > 1 and incoming >= 12:
            return "对局提醒：这是高压围攻回合，先削减场面或补足防线，通常比贪一张单卡价值更重要。"

        return ""

    def _first_other_card(cards: list[dict], chosen_card_index) -> dict | None:
        for card in cards:
            if not isinstance(card, dict):
                continue
            if card.get("index") == chosen_card_index:
                continue
            return card
        return None

    def _looks_like_slow_setup_card(card: dict) -> bool:
        if not isinstance(card, dict):
            return False
        if _is_power_card(card):
            return True

        text = _card_visible_text(card).lower()
        if not text:
            return False

        setup_markers = (
            "upgrade",
            "抽",
            "draw",
            "发现",
            "retain",
            "保留",
            "力量",
            "strength",
        )
        return any(marker in text for marker in setup_markers) and _extract_visible_attack_damage(card) is None and _extract_visible_block_amount(card) is None

    def _why_not_other_card_line(step: dict, state: dict, playable_cards: list[dict]) -> str:
        preview = get_combat_action_preview(
            request_state=state,
            action_name=str(step.get("action_name", "play_card") or "play_card"),
            card_index=step.get("card_index"),
            target_index=step.get("target_index"),
        )
        if isinstance(preview, dict):
            alternative_line = str(preview.get("alternative_line", "")).strip()
            if alternative_line:
                return alternative_line

        classified = _classify_playable_cards(playable_cards)
        chosen_index = step.get("card_index")
        chosen_name = str(step.get("label", "")).strip()
        chosen_reason = str(step.get("reason", "")).strip()
        incoming = _incoming_damage(state)
        block = _player_block(state)
        unblocked = max(0, incoming - block)

        if "收头" in chosen_reason or "斩杀" in chosen_reason:
            alt = _first_other_card(classified["defensive_cards"], chosen_index)
            if alt:
                alt_name = clip_text(alt.get("name", "另一张牌"), 16)
                return f"没先打【{alt_name}】，因为这手已经有可见收头线，纯补防会错过直接结束战斗或减压的窗口。"

        if "贪输出" in chosen_reason:
            alt = _first_other_card(classified["defensive_cards"], chosen_index)
            if alt:
                alt_name = clip_text(alt.get("name", "另一张牌"), 16)
                return f"没先打【{alt_name}】，因为当前直伤缺口只有 {unblocked} 点，这手先把对面压进稳定收头线更赚。"

        if "边挡边打" in chosen_reason:
            alt = _first_other_card(classified["defensive_cards"], chosen_index)
            if alt:
                alt_name = clip_text(alt.get("name", "另一张牌"), 16)
                return f"没先打【{alt_name}】，因为【{chosen_name}】这手也能补防，同时还能推进击杀节奏。"

        if "惩罚技能牌" in chosen_reason:
            alt = _first_other_card(classified["defensive_cards"], chosen_index)
            if alt:
                alt_name = clip_text(alt.get("name", "另一张牌"), 16)
                return f"没先打【{alt_name}】，因为这类精英会从你的技能牌里赚钱，这手纯补防反而可能让后续更痛。"

        if "防御牌" in chosen_reason or "补防线" in chosen_reason:
            alt = _first_other_card(classified["attack_cards"], chosen_index)
            if alt:
                alt_name = clip_text(alt.get("name", "另一张牌"), 16)
                return f"没先打【{alt_name}】，因为当前还有 {unblocked} 点可见直伤缺口，先保住这轮更稳。"

        if "单卡价值" in chosen_reason:
            alt = _first_other_card(playable_cards, chosen_index)
            if alt:
                alt_name = clip_text(alt.get("name", "另一张牌"), 16)
                return f"没先打【{alt_name}】，因为这类 Boss 会惩罚高频出牌，这手更需要单卡就能换到明确数值。"

        alt = _first_other_card(classified["risk_marked_cards"], chosen_index)
        if alt:
            alt_name = clip_text(alt.get("name", "另一张牌"), 16)
            return f"没先打【{alt_name}】，因为它带有可见副作用或风险标记，本地不适合直接替你拍板。"

        alt = _first_other_card(classified["unclassified_cards"], chosen_index)
        if alt:
            alt_name = clip_text(alt.get("name", "另一张牌"), 16)
            return f"没先打【{alt_name}】，因为它更依赖整回合资源分配，本地单步快判不想硬做过度承诺。"

        alt = _first_other_card(playable_cards, chosen_index)
        if _looks_like_slow_setup_card(alt):
            alt_name = clip_text(alt.get("name", "另一张牌"), 16)
            return f"没先打【{alt_name}】，因为它更像慢收益或铺垫牌，这个回合直接打它会亏掉当前节奏。"

        return ""

    def _choose_target_enemy(card: dict, state: dict) -> dict | None:
        targets = _target_candidates_for_card(card, state)
        if not targets:
            return None
        if len(targets) == 1:
            return targets[0]

        def _priority(enemy: dict) -> tuple[int, int, int, int]:
            damage = _enemy_intent_damage(enemy)
            hp = enemy.get("current_hp")
            hp_value = hp if isinstance(hp, int) else 999
            intent_type = _enemy_intent_type(enemy)
            intent_weight = 2 if damage > 0 else 1 if intent_type in {"BUFF", "DEBUFF"} else 0
            index = enemy.get("index")
            index_value = index if isinstance(index, int) else 999
            return (-intent_weight, -damage, hp_value, index_value)

        return sorted(targets, key=_priority)[0]

    def _candidate_target_variants(card: dict, state: dict) -> list[dict | None]:
        if not bool(card.get("requires_target", False)):
            return [None]

        targets = _target_candidates_for_card(card, state)
        if targets:
            return [target for target in targets if isinstance(target, dict)]

        fallback_target = _choose_target_enemy(card, state)
        if isinstance(fallback_target, dict):
            return [fallback_target]

        card_index = card.get("index")
        if not isinstance(card_index, int):
            return []
        preview = get_combat_action_preview(
            request_state=state,
            action_name="play_card",
            card_index=card_index,
        )
        if isinstance(preview, dict) and preview.get("enabled") is not False:
            preview_target_index = preview.get("target_index")
            if isinstance(preview_target_index, int):
                enemies = _living_enemies(state)
                matched_target = next(
                    (
                        enemy
                        for enemy in enemies
                        if isinstance(enemy, dict) and enemy.get("index") == preview_target_index
                    ),
                    None,
                )
                if isinstance(matched_target, dict):
                    return [matched_target]
        return []

    def _target_position_label(state: dict, target_index: int | None) -> str:
        if not isinstance(target_index, int):
            return ""
        enemies = _living_enemies(state)
        for position, enemy in enumerate(enemies, start=1):
            if enemy.get("index") != target_index:
                continue
            total = len(enemies)
            if total <= 1:
                return "唯一目标"
            if total == 2:
                return "左位" if position == 1 else "右位"
            if total == 3:
                return ("左位", "中位", "右位")[position - 1]
            return f"第{position}位/{total}"
        return ""

    def _target_display_label(state: dict, target_name: str, target_index: int | None) -> str:
        resolved_name = str(target_name or "").strip()
        position = _target_position_label(state, target_index)
        if resolved_name and position:
            return f"{resolved_name} [{position}]"
        if resolved_name:
            return resolved_name
        if position:
            return position
        if isinstance(target_index, int):
            return f"目标{target_index}"
        return ""

    def _target_reason(card: dict, state: dict, target: dict | None) -> str:
        if not isinstance(target, dict):
            return ""

        targets = _target_candidates_for_card(card, state)
        if len(targets) <= 1:
            return ""

        name = clip_text(target.get("name", "目标"), 16)
        damage = _enemy_intent_damage(target)
        if damage > 0:
            return f"多目标里先压【{name}】，因为它本回合可见伤害更高。"

        intent_type = _enemy_intent_type(target)
        if intent_type in {"BUFF", "DEBUFF"}:
            return f"多目标里先压【{name}】，因为它正在做增益或铺场，放着不管容易滚雪球。"

        hp = target.get("current_hp")
        if isinstance(hp, int):
            return f"多目标里先压【{name}】，优先处理更容易被收掉的目标，减少下轮场面压力。"

        return ""

    def _format_playable_card_entry(card: dict, state: dict) -> str:
        card_index = card.get("index", "?")
        display_index = card_index + 1 if isinstance(card_index, int) else "?"
        card_name = clip_text(card.get("name", "卡牌"), 20)
        cost = card.get("energy_cost", "?")
        entry = f"{display_index}:{card_name}(耗能 {cost})"

        if card.get("requires_target"):
            targets = _target_candidates_for_card(card, state)
            if targets:
                target_names = [
                    clip_text(target.get("name", f"目标{target.get('index', '?')}"), 16)
                    for target in targets[:3]
                    if isinstance(target, dict)
                ]
                if target_names:
                    entry += " -> " + "/".join(target_names)
            else:
                valid_targets = card.get("valid_target_indices", [])
                if isinstance(valid_targets, list) and valid_targets:
                    entry += " -> " + "/".join(f"敌人{item}" for item in valid_targets[:4])

        if not _is_local_safe_card(card):
            entry += " [本地不主动推荐]"
        return entry

    def _build_play_step(card: dict, state: dict, reason: str, target_override: dict | None = None) -> dict | None:
        card_index = card.get("index")
        if not isinstance(card_index, int):
            return None

        step = {
            "label": clip_text(card.get("name", "卡牌"), 20),
            "action_name": "play_card",
            "card_index": card_index,
            "reason": reason,
        }

        if card.get("requires_target"):
            target = target_override if isinstance(target_override, dict) else _choose_target_enemy(card, state)
            if not isinstance(target, dict):
                return None
            target_index = target.get("index")
            if not isinstance(target_index, int):
                return None
            step["target_index"] = target_index
            step["target_name"] = clip_text(target.get("name", f"敌人{target_index}"), 20)
            target_reason = _target_reason(card, state, target)
            if target_reason:
                step["target_reason"] = target_reason

        return step

    def _step_signature(step: dict | None) -> tuple[str, int | None, int | None]:
        if not isinstance(step, dict):
            return ("", None, None)
        action_name = str(step.get("action_name", "") or "").strip().lower()
        card_index = step.get("card_index") if isinstance(step.get("card_index"), int) else None
        target_index = step.get("target_index") if isinstance(step.get("target_index"), int) else None
        return (action_name, card_index, target_index)

    def _find_playable_card_by_index(playable_cards: list[dict], card_index: int | None) -> dict | None:
        if not isinstance(card_index, int):
            return None
        for card in playable_cards:
            if not isinstance(card, dict):
                continue
            if card.get("index") == card_index:
                return card
        return None

    def _local_step_preview(step: dict, state: dict) -> dict | None:
        action_name = str(step.get("action_name", "") or "").strip().lower()
        if action_name == "play_card" and isinstance(step.get("card_index"), int):
            preview = get_combat_action_preview(
                request_state=state,
                action_name="play_card",
                card_index=step.get("card_index"),
                target_index=step.get("target_index"),
            )
            return preview if isinstance(preview, dict) else None
        if action_name == "end_turn":
            preview = get_combat_action_preview(
                request_state=state,
                action_name="end_turn",
            )
            return preview if isinstance(preview, dict) else None
        return None

    def _preview_summary(preview: dict | None) -> dict | None:
        if not isinstance(preview, dict):
            return None
        return {
            "projected_damage": preview.get("projected_damage"),
            "projected_block_delta": preview.get("projected_block_delta"),
            "projected_unblocked_after": preview.get("projected_unblocked_after"),
            "projected_incoming_after": preview.get("projected_incoming_after"),
            "projected_block_after": preview.get("projected_block_after"),
            "remaining_energy": preview.get("remaining_energy"),
            "projected_kill_count": preview.get("projected_kill_count"),
            "target_name": preview.get("target_name"),
        }

    def _default_local_reason(card: dict | None, state: dict, *, for_end_turn: bool = False) -> str:
        if for_end_turn:
            incoming = _incoming_damage(state)
            if incoming > 0:
                return f"当前没有更稳的单步结论，先结束回合并接受这轮可见信息。敌方可见伤害 {incoming}。"
            return "当前没有更高价值的单步信息，先结束回合。"

        if not isinstance(card, dict):
            return "按可见信息先执行这一手。"

        if _is_safe_defense_card(card):
            return "这张牌的可见防守收益比较直白，本地单步模式会优先把防线缺口补住。"
        if _is_blocking_attack_card(card):
            return "这张牌能边挡边打，本地单步模式会把它当成防守和推进的折中选择。"
        if _is_safe_attack_card(card):
            return "这张牌的可见输出收益比较直白，本地单步模式把它当成稳的推进动作。"
        if _has_visible_risk_marker(card):
            return "这张牌带有可见副作用或风险标记，只作为低优先备选展示。"
        return "这张牌更依赖整回合资源分配，只作为低优先备选展示。"

    def _local_choice_bucket(card: dict | None) -> str:
        if not isinstance(card, dict):
            return "neutral"
        if _is_blocking_attack_card(card):
            return "hybrid"
        if _is_safe_defense_card(card):
            return "defense"
        if _is_safe_attack_card(card):
            return "attack"
        if _has_visible_risk_marker(card):
            return "risk"
        return "uncertain"

    def _local_candidate_score(
        step: dict,
        preview: dict | None,
        state: dict,
        *,
        playable_cards: list[dict],
        chosen_signature: tuple[str, int | None, int | None],
    ) -> float:
        action_name = str(step.get("action_name", "") or "").strip().lower()
        incoming = _incoming_damage(state)
        current_block = _player_block(state)
        unblocked = max(0, incoming - current_block)
        living_enemy_count = len(_living_enemies(state))
        card = _find_playable_card_by_index(playable_cards, step.get("card_index"))
        bucket = _local_choice_bucket(card)

        score = 0.0
        if action_name == "end_turn":
            score -= 12.0
            if not playable_cards:
                score += 18.0
            if unblocked <= 0:
                score += 4.0
        else:
            if bucket == "defense":
                score += 7.0
                if unblocked > 0:
                    score += 6.0
            elif bucket == "hybrid":
                score += 8.0
            elif bucket == "attack":
                score += 5.0
                if unblocked <= 0:
                    score += 3.0
            elif bucket == "uncertain":
                score -= 4.0
            elif bucket == "risk":
                score -= 9.0

            if living_enemy_count > 1 and card and _is_aoe_attack_card(card):
                score += 5.0

        if isinstance(preview, dict):
            projected_gap = int(preview.get("projected_unblocked_after", unblocked) or 0)
            projected_damage = int(preview.get("projected_damage", 0) or 0)
            projected_block_delta = int(preview.get("projected_block_delta", 0) or 0)
            projected_prevented_damage = int(preview.get("projected_prevented_damage", 0) or 0)
            projected_kill_count = int(preview.get("projected_kill_count", 0) or 0)
            remaining_energy = int(preview.get("remaining_energy", 0) or 0)
            preview_confidence = float(preview.get("confidence", 0.0) or 0.0)
            score += projected_kill_count * 20.0
            score += projected_damage * (0.85 if unblocked <= 0 else 0.55)
            score += projected_block_delta * (2.0 if unblocked > 0 else 0.45)
            score += projected_prevented_damage * 1.2
            score -= projected_gap * (3.6 if unblocked > 0 else 0.8)
            score += remaining_energy * 0.2
            score += preview_confidence * 2.5

            if action_name == "end_turn":
                score -= projected_gap * 1.5
        elif action_name != "end_turn":
            # Keep legal cards that lack a stable projection visible, but behind fully scored lines.
            score -= 4.5

        if _step_signature(step) == chosen_signature:
            score += 6.0

        return round(score, 3)

    def _local_rank_confidences(candidates: list[dict]) -> dict[tuple[str, int | None, int | None], float]:
        if not candidates:
            return {}
        top = candidates[:3]
        raw_scores = [float(item.get("score", 0.0) or 0.0) for item in top]
        max_score = max(raw_scores)
        spread = max_score - min(raw_scores)
        temperature = max(4.0, spread / 1.8)
        shifted = [math.exp((score - max_score) / temperature) for score in raw_scores]
        total = sum(shifted)
        if total <= 0:
            uniform = round(1.0 / float(len(top)), 3)
            return {_step_signature(item): uniform for item in top}
        return {
            _step_signature(top[index]): round(shifted[index] / total, 3)
            for index in range(len(top))
        }

    def _local_display_scores(candidates: list[dict]) -> dict[tuple[str, int | None, int | None], float]:
        if not candidates:
            return {}
        top = candidates[:3]
        raw_scores = [float(item.get("score", 0.0) or 0.0) for item in top]
        high = max(raw_scores)
        low = min(raw_scores)
        if high - low < 1e-6:
            return {
                _step_signature(item): 100.0
                for item in top
            }
        return {
            _step_signature(top[index]): round(30.0 + (70.0 * ((raw_scores[index] - low) / (high - low))), 1)
            for index in range(len(top))
        }

    def _local_overall_confidence(candidates: list[dict]) -> float:
        if not candidates:
            return 0.0
        if len(candidates) == 1:
            base = 0.9
        else:
            best = float(candidates[0].get("score", 0.0) or 0.0)
            second = float(candidates[1].get("score", 0.0) or 0.0)
            margin = best - second
            base = 0.66 + (0.24 * math.tanh(margin / 7.0))
        bucket = str(candidates[0].get("bucket", "") or "")
        if bucket == "risk":
            base -= 0.12
        elif bucket == "uncertain":
            base -= 0.08
        elif bucket == "hybrid":
            base += 0.04
        return round(max(0.42, min(0.95, base)), 2)

    def _build_local_ranked_candidates(
        state: dict,
        playable_cards: list[dict],
        *,
        chosen_step: dict | None = None,
    ) -> dict[str, object]:
        actions = set(get_available_action_names(state))
        candidates: list[dict] = []
        seen: set[tuple[str, int | None, int | None]] = set()
        chosen_signature = _step_signature(chosen_step)

        def append_step(step: dict | None, *, card: dict | None = None, for_end_turn: bool = False) -> None:
            if not isinstance(step, dict):
                return
            signature = _step_signature(step)
            if signature in seen:
                return
            preview = _local_step_preview(step, state)
            resolved_card = card if isinstance(card, dict) else _find_playable_card_by_index(playable_cards, step.get("card_index"))
            label = (
                str(step.get("label", "")).strip()
                or str((resolved_card or {}).get("name", "")).strip()
                or str((preview or {}).get("label", "")).strip()
                or str(step.get("action_name", "")).strip()
                or "candidate"
            )
            target_name = str(step.get("target_name", "") or (preview or {}).get("target_name", "") or "").strip()
            score = _local_candidate_score(
                step,
                preview,
                state,
                playable_cards=playable_cards,
                chosen_signature=chosen_signature,
            )
            bucket = "end_turn" if for_end_turn else _local_choice_bucket(resolved_card)
            candidates.append(
                {
                    "action_name": str(step.get("action_name", "")).strip(),
                    "candidate_id": f"{signature[0]}|{signature[1] if signature[1] is not None else '-'}|{signature[2] if signature[2] is not None else '-'}",
                    "label": label,
                    "card_name": str((resolved_card or {}).get("name", "") or label).strip(),
                    "card_index": step.get("card_index"),
                    "target_index": step.get("target_index"),
                    "target_name": target_name,
                    "score": score,
                    "bucket": bucket,
                    "reason": str(step.get("reason", "") or (preview or {}).get("reason", "") or "").strip(),
                    "preview_enabled": bool((preview or {}).get("enabled", True)) if isinstance(preview, dict) else False,
                }
            )
            seen.add(signature)

        if isinstance(chosen_step, dict):
            append_step(chosen_step)

        for card in playable_cards:
            if not isinstance(card, dict):
                continue
            for target in _candidate_target_variants(card, state):
                step = _build_play_step(
                    card,
                    state,
                    _default_local_reason(card, state),
                    target_override=target,
                )
                append_step(step, card=card)

        if "end_turn" in actions:
            append_step(
                {
                    "action_name": "end_turn",
                    "label": "结束回合",
                    "reason": _default_local_reason(None, state, for_end_turn=True),
                },
                for_end_turn=True,
            )

        candidates.sort(key=lambda item: (float(item.get("score", 0.0) or 0.0), str(item.get("candidate_id", ""))), reverse=True)
        if chosen_signature != ("", None, None):
            chosen_index = next(
                (
                    index
                    for index, item in enumerate(candidates)
                    if _step_signature(item) == chosen_signature
                ),
                None,
            )
            if isinstance(chosen_index, int) and chosen_index > 0:
                chosen_item = dict(candidates.pop(chosen_index))
                next_best = float(candidates[0].get("score", 0.0) or 0.0) if candidates else float(chosen_item.get("score", 0.0) or 0.0)
                chosen_item["score"] = round(max(float(chosen_item.get("score", 0.0) or 0.0), next_best + 0.25), 3)
                candidates.insert(0, chosen_item)
        rank_confidences = _local_rank_confidences(candidates)
        display_scores = _local_display_scores(candidates)
        best_score = float(candidates[0].get("score", 0.0) or 0.0) if candidates else 0.0
        for rank, item in enumerate(candidates[:3], start=1):
            signature = _step_signature(item)
            item["rank"] = rank
            item["rank_confidence"] = rank_confidences.get(signature, 0.0)
            item["score_gap_vs_best"] = round(best_score - float(item.get("score", 0.0) or 0.0), 3)
            item["display_score"] = display_scores.get(signature, 100.0)

        return {
            "top_candidates": [
                {
                    "rank": int(item.get("rank", 0) or 0),
                    "candidate_id": item.get("candidate_id"),
                    "label": item.get("label"),
                    "action_name": item.get("action_name"),
                    "card_name": item.get("card_name"),
                    "card_index": item.get("card_index"),
                    "target_index": item.get("target_index"),
                    "target_name": item.get("target_name"),
                    "score": item.get("score"),
                    "rank_confidence": item.get("rank_confidence"),
                    "score_gap_vs_best": item.get("score_gap_vs_best"),
                    "display_score": item.get("display_score"),
                    "bucket": item.get("bucket"),
                    "preview_enabled": item.get("preview_enabled"),
                }
                for item in candidates[:3]
            ],
            "margin_confidence": _local_overall_confidence(candidates),
            "ranking_source": "local_visible_heuristics",
            "candidate_count": len(candidates),
            "playable_card_count": len(playable_cards),
            "available_actions": sorted(actions),
        }

    def _first_safe_combat_step(playable_cards: list[dict], state: dict) -> dict | None:
        current_block = _player_block(state)
        incoming = _incoming_damage(state)
        unblocked = max(0, incoming - current_block)
        hp_now, _ = _player_hp_tuple(state)
        classified = _classify_playable_cards(playable_cards)
        defensive_cards = classified["defensive_cards"]
        blocking_attack_cards = classified["blocking_attack_cards"]
        zero_cost_cards = classified["zero_cost_cards"]
        best_attack = _best_safe_attack_choice(playable_cards, state)
        best_blocking_attack = _best_blocking_attack_choice(playable_cards, state)
        attack_card = best_attack.get("card") if isinstance(best_attack, dict) else None
        attack_target = best_attack.get("target") if isinstance(best_attack, dict) else None
        blocking_attack_card = best_blocking_attack.get("card") if isinstance(best_blocking_attack, dict) else None
        blocking_attack_target = best_blocking_attack.get("target") if isinstance(best_blocking_attack, dict) else None

        chosen = None
        reason = ""
        if best_attack and (
            best_attack.get("finisher_note")
            or best_attack.get("near_finisher_note")
            or incoming <= current_block
            or (unblocked <= 5 and not defensive_cards)
        ):
            chosen = attack_card
            reason = str(best_attack.get("reason", "")).strip()
        elif _enemy_has_skill_tax(state) and best_attack and isinstance(hp_now, int) and hp_now - unblocked >= 18:
            chosen = attack_card
            reason = "这类精英会惩罚技能牌；当前血线还能承受这一轮，先用攻击推进更稳。"
        elif incoming > current_block and blocking_attack_cards and unblocked <= 8 and best_blocking_attack:
            chosen = blocking_attack_card
            reason = str(best_blocking_attack.get("reason", "")).strip()
        elif incoming > current_block and defensive_cards:
            chosen = defensive_cards[0]
            reason = "敌人当前有可见伤害，本地单步模式先打一张防御牌，打完再按新状态重算。"
        elif best_attack:
            chosen = attack_card
            reason = str(best_attack.get("reason", "")).strip()
        elif zero_cost_cards:
            chosen = zero_cost_cards[0]
            reason = "这张牌当前 0 费，且没有看到明显额外代价，先打它最稳。"

        if not chosen:
            return None

        target_override = None
        if chosen is attack_card:
            target_override = attack_target
        elif chosen is blocking_attack_card:
            target_override = blocking_attack_target

        step = _build_play_step(chosen, state, reason, target_override=target_override)
        if not step:
            return None

        display_index = chosen.get("index")
        if isinstance(display_index, int):
            step["display_index"] = display_index + 1
        return step

    def _best_safe_defense_choice(playable_cards: list[dict], state: dict) -> dict | None:
        choices: list[dict] = []
        for card in playable_cards:
            if not _is_safe_defense_card(card):
                continue

            block_amount = _extract_visible_block_amount(card)
            if block_amount is None:
                continue

            energy_cost = card.get("energy_cost", 99)
            energy_score = -energy_cost if isinstance(energy_cost, int) else -99
            reason = "杩欏紶鐗岃兘鍏堣ˉ闃茬嚎锛岄€傚悎鍦ㄩ珮鍘嬪洖鍚堟妸鏄庨潰缂哄彛鍏堟敹浣忋€?"
            if _enemy_has_skill_tax(state):
                reason = "杩欑被鏁屼汉浼氭斁澶ф妧鑳界墝浠ｄ环锛岃繖鎵嬪厛鐢ㄧǔ瀹氶槻鐗岀‘淇濅笉鍑虹幇鏄庢樉婕忛槻銆?"
            choices.append(
                {
                    "card": card,
                    "target": None,
                    "block_amount": block_amount,
                    "score": (block_amount, energy_score),
                    "reason": reason,
                }
            )

        if not choices:
            return None
        return sorted(choices, key=lambda item: item["score"], reverse=True)[0]

    def _build_visible_turn_outline(playable_cards: list[dict], state: dict, first_step: dict | None = None) -> dict | None:
        seed_action = None
        if isinstance(first_step, dict):
            seed_action = {
                "action_name": first_step.get("action_name", "play_card"),
                "card_index": first_step.get("card_index"),
                "target_index": first_step.get("target_index"),
                "reason": first_step.get("reason"),
            }

        plan = get_combat_turn_plan(
            request_state=state,
            max_steps=3,
            seed_action=seed_action,
        )
        if not isinstance(plan, dict):
            return None

        steps = list(plan.get("steps", []) or [])
        if not steps:
            return None

        notes = list(plan.get("notes", []) or [])
        return {
            "mode": "visible_turn_outline",
            "steps": steps,
            "projected_block": plan.get("projected_block"),
            "projected_unblocked": plan.get("projected_unblocked"),
            "remaining_energy": plan.get("remaining_energy"),
            "note": " ".join(str(item).strip() for item in notes if str(item).strip()) or "Visible-only outline. Recompute after each card.",
        }

    def _first_runtime_step(state: dict) -> dict | None:
        plan = get_combat_turn_plan(
            request_state=state,
            max_steps=1,
        )
        if not isinstance(plan, dict):
            return None

        steps = list(plan.get("steps", []) or [])
        if not steps:
            return None

        first_step = dict(steps[0]) if isinstance(steps[0], dict) else None
        if not isinstance(first_step, dict):
            return None

        card_index = first_step.get("card_index")
        if isinstance(card_index, int):
            first_step["display_index"] = card_index + 1
        return first_step

    def _playable_card_by_index(playable_cards: list[dict], card_index: int | None) -> dict | None:
        if not isinstance(card_index, int):
            return None
        for card in playable_cards:
            if not isinstance(card, dict):
                continue
            if card.get("index") == card_index:
                return card
        return None

    def _should_prefer_safe_first_step(
        runtime_step: dict | None,
        safe_step: dict | None,
        playable_cards: list[dict],
        state: dict,
    ) -> bool:
        if not isinstance(runtime_step, dict) or not isinstance(safe_step, dict):
            return False
        if str(runtime_step.get("action_name", "")).strip() != "play_card":
            return False
        if str(safe_step.get("action_name", "")).strip() != "play_card":
            return False

        incoming = _incoming_damage(state)
        current_block = _player_block(state)
        unblocked = max(0, incoming - current_block)
        if unblocked < 6:
            return False

        runtime_card = _playable_card_by_index(playable_cards, runtime_step.get("card_index"))
        safe_card = _playable_card_by_index(playable_cards, safe_step.get("card_index"))
        if not isinstance(runtime_card, dict) or not isinstance(safe_card, dict):
            return False
        if _is_safe_defense_card(runtime_card):
            return False
        if not _is_safe_defense_card(safe_card):
            return False

        # When the runtime plan sees no explicit visible numbers, prefer the safer
        # defensive fallback under real incoming pressure.
        if _extract_visible_attack_damage(runtime_card) is not None:
            return False
        if _extract_visible_block_amount(runtime_card) is not None:
            return False
        return True

    def _render_turn_outline(turn_outline: dict | None, state: dict) -> str:
        if not isinstance(turn_outline, dict):
            return ""

        steps = list(turn_outline.get("steps", []) or [])
        if not steps:
            return ""

        lines = ["可见行动摘要："]
        for index, step in enumerate(steps[:3], start=1):
            label = str(step.get("label", "")).strip() or "卡牌"
            raw_target_name = step.get("target_name")
            target_name = str(raw_target_name).strip() if raw_target_name else ""
            target_label = _target_display_label(state, target_name, step.get("target_index"))
            target_hint = f" -> {target_label}" if target_label else ""
            lines.append(f"{index}. {label}{target_hint}")

        projected_unblocked = turn_outline.get("projected_unblocked")
        remaining_energy = turn_outline.get("remaining_energy")
        if isinstance(projected_unblocked, int):
            lines.append(f"预计剩余伤害缺口：{projected_unblocked}。")
        if isinstance(remaining_energy, int):
            lines.append(f"预计剩余能量：{remaining_energy}。")
        note = str(turn_outline.get("note", "")).strip()
        if note:
            lines.append(note)
        return "\n".join(line for line in lines if line)

    def _build_single_step_reply(step: dict, state: dict) -> str:
        playable_cards = _playable_cards(state)
        explanation = get_combat_explanation_summary(
            request_state=state,
            action_name=str(step.get("action_name", "play_card") or "play_card"),
            card_index=step.get("card_index"),
            target_index=step.get("target_index"),
        )
        posture = _combat_posture(state, playable_cards)
        energy = _player_energy(state)
        block = _player_block(state)
        incoming = _incoming_damage(state)
        headline = str((explanation or {}).get("headline", "")).strip() or posture["headline"]
        teaching = str((explanation or {}).get("teaching", "")).strip() or posture["teaching"]
        matchup_note = str((explanation or {}).get("matchup_note", "")).strip() or _high_pressure_matchup_note(state)
        alternative_line = _why_not_other_card_line(step, state, playable_cards)
        turn_outline = _build_visible_turn_outline(playable_cards, state, first_step=step)

        display_hint = ""
        if isinstance(step.get("display_index"), int):
            display_hint = f"{step['display_index']}号牌"

        target_hint = ""
        if str(step.get("target_name", "")).strip():
            target_hint = f"，目标选【{step['target_name']}】"

        action_line = f"这一步先打{display_hint}【{step['label']}】{target_hint}。"
        return "\n".join(
            line
            for line in [
                "本地单步建议：我这次只建议当前这一手，不规划整回合，打完后请按新状态再判断下一手。",
                headline,
                action_line + str(step.get("reason", "")),
                str(step.get("target_reason", "")).strip(),
                teaching,
                matchup_note,
                alternative_line,
                _render_turn_outline(turn_outline, state),
                f"当前能量：{energy}，当前格挡：{block}，敌方预计伤害：{incoming}。",
                _enemy_front_line(state),
            ]
            if line
        )

    def _build_uncertain_reply(playable_cards: list[dict], state: dict) -> str:
        explanation = get_combat_explanation_summary(request_state=state)
        posture = _combat_posture(state, playable_cards)
        energy = _player_energy(state)
        block = _player_block(state)
        incoming = _incoming_damage(state)
        preview = " ; ".join(_format_playable_card_entry(card, state) for card in playable_cards[:6])
        reason_lines = _uncertain_reason_lines(playable_cards, state)
        headline = str((explanation or {}).get("headline", "")).strip() or posture["headline"]
        teaching = str((explanation or {}).get("teaching", "")).strip() or posture["teaching"]
        matchup_note = str((explanation or {}).get("matchup_note", "")).strip() or _high_pressure_matchup_note(state)

        lines = [
            "本地单步建议：这一手暂时不在本地直接点具体出牌。",
            headline,
            "为了避免误导，我不会在这里硬做整回合规划。",
        ]
        lines.extend(reason_lines)
        lines.extend(
            [
                teaching,
                matchup_note,
                f"当前能量：{energy}，当前格挡：{block}，敌方预计伤害：{incoming}。",
                _enemy_front_line(state),
                f"当前可打牌：{preview}",
            ]
        )
        return "\n".join(line for line in lines if line)

    def _build_rl_end_turn_reply(state: dict, rl_step: dict, playable_cards: list[dict]) -> str:
        explanation = get_combat_explanation_summary(
            request_state=state,
            action_name="end_turn",
        )
        posture = _combat_posture(state, playable_cards)
        energy = _player_energy(state)
        block = _player_block(state)
        incoming = _incoming_damage(state)
        preview = dict(rl_step.get("preview", {}) or {})
        headline = str((explanation or {}).get("headline", "")).strip() or posture["headline"]
        teaching = str((explanation or {}).get("teaching", "")).strip() or posture["teaching"]
        matchup_note = str((explanation or {}).get("matchup_note", "")).strip() or _high_pressure_matchup_note(state)
        reason = str(preview.get("reason", "") or rl_step.get("reason", "")).strip()
        policy_name = str(rl_step.get("policy_name", "")).strip()
        policy_line = f"RL policy: {policy_name}。" if policy_name else "RL policy ranked the current legal actions."

        return "\n".join(
            line
            for line in [
                "本地单步建议：这一手先结束回合。",
                headline,
                policy_line,
                reason,
                teaching,
                matchup_note,
                f"当前能量：{energy}，当前格挡：{block}，敌方预计伤害：{incoming}。",
                _enemy_front_line(state),
            ]
            if line
        )

    def _decision_signature(decision: dict | None) -> tuple[str, int | None, int | None]:
        if not isinstance(decision, dict):
            return ("", None, None)
        action_name = str(decision.get("action_name", "") or "").strip()
        if action_name == "play_card" and isinstance(decision.get("card_index"), int):
            return (
                action_name,
                int(decision["card_index"]),
                decision.get("target_index") if isinstance(decision.get("target_index"), int) else None,
            )
        if action_name == "end_turn":
            return ("end_turn", None, None)
        return (action_name, None, None)

    def _has_explicit_combat_action(decision: dict | None) -> bool:
        action_name, card_index, _target_index = _decision_signature(decision)
        if action_name == "end_turn":
            return True
        return action_name == "play_card" and isinstance(card_index, int)

    def _build_rl_combat_decision(state: dict, rl_step: dict, playable_cards: list[dict]) -> dict | None:
        if not isinstance(rl_step, dict):
            return None
        preview = dict(rl_step.get("preview", {}) or {})
        action_name = str(rl_step.get("action_name", "") or "")
        debug_summary = {
            "policy_name": rl_step.get("policy_name"),
            "policy_type": rl_step.get("policy_type"),
            "policy_path": rl_step.get("policy_path"),
            "candidate_id": rl_step.get("candidate_id"),
            "top_candidates": list((rl_step.get("policy_debug", {}) or {}).get("top_candidates", []) or []),
        }

        if action_name == "end_turn":
            explanation = get_combat_explanation_summary(
                request_state=state,
                action_name="end_turn",
            )
            posture = _combat_posture(state, playable_cards)
            headline = str((explanation or {}).get("headline", "")).strip() or posture["headline"]
            return {
                "type": "combat_end_turn",
                "label": "结束回合",
                "action_name": "end_turn",
                "confidence": float(rl_step.get("confidence", 0.0) or 0.0),
                "source": "combat_rl_policy",
                "reasons": [
                    "RL combat policy ranked the current legal actions and preferred ending the turn here.",
                    headline,
                    str(preview.get("reason", "") or rl_step.get("reason", "")).strip(),
                ],
                "reply_text": _build_rl_end_turn_reply(state, rl_step, playable_cards),
                "debug_summary": debug_summary,
            }

        if action_name == "play_card" and isinstance(rl_step.get("card_index"), int):
            explanation = get_combat_explanation_summary(
                request_state=state,
                action_name="play_card",
                card_index=rl_step.get("card_index"),
                target_index=rl_step.get("target_index"),
            )
            posture = _combat_posture(state, playable_cards)
            headline = str((explanation or {}).get("headline", "")).strip() or posture["headline"]
            turn_outline = _build_visible_turn_outline(playable_cards, state, first_step=rl_step)
            decision = {
                "type": "combat_safe_summary",
                "mode": "single_step",
                "label": "单步战斗建议",
                "action_name": "play_card",
                "card_index": rl_step["card_index"],
                "card_name": str(rl_step.get("label", "") or rl_step.get("card_name", "") or ""),
                "confidence": float(rl_step.get("confidence", 0.0) or 0.0),
                "source": "combat_rl_policy",
                "reasons": [
                    "RL combat policy ranked the current legal actions and selected this single-step line.",
                    headline,
                    str(preview.get("reason", "") or rl_step.get("reason", "")).strip(),
                ],
                "reply_text": _build_single_step_reply(rl_step, state),
                "debug_summary": debug_summary,
            }
            if turn_outline:
                decision["turn_outline"] = turn_outline
            if isinstance(rl_step.get("display_index"), int):
                decision["display_index"] = rl_step["display_index"]
            if isinstance(rl_step.get("target_index"), int):
                decision["target_index"] = rl_step["target_index"]
            if str(rl_step.get("target_name", "")).strip():
                decision["target_name"] = rl_step["target_name"]
            return decision
        return None

    def _should_accept_rl_combat_decision(local_decision: dict | None, rl_decision: dict | None) -> bool:
        if not isinstance(rl_decision, dict):
            return False
        if not isinstance(local_decision, dict):
            return True

        # Keep runtime safe: when local combat rules already produce an explicit move,
        # only let RL replace it if we intentionally relax this gate later.
        if _has_explicit_combat_action(local_decision):
            return False
        return True

    def _merge_rl_debug_into_local_decision(local_decision: dict | None, rl_decision: dict | None) -> dict | None:
        if not isinstance(local_decision, dict) or not isinstance(rl_decision, dict):
            return local_decision
        merged = dict(local_decision)
        debug_summary = dict(merged.get("debug_summary", {}) or {})
        rl_debug = dict(rl_decision.get("debug_summary", {}) or {})
        if rl_debug:
            debug_summary["rl_policy"] = rl_debug
        if str(rl_decision.get("source", "")).strip():
            debug_summary["rl_source"] = rl_decision.get("source")
        if str(rl_decision.get("confidence", "")).strip():
            debug_summary["rl_confidence"] = rl_decision.get("confidence")
        merged["debug_summary"] = debug_summary
        return merged

    def _build_local_combat_fast_decision(state: dict, playable_cards: list[dict], actions: set[str]) -> dict | None:
        if "play_card" not in actions or not playable_cards:
            return None

        first_step = _first_runtime_step(state)
        safe_first_step = _first_safe_combat_step(playable_cards, state)
        if not isinstance(first_step, dict) or first_step.get("action_name") != "play_card":
            first_step = safe_first_step
        elif _should_prefer_safe_first_step(first_step, safe_first_step, playable_cards, state):
            first_step = safe_first_step
        if first_step:
            first_preview = _local_step_preview(first_step, state)
            explanation = get_combat_explanation_summary(
                request_state=state,
                action_name=str(first_step.get("action_name", "play_card") or "play_card"),
                card_index=first_step.get("card_index"),
                target_index=first_step.get("target_index"),
            )
            posture = _combat_posture(state, playable_cards)
            headline = str((explanation or {}).get("headline", "")).strip() or posture["headline"]
            turn_outline = _build_visible_turn_outline(playable_cards, state, first_step=first_step)
            debug_summary = _build_local_ranked_candidates(
                state,
                playable_cards,
                chosen_step=first_step,
            )
            decision = {
                "type": "combat_safe_summary",
                "mode": "single_step",
                "label": "单步战斗建议",
                "action_name": first_step["action_name"],
                "card_index": first_step["card_index"],
                "card_name": first_step["label"],
                "confidence": float(debug_summary.get("margin_confidence", 0.84) or 0.84),
                "source": "local_combat_rules",
                "reasons": [
                    "本地战斗快判现在只做单步决策，不再规划整回合。",
                    headline,
                    str(first_step.get("reason", "")).strip(),
                ],
                "reply_text": _build_single_step_reply(first_step, state),
                "debug_summary": debug_summary,
            }
            preview_summary = _preview_summary(first_preview)
            if preview_summary:
                decision["preview_summary"] = preview_summary
            if turn_outline:
                decision["turn_outline"] = turn_outline
            if isinstance(first_step.get("display_index"), int):
                decision["display_index"] = first_step["display_index"]
            if isinstance(first_step.get("target_index"), int):
                decision["target_index"] = first_step["target_index"]
            if str(first_step.get("target_name", "")).strip():
                decision["target_name"] = first_step["target_name"]
            return decision

        if len(playable_cards) == 1:
            only_card = playable_cards[0]
            single_step = _build_play_step(
                only_card,
                state,
                "当前只有这一张牌能打，先执行这一手，打完后再按新状态继续判断。",
            )
            if single_step:
                single_preview = _local_step_preview(single_step, state)
                explanation = get_combat_explanation_summary(
                    request_state=state,
                    action_name="play_card",
                    card_index=single_step.get("card_index"),
                    target_index=single_step.get("target_index"),
                )
                posture = _combat_posture(state, playable_cards)
                headline = str((explanation or {}).get("headline", "")).strip() or posture["headline"]
                turn_outline = _build_visible_turn_outline(playable_cards, state, first_step=single_step)
                debug_summary = _build_local_ranked_candidates(
                    state,
                    playable_cards,
                    chosen_step=single_step,
                )
                decision = {
                    "type": "combat_play_card",
                    "mode": "single_step",
                    "label": f"打出 {single_step['label']}",
                    "action_name": "play_card",
                    "card_index": single_step["card_index"],
                    "card_name": single_step["label"],
                    "confidence": float(debug_summary.get("margin_confidence", 0.82) or 0.82),
                    "source": "local_combat_rules",
                    "reasons": [
                        "当前只有这一张牌能打。",
                        headline,
                        "本地快判只处理这一手，不会继续往后编连招。",
                    ],
                    "reply_text": _build_single_step_reply(single_step, state),
                    "debug_summary": debug_summary,
                }
                preview_summary = _preview_summary(single_preview)
                if preview_summary:
                    decision["preview_summary"] = preview_summary
                if turn_outline:
                    decision["turn_outline"] = turn_outline
                if isinstance(single_step.get("target_index"), int):
                    decision["target_index"] = single_step["target_index"]
                if str(single_step.get("target_name", "")).strip():
                    decision["target_name"] = single_step["target_name"]
                return decision

        debug_summary = _build_local_ranked_candidates(state, playable_cards)
        return {
            "type": "combat_safe_summary",
            "mode": "single_step",
            "label": "单步战斗建议",
            "confidence": float(debug_summary.get("margin_confidence", 0.68) or 0.68),
            "source": "local_combat_rules",
            "reasons": _uncertain_reason_lines(playable_cards, state) or [
                "当前可打牌里包含本地无法安全验证副作用的牌。",
                "为了避免幻觉，这一步不在本地直接指定出牌。",
            ],
            "reply_text": _build_uncertain_reply(playable_cards, state),
            "debug_summary": debug_summary,
        }

    def _build_combat_fast_decision(state: dict) -> dict | None:
        actions = set(get_available_action_names(state))
        playable_cards = _playable_cards(state)

        if not playable_cards and "end_turn" in actions:
            incoming = _incoming_damage(state)
            explanation = get_combat_explanation_summary(
                request_state=state,
                action_name="end_turn",
            )
            posture = _combat_posture(state, playable_cards)
            headline = str((explanation or {}).get("headline", "")).strip() or posture["headline"]
            teaching = str((explanation or {}).get("teaching", "")).strip() or posture["teaching"]
            reasons = ["当前没有可打出的牌。"]
            if incoming > 0:
                reasons.append(f"敌人下个回合预计会打 {incoming} 点，先过回合最直接。")
            debug_summary = _build_local_ranked_candidates(
                state,
                playable_cards,
                chosen_step={"action_name": "end_turn", "label": "结束回合"},
            )
            return {
                "type": "combat_end_turn",
                "label": "结束回合",
                "action_name": "end_turn",
                "confidence": float(debug_summary.get("margin_confidence", 0.88) or 0.88),
                "source": "local_combat_rules",
                "reasons": reasons,
                "reply_text": "\n".join(
                    line
                    for line in [
                        "本地单步建议：这回合没有可打出的牌，先结束回合。",
                        headline,
                        teaching,
                        _enemy_front_line(state),
                    ]
                    if line
                ),
                "debug_summary": debug_summary,
            }

        local_decision = _build_local_combat_fast_decision(state, playable_cards, actions)
        if callable(choose_combat_rl_step):
            rl_step = choose_combat_rl_step(request_state=state)
            rl_decision = _build_rl_combat_decision(state, rl_step, playable_cards)
            if _decision_signature(local_decision) == _decision_signature(rl_decision):
                return _merge_rl_debug_into_local_decision(local_decision, rl_decision)
            if _should_accept_rl_combat_decision(local_decision, rl_decision):
                return rl_decision
        return local_decision

    return {
        "_playable_cards": _playable_cards,
        "_incoming_damage": _incoming_damage,
        "_target_candidates_for_card": _target_candidates_for_card,
        "_format_playable_card_entry": _format_playable_card_entry,
        "_first_safe_combat_step": _first_safe_combat_step,
        "_build_visible_turn_outline": _build_visible_turn_outline,
        "_build_combat_fast_decision": _build_combat_fast_decision,
    }
