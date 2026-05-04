from __future__ import annotations

from typing import Any, Iterable


ENCOUNTER_PROFILE_PRIORITY = (
    {
        "profile_id": "guardian_setup_window",
        "display_name": "Guardian Setup Window",
        "trigger_tags": {"guardian_setup_window"},
        "notes": [
            "Guardian low-pressure windows should bias toward setup value instead of low-impact attacks.",
            "This profile is intended as the first encounter-specific teacher target.",
        ],
    },
    {
        "profile_id": "lagavulin_setup_window",
        "display_name": "Lagavulin Setup Window",
        "trigger_tags": {"lagavulin_setup_window"},
        "notes": [
            "Lagavulin setup windows reward long-term value before visible pressure starts.",
        ],
    },
    {
        "profile_id": "champ_setup_window",
        "display_name": "Champ Setup Window",
        "trigger_tags": {"champ_setup_window"},
        "notes": [
            "Champ setup windows prefer scaling and durable setup over weak filler attacks.",
        ],
    },
    {
        "profile_id": "time_eater",
        "display_name": "Time Eater",
        "trigger_tags": {"time_eater"},
        "notes": [
            "Time Eater should prefer high single-card value and avoid low-impact filler plays.",
        ],
    },
    {
        "profile_id": "slime_boss",
        "display_name": "Slime Boss",
        "trigger_tags": {"slime_boss"},
        "notes": [
            "Slime Boss lines should explicitly value safe split windows.",
        ],
    },
)

LAGAVULIN_INTENT_MODELS: dict[str, dict[str, Any]] = {
    "SLEEP_MOVE": {
        "move_id": "SLEEP_MOVE",
        "display_name": "Sleep",
        "intent_type": "Sleep",
        "damage_min": 0,
        "damage_max": 0,
        "hits": 0,
        "stage": "setup",
    },
    "STUNNED": {
        "move_id": "STUNNED",
        "display_name": "Stunned",
        "intent_type": "Stun",
        "damage_min": 0,
        "damage_max": 0,
        "hits": 0,
        "stage": "setup",
    },
    "SLASH_MOVE": {
        "move_id": "SLASH_MOVE",
        "display_name": "Heavy Slash",
        "intent_type": "Attack",
        "damage_min": 15,
        "damage_max": 25,
        "hits": 1,
        "stage": "pressure",
    },
    "DISEMBOWEL_MOVE": {
        "move_id": "DISEMBOWEL_MOVE",
        "display_name": "Disembowel",
        "intent_type": "Attack",
        "damage_min": 14,
        "damage_max": 24,
        "hits": 2,
        "stage": "pressure",
    },
    "SLASH2_MOVE": {
        "move_id": "SLASH2_MOVE",
        "display_name": "Slash + Block",
        "intent_type": "Attack",
        "damage_min": 10,
        "damage_max": 16,
        "hits": 1,
        "stage": "pressure",
    },
    "SOUL_SIPHON_MOVE": {
        "move_id": "SOUL_SIPHON_MOVE",
        "display_name": "Soul Siphon",
        "intent_type": "Debuff",
        "damage_min": 0,
        "damage_max": 0,
        "hits": 0,
        "stage": "recovery",
    },
}

LAGAVULIN_NEXT_MOVE: dict[str, str] = {
    "SLEEP_MOVE": "SLASH_MOVE",
    "STUNNED": "SLASH_MOVE",
    "SLASH_MOVE": "DISEMBOWEL_MOVE",
    "DISEMBOWEL_MOVE": "SLASH2_MOVE",
    "SLASH2_MOVE": "SOUL_SIPHON_MOVE",
    "SOUL_SIPHON_MOVE": "SLASH_MOVE",
}

ENEMY_ALIAS_GROUPS = (
    {
        "tokens": {
            "Gremlin Nob",
            "Nob",
            "地精大块头",
            "大块头地精",
        },
    },
    {
        "tokens": {
            "Time Eater",
            "时空吞噬者",
            "时之吞噬者",
            "时间吞噬者",
            "时空食客",
        },
    },
    {
        "tokens": {
            "Lagavulin",
            "乐加维林",
            "乐加维林祖母",
            "乐加维林族母",
            "拉加维林",
        },
    },
    {
        "tokens": {
            "Guardian",
            "The Guardian",
            "守护者",
            "守卫者",
            "卫士",
        },
    },
    {
        "tokens": {
            "Champ",
            "冠军",
            "斗士冠军",
        },
    },
    {
        "tokens": {
            "Slime Boss",
            "史莱姆老大",
            "史莱姆首领",
            "大史莱姆",
            "史莱姆Boss",
        },
    },
    {
        "tokens": {
            "Donu",
            "多努",
        },
    },
    {
        "tokens": {
            "Deca",
            "德卡",
        },
    },
    {
        "tokens": {
            "Reptomancer",
            "蛇女",
            "蛇发女妖",
            "爬虫术士",
        },
    },
    {
        "tokens": {
            "Dagger",
            "匕首",
        },
    },
    {
        "tokens": {
            "The Collector",
            "Collector",
            "收藏家",
        },
    },
    {
        "tokens": {
            "Torch Head",
            "火把头",
        },
    },
    {
        "tokens": {
            "Bronze Automaton",
            "青铜机偶",
            "铜制机偶",
        },
    },
    {
        "tokens": {
            "Bronze Orb",
            "青铜球",
            "青铜宝珠",
        },
    },
    {
        "tokens": {
            "Book of Stabbing",
            "持刀之书",
        },
    },
    {
        "tokens": {
            "Hexaghost",
            "六火幽魂",
        },
    },
)

_TOKEN_ALIAS_LOOKUP: dict[str, set[str]] = {}
for group in ENEMY_ALIAS_GROUPS:
    normalized_group = {
        str(token).strip()
        for token in list(group.get("tokens", set()) or set())
        if str(token).strip()
    }
    for token in normalized_group:
        _TOKEN_ALIAS_LOOKUP.setdefault(token, set()).update(normalized_group)


def _normalize_tags(tags: Iterable[Any] | None) -> set[str]:
    if tags is None:
        return set()
    return {
        str(tag).strip()
        for tag in tags
        if str(tag).strip()
    }


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (
        " ",
        "\n",
        "\t",
        "\r",
        ":",
        ",",
        ".",
        "!",
        "?",
        "(",
        ")",
        "[",
        "]",
        "{",
        "}",
        "`",
        "'",
        '"',
        "_",
        "-",
        "/",
        "\\",
        "+",
    ):
        text = text.replace(token, "")
    return text


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def expand_enemy_aliases(*tokens: str) -> set[str]:
    expanded: set[str] = set()
    for token in tokens:
        normalized = str(token or "").strip()
        if not normalized:
            continue
        aliases = _TOKEN_ALIAS_LOOKUP.get(normalized, {normalized})
        for alias in aliases:
            normalized_alias = _normalize_text(alias)
            if normalized_alias:
                expanded.add(normalized_alias)
    return expanded


def _normalized_enemy_candidates(value: Any) -> set[str]:
    if isinstance(value, dict):
        texts = [
            value.get("name"),
            value.get("enemy_id"),
            value.get("id"),
            value.get("enemy_name"),
            value.get("monster_name"),
            value.get("monster_id"),
        ]
    elif isinstance(value, (list, tuple, set)):
        texts = list(value)
    else:
        texts = [value]

    normalized: set[str] = set()
    for text in texts:
        normalized_text = _normalize_text(text)
        if normalized_text:
            normalized.add(normalized_text)
    return normalized


def enemy_name_matches(value: Any, *tokens: str, allow_substring: bool = True) -> bool:
    normalized_candidates = _normalized_enemy_candidates(value)
    if not normalized_candidates:
        return False
    normalized_tokens = expand_enemy_aliases(*tokens)
    if not normalized_tokens:
        return False
    if allow_substring:
        return any(
            candidate in normalized_tokens or any(token in candidate for token in normalized_tokens)
            for candidate in normalized_candidates
        )
    return any(candidate in normalized_tokens for candidate in normalized_candidates)


def _coerce_combat_state(payload: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    combat = payload.get("combat")
    if isinstance(combat, dict):
        player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
        return {
            "enemies": [dict(enemy) for enemy in list(combat.get("enemies", []) or []) if isinstance(enemy, dict)],
            "incoming_damage": payload.get("incoming_damage"),
            "turn": payload.get("turn"),
            "current_hp": player.get("current_hp", (payload.get("run", {}) or {}).get("current_hp")),
            "block": player.get("block"),
        }
    return dict(payload)


def _state_incoming_damage(combat_state: dict[str, Any]) -> int:
    raw = combat_state.get("incoming_damage")
    if isinstance(raw, int):
        return raw
    total = 0
    for enemy in list(combat_state.get("enemies", []) or []):
        if not isinstance(enemy, dict):
            continue
        intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
        for intent in intents:
            if not isinstance(intent, dict):
                continue
            total_damage = intent.get("total_damage")
            damage = intent.get("damage")
            hits = intent.get("hits")
            if isinstance(total_damage, int):
                total += total_damage
            elif isinstance(damage, int) and isinstance(hits, int):
                total += damage * hits
            elif isinstance(damage, int):
                total += damage
    return total


def _first_living_enemy(
    combat_state: dict[str, Any],
    *tokens: str,
) -> dict[str, Any] | None:
    enemies = [enemy for enemy in list(combat_state.get("enemies", []) or []) if isinstance(enemy, dict)]
    for enemy in enemies:
        if not enemy.get("is_alive", True):
            continue
        if enemy_name_matches(enemy, *tokens):
            return enemy
    for enemy in enemies:
        if enemy_name_matches(enemy, *tokens):
            return enemy
    return None


def _forecast_summary_text(
    current_move_id: str,
    predicted_steps: list[dict[str, Any]],
    pressure_in_turns: int | None,
) -> str:
    bits: list[str] = []
    current_label = str(current_move_id or "").strip() or "unknown"
    bits.append(f"current={current_label}")
    if isinstance(pressure_in_turns, int):
        bits.append(f"pressure_in={pressure_in_turns}")
    future_labels: list[str] = []
    for step in predicted_steps[:2]:
        move_id = str(step.get("move_id", "") or "").strip()
        damage_min = _coerce_int(step.get("damage_min"), 0)
        damage_max = _coerce_int(step.get("damage_max"), 0)
        hits = _coerce_int(step.get("hits"), 0)
        if damage_max > 0:
            damage_text = f"{damage_min}-{damage_max}"
            if hits > 1:
                damage_text += f"x{hits}"
            future_labels.append(f"{move_id}({damage_text})")
        else:
            future_labels.append(move_id)
    if future_labels:
        bits.append("next=" + " -> ".join(future_labels))
    return " | ".join(bit for bit in bits if bit)


def encounter_tags_from_state(payload: dict[str, Any] | None) -> set[str]:
    combat_state = _coerce_combat_state(payload)
    enemies = [enemy for enemy in list(combat_state.get("enemies", []) or []) if isinstance(enemy, dict)]
    if not enemies:
        return set()

    incoming_damage = _state_incoming_damage(combat_state)
    tags: set[str] = set()
    if any(enemy_name_matches(enemy, "Time Eater") for enemy in enemies):
        tags.add("time_eater")
    if incoming_damage <= 0 and any(enemy_name_matches(enemy, "Lagavulin") for enemy in enemies):
        tags.add("lagavulin_setup_window")
    if incoming_damage <= 0 and any(enemy_name_matches(enemy, "Guardian", "The Guardian") for enemy in enemies):
        tags.add("guardian_setup_window")
    if incoming_damage <= 0 and any(enemy_name_matches(enemy, "Champ") for enemy in enemies):
        tags.add("champ_setup_window")
    if any(enemy_name_matches(enemy, "Slime Boss") for enemy in enemies):
        tags.add("slime_boss")
    return tags


def build_encounter_intent_forecast(
    encounter_profile: dict[str, Any] | None,
    payload: dict[str, Any] | None,
    *,
    lookahead: int = 3,
) -> dict[str, Any]:
    profile = encounter_profile if isinstance(encounter_profile, dict) else {}
    profile_id = str(profile.get("profile_id", "") or "")
    combat_state = _coerce_combat_state(payload)
    incoming_damage = _state_incoming_damage(combat_state)

    if profile_id == "lagavulin_setup_window" or any(
        enemy_name_matches(enemy, "Lagavulin")
        for enemy in list(combat_state.get("enemies", []) or [])
        if isinstance(enemy, dict)
    ):
        enemy = _first_living_enemy(combat_state, "Lagavulin")
        current_move_id = str(
            (enemy or {}).get("move_id")
            or (enemy or {}).get("intent")
            or ("STUNNED" if incoming_damage <= 0 else "SLASH_MOVE")
        ).strip().upper()
        if current_move_id not in LAGAVULIN_INTENT_MODELS:
            current_move_id = "STUNNED" if incoming_damage <= 0 else "SLASH_MOVE"
        current_step = dict(LAGAVULIN_INTENT_MODELS.get(current_move_id, {}) or {})
        predicted_steps: list[dict[str, Any]] = []
        cursor = current_move_id
        for offset in range(1, max(1, int(lookahead)) + 1):
            cursor = LAGAVULIN_NEXT_MOVE.get(cursor, "SLASH_MOVE")
            spec = dict(LAGAVULIN_INTENT_MODELS.get(cursor, {}) or {})
            spec["offset"] = offset
            predicted_steps.append(spec)
        pressure_in_turns = 0 if incoming_damage > 0 or _coerce_int(current_step.get("damage_max"), 0) > 0 else None
        if pressure_in_turns is None:
            for step in predicted_steps:
                if _coerce_int(step.get("damage_max"), 0) > 0:
                    pressure_in_turns = _coerce_int(step.get("offset"), 0)
                    break
        return {
            "available": True,
            "profile_id": "lagavulin_setup_window",
            "source": "fixed_cycle_from_live_capture",
            "current_move_id": current_move_id,
            "current_step": current_step,
            "predicted_steps": predicted_steps,
            "pressure_in_turns": pressure_in_turns,
            "pressure_now": bool(incoming_damage > 0 or _coerce_int(current_step.get("damage_max"), 0) > 0),
            "summary": _forecast_summary_text(current_move_id, predicted_steps, pressure_in_turns),
            "notes": [
                "Lagavulin future intents are modeled as a fixed public-information cycle.",
                "Damage ranges are approximate and sourced from observed live captures.",
            ],
        }

    return {
        "available": False,
        "profile_id": profile_id or "generic_visible_rollout",
        "source": "no_fixed_forecast",
        "current_move_id": "",
        "current_step": {},
        "predicted_steps": [],
        "pressure_in_turns": None,
        "pressure_now": bool(incoming_damage > 0),
        "summary": "",
        "notes": [],
    }


def candidate_matchup_tags(candidate: dict[str, Any]) -> set[str]:
    preview = dict(candidate.get("preview", {}) or {})
    raw_tags = list(candidate.get("matchup_tags", []) or []) + list(preview.get("matchup_tags", []) or [])
    return _normalize_tags(raw_tags)


def detect_encounter_profile_from_tags(tags: Iterable[Any] | None, *, source: str = "matchup_tags") -> dict[str, Any]:
    observed_tags = _normalize_tags(tags)
    for profile in ENCOUNTER_PROFILE_PRIORITY:
        matched_tags = sorted(observed_tags & set(profile.get("trigger_tags", set())))
        if matched_tags:
            return {
                "profile_id": profile["profile_id"],
                "display_name": profile["display_name"],
                "active_tags": matched_tags,
                "notes": list(profile.get("notes", []) or []),
                "source": source,
            }

    return {
        "profile_id": "generic_visible_rollout",
        "display_name": "Generic Visible Rollout",
        "active_tags": [],
        "notes": [
            "No encounter-specific profile matched; using generic visible-rollout ranking.",
        ],
        "source": source,
    }


def detect_encounter_profile_from_candidate(candidate: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(candidate, dict):
        return detect_encounter_profile_from_tags([], source="matchup_tags")
    return detect_encounter_profile_from_tags(candidate_matchup_tags(candidate), source="matchup_tags")


def detect_encounter_profile_from_state(payload: dict[str, Any] | None) -> dict[str, Any]:
    return detect_encounter_profile_from_tags(encounter_tags_from_state(payload), source="combat_state")


def detect_encounter_profile_from_candidates(
    candidates: list[dict[str, Any]],
    *,
    combat_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    observed_tags: set[str] = set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        observed_tags.update(candidate_matchup_tags(candidate))
    state_tags = encounter_tags_from_state(combat_state)
    combined_tags = set(observed_tags) | set(state_tags)
    source = "matchup_tags"
    if state_tags and observed_tags:
        source = "matchup_tags+combat_state"
    elif state_tags:
        source = "combat_state"
    return detect_encounter_profile_from_tags(combined_tags, source=source)
