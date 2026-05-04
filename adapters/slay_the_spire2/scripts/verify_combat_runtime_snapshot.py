from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"

if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

from combat_runtime import _build_combat_view, _card_energy_cost  # noqa: E402
from scene_objects import build_combat_scene_state  # noqa: E402
import skills  # noqa: E402


def load_state(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object root.")
    state = payload.get("state", payload)
    if not isinstance(state, dict):
        raise ValueError(f"{path} does not contain a valid state payload.")
    return state


def _check(condition: bool, message: str, *, errors: list[str]) -> None:
    if not condition:
        errors.append(message)


def find_fixture(directory: str, pattern: str) -> Path:
    fixture = next((ADAPTER_DIR / "fixtures" / directory).glob(pattern), None)
    if fixture is None:
        raise FileNotFoundError(f"Missing fixture matching {directory}/{pattern}")
    return fixture


def find_power_snapshot_fixture() -> Path:
    benchmarks_dir = ADAPTER_DIR / "fixtures" / "combat_benchmarks"
    preferred = sorted(benchmarks_dir.glob("*e1aca5fd.json"))
    candidates = preferred or sorted(benchmarks_dir.glob("*.json"))

    for path in candidates:
        try:
            state = load_state(path)
            scene = build_combat_scene_state(state).to_dict()
        except Exception:
            continue

        player = dict(scene.get("player", {}) or {})
        enemies = list(scene.get("enemies", []) or [])
        enemy0 = dict(enemies[0] or {}) if enemies else {}
        player_powers = len(player.get("powers", []) or [])
        enemy_powers = len(enemy0.get("powers", []) or [])
        if player_powers >= 3 and enemy_powers >= 1:
            return path

    raise FileNotFoundError(
        "Missing a combat_benchmarks fixture with both player and enemy powers for power snapshot verification."
    )


def check_single_enemy_fixture() -> list[str]:
    errors: list[str] = []
    state = load_state(ADAPTER_DIR / "fixtures" / "captured" / "act2_reptomancer_turn3.json")
    scene = build_combat_scene_state(state).to_dict()
    view = _build_combat_view(state)
    first_hand = dict(scene.get("hand", [{}])[0] or {})

    _check(len(scene.get("hand", []) or []) == 5, "single-enemy fixture should expose 5 hand cards", errors=errors)
    _check(len(scene.get("playable_cards", []) or []) == 4, "single-enemy fixture should expose 4 playable cards", errors=errors)
    _check(len(scene.get("enemies", []) or []) == 1, "single-enemy fixture should expose 1 enemy", errors=errors)
    _check(scene.get("incoming_damage") == 12, "single-enemy fixture should report 12 incoming damage", errors=errors)
    _check(first_hand.get("card_id") == "DEFEND_IRONCLAD", "first hand card should preserve card_id", errors=errors)
    _check(first_hand.get("energy_cost") == 1, "first hand card should preserve visible energy cost", errors=errors)
    _check(first_hand.get("playable") is True, "first hand card should preserve playable flag", errors=errors)
    _check(first_hand.get("requires_target") is False, "defend should not require a target", errors=errors)
    _check(view.get("incoming_damage") == scene.get("incoming_damage"), "combat view and scene should agree on incoming damage", errors=errors)
    _check(len(view.get("playable_cards", []) or []) == len(scene.get("playable_cards", []) or []), "combat view and scene should agree on playable count", errors=errors)
    return errors


def check_multi_enemy_fixture() -> list[str]:
    errors: list[str] = []
    state = load_state(ADAPTER_DIR / "fixtures" / "captured" / "act2_reptomancer_t3.json")
    scene = build_combat_scene_state(state).to_dict()
    enemies = list(scene.get("enemies", []) or [])

    _check(len(enemies) == 3, "multi-enemy fixture should keep all 3 alive enemies", errors=errors)
    _check(scene.get("incoming_damage") == 4, "multi-enemy fixture should sum only visible attack damage", errors=errors)
    _check(any(enemy.get("name") == "树枝史莱姆（小）" for enemy in enemies), "multi-enemy fixture should preserve enemy names", errors=errors)
    _check(all("intents" in enemy for enemy in enemies), "multi-enemy fixture enemies should retain intents", errors=errors)
    return errors


def check_missing_card_id_fixture() -> list[str]:
    errors: list[str] = []
    state = load_state(
        ADAPTER_DIR
        / "fixtures"
        / "combat_encounter_benchmarks"
        / "time_eater_time_eater_turn_3_combat_time_eater_prefers_single_card_value_attack.json"
    )
    scene = build_combat_scene_state(state).to_dict()
    view = _build_combat_view(state)
    first_hand = dict(scene.get("hand", [{}])[0] or {})
    first_view = dict(view.get("hand", [{}])[0] or {})

    _check(first_hand.get("name") == "Anger", "missing-card-id fixture should preserve card name", errors=errors)
    _check(first_hand.get("card_id") == "Anger", "missing-card-id fixture should backfill a stable card_id", errors=errors)
    _check(first_hand.get("requires_target") is True, "anger should require a target", errors=errors)
    _check(first_hand.get("valid_target_indices") == [0], "anger should preserve valid target indices", errors=errors)
    _check(first_view.get("card_id") == first_hand.get("card_id"), "combat view should reuse the same resolved card_id", errors=errors)
    _check(view.get("incoming_damage") == 0, "non-attack intents should not inflate incoming damage", errors=errors)
    return errors


def synthetic_x_cost_state() -> dict[str, Any]:
    return {
        "screen": "COMBAT",
        "turn": 9,
        "available_actions": ["play_card", "end_turn"],
        "run": {
            "character_id": "ironclad",
            "character_name": "Ironclad",
            "current_hp": 55,
            "max_hp": 80,
            "floor": 7,
            "deck": [{"name": "Whirlwind"}, {"name": "Strike"}],
            "relics": [{"relic_id": "BURNING_BLOOD", "name": "Burning Blood"}, "Anchor"],
        },
        "combat": {
            "player": {
                "current_hp": 55,
                "max_hp": 80,
                "energy": 3,
                "max_energy": 4,
                "block": 5,
            },
            "draw_pile_count": 11,
            "discard_pile": {"count": 4},
            "exhaust_pile": {"cards": [{"name": "Wound"}]},
            "hand": [
                {
                    "index": 0,
                    "card_id": "WHIRLWIND",
                    "name": "Whirlwind",
                    "cost": "X",
                    "playable": True,
                    "requires_target": False,
                    "target_type": "AllEnemy",
                },
                {
                    "index": 1,
                    "name": "Ghost Swing",
                    "card_type": "Attack",
                    "playable": True,
                    "requires_target": True,
                    "valid_target_indices": [0],
                },
            ],
            "enemies": [
                {
                    "index": 0,
                    "name": "Cultist",
                    "enemy_id": "cultist",
                    "current_hp": 48,
                    "max_hp": 48,
                    "is_alive": True,
                    "is_hittable": True,
                    "intents": [{"intent_type": "Attack", "total_damage": 6}],
                }
            ],
        },
    }


def check_synthetic_cost_fallbacks() -> list[str]:
    errors: list[str] = []
    state = synthetic_x_cost_state()
    scene = build_combat_scene_state(state).to_dict()
    view = _build_combat_view(state)
    hand = list(view.get("hand", []) or [])

    _check(len(hand) == 2, "synthetic fixture should expose both hand cards", errors=errors)
    _check(hand[0].get("has_x_cost") is True, "x-cost card should preserve has_x_cost", errors=errors)
    _check(_card_energy_cost(hand[0], view.get("energy")) == 3, "x-cost card should resolve to current energy", errors=errors)
    _check(hand[1].get("energy_cost") is None, "hidden-cost playable card should keep unknown visible cost", errors=errors)
    _check(_card_energy_cost(hand[1], view.get("energy")) == 1, "hidden-cost playable card should use conservative fallback cost", errors=errors)
    _check(scene.get("incoming_damage") == 6, "synthetic fixture should preserve incoming damage", errors=errors)
    _check(len(scene.get("playable_cards", []) or []) == 2, "synthetic fixture should preserve playable cards", errors=errors)
    return errors


def check_shared_meta_fields() -> list[str]:
    errors: list[str] = []
    state = synthetic_x_cost_state()
    scene = build_combat_scene_state(state).to_dict()
    view = _build_combat_view(state)
    payload = skills.query_combat_rl_state(request_state=state)
    observation = dict(payload.get("observation", {}) or {})
    scalars = dict(observation.get("scalars", {}) or {})

    _check(scene.get("turn") == 9, "scene state should preserve combat turn", errors=errors)
    _check(scene.get("max_energy") == 4, "scene state should preserve max energy", errors=errors)
    _check(scene.get("relics") == ["Burning Blood", "Anchor"], "scene state should preserve normalized relic names", errors=errors)
    _check(scene.get("piles") == {"draw": 11, "discard": 4, "exhaust": 1}, "scene state should preserve pile counts", errors=errors)
    _check(view.get("turn") == scene.get("turn"), "combat view should reuse shared turn", errors=errors)
    _check(view.get("max_energy") == scene.get("max_energy"), "combat view should reuse shared max energy", errors=errors)
    _check(view.get("relics") == scene.get("relics"), "combat view should reuse shared relics", errors=errors)
    _check(view.get("piles") == scene.get("piles"), "combat view should reuse shared pile counts", errors=errors)
    _check(scalars.get("turn") == 9.0, "rl observation should reuse shared turn", errors=errors)
    _check(scalars.get("draw_pile_count") == 11.0, "rl observation should reuse shared draw pile count", errors=errors)
    _check(scalars.get("discard_pile_count") == 4.0, "rl observation should reuse shared discard pile count", errors=errors)
    _check(scalars.get("exhaust_pile_count") == 1.0, "rl observation should reuse shared exhaust pile count", errors=errors)
    _check(observation.get("relics", {}).get("names") == ["Burning Blood", "Anchor"], "rl observation should reuse shared relic names", errors=errors)
    _check(observation.get("player", {}).get("max_energy") == 4, "rl observation should reuse shared max energy", errors=errors)
    return errors


def check_rl_bundle_fixture() -> list[str]:
    errors: list[str] = []
    state = load_state(
        ADAPTER_DIR
        / "fixtures"
        / "combat_encounter_benchmarks"
        / "time_eater_time_eater_turn_3_combat_time_eater_prefers_single_card_value_attack.json"
    )
    payload = skills.query_combat_rl_state(request_state=state)
    observation = dict(payload.get("observation", {}) or {})
    hand = list(observation.get("hand", []) or [])
    candidates = list(payload.get("candidates", []) or [])

    _check(payload.get("phase") == "COMBAT", "rl bundle should stay in combat phase", errors=errors)
    _check(len(hand) == 2, "rl bundle should preserve hand entries from shared scene state", errors=errors)
    _check(bool(hand) and hand[0].get("card_id") == "Anger", "rl bundle should preserve resolved card_id", errors=errors)
    _check(bool(hand) and hand[0].get("requires_target") is True, "rl bundle should preserve targeting requirements", errors=errors)
    _check(bool(candidates), "rl bundle should still produce candidates", errors=errors)
    if candidates:
        _check(
            any(candidate.get("target_index") == 0 for candidate in candidates if candidate.get("action_name") == "play_card"),
            "rl bundle should still produce targeted play_card candidates",
            errors=errors,
        )
    return errors


def check_turn_plan_projection() -> list[str]:
    errors: list[str] = []
    state = synthetic_x_cost_state()
    plan = skills.query_combat_turn_plan(request_state=state, max_steps=2)
    steps = list(plan.get("steps", []) or [])
    scene_state = dict(plan.get("scene_state", {}) or {})

    _check(plan.get("phase") == "COMBAT", "turn plan should stay in combat phase", errors=errors)
    _check(len(steps) == 2, "turn plan should produce two projected steps for the synthetic fixture", errors=errors)
    if steps:
        _check("reason" in steps[0] and "confidence" in steps[0], "turn plan steps should reuse normalized step payloads", errors=errors)
    _check(plan.get("remaining_energy") == 0, "turn plan should preserve projected remaining energy", errors=errors)
    _check(plan.get("projected_unblocked") == 1, "turn plan should preserve projected unblocked damage", errors=errors)
    _check(scene_state.get("turn") == 9, "turn plan response should preserve shared scene turn", errors=errors)
    _check(scene_state.get("max_energy") == 4, "turn plan response should preserve shared max energy", errors=errors)
    _check(scene_state.get("relics") == ["Burning Blood", "Anchor"], "turn plan response should preserve shared relics", errors=errors)
    return errors


def check_power_snapshot_fixture() -> list[str]:
    errors: list[str] = []
    fixture = find_power_snapshot_fixture()
    state = load_state(fixture)
    scene = build_combat_scene_state(state).to_dict()
    payload = skills.query_combat_rl_state(request_state=state)
    observation = dict(payload.get("observation", {}) or {})
    player = dict(scene.get("player", {}) or {})
    enemies = list(scene.get("enemies", []) or [])
    player_summary = dict(observation.get("player", {}).get("power_summary", {}) or {})
    enemy_summary = dict((observation.get("enemies", [{}])[0] or {}).get("power_summary", {}) or {})
    dexterity = player_summary.get("dexterity")
    enemy_total = enemy_summary.get("total_count")

    _check(len(player.get("powers", []) or []) == 3, "power fixture should preserve player power list in scene state", errors=errors)
    _check(len(enemies) == 1 and len((enemies[0] or {}).get("powers", []) or []) == 1, "power fixture should preserve enemy powers in scene state", errors=errors)
    _check(isinstance(dexterity, (int, float)), "rl observation should provide a numeric player dexterity summary", errors=errors)
    if isinstance(dexterity, (int, float)):
        _check(float(dexterity) >= 0.0, "rl observation dexterity summary should remain non-negative", errors=errors)
    _check(isinstance(enemy_total, (int, float)), "rl observation should provide enemy power count summary", errors=errors)
    if isinstance(enemy_total, (int, float)):
        _check(float(enemy_total) >= 1.0, "rl observation enemy power count summary should remain >= 1", errors=errors)
    return errors


def main() -> int:
    checks: list[tuple[str, Callable[[], list[str]]]] = [
        ("single_enemy_fixture", check_single_enemy_fixture),
        ("multi_enemy_fixture", check_multi_enemy_fixture),
        ("missing_card_id_fixture", check_missing_card_id_fixture),
        ("synthetic_cost_fallbacks", check_synthetic_cost_fallbacks),
        ("shared_meta_fields", check_shared_meta_fields),
        ("rl_bundle_fixture", check_rl_bundle_fixture),
        ("turn_plan_projection", check_turn_plan_projection),
        ("power_snapshot_fixture", check_power_snapshot_fixture),
    ]

    failures = 0
    for name, check in checks:
        errors = check()
        if errors:
            failures += 1
            print(f"[FAIL] {name}")
            for error in errors:
                print(f"  - {error}")
        else:
            print(f"[PASS] {name}")

    print(f"\nSummary: {len(checks) - failures}/{len(checks)} checks passed.")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
