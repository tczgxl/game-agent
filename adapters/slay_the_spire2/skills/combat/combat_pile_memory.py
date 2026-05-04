from __future__ import annotations

from collections import Counter
from copy import deepcopy
from typing import Any

from card_catalog import coerce_runtime_card


SELF_EXHAUST_HINTS = {
    "seeingred",
    "offering",
    "purity",
    "burningpact",
}

OTHER_EXHAUST_HINTS = {
    "truegrit",
    "secondwind",
    "fiendfire",
    "seversoul",
    "burningpact",
}


def _normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    for token in (
        " ",
        "\n",
        "\t",
        "\r",
        "_",
        "-",
        "/",
        "\\",
        ":",
        ",",
        ".",
        "!",
        "?",
        "+",
        "(",
        ")",
        "[",
        "]",
        "{",
        "}",
        "'",
        '"',
    ):
        text = text.replace(token, "")
    return text


def _counter_total(counter: Counter[str]) -> int:
    return sum(int(value) for value in counter.values())


def _counter_copy(counter: Counter[str]) -> Counter[str]:
    return Counter({key: int(value) for key, value in counter.items() if int(value) > 0})


def _counter_subtract(left: Counter[str], right: Counter[str]) -> Counter[str]:
    result: Counter[str] = Counter()
    for key, value in left.items():
        remaining = int(value) - int(right.get(key, 0))
        if remaining > 0:
            result[key] = remaining
    return result


def _counter_intersection(left: Counter[str], right: Counter[str]) -> Counter[str]:
    result: Counter[str] = Counter()
    for key, value in left.items():
        shared = min(int(value), int(right.get(key, 0)))
        if shared > 0:
            result[key] = shared
    return result


def _counter_update_many(*counters: Counter[str]) -> Counter[str]:
    result: Counter[str] = Counter()
    for counter in counters:
        for key, value in dict(counter or {}).items():
            if int(value) > 0:
                result[key] += int(value)
    return result


def _counter_fits_within(total: Counter[str], subset: Counter[str]) -> bool:
    for key, value in subset.items():
        if int(value) > int(total.get(key, 0)):
            return False
    return True


def _signature_from_card(raw_card: Any) -> tuple[str, dict[str, Any]]:
    card = raw_card if isinstance(raw_card, dict) else {}
    runtime_card = coerce_runtime_card(card)
    card_id = str(runtime_card.card_id or card.get("card_id", card.get("id", "")) or "").strip()
    name = str(runtime_card.name or card.get("name", "") or "").strip()
    upgraded = bool(runtime_card.upgraded or card.get("upgraded", False))
    signature_base = _normalize_text(card_id or name or "unknown_card")
    signature = f"{signature_base}|u{1 if upgraded else 0}"
    exemplar = {
        "card_id": card_id,
        "name": name,
        "card_type": str(runtime_card.card_type or card.get("card_type", card.get("type", "")) or "").strip(),
        "target_type": str(runtime_card.target_type or card.get("target_type", card.get("target", "")) or "").strip(),
        "rarity": str(runtime_card.rarity or card.get("rarity", "") or "").strip(),
        "cost": runtime_card.cost if runtime_card.cost is not None else card.get("energy_cost", card.get("cost")),
        "upgraded": upgraded,
        "base_damage": runtime_card.base_damage if runtime_card.base_damage is not None else card.get("base_damage", card.get("damage")),
        "base_block": runtime_card.base_block if runtime_card.base_block is not None else card.get("base_block", card.get("block")),
        "keywords": list(runtime_card.keywords),
        "tags": list(runtime_card.tags),
    }
    return signature, exemplar


def _counter_from_cards(raw_cards: Any) -> tuple[Counter[str], dict[str, dict[str, Any]]]:
    counter: Counter[str] = Counter()
    exemplars: dict[str, dict[str, Any]] = {}
    for raw_card in list(raw_cards or []):
        if not isinstance(raw_card, dict):
            continue
        signature, exemplar = _signature_from_card(raw_card)
        counter[signature] += 1
        exemplars[signature] = exemplar
    return counter, exemplars


def _state_turn(state: dict[str, Any]) -> int | None:
    return state.get("turn") if isinstance(state.get("turn"), int) else None


def _state_floor(state: dict[str, Any]) -> int | None:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    floor = run.get("floor", state.get("floor"))
    return floor if isinstance(floor, int) else None


def _player_energy(state: dict[str, Any]) -> int | None:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    return player.get("energy") if isinstance(player.get("energy"), int) else None


def _player_max_energy(state: dict[str, Any]) -> int | None:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    for value in (run.get("max_energy"), player.get("max_energy"), player.get("energy_cap")):
        if isinstance(value, int):
            return value
    return None


def _enemy_names(state: dict[str, Any]) -> tuple[str, ...]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    names = [
        str(enemy.get("name", "")).strip()
        for enemy in enemies
        if isinstance(enemy, dict) and bool(enemy.get("is_alive", True))
    ]
    return tuple(sorted(name for name in names if name))


def _hand_counter(state: dict[str, Any]) -> tuple[Counter[str], dict[str, dict[str, Any]]]:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    hand = combat.get("hand", []) if isinstance(combat.get("hand"), list) else []
    return _counter_from_cards(hand)


def _deck_counter(state: dict[str, Any]) -> tuple[Counter[str], dict[str, dict[str, Any]]]:
    run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
    deck = run.get("deck", []) if isinstance(run.get("deck"), list) else []
    return _counter_from_cards(deck)


def _state_fingerprint(state: dict[str, Any], hand_counter: Counter[str]) -> str:
    combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
    player = combat.get("player", {}) if isinstance(combat.get("player"), dict) else {}
    enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
    enemy_bits: list[str] = []
    for enemy in enemies:
        if not isinstance(enemy, dict):
            continue
        name = str(enemy.get("name", "")).strip()
        hp = enemy.get("current_hp")
        block = enemy.get("block")
        alive = bool(enemy.get("is_alive", True))
        enemy_bits.append(f"{name}|{hp}|{block}|{1 if alive else 0}")
    hand_bits = [f"{key}:{value}" for key, value in sorted(hand_counter.items())]
    parts = [
        str(_state_turn(state)),
        str(player.get("current_hp")),
        str(player.get("block")),
        str(player.get("energy")),
        "|".join(sorted(enemy_bits)),
        "|".join(hand_bits),
    ]
    return "||".join(parts)


def _candidate_signature(candidate: dict[str, Any]) -> str:
    raw_card_id = str(candidate.get("card_id", "") or candidate.get("card_name", "")).strip()
    upgraded = bool(candidate.get("upgraded", False))
    base = _normalize_text(raw_card_id or "unknown_card")
    return f"{base}|u{1 if upgraded else 0}"


def _card_type_from_signature(signature: str, exemplars: dict[str, dict[str, Any]]) -> str:
    exemplar = exemplars.get(signature, {})
    return str(exemplar.get("card_type", "") or "").strip().upper()


def _card_cost_from_signature(signature: str, exemplars: dict[str, dict[str, Any]]) -> int | None:
    exemplar = exemplars.get(signature, {})
    cost = exemplar.get("cost")
    return cost if isinstance(cost, int) else None


def _candidate_exhaust_kind(candidate: dict[str, Any] | None, signature: str, exemplars: dict[str, dict[str, Any]]) -> str:
    candidate_dict = candidate if isinstance(candidate, dict) else {}
    exemplar = exemplars.get(signature, {})
    joined = " ".join(
        [
            str(candidate_dict.get("card_id", "") or ""),
            str(candidate_dict.get("card_name", "") or ""),
            str(exemplar.get("card_id", "") or ""),
            str(exemplar.get("name", "") or ""),
        ]
    )
    normalized = _normalize_text(joined)
    if any(token in normalized for token in SELF_EXHAUST_HINTS):
        return "self"
    if any(token in normalized for token in OTHER_EXHAUST_HINTS):
        return "other"
    return ""


def _candidate_matches_energy(candidate: dict[str, Any], next_energy: int | None) -> float:
    if not isinstance(next_energy, int):
        return 0.0
    preview = candidate.get("preview", {}) if isinstance(candidate.get("preview"), dict) else {}
    remaining_energy = preview.get("remaining_energy")
    if isinstance(remaining_energy, int) and remaining_energy == next_energy:
        return 1.0
    return 0.0


def _candidate_energy_cost(candidate: dict[str, Any]) -> int | None:
    preview = candidate.get("preview", {}) if isinstance(candidate.get("preview"), dict) else {}
    return preview.get("energy_cost") if isinstance(preview.get("energy_cost"), int) else None


def _find_play_sequence(
    removed: Counter[str],
    previous_candidates: list[dict[str, Any]],
    previous_energy: int | None,
    next_state: dict[str, Any],
    exemplars: dict[str, dict[str, Any]],
) -> list[tuple[str, dict[str, Any]]]:
    next_energy = _player_energy(next_state)
    energy_delta = None
    if isinstance(previous_energy, int) and isinstance(next_energy, int):
        energy_delta = max(0, previous_energy - next_energy)

    ranked: list[tuple[float, str, dict[str, Any], int | None]] = []
    for candidate in list(previous_candidates or []):
        if not isinstance(candidate, dict):
            continue
        if str(candidate.get("action_name", "")).strip() != "play_card":
            continue
        signature = _candidate_signature(candidate)
        if removed.get(signature, 0) <= 0:
            continue
        cost = _candidate_energy_cost(candidate)
        score = 2.0 + _candidate_matches_energy(candidate, next_energy)
        if isinstance(energy_delta, int) and isinstance(cost, int) and cost == energy_delta:
            score += 1.5
        ranked.append((score, signature, candidate, cost))

    if not ranked:
        if isinstance(energy_delta, int) and energy_delta > 0 and _counter_total(removed) >= 1:
            removed_signatures = []
            for signature, count in removed.items():
                for _ in range(int(count)):
                    removed_signatures.append(signature)
            if len(removed_signatures) >= 2:
                best_pair: list[tuple[str, dict[str, Any]]] = []
                for left_index, left_signature in enumerate(removed_signatures):
                    left_cost = _card_cost_from_signature(left_signature, exemplars)
                    if not isinstance(left_cost, int):
                        continue
                    if left_cost == energy_delta:
                        return [(left_signature, {})]
                    for right_index in range(left_index + 1, len(removed_signatures)):
                        right_signature = removed_signatures[right_index]
                        right_cost = _card_cost_from_signature(right_signature, exemplars)
                        if not isinstance(right_cost, int):
                            continue
                        if left_cost + right_cost == energy_delta:
                            best_pair = [(left_signature, {}), (right_signature, {})]
                            break
                    if best_pair:
                        return best_pair
        for signature, count in removed.items():
            if count > 0:
                return [(signature, {})]
        return []

    if isinstance(energy_delta, int) and energy_delta > 0 and _counter_total(removed) >= 2:
        best_combo: list[tuple[str, dict[str, Any]]] = []
        best_score = -1.0
        for left_index, (_, left_signature, left_candidate, left_cost) in enumerate(ranked):
            for right_index in range(left_index + 1, len(ranked)):
                _, right_signature, right_candidate, right_cost = ranked[right_index]
                if not isinstance(left_cost, int) or not isinstance(right_cost, int):
                    continue
                if left_cost + right_cost != energy_delta:
                    continue
                needed = Counter({left_signature: 1, right_signature: 1})
                if any(needed[key] > removed.get(key, 0) for key in needed):
                    continue
                combo_score = 5.0
                if left_signature != right_signature:
                    combo_score += 0.5
                if combo_score > best_score:
                    best_score = combo_score
                    best_combo = [
                        (left_signature, left_candidate),
                        (right_signature, right_candidate),
                    ]
        if best_combo:
            return best_combo

    ranked.sort(key=lambda item: item[0], reverse=True)
    best_signature, best_candidate = ranked[0][1], ranked[0][2]
    return [(best_signature, best_candidate)]


class CombatPileMemoryTracker:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._active = False
        self._character_id = ""
        self._floor: int | None = None
        self._deck_signature: tuple[tuple[str, int], ...] = ()
        self._enemy_names: tuple[str, ...] = ()
        self._turn: int | None = None
        self._hand: Counter[str] = Counter()
        self._draw: Counter[str] = Counter()
        self._discard: Counter[str] = Counter()
        self._exhaust: Counter[str] = Counter()
        self._active_cards: Counter[str] = Counter()
        self._exemplars: dict[str, dict[str, Any]] = {}
        self._history_depth = 0
        self._exact = False
        self._cold_start = True
        self._notes: list[str] = []
        self._prev_fingerprint = ""
        self._prev_candidates: list[dict[str, Any]] = []
        self._prev_energy: int | None = None

    def _remember_exemplars(self, *collections: dict[str, dict[str, Any]]) -> None:
        for collection in collections:
            for signature, exemplar in dict(collection or {}).items():
                if not signature:
                    continue
                self._exemplars[signature] = deepcopy(exemplar)

    def _same_session(self, state: dict[str, Any], deck_counter: Counter[str]) -> bool:
        if not self._active:
            return False

        run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
        character_id = str(run.get("character_id", "") or "").strip()
        if character_id and self._character_id and character_id != self._character_id:
            return False

        floor = _state_floor(state)
        if isinstance(floor, int) and isinstance(self._floor, int) and floor != self._floor:
            return False

        deck_signature = tuple(sorted((key, int(value)) for key, value in deck_counter.items() if int(value) > 0))
        if deck_signature != self._deck_signature:
            return False

        current_turn = _state_turn(state)
        if isinstance(current_turn, int) and isinstance(self._turn, int):
            if current_turn < self._turn:
                return False
            if current_turn == 1 and self._turn >= 1 and _enemy_names(state) != self._enemy_names:
                return False

        return True

    def _consume_drawn_cards(self, drawn: Counter[str]) -> None:
        for signature, count in list(drawn.items()):
            need = int(count)
            while need > 0:
                available = int(self._draw.get(signature, 0))
                if available >= need:
                    self._draw[signature] -= need
                    if self._draw[signature] <= 0:
                        del self._draw[signature]
                    need = 0
                    break
                if available > 0:
                    need -= available
                    del self._draw[signature]
                if _counter_total(self._draw) <= 0 and _counter_total(self._discard) > 0:
                    self._draw.update(self._discard)
                    self._discard.clear()
                    self._notes.append("reshuffled_discard_into_draw")
                    continue
                self._exact = False
                self._notes.append("observed_draw_not_found_in_known_draw_pile")
                break

    def _start_session(
        self,
        state: dict[str, Any],
        deck_counter: Counter[str],
        hand_counter: Counter[str],
        exemplars: dict[str, dict[str, Any]],
        *,
        current_candidates: list[dict[str, Any]] | None,
    ) -> None:
        self.reset()
        run = state.get("run", {}) if isinstance(state.get("run"), dict) else {}
        self._active = True
        self._character_id = str(run.get("character_id", "") or "").strip()
        self._floor = _state_floor(state)
        self._deck_signature = tuple(sorted((key, int(value)) for key, value in deck_counter.items() if int(value) > 0))
        self._enemy_names = _enemy_names(state)
        self._turn = _state_turn(state)
        self._hand = _counter_copy(hand_counter)
        self._draw = _counter_subtract(deck_counter, hand_counter)
        self._discard = Counter()
        self._exhaust = Counter()
        self._active_cards = Counter()
        self._history_depth = 1
        self._exact = True
        self._cold_start = False
        self._remember_exemplars(exemplars)

        current_turn = _state_turn(state)
        hand_total = _counter_total(hand_counter)
        current_energy = _player_energy(state)
        max_energy = _player_max_energy(state)
        if current_turn is None or current_turn > 1:
            self._exact = False
            self._cold_start = True
            self._notes.append("session_started_after_turn_one")
        elif hand_total <= 0:
            self._exact = False
            self._cold_start = True
            self._notes.append("session_started_without_visible_hand")
        elif isinstance(current_energy, int) and isinstance(max_energy, int) and current_energy < max_energy:
            self._exact = False
            self._cold_start = True
            self._notes.append("session_started_mid_turn")

        self._prev_fingerprint = _state_fingerprint(state, hand_counter)
        self._prev_candidates = [deepcopy(candidate) for candidate in list(current_candidates or []) if isinstance(candidate, dict)]
        self._prev_energy = _player_energy(state)

    def _advance_same_turn(
        self,
        *,
        current_hand: Counter[str],
        next_state: dict[str, Any],
    ) -> None:
        previous_hand = _counter_copy(self._hand)
        removed = _counter_subtract(previous_hand, current_hand)
        play_sequence = _find_play_sequence(removed, self._prev_candidates, self._prev_energy, next_state, self._exemplars)

        routed_removed = Counter()
        for played_signature, _ in play_sequence:
            routed_removed[played_signature] += 1
            removed[played_signature] -= 1
            if removed[played_signature] <= 0:
                removed.pop(played_signature, None)

        remaining_after_removed = _counter_subtract(previous_hand, routed_removed)
        remaining_after_removed = _counter_subtract(remaining_after_removed, removed)
        drawn = _counter_subtract(current_hand, remaining_after_removed)
        self._consume_drawn_cards(drawn)

        for played_signature, played_candidate in play_sequence:
            played_type = _card_type_from_signature(played_signature, self._exemplars)
            exhaust_kind = _candidate_exhaust_kind(played_candidate, played_signature, self._exemplars)
            if played_type == "POWER":
                self._active_cards[played_signature] += 1
            elif exhaust_kind == "self":
                self._exhaust[played_signature] += 1
            else:
                self._discard[played_signature] += 1

        if play_sequence and removed:
            last_signature, last_candidate = play_sequence[-1]
            exhaust_kind = _candidate_exhaust_kind(last_candidate, last_signature, self._exemplars)
            if exhaust_kind == "other":
                self._exhaust.update(removed)
            else:
                self._discard.update(removed)
                self._exact = False
                self._notes.append("same_turn_multi_card_removal_was_approximated")
        elif removed:
            self._discard.update(removed)
            self._exact = False
            self._notes.append("same_turn_play_inference_failed")

    def _advance_turn(
        self,
        *,
        current_hand: Counter[str],
        deck_counter: Counter[str],
    ) -> None:
        previous_hand = _counter_copy(self._hand)
        persisted = _counter_intersection(previous_hand, current_hand)
        discarded = _counter_subtract(previous_hand, persisted)
        if discarded:
            self._discard.update(discarded)
        drawn = _counter_subtract(current_hand, persisted)
        self._consume_drawn_cards(drawn)

        occupied = _counter_update_many(current_hand, self._discard, self._exhaust, self._active_cards)
        if not _counter_fits_within(deck_counter, occupied):
            self._exact = False
            self._notes.append("turn_start_reconcile_failed")
            return

        reconciled_draw = _counter_subtract(deck_counter, occupied)
        if reconciled_draw != self._draw:
            self._draw = reconciled_draw
            if not any(
                note in self._notes
                for note in (
                    "same_turn_multi_card_removal_was_approximated",
                    "same_turn_play_inference_failed",
                    "session_started_after_turn_one",
                    "session_started_without_visible_hand",
                    "session_started_mid_turn",
                )
            ):
                self._exact = True
            self._notes.append("turn_start_reconciled_from_full_deck")

    def _serialize_zone(self, counter: Counter[str], zone: str) -> list[dict[str, Any]]:
        cards: list[dict[str, Any]] = []
        for signature, count in sorted(counter.items()):
            exemplar = dict(self._exemplars.get(signature, {}) or {})
            for _ in range(int(count)):
                cards.append(
                    {
                        "zone": zone,
                        "card_id": str(exemplar.get("card_id", "") or ""),
                        "name": str(exemplar.get("name", "") or ""),
                        "card_type": str(exemplar.get("card_type", "") or ""),
                        "target_type": str(exemplar.get("target_type", "") or ""),
                        "rarity": str(exemplar.get("rarity", "") or ""),
                        "energy_cost": exemplar.get("cost"),
                        "upgraded": bool(exemplar.get("upgraded", False)),
                        "base_damage": exemplar.get("base_damage"),
                        "base_block": exemplar.get("base_block"),
                        "keywords": list(exemplar.get("keywords", []) or []),
                        "tags": list(exemplar.get("tags", []) or []),
                    }
                )
        return cards

    def export(self) -> dict[str, Any]:
        return {
            "source": "combat_pile_memory_tracker" if self._active else "unavailable",
            "exact": bool(self._exact),
            "cold_start": bool(self._cold_start),
            "history_depth": int(self._history_depth),
            "notes": list(self._notes[-8:]),
            "draw_count": _counter_total(self._draw),
            "discard_count": _counter_total(self._discard),
            "exhaust_count": _counter_total(self._exhaust),
            "draw_cards": self._serialize_zone(self._draw, "draw_pile"),
            "discard_cards": self._serialize_zone(self._discard, "discard_pile"),
            "exhaust_cards": self._serialize_zone(self._exhaust, "exhaust_pile"),
        }

    def observe(
        self,
        state: dict[str, Any],
        *,
        current_candidates: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if str(state.get("screen", "UNKNOWN")).upper() != "COMBAT":
            self.reset()
            return self.export()

        deck_counter, deck_exemplars = _deck_counter(state)
        hand_counter, hand_exemplars = _hand_counter(state)
        self._remember_exemplars(deck_exemplars, hand_exemplars)

        if not self._same_session(state, deck_counter):
            self._start_session(
                state,
                deck_counter,
                hand_counter,
                {**deck_exemplars, **hand_exemplars},
                current_candidates=current_candidates,
            )
            return self.export()

        fingerprint = _state_fingerprint(state, hand_counter)
        if fingerprint != self._prev_fingerprint:
            current_turn = _state_turn(state)
            if isinstance(current_turn, int) and isinstance(self._turn, int) and current_turn > self._turn:
                self._advance_turn(current_hand=hand_counter, deck_counter=deck_counter)
            else:
                self._advance_same_turn(current_hand=hand_counter, next_state=state)
            self._history_depth += 1
            self._hand = _counter_copy(hand_counter)
            self._turn = current_turn
            self._prev_fingerprint = fingerprint
            self._prev_energy = _player_energy(state)

        self._prev_candidates = [deepcopy(candidate) for candidate in list(current_candidates or []) if isinstance(candidate, dict)]
        if fingerprint == self._prev_fingerprint:
            self._prev_energy = _player_energy(state)
        return self.export()


_LIVE_TRACKER = CombatPileMemoryTracker()


def observe_live_combat_piles(
    state: dict[str, Any],
    *,
    current_candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return _LIVE_TRACKER.observe(state, current_candidates=current_candidates)


def reset_live_combat_pile_memory() -> None:
    _LIVE_TRACKER.reset()


__all__ = [
    "CombatPileMemoryTracker",
    "observe_live_combat_piles",
    "reset_live_combat_pile_memory",
]
