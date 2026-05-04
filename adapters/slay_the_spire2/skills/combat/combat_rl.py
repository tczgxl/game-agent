from __future__ import annotations

import importlib.util
import json
import math
import os
from pathlib import Path
from typing import Any

import numpy as np

from combat_encounter_profile import detect_encounter_profile_from_candidates
from combat_pile_memory import observe_live_combat_piles, reset_live_combat_pile_memory
from deck_ops import build_runtime_deck
from scene_objects import build_combat_scene_state


OBSERVATION_FEATURE_NAMES = [
    "turn",
    "floor",
    "player_current_hp",
    "player_max_hp",
    "player_hp_ratio",
    "player_block",
    "player_energy",
    "incoming_damage",
    "visible_unblocked_gap",
    "enemy_count",
    "attacker_count",
    "hand_count",
    "playable_count",
    "attack_cards_in_hand",
    "skill_cards_in_hand",
    "power_cards_in_hand",
    "total_playable_damage",
    "total_playable_block",
    "lowest_enemy_hp",
    "highest_enemy_hp",
    "highest_intent_damage",
    "deck_size",
    "player_max_energy",
    "relic_count",
    "draw_pile_count",
    "discard_pile_count",
    "exhaust_pile_count",
    "player_power_count",
    "player_buff_count",
    "player_debuff_count",
    "player_strength",
    "player_dexterity",
    "player_artifact",
    "player_vulnerable",
    "player_weak",
    "player_frail",
    "player_poison",
    "enemy_power_count_total",
    "enemy_buff_count_total",
    "enemy_debuff_count_total",
    "enemy_strength_total",
    "enemy_artifact_total",
    "enemy_vulnerable_total",
    "enemy_weak_total",
    "enemy_poison_total",
    "enemy_has_skill_tax",
    "enemy_has_card_count_tax",
    "encounter_is_guardian_setup_window",
    "encounter_is_lagavulin_setup_window",
    "encounter_is_champ_setup_window",
    "encounter_is_time_eater",
    "encounter_is_slime_boss",
]

CANDIDATE_FEATURE_NAMES = [
    "is_end_turn",
    "is_play_card",
    "card_cost",
    "card_damage",
    "card_block",
    "projected_damage",
    "projected_block_delta",
    "projected_self_damage",
    "projected_unblocked_after",
    "gap_reduction",
    "gap_remaining_ratio",
    "post_gap_leq_one",
    "post_gap_zero",
    "projected_kill_count",
    "projected_prevented_damage",
    "remaining_energy",
    "local_confidence",
    "targets_all_enemies",
    "requires_target",
    "is_attack",
    "is_skill",
    "is_power",
    "target_current_hp",
    "target_remaining_hp_after",
    "target_damage_ratio",
    "target_intent_damage",
    "target_is_attacker",
    "projected_split_triggered",
    "skill_tax_attack",
    "skill_tax_skill",
]

STATE_TRUE_RL_HINT_KEY = "_ow_true_rl_capture"


BUFF_POWER_IDS = {
    "artifact",
    "barricade",
    "buffer",
    "dexterity",
    "enrage",
    "flight",
    "focus",
    "intangible",
    "mantra",
    "metallicize",
    "minion",
    "platedarmor",
    "regeneration",
    "regen",
    "ritual",
    "sharp_hide",
    "strength",
    "thorns",
}


DEBUFF_POWER_IDS = {
    "constricted",
    "entangled",
    "frail",
    "hex",
    "lockon",
    "lose_dexterity",
    "lose_strength",
    "nodraw",
    "poison",
    "vulnerable",
    "weak",
}


TRACKED_POWER_FEATURES = (
    "strength",
    "dexterity",
    "artifact",
    "vulnerable",
    "weak",
    "frail",
    "poison",
)


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def _coerce_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return default


def _round_float(value: Any, digits: int = 4) -> float:
    return round(_coerce_float(value), digits)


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


def _normalize_action_payload(action_name: str, card_index: int | None, target_index: int | None) -> dict[str, Any]:
    payload = {"action_name": str(action_name or "").strip()}
    if isinstance(card_index, int):
        payload["card_index"] = card_index
    if isinstance(target_index, int):
        payload["target_index"] = target_index
    return payload


def _first_int(*values: Any) -> int | None:
    for value in values:
        if isinstance(value, int):
            return value
    return None


def _normalize_relic_name(relic: Any) -> str:
    if isinstance(relic, dict):
        for key in ("name", "id", "relic_id", "label", "key"):
            value = str(relic.get(key, "") or "").strip()
            if value:
                return value
        return ""
    return str(relic or "").strip()


def _canonical_power_id(value: Any) -> str:
    normalized = _normalize_text(value)
    if not normalized:
        return ""

    if "losestrength" in normalized:
        return "lose_strength"
    if "losedexterity" in normalized:
        return "lose_dexterity"
    if "strength" in normalized:
        return "strength"
    if "dexterity" in normalized:
        return "dexterity"
    if "artifact" in normalized:
        return "artifact"
    if "vulnerable" in normalized or normalized == "vuln":
        return "vulnerable"
    if "weak" in normalized:
        return "weak"
    if "frail" in normalized:
        return "frail"
    if "poison" in normalized:
        return "poison"
    if "lockon" in normalized:
        return "lockon"
    if "constricted" in normalized:
        return "constricted"
    if "entangled" in normalized:
        return "entangled"
    if "hex" in normalized:
        return "hex"
    if "nodraw" in normalized:
        return "nodraw"
    if "ritual" in normalized:
        return "ritual"
    if "metallicize" in normalized:
        return "metallicize"
    if "platedarmor" in normalized:
        return "platedarmor"
    if "thorns" in normalized:
        return "thorns"
    if "barricade" in normalized:
        return "barricade"
    if "buffer" in normalized:
        return "buffer"
    if "flight" in normalized:
        return "flight"
    if "focus" in normalized:
        return "focus"
    if "mantra" in normalized:
        return "mantra"
    if "intangible" in normalized:
        return "intangible"
    if "regen" in normalized or "regeneration" in normalized:
        return "regeneration"
    if "minion" in normalized:
        return "minion"
    if "enrage" in normalized:
        return "enrage"
    if "sharphide" in normalized:
        return "sharp_hide"
    return normalized


def _infer_power_kind(canonical_id: str, raw_type: Any = None, forced_kind: str = "") -> str:
    normalized_forced = _normalize_text(forced_kind)
    if normalized_forced in {"buff", "debuff"}:
        return normalized_forced

    normalized_type = _normalize_text(raw_type)
    if normalized_type in {"buff", "debuff"}:
        return normalized_type
    if normalized_type.endswith("buff"):
        return "buff"
    if normalized_type.endswith("debuff"):
        return "debuff"

    if canonical_id in BUFF_POWER_IDS:
        return "buff"
    if canonical_id in DEBUFF_POWER_IDS:
        return "debuff"
    return ""


def _normalize_power_entry(entry: Any, forced_kind: str = "") -> dict[str, Any] | None:
    if isinstance(entry, str):
        canonical_id = _canonical_power_id(entry)
        if not canonical_id:
            return None
        return {
            "id": str(entry).strip(),
            "canonical_id": canonical_id,
            "amount": 1.0,
            "kind": _infer_power_kind(canonical_id, forced_kind=forced_kind),
        }

    if not isinstance(entry, dict):
        return None

    raw_id = ""
    for key in ("id", "power_id", "powerId", "name", "power_name", "label", "key"):
        value = str(entry.get(key, "") or "").strip()
        if value:
            raw_id = value
            break
    if not raw_id:
        return None

    amount = None
    for key in ("amount", "stack", "stacks", "count", "counter", "value"):
        value = entry.get(key)
        if isinstance(value, (int, float)):
            amount = float(value)
            break
    if amount is None:
        amount = 1.0

    canonical_id = _canonical_power_id(raw_id)
    if not canonical_id:
        return None

    explicit_kind = forced_kind
    if not explicit_kind:
        if bool(entry.get("is_debuff", False)):
            explicit_kind = "debuff"
        elif bool(entry.get("is_buff", False)):
            explicit_kind = "buff"

    kind = _infer_power_kind(
        canonical_id,
        raw_type=entry.get("power_type", entry.get("type", entry.get("category"))),
        forced_kind=explicit_kind,
    )
    return {
        "id": raw_id,
        "canonical_id": canonical_id,
        "amount": amount,
        "kind": kind,
    }


def _normalize_power_collection(value: Any, forced_kind: str = "") -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if isinstance(value, list):
        for item in value:
            normalized = _normalize_power_entry(item, forced_kind=forced_kind)
            if isinstance(normalized, dict):
                entries.append(normalized)
        return entries

    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, dict):
                enriched = dict(item)
                if not any(str(enriched.get(field, "")).strip() for field in ("id", "power_id", "powerId", "name", "label", "key")):
                    enriched["id"] = key
                normalized = _normalize_power_entry(enriched, forced_kind=forced_kind)
            elif isinstance(item, (int, float)):
                normalized = _normalize_power_entry({"id": key, "amount": item}, forced_kind=forced_kind)
            else:
                normalized = _normalize_power_entry({"id": key}, forced_kind=forced_kind)
            if isinstance(normalized, dict):
                entries.append(normalized)
    return entries


def _extract_entity_powers(entity: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(entity, dict):
        return []

    seen: set[tuple[str, float, str]] = set()
    powers: list[dict[str, Any]] = []
    for key, forced_kind in (
        ("powers", ""),
        ("power_list", ""),
        ("status_effects", ""),
        ("statuses", ""),
        ("buffs", "buff"),
        ("debuffs", "debuff"),
    ):
        normalized_entries = _normalize_power_collection(entity.get(key), forced_kind=forced_kind)
        for entry in normalized_entries:
            signature = (
                str(entry.get("canonical_id", "") or ""),
                float(entry.get("amount", 0.0) or 0.0),
                str(entry.get("kind", "") or ""),
            )
            if signature in seen:
                continue
            seen.add(signature)
            powers.append(entry)
    return powers


def _summarize_powers(entries: list[dict[str, Any]]) -> dict[str, Any]:
    summary = {
        "total_count": len(entries),
        "buff_count": 0,
        "debuff_count": 0,
        "entries": [
            {
                "id": str(entry.get("id", "") or ""),
                "canonical_id": str(entry.get("canonical_id", "") or ""),
                "amount": _round_float(entry.get("amount", 0.0)),
                "kind": str(entry.get("kind", "") or ""),
            }
            for entry in entries
        ],
    }
    for feature_name in TRACKED_POWER_FEATURES:
        summary[feature_name] = 0.0

    for entry in entries:
        kind = str(entry.get("kind", "") or "")
        if kind == "buff":
            summary["buff_count"] += 1
        elif kind == "debuff":
            summary["debuff_count"] += 1

        canonical_id = str(entry.get("canonical_id", "") or "")
        if canonical_id in TRACKED_POWER_FEATURES:
            summary[canonical_id] += _coerce_float(entry.get("amount", 0.0), default=0.0)

    return summary


class LinearCandidateRanker:
    def __init__(self, config: dict[str, Any]) -> None:
        self._config = dict(config or {})
        self.name = str(self._config.get("name", "linear_candidate_ranker") or "linear_candidate_ranker")
        self.policy_type = str(self._config.get("type", "linear_candidate_ranker") or "linear_candidate_ranker")
        self.bias = _coerce_float(self._config.get("bias", 0.0))
        self.candidate_weights = {
            str(key): _coerce_float(value)
            for key, value in dict(self._config.get("candidate_weights", {}) or {}).items()
        }
        self.observation_weights = {
            str(key): _coerce_float(value)
            for key, value in dict(self._config.get("observation_weights", {}) or {}).items()
        }
        self.action_bias = {
            str(key): _coerce_float(value)
            for key, value in dict(self._config.get("action_bias", {}) or {}).items()
        }
        self.card_type_bias = {
            str(key).upper(): _coerce_float(value)
            for key, value in dict(self._config.get("card_type_bias", {}) or {}).items()
        }

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "policy_type": self.policy_type,
            "format": "json_linear_ranker",
        }

    def score_candidates(
        self,
        observation: dict[str, Any],
        candidates: list[dict[str, Any]],
        _context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        observation_scalars = dict(observation.get("scalars", {}) or {})
        scores: list[float] = []
        for candidate in candidates:
            features = dict(candidate.get("features", {}) or {})
            score = self.bias
            for feature_name, weight in self.candidate_weights.items():
                score += _coerce_float(features.get(feature_name, 0.0)) * weight
            for feature_name, weight in self.observation_weights.items():
                score += _coerce_float(observation_scalars.get(feature_name, 0.0)) * weight

            action_name = str(candidate.get("action_name", "") or "")
            if action_name:
                score += self.action_bias.get(action_name, 0.0)

            card_type = str(candidate.get("card_type", "") or "").upper()
            if card_type:
                score += self.card_type_bias.get(card_type, 0.0)
            scores.append(score)

        return {
            "scores": scores,
            "policy_name": self.name,
            "policy_type": self.policy_type,
        }


class MlpCandidateRanker:
    def __init__(self, config: dict[str, Any]) -> None:
        self._config = dict(config or {})
        self.name = str(self._config.get("name", "mlp_candidate_ranker") or "mlp_candidate_ranker")
        self.policy_type = str(self._config.get("type", "mlp_candidate_ranker") or "mlp_candidate_ranker")
        self.hidden_activation = str(self._config.get("hidden_activation", "relu") or "relu").strip().lower()
        self.candidate_feature_names = [
            str(item).strip()
            for item in list(self._config.get("candidate_feature_names", []) or [])
            if str(item).strip()
        ]
        self.observation_feature_names = [
            str(item).strip()
            for item in list(self._config.get("observation_feature_names", []) or [])
            if str(item).strip()
        ]

        network = dict(self._config.get("network", {}) or {})
        self.W1 = np.asarray(network.get("W1", []), dtype=np.float64)
        self.b1 = np.asarray(network.get("b1", []), dtype=np.float64)
        self.W2 = np.asarray(network.get("W2", []), dtype=np.float64)
        self.b2 = float(network.get("b2", 0.0) or 0.0)

        normalization = dict(self._config.get("normalization", {}) or {})
        self.candidate_mean = np.asarray(normalization.get("candidate_mean", []), dtype=np.float64)
        self.candidate_std = np.asarray(normalization.get("candidate_std", []), dtype=np.float64)
        self.observation_mean = np.asarray(normalization.get("observation_mean", []), dtype=np.float64)
        self.observation_std = np.asarray(normalization.get("observation_std", []), dtype=np.float64)

        if self.W1.ndim != 2 or self.W2.ndim != 1:
            raise RuntimeError("Invalid MLP network shapes.")
        if self.b1.ndim != 1:
            raise RuntimeError("Invalid MLP hidden bias shape.")
        if self.W1.shape[1] != self.b1.shape[0]:
            raise RuntimeError("MLP hidden layer dimensions do not match.")
        if self.W1.shape[1] != self.W2.shape[0]:
            raise RuntimeError("MLP output layer dimensions do not match.")

        expected_input = len(self.candidate_feature_names) + len(self.observation_feature_names)
        if self.W1.shape[0] != expected_input:
            raise RuntimeError("MLP input width does not match feature configuration.")
        if len(self.candidate_mean) != len(self.candidate_feature_names) or len(self.candidate_std) != len(self.candidate_feature_names):
            raise RuntimeError("Candidate normalization shape does not match feature configuration.")
        if len(self.observation_mean) != len(self.observation_feature_names) or len(self.observation_std) != len(self.observation_feature_names):
            raise RuntimeError("Observation normalization shape does not match feature configuration.")

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "policy_type": self.policy_type,
            "format": "json_mlp_ranker",
            "training_target": str((self._config.get("metadata", {}) or {}).get("training_target", "top1_imitation") or "top1_imitation"),
        }

    def _activate(self, value: np.ndarray) -> np.ndarray:
        if self.hidden_activation == "relu":
            return np.maximum(value, 0.0)
        if self.hidden_activation == "tanh":
            return np.tanh(value)
        raise RuntimeError(f"Unsupported hidden activation `{self.hidden_activation}`.")

    def _build_input(self, observation: dict[str, Any], candidate: dict[str, Any]) -> np.ndarray:
        observation_scalars = dict(observation.get("scalars", {}) or {})
        candidate_features = dict(candidate.get("features", {}) or {})

        candidate_vector = np.asarray(
            [_coerce_float(candidate_features.get(name, 0.0)) for name in self.candidate_feature_names],
            dtype=np.float64,
        )
        observation_vector = np.asarray(
            [_coerce_float(observation_scalars.get(name, 0.0)) for name in self.observation_feature_names],
            dtype=np.float64,
        )
        candidate_std = np.where(self.candidate_std < 1e-8, 1.0, self.candidate_std)
        observation_std = np.where(self.observation_std < 1e-8, 1.0, self.observation_std)
        candidate_vector = (candidate_vector - self.candidate_mean) / candidate_std
        observation_vector = (observation_vector - self.observation_mean) / observation_std
        return np.concatenate([candidate_vector, observation_vector], axis=0)

    def score_candidates(
        self,
        observation: dict[str, Any],
        candidates: list[dict[str, Any]],
        _context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not candidates:
            return {
                "scores": [],
                "policy_name": self.name,
                "policy_type": self.policy_type,
                "confidence": 0.0,
            }

        scores: list[float] = []
        for candidate in candidates:
            input_vector = self._build_input(observation, candidate)
            hidden = self._activate((input_vector @ self.W1) + self.b1)
            score = float((hidden @ self.W2) + self.b2)
            scores.append(score)

        shifted = np.asarray(scores, dtype=np.float64) - float(np.max(scores))
        exp_scores = np.exp(shifted)
        probs = exp_scores / float(np.sum(exp_scores))
        confidence = float(np.max(probs))
        return {
            "scores": scores,
            "policy_name": self.name,
            "policy_type": self.policy_type,
            "confidence": confidence,
        }


def build_combat_rl_exports(env: dict) -> dict[str, object]:
    get_combat_action_preview = env["get_combat_action_preview"]
    policy_cache: dict[str, Any] = {
        "path": "",
        "mtime": None,
        "policy": None,
        "meta": {},
        "error": "",
    }

    def _env_bool(name: str, default: bool = False) -> bool:
        raw = str(os.getenv(name, "")).strip().lower()
        if not raw:
            return default
        return raw in {"1", "true", "yes", "on"}

    def _env_float(name: str, default: float) -> float:
        raw = str(os.getenv(name, "")).strip()
        if not raw:
            return default
        try:
            return float(raw)
        except ValueError:
            return default

    def _safe_policy_name(policy: Any) -> str:
        for attr in ("name", "policy_name"):
            value = getattr(policy, attr, None)
            if str(value or "").strip():
                return str(value).strip()
        return policy.__class__.__name__

    def _safe_policy_type(policy: Any) -> str:
        for attr in ("policy_type", "type"):
            value = getattr(policy, attr, None)
            if str(value or "").strip():
                return str(value).strip()
        return policy.__class__.__name__

    def _load_python_policy(path: Path) -> tuple[Any, dict[str, Any]]:
        module_name = f"sts2_rl_policy_{abs(hash(str(path)))}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Cannot import RL policy module from {path}")

        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        policy = getattr(module, "POLICY", None)
        if policy is None:
            for builder_name in ("load_policy", "build_policy"):
                builder = getattr(module, builder_name, None)
                if callable(builder):
                    policy = builder()
                    break

        if policy is None:
            score_candidates = getattr(module, "score_candidates", None)
            if callable(score_candidates):
                policy = module

        if policy is None:
            raise RuntimeError(
                "Python RL policy must expose POLICY, load_policy(), build_policy(), or score_candidates()."
            )

        if not any(
            callable(getattr(policy, attr, None))
            for attr in ("score_candidates", "predict", "choose_candidate")
        ) and not callable(policy):
            raise RuntimeError(
                "Loaded RL policy object must implement score_candidates(), predict(), choose_candidate(), or be callable."
            )

        metadata = {
            "format": "python_module",
            "policy_name": _safe_policy_name(policy),
            "policy_type": _safe_policy_type(policy),
        }
        return policy, metadata

    def _load_json_policy(path: Path) -> tuple[Any, dict[str, Any]]:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise RuntimeError("JSON RL policy root must be an object.")

        policy_type = str(payload.get("type", "linear_candidate_ranker") or "linear_candidate_ranker").strip()
        if policy_type == "linear_candidate_ranker":
            policy = LinearCandidateRanker(payload)
        elif policy_type == "mlp_candidate_ranker":
            policy = MlpCandidateRanker(payload)
        else:
            raise RuntimeError(
                "JSON RL policy currently supports only type=linear_candidate_ranker or type=mlp_candidate_ranker."
            )
        metadata = policy.describe()
        return policy, metadata

    def _load_policy() -> tuple[Any | None, dict[str, Any]]:
        configured_path = str(os.getenv("STS2_RL_POLICY_PATH", "")).strip()
        min_confidence = _env_float("STS2_RL_MIN_CONFIDENCE", 0.94)

        if not configured_path:
            return None, {
                "configured": False,
                "loaded": False,
                "path": "",
                "error": "",
                "min_confidence": min_confidence,
            }

        path = Path(configured_path).expanduser()
        try:
            resolved = path.resolve(strict=True)
            stat = resolved.stat()
        except OSError as exc:
            error = f"policy_path_unavailable: {exc}"
            policy_cache.update(
                {
                    "path": configured_path,
                    "mtime": None,
                    "policy": None,
                    "meta": {},
                    "error": error,
                }
            )
            return None, {
                "configured": True,
                "loaded": False,
                "path": configured_path,
                "error": error,
                "min_confidence": min_confidence,
            }

        cache_hit = (
            policy_cache.get("path") == str(resolved)
            and policy_cache.get("mtime") == stat.st_mtime
            and policy_cache.get("policy") is not None
            and not policy_cache.get("error")
        )
        if cache_hit:
            meta = dict(policy_cache.get("meta", {}) or {})
            meta.update(
                {
                    "configured": True,
                    "loaded": True,
                    "path": str(resolved),
                    "error": "",
                    "min_confidence": min_confidence,
                }
            )
            return policy_cache.get("policy"), meta

        try:
            suffix = resolved.suffix.lower()
            if suffix == ".py":
                policy, metadata = _load_python_policy(resolved)
            elif suffix == ".json":
                policy, metadata = _load_json_policy(resolved)
            else:
                raise RuntimeError(
                    f"Unsupported RL policy format `{resolved.suffix}`. Use .py or .json."
                )

            policy_cache.update(
                {
                    "path": str(resolved),
                    "mtime": stat.st_mtime,
                    "policy": policy,
                    "meta": metadata,
                    "error": "",
                }
            )
            metadata = dict(metadata or {})
            metadata.update(
                {
                    "configured": True,
                    "loaded": True,
                    "path": str(resolved),
                    "error": "",
                    "min_confidence": min_confidence,
                }
            )
            return policy, metadata
        except Exception as exc:
            error = str(exc)
            policy_cache.update(
                {
                    "path": str(resolved),
                    "mtime": stat.st_mtime,
                    "policy": None,
                    "meta": {},
                    "error": error,
                }
            )
            return None, {
                "configured": True,
                "loaded": False,
                "path": str(resolved),
                "error": error,
                "min_confidence": min_confidence,
            }

    def _available_action_names(state: dict[str, Any]) -> list[str]:
        names = [
            str(item).strip()
            for item in list(state.get("available_actions", []) or [])
            if str(item).strip()
        ]
        if names:
            return names

        fallback = env["_get_available_action_names"](state)
        return [str(item).strip() for item in fallback if str(item).strip()]

    def _hand_entries(scene_state: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            dict(card)
            for card in list(scene_state.get("hand", []) or [])
            if isinstance(card, dict)
        ]

    def _enemy_intent_damage(enemy: dict[str, Any]) -> int:
        total = 0
        for intent in list(enemy.get("intents", []) or []):
            if isinstance(intent, dict) and isinstance(intent.get("total_damage"), int):
                total += int(intent.get("total_damage"))
        return total

    def _normalized_enemy_name(name: Any) -> str:
        return "".join(ch.lower() for ch in str(name or "") if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")

    def _enemy_name_matches(name: Any, *tokens: str) -> bool:
        normalized_name = _normalized_enemy_name(name)
        if not normalized_name:
            return False
        for token in tokens:
            normalized_token = _normalized_enemy_name(token)
            if normalized_token and normalized_token in normalized_name:
                return True
        return False

    def _enemy_has_skill_tax(scene_state: dict[str, Any]) -> bool:
        return any(
            isinstance(enemy, dict)
            and _enemy_name_matches(enemy.get("name"), "Gremlin Nob", "Nob", "地精大块头")
            for enemy in list(scene_state.get("enemies", []) or [])
        )

    def _enemy_has_card_count_tax(scene_state: dict[str, Any]) -> bool:
        return any(
            isinstance(enemy, dict)
            and _enemy_name_matches(enemy.get("name"), "Time Eater", "时间吞噬者")
            for enemy in list(scene_state.get("enemies", []) or [])
        )

    def _alive_enemies(scene_state: dict[str, Any]) -> list[dict[str, Any]]:
        enemies = list(scene_state.get("enemies", []) or [])
        return [
            enemy
            for enemy in enemies
            if isinstance(enemy, dict) and enemy.get("is_alive", True) and enemy.get("is_hittable", True)
        ]

    def _playable_cards(hand_entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            card
            for card in hand_entries
            if isinstance(card, dict) and bool(card.get("playable", False))
        ]

    def _card_type_counts(cards: list[dict[str, Any]]) -> dict[str, int]:
        counts = {"ATTACK": 0, "SKILL": 0, "POWER": 0}
        for card in cards:
            card_type = str(card.get("card_type", "") or "").strip().upper()
            if card_type in counts:
                counts[card_type] += 1
        return counts

    def _extract_persisted_pile_memory(state: dict[str, Any]) -> dict[str, Any]:
        hint = state.get(STATE_TRUE_RL_HINT_KEY)
        if not isinstance(hint, dict):
            return {}

        piles = hint.get("piles", {}) if isinstance(hint.get("piles"), dict) else {}
        if not isinstance(piles, dict):
            return {}

        has_any_payload = any(
            key in piles
            for key in (
                "draw_cards",
                "discard_cards",
                "exhaust_cards",
                "draw_count",
                "discard_count",
                "exhaust_count",
            )
        )
        if not has_any_payload:
            return {}

        persisted = {
            "draw_count": piles.get("draw_count"),
            "discard_count": piles.get("discard_count"),
            "exhaust_count": piles.get("exhaust_count"),
            "draw_cards": list(piles.get("draw_cards", []) or []),
            "discard_cards": list(piles.get("discard_cards", []) or []),
            "exhaust_cards": list(piles.get("exhaust_cards", []) or []),
            "source": str(piles.get("source", "") or "persisted_capture_hint"),
            "exact": bool(piles.get("exact", False)),
            "cold_start": bool(piles.get("cold_start", False)),
            "history_depth": int(piles.get("history_depth", 0) or 0),
            "notes": list(piles.get("notes", []) or []),
        }
        if "loaded_from_capture_hint" not in persisted["notes"]:
            persisted["notes"].append("loaded_from_capture_hint")
        return persisted

    def _build_observation(
        state: dict[str, Any],
        *,
        scene_state: dict[str, Any] | None = None,
        deck_state: dict[str, Any] | None = None,
        pile_memory: dict[str, Any] | None = None,
        candidates: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        scene_state = dict(scene_state or build_combat_scene_state(state).to_dict())
        deck_state = dict(deck_state or build_runtime_deck(state).to_dict())
        pile_memory = dict(pile_memory or {})
        player_state = dict(scene_state.get("player", {}) or {})
        hand_entries = _hand_entries(scene_state)
        playable_cards = _playable_cards(hand_entries)
        enemies = _alive_enemies(scene_state)
        piles_state = dict(scene_state.get("piles", {}) or {})
        relic_names = [_normalize_relic_name(item) for item in list(scene_state.get("relics", []) or [])]
        relic_names = [name for name in relic_names if name]

        current_hp = _first_int(player_state.get("current_hp"), scene_state.get("current_hp"))
        max_hp = _first_int(player_state.get("max_hp"), scene_state.get("max_hp"))
        player_block = _first_int(player_state.get("block"), scene_state.get("block")) or 0
        player_energy = _first_int(player_state.get("energy"), scene_state.get("energy")) or 0
        player_max_energy = _first_int(scene_state.get("max_energy"), player_state.get("max_energy")) or player_energy
        incoming_damage = int(scene_state.get("incoming_damage", 0) or 0)
        visible_unblocked_gap = max(0, incoming_damage - player_block)
        enemy_hps = [int(enemy.get("current_hp", 0) or 0) for enemy in enemies]
        enemy_intent_damage = [_enemy_intent_damage(enemy) for enemy in enemies]
        attacker_count = sum(1 for damage in enemy_intent_damage if damage > 0)
        type_counts = _card_type_counts(playable_cards)
        playable_damage = sum(int(card.get("base_damage", 0) or 0) for card in playable_cards)
        playable_block = sum(int(card.get("base_block", 0) or 0) for card in playable_cards)
        deck_cards = list(deck_state.get("cards", []) or [])
        deck_size = len(deck_cards)
        draw_pile_count = _first_int(piles_state.get("draw"), piles_state.get("draw_count")) or 0
        discard_pile_count = _first_int(piles_state.get("discard"), piles_state.get("discard_count")) or 0
        exhaust_pile_count = _first_int(piles_state.get("exhaust"), piles_state.get("exhaust_count")) or 0
        draw_pile_cards = list(pile_memory.get("draw_cards", []) or [])
        discard_pile_cards = list(pile_memory.get("discard_cards", []) or [])
        exhaust_pile_cards = list(pile_memory.get("exhaust_cards", []) or [])
        pile_memory_exact = bool(pile_memory.get("exact", False))
        if pile_memory_exact and draw_pile_cards:
            draw_pile_count = len(draw_pile_cards)
        elif pile_memory_exact and isinstance(pile_memory.get("draw_count"), int):
            draw_pile_count = int(pile_memory.get("draw_count", 0) or 0)
        if pile_memory_exact and discard_pile_cards:
            discard_pile_count = len(discard_pile_cards)
        elif pile_memory_exact and isinstance(pile_memory.get("discard_count"), int):
            discard_pile_count = int(pile_memory.get("discard_count", 0) or 0)
        if pile_memory_exact and exhaust_pile_cards:
            exhaust_pile_count = len(exhaust_pile_cards)
        elif pile_memory_exact and isinstance(pile_memory.get("exhaust_count"), int):
            exhaust_pile_count = int(pile_memory.get("exhaust_count", 0) or 0)

        encounter_profile = detect_encounter_profile_from_candidates(
            [dict(candidate) for candidate in list(candidates or []) if isinstance(candidate, dict)],
            combat_state=scene_state,
        )
        encounter_profile_id = str(encounter_profile.get("profile_id", "") or "").strip()
        enemy_has_skill_tax = _enemy_has_skill_tax(scene_state)
        enemy_has_card_count_tax = _enemy_has_card_count_tax(scene_state)

        player_powers = _extract_entity_powers(player_state)
        player_power_summary = _summarize_powers(player_powers)

        enemy_structured_payloads: list[dict[str, Any]] = []
        enemy_power_totals = {
            "total_count": 0.0,
            "buff_count": 0.0,
            "debuff_count": 0.0,
            "strength": 0.0,
            "artifact": 0.0,
            "vulnerable": 0.0,
            "weak": 0.0,
            "poison": 0.0,
        }
        for enemy in enemies:
            enemy_index = enemy.get("index")
            enemy_powers = _extract_entity_powers(enemy)
            enemy_power_summary = _summarize_powers(enemy_powers)
            enemy_structured_payloads.append(
                {
                    "index": enemy_index,
                    "name": str(enemy.get("name", "") or ""),
                    "current_hp": enemy.get("current_hp"),
                    "max_hp": enemy.get("max_hp"),
                    "intent_damage": _enemy_intent_damage(enemy),
                    "is_attacker": _enemy_intent_damage(enemy) > 0,
                    "powers": enemy_power_summary.get("entries", []),
                    "power_summary": {
                        "total_count": enemy_power_summary.get("total_count", 0),
                        "buff_count": enemy_power_summary.get("buff_count", 0),
                        "debuff_count": enemy_power_summary.get("debuff_count", 0),
                        "strength": _round_float(enemy_power_summary.get("strength", 0.0)),
                        "artifact": _round_float(enemy_power_summary.get("artifact", 0.0)),
                        "vulnerable": _round_float(enemy_power_summary.get("vulnerable", 0.0)),
                        "weak": _round_float(enemy_power_summary.get("weak", 0.0)),
                        "poison": _round_float(enemy_power_summary.get("poison", 0.0)),
                    },
                }
            )
            enemy_power_totals["total_count"] += _coerce_float(enemy_power_summary.get("total_count", 0))
            enemy_power_totals["buff_count"] += _coerce_float(enemy_power_summary.get("buff_count", 0))
            enemy_power_totals["debuff_count"] += _coerce_float(enemy_power_summary.get("debuff_count", 0))
            enemy_power_totals["strength"] += _coerce_float(enemy_power_summary.get("strength", 0.0))
            enemy_power_totals["artifact"] += _coerce_float(enemy_power_summary.get("artifact", 0.0))
            enemy_power_totals["vulnerable"] += _coerce_float(enemy_power_summary.get("vulnerable", 0.0))
            enemy_power_totals["weak"] += _coerce_float(enemy_power_summary.get("weak", 0.0))
            enemy_power_totals["poison"] += _coerce_float(enemy_power_summary.get("poison", 0.0))

        scalars = {
            "turn": _coerce_float(scene_state.get("turn")),
            "floor": _coerce_float(scene_state.get("floor")),
            "player_current_hp": _coerce_float(current_hp),
            "player_max_hp": _coerce_float(max_hp),
            "player_hp_ratio": _coerce_float(current_hp / max_hp if isinstance(current_hp, int) and isinstance(max_hp, int) and max_hp > 0 else 0.0),
            "player_block": _coerce_float(player_block),
            "player_energy": _coerce_float(player_energy),
            "incoming_damage": _coerce_float(incoming_damage),
            "visible_unblocked_gap": _coerce_float(visible_unblocked_gap),
            "enemy_count": _coerce_float(len(enemies)),
            "attacker_count": _coerce_float(attacker_count),
            "hand_count": _coerce_float(len(hand_entries)),
            "playable_count": _coerce_float(len(playable_cards)),
            "attack_cards_in_hand": _coerce_float(type_counts["ATTACK"]),
            "skill_cards_in_hand": _coerce_float(type_counts["SKILL"]),
            "power_cards_in_hand": _coerce_float(type_counts["POWER"]),
            "total_playable_damage": _coerce_float(playable_damage),
            "total_playable_block": _coerce_float(playable_block),
            "lowest_enemy_hp": _coerce_float(min(enemy_hps) if enemy_hps else 0),
            "highest_enemy_hp": _coerce_float(max(enemy_hps) if enemy_hps else 0),
            "highest_intent_damage": _coerce_float(max(enemy_intent_damage) if enemy_intent_damage else 0),
            "deck_size": _coerce_float(deck_size),
            "player_max_energy": _coerce_float(player_max_energy),
            "relic_count": _coerce_float(len(relic_names)),
            "draw_pile_count": _coerce_float(draw_pile_count),
            "discard_pile_count": _coerce_float(discard_pile_count),
            "exhaust_pile_count": _coerce_float(exhaust_pile_count),
            "player_power_count": _coerce_float(player_power_summary.get("total_count", 0)),
            "player_buff_count": _coerce_float(player_power_summary.get("buff_count", 0)),
            "player_debuff_count": _coerce_float(player_power_summary.get("debuff_count", 0)),
            "player_strength": _coerce_float(player_power_summary.get("strength", 0.0)),
            "player_dexterity": _coerce_float(player_power_summary.get("dexterity", 0.0)),
            "player_artifact": _coerce_float(player_power_summary.get("artifact", 0.0)),
            "player_vulnerable": _coerce_float(player_power_summary.get("vulnerable", 0.0)),
            "player_weak": _coerce_float(player_power_summary.get("weak", 0.0)),
            "player_frail": _coerce_float(player_power_summary.get("frail", 0.0)),
            "player_poison": _coerce_float(player_power_summary.get("poison", 0.0)),
            "enemy_power_count_total": _coerce_float(enemy_power_totals["total_count"]),
            "enemy_buff_count_total": _coerce_float(enemy_power_totals["buff_count"]),
            "enemy_debuff_count_total": _coerce_float(enemy_power_totals["debuff_count"]),
            "enemy_strength_total": _coerce_float(enemy_power_totals["strength"]),
            "enemy_artifact_total": _coerce_float(enemy_power_totals["artifact"]),
            "enemy_vulnerable_total": _coerce_float(enemy_power_totals["vulnerable"]),
            "enemy_weak_total": _coerce_float(enemy_power_totals["weak"]),
            "enemy_poison_total": _coerce_float(enemy_power_totals["poison"]),
            "enemy_has_skill_tax": 1.0 if enemy_has_skill_tax else 0.0,
            "enemy_has_card_count_tax": 1.0 if enemy_has_card_count_tax else 0.0,
            "encounter_is_guardian_setup_window": 1.0 if encounter_profile_id == "guardian_setup_window" else 0.0,
            "encounter_is_lagavulin_setup_window": 1.0 if encounter_profile_id == "lagavulin_setup_window" else 0.0,
            "encounter_is_champ_setup_window": 1.0 if encounter_profile_id == "champ_setup_window" else 0.0,
            "encounter_is_time_eater": 1.0 if encounter_profile_id == "time_eater" else 0.0,
            "encounter_is_slime_boss": 1.0 if encounter_profile_id == "slime_boss" else 0.0,
        }

        return {
            "version": 1,
            "phase": "COMBAT",
            "scalars": scalars,
            "observation_vector": [_round_float(scalars.get(name, 0.0)) for name in OBSERVATION_FEATURE_NAMES],
            "observation_feature_names": list(OBSERVATION_FEATURE_NAMES),
            "player": {
                "current_hp": current_hp,
                "max_hp": max_hp,
                "block": player_block,
                "energy": player_energy,
                "max_energy": player_max_energy,
                "hp_ratio": _round_float(scalars.get("player_hp_ratio", 0.0)),
                "powers": player_power_summary.get("entries", []),
                "power_summary": {
                    "total_count": player_power_summary.get("total_count", 0),
                    "buff_count": player_power_summary.get("buff_count", 0),
                    "debuff_count": player_power_summary.get("debuff_count", 0),
                    "strength": _round_float(player_power_summary.get("strength", 0.0)),
                    "dexterity": _round_float(player_power_summary.get("dexterity", 0.0)),
                    "artifact": _round_float(player_power_summary.get("artifact", 0.0)),
                    "vulnerable": _round_float(player_power_summary.get("vulnerable", 0.0)),
                    "weak": _round_float(player_power_summary.get("weak", 0.0)),
                    "frail": _round_float(player_power_summary.get("frail", 0.0)),
                    "poison": _round_float(player_power_summary.get("poison", 0.0)),
                },
            },
            "enemies": enemy_structured_payloads,
            "hand": hand_entries,
            "playable_cards": playable_cards,
            "piles": {
                "draw_count": draw_pile_count,
                "discard_count": discard_pile_count,
                "exhaust_count": exhaust_pile_count,
                "draw_cards": draw_pile_cards,
                "discard_cards": discard_pile_cards,
                "exhaust_cards": exhaust_pile_cards,
                "source": str(pile_memory.get("source", "") or ""),
                "exact": bool(pile_memory.get("exact", False)),
                "cold_start": bool(pile_memory.get("cold_start", False)),
                "history_depth": int(pile_memory.get("history_depth", 0) or 0),
                "notes": list(pile_memory.get("notes", []) or []),
            },
            "relics": {
                "count": len(relic_names),
                "names": relic_names,
            },
            "encounter_profile": {
                "profile_id": encounter_profile_id or "generic_visible_rollout",
                "display_name": str(encounter_profile.get("display_name", "") or ""),
                "active_tags": list(encounter_profile.get("active_tags", []) or []),
                "source": str(encounter_profile.get("source", "") or ""),
            },
            "scene_state": scene_state,
            "deck_state": deck_state,
        }

    def _fallback_target_indices(scene_state: dict[str, Any]) -> list[int]:
        fallback = []
        for enemy in _alive_enemies(scene_state):
            enemy_index = enemy.get("index")
            if isinstance(enemy_index, int):
                fallback.append(enemy_index)
        return fallback

    def _target_metrics(target_index: int | None, scene_state: dict[str, Any]) -> tuple[int, int, int]:
        if not isinstance(target_index, int):
            return 0, 0, 0
        for enemy in _alive_enemies(scene_state):
            if enemy.get("index") != target_index:
                continue
            intent_damage = _enemy_intent_damage(enemy)
            current_hp = int(enemy.get("current_hp", 0) or 0)
            return current_hp, intent_damage, 1 if intent_damage > 0 else 0
        return 0, 0, 0

    def _build_candidate_features(
        card: dict[str, Any] | None,
        preview: dict[str, Any],
        scene_state: dict[str, Any],
    ) -> dict[str, float]:
        current_gap = max(
            0,
            int(scene_state.get("incoming_damage", 0) or 0) - int(scene_state.get("block", 0) or 0),
        )
        projected_gap = int(preview.get("projected_unblocked_after", 0) or 0)
        gap_reduction = max(0, current_gap - projected_gap)
        target_current_hp, target_intent_damage, target_is_attacker = _target_metrics(
            _int_or_none(preview.get("target_index")),
            scene_state,
        )
        projected_damage = int(preview.get("projected_damage", 0) or 0)
        target_remaining_hp_after = max(0, target_current_hp - projected_damage)
        card_type = str((card or {}).get("card_type", "") or "").strip().upper()
        skill_tax_active = _enemy_has_skill_tax(scene_state)
        features = {
            "is_end_turn": 1.0 if str(preview.get("action_name", "")).strip() == "end_turn" else 0.0,
            "is_play_card": 1.0 if str(preview.get("action_name", "")).strip() == "play_card" else 0.0,
            "card_cost": _coerce_float(preview.get("energy_cost", 0)),
            "card_damage": _coerce_float((card or {}).get("base_damage", 0)),
            "card_block": _coerce_float((card or {}).get("base_block", 0)),
            "projected_damage": _coerce_float(projected_damage),
            "projected_block_delta": _coerce_float(preview.get("projected_block_delta", 0)),
            "projected_self_damage": _coerce_float(preview.get("projected_self_damage", 0)),
            "projected_unblocked_after": _coerce_float(projected_gap),
            "gap_reduction": _coerce_float(gap_reduction),
            "gap_remaining_ratio": _coerce_float(projected_gap / current_gap if current_gap > 0 else 0.0),
            "post_gap_leq_one": 1.0 if projected_gap <= 1 else 0.0,
            "post_gap_zero": 1.0 if projected_gap <= 0 else 0.0,
            "projected_kill_count": _coerce_float(preview.get("projected_kill_count", 0)),
            "projected_prevented_damage": _coerce_float(preview.get("projected_prevented_damage", 0)),
            "remaining_energy": _coerce_float(preview.get("remaining_energy", 0)),
            "local_confidence": _coerce_float(preview.get("confidence", 0)),
            "targets_all_enemies": 1.0 if bool(preview.get("targets_all_enemies", False)) else 0.0,
            "requires_target": 1.0 if bool((card or {}).get("requires_target", False)) else 0.0,
            "is_attack": 1.0 if card_type == "ATTACK" else 0.0,
            "is_skill": 1.0 if card_type == "SKILL" else 0.0,
            "is_power": 1.0 if card_type == "POWER" else 0.0,
            "target_current_hp": _coerce_float(target_current_hp),
            "target_remaining_hp_after": _coerce_float(target_remaining_hp_after),
            "target_damage_ratio": _coerce_float(projected_damage / target_current_hp if target_current_hp > 0 else 0.0),
            "target_intent_damage": _coerce_float(target_intent_damage),
            "target_is_attacker": _coerce_float(target_is_attacker),
            "projected_split_triggered": 1.0 if bool(preview.get("projected_split_triggered", False)) else 0.0,
            "skill_tax_attack": 1.0 if skill_tax_active and card_type == "ATTACK" else 0.0,
            "skill_tax_skill": 1.0 if skill_tax_active and card_type == "SKILL" else 0.0,
        }
        return {name: _round_float(features.get(name, 0.0)) for name in CANDIDATE_FEATURE_NAMES}

    def _build_candidate(
        action_name: str,
        preview: dict[str, Any],
        scene_state: dict[str, Any],
        card: dict[str, Any] | None = None,
        requested_target_index: int | None = None,
    ) -> dict[str, Any]:
        resolved_card_index = _int_or_none(preview.get("card_index"))
        if not isinstance(resolved_card_index, int):
            resolved_card_index = _int_or_none((card or {}).get("index"))
        resolved_target_index = _int_or_none(preview.get("target_index"))
        if not isinstance(resolved_target_index, int):
            resolved_target_index = requested_target_index
        action = _normalize_action_payload(
            action_name,
            resolved_card_index,
            resolved_target_index,
        )
        card_name = str((card or {}).get("name", "") or preview.get("label", "") or "").strip()
        candidate_id = f"{action['action_name']}|{action.get('card_index', '-')}|{action.get('target_index', '-')}"
        normalized_preview = dict(preview)
        if isinstance(action.get("card_index"), int) and not isinstance(_int_or_none(normalized_preview.get("card_index")), int):
            normalized_preview["card_index"] = action["card_index"]
        if isinstance(action.get("target_index"), int) and not isinstance(_int_or_none(normalized_preview.get("target_index")), int):
            normalized_preview["target_index"] = action["target_index"]
        features = _build_candidate_features(card, normalized_preview, scene_state)

        return {
            "candidate_id": candidate_id,
            "action_name": action["action_name"],
            "card_index": action.get("card_index"),
            "target_index": action.get("target_index"),
            "label": str(preview.get("label", card_name or action_name) or card_name or action_name),
            "card_name": card_name,
            "card_id": str((card or {}).get("card_id", "") or ""),
            "card_type": str((card or {}).get("card_type", "") or ""),
            "enabled": bool(preview.get("enabled", False)),
            "reason": str(preview.get("reason", "") or ""),
            "headline": str(preview.get("headline", "") or ""),
            "teaching": str(preview.get("teaching", "") or ""),
            "matchup_note": str(preview.get("matchup_note", "") or ""),
            "target_name": str(preview.get("target_name", "") or ""),
            "target_reason": str(preview.get("target_reason", "") or ""),
            "notes": list(preview.get("notes", []) or []),
            "matchup_tags": list(preview.get("matchup_tags", []) or []),
            "action": action,
            "features": features,
            "feature_vector": [features[name] for name in CANDIDATE_FEATURE_NAMES],
            "preview": normalized_preview,
        }

    def _build_candidates(state: dict[str, Any], scene_state: dict[str, Any]) -> list[dict[str, Any]]:
        hand_entries = _hand_entries(scene_state)
        playable_cards = _playable_cards(hand_entries)
        available_actions = set(_available_action_names(state))
        candidates: list[dict[str, Any]] = []

        if "play_card" in available_actions:
            for card in playable_cards:
                card_index = _int_or_none(card.get("index"))
                if not isinstance(card_index, int):
                    continue

                target_indices: list[int | None] = [None]
                if bool(card.get("requires_target", False)):
                    valid_targets = [
                        target
                        for target in list(card.get("valid_target_indices", []) or [])
                        if isinstance(target, int)
                    ]
                    target_indices = valid_targets or _fallback_target_indices(scene_state)
                    if not target_indices:
                        preview = get_combat_action_preview(
                            action_name="play_card",
                            card_index=card_index,
                            request_state=state,
                        )
                        if isinstance(preview, dict):
                            candidates.append(
                                _build_candidate(
                                    "play_card",
                                    preview,
                                    scene_state,
                                    card=card,
                                )
                            )
                        continue

                for target_index in target_indices:
                    preview = get_combat_action_preview(
                        action_name="play_card",
                        card_index=card_index,
                        target_index=target_index,
                        request_state=state,
                    )
                    if not isinstance(preview, dict):
                        continue
                    candidates.append(
                        _build_candidate(
                            "play_card",
                            preview,
                            scene_state,
                            card=card,
                            requested_target_index=target_index,
                        )
                    )

        include_end_turn = _env_bool("STS2_RL_INCLUDE_END_TURN", True)
        if include_end_turn and "end_turn" in available_actions:
            preview = get_combat_action_preview(
                action_name="end_turn",
                request_state=state,
            )
            if isinstance(preview, dict):
                candidates.append(_build_candidate("end_turn", preview, scene_state))

        deduped_candidates: list[dict[str, Any]] = []
        seen_candidate_ids: set[str] = set()
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            candidate_id = str(candidate.get("candidate_id", "") or "").strip()
            if candidate_id and candidate_id in seen_candidate_ids:
                continue
            if candidate_id:
                seen_candidate_ids.add(candidate_id)
            deduped_candidates.append(candidate)

        return [
            dict(candidate, candidate_index=index)
            for index, candidate in enumerate(deduped_candidates)
            if isinstance(candidate, dict)
        ]

    def get_combat_rl_state(request_state=None, **_kwargs) -> dict[str, Any]:
        state = request_state if isinstance(request_state, dict) else env["_get_game_state_safe"]()
        if str(state.get("screen", "UNKNOWN")).upper() != "COMBAT":
            reset_live_combat_pile_memory()
            return {}

        scene_state = build_combat_scene_state(state).to_dict()
        deck_state = build_runtime_deck(state).to_dict()
        candidates = _build_candidates(state, scene_state)
        pile_memory = _extract_persisted_pile_memory(state)
        if not pile_memory:
            pile_memory = observe_live_combat_piles(state, current_candidates=candidates)
        observation = _build_observation(
            state,
            scene_state=scene_state,
            deck_state=deck_state,
            pile_memory=pile_memory,
            candidates=candidates,
        )
        _, policy_meta = _load_policy()

        return {
            "version": 1,
            "phase": "COMBAT",
            "observation": observation,
            "candidates": candidates,
            "candidate_feature_names": list(CANDIDATE_FEATURE_NAMES),
            "action_mask": [1 for _ in candidates],
            "policy": policy_meta,
            "scene_state": scene_state,
            "deck_state": observation.get("deck_state", {}),
        }

    def _normalize_policy_scores(
        policy_result: Any,
        candidates: list[dict[str, Any]],
    ) -> tuple[list[float] | None, dict[str, Any]]:
        meta: dict[str, Any] = {}

        if isinstance(policy_result, dict):
            meta = {
                key: value
                for key, value in policy_result.items()
                if key not in {"scores", "candidate_scores", "candidate_id", "chosen_candidate_id"}
            }
            raw_scores = policy_result.get("scores", policy_result.get("candidate_scores"))
            if raw_scores is not None:
                policy_result = raw_scores
            else:
                candidate_id = str(
                    policy_result.get("candidate_id", policy_result.get("chosen_candidate_id", "")) or ""
                ).strip()
                if candidate_id:
                    scores = []
                    for candidate in candidates:
                        scores.append(1.0 if candidate.get("candidate_id") == candidate_id else 0.0)
                    return scores, meta

        if isinstance(policy_result, list) and len(policy_result) == len(candidates):
            return [_coerce_float(value) for value in policy_result], meta

        if isinstance(policy_result, tuple) and len(policy_result) == len(candidates):
            return [_coerce_float(value) for value in policy_result], meta

        if isinstance(policy_result, dict):
            scores = []
            for candidate in candidates:
                if candidate.get("candidate_id") not in policy_result:
                    return None, meta
                scores.append(_coerce_float(policy_result.get(candidate["candidate_id"])))
            return scores, meta

        return None, meta

    def _run_policy(
        policy: Any,
        observation: dict[str, Any],
        candidates: list[dict[str, Any]],
        context: dict[str, Any],
    ) -> tuple[list[float] | None, dict[str, Any]]:
        if hasattr(policy, "score_candidates") and callable(policy.score_candidates):
            result = policy.score_candidates(observation, candidates, context)
        elif hasattr(policy, "predict") and callable(policy.predict):
            result = policy.predict(observation, candidates, context)
        elif hasattr(policy, "choose_candidate") and callable(policy.choose_candidate):
            result = policy.choose_candidate(observation, candidates, context)
        elif callable(policy):
            result = policy(observation, candidates, context)
        else:
            return None, {"error": "policy_object_not_callable"}

        return _normalize_policy_scores(result, candidates)

    def _margin_confidence(scores: list[float], explicit_confidence: Any = None) -> float:
        if isinstance(explicit_confidence, (int, float)):
            return max(0.0, min(1.0, float(explicit_confidence)))

        if not scores:
            return 0.0
        if len(scores) == 1:
            return 0.9

        sorted_scores = sorted(scores, reverse=True)
        margin = sorted_scores[0] - sorted_scores[1]
        return max(0.0, min(0.99, 0.5 + (0.45 * math.tanh(margin / 4.0))))

    def _top_rank_confidences(scores: list[float], ranked_indices: list[int], limit: int = 3) -> dict[int, float]:
        top_indices = list(ranked_indices[:limit])
        if not top_indices:
            return {}

        top_scores = [float(scores[index]) for index in top_indices]
        max_score = max(top_scores)
        spread = max_score - min(top_scores)
        temperature = max(0.75, spread / 1.8)
        shifted = [math.exp((score - max_score) / temperature) for score in top_scores]
        total = sum(shifted)
        if total <= 0:
            uniform = 1.0 / float(len(top_indices))
            return {index: _round_float(uniform) for index in top_indices}
        return {
            top_indices[offset]: _round_float(shifted[offset] / total)
            for offset in range(len(top_indices))
        }

    def _top_display_scores(scores: list[float], ranked_indices: list[int], limit: int = 3) -> dict[int, float]:
        top_indices = list(ranked_indices[:limit])
        if not top_indices:
            return {}

        top_scores = [float(scores[index]) for index in top_indices]
        high = max(top_scores)
        low = min(top_scores)
        if high - low < 1e-6:
            return {index: 100.0 for index in top_indices}
        return {
            top_indices[offset]: _round_float(
                30.0 + (70.0 * ((float(scores[top_indices[offset]]) - low) / (high - low))),
                digits=1,
            )
            for offset in range(len(top_indices))
        }

    def choose_combat_rl_step(
        request_state=None,
        min_confidence: float | None = None,
        **_kwargs,
    ) -> dict[str, Any] | None:
        bundle = get_combat_rl_state(request_state=request_state)
        if not bundle:
            return None

        policy, policy_meta = _load_policy()
        if policy is None:
            return None

        observation = dict(bundle.get("observation", {}) or {})
        candidates = list(bundle.get("candidates", []) or [])
        if not candidates:
            return None

        scores, run_meta = _run_policy(
            policy,
            observation,
            candidates,
            {
                "policy": dict(policy_meta or {}),
                "candidate_feature_names": list(CANDIDATE_FEATURE_NAMES),
                "observation_feature_names": list(OBSERVATION_FEATURE_NAMES),
            },
        )
        if not isinstance(scores, list) or len(scores) != len(candidates):
            return None

        best_index = max(range(len(candidates)), key=lambda index: scores[index])
        best_candidate = candidates[best_index]
        if not bool(best_candidate.get("enabled", False)):
            return None

        threshold = float(min_confidence) if isinstance(min_confidence, (int, float)) else _env_float(
            "STS2_RL_MIN_CONFIDENCE",
            0.94,
        )
        allow_runtime_end_turn_with_playables = _env_bool("STS2_RL_ALLOW_END_TURN_WITH_PLAYABLES", False)
        if (
            str(best_candidate.get("action_name", "") or "") == "end_turn"
            and not allow_runtime_end_turn_with_playables
            and any(
                bool(candidate.get("enabled", False)) and str(candidate.get("action_name", "") or "") == "play_card"
                for candidate in candidates
            )
        ):
            return None
        confidence = _margin_confidence(scores, explicit_confidence=run_meta.get("confidence"))
        if confidence < threshold:
            return None

        ranked_indices = sorted(range(len(candidates)), key=lambda index: scores[index], reverse=True)
        top_rank_confidences = _top_rank_confidences(scores, ranked_indices, limit=3)
        top_display_scores = _top_display_scores(scores, ranked_indices, limit=3)
        best_score = float(scores[ranked_indices[0]]) if ranked_indices else 0.0
        top_candidates = []
        for rank, candidate_index in enumerate(ranked_indices[:3], start=1):
            candidate = candidates[candidate_index]
            top_candidates.append(
                {
                    "rank": rank,
                    "candidate_id": candidate.get("candidate_id"),
                    "label": candidate.get("label"),
                    "action_name": candidate.get("action_name"),
                    "card_name": candidate.get("card_name"),
                    "card_index": candidate.get("card_index"),
                    "target_index": candidate.get("target_index"),
                    "target_name": candidate.get("target_name"),
                    "score": _round_float(scores[candidate_index]),
                    "rank_confidence": top_rank_confidences.get(candidate_index, 0.0),
                    "score_gap_vs_best": _round_float(best_score - float(scores[candidate_index])),
                    "display_score": top_display_scores.get(candidate_index, 100.0),
                }
            )

        preview = dict(best_candidate.get("preview", {}) or {})
        policy_name = str(
            run_meta.get("policy_name", "")
            or policy_meta.get("policy_name", "")
            or _safe_policy_name(policy)
        ).strip()
        policy_type = str(
            run_meta.get("policy_type", "")
            or policy_meta.get("policy_type", "")
            or _safe_policy_type(policy)
        ).strip()

        step = {
            "action_name": best_candidate.get("action_name"),
            "card_index": best_candidate.get("card_index"),
            "card_id": best_candidate.get("card_id"),
            "card_type": best_candidate.get("card_type"),
            "target_index": best_candidate.get("target_index"),
            "target_name": best_candidate.get("target_name"),
            "target_reason": best_candidate.get("target_reason"),
            "label": best_candidate.get("card_name") or best_candidate.get("label"),
            "card_name": best_candidate.get("card_name"),
            "reason": str(best_candidate.get("reason", "") or preview.get("reason", "")),
            "confidence": round(confidence, 2),
            "candidate_id": best_candidate.get("candidate_id"),
            "source": "combat_rl_policy",
            "preview": preview,
            "candidate_features": dict(best_candidate.get("features", {}) or {}),
            "policy_name": policy_name,
            "policy_type": policy_type,
            "policy_path": policy_meta.get("path", ""),
            "policy_debug": {
                "top_candidates": top_candidates,
                "scores": [_round_float(score) for score in scores],
                "margin_confidence": round(confidence, 2),
                "min_confidence": round(threshold, 2),
                "candidate_count": len(candidates),
                "ranking_source": "combat_rl_policy",
                "notes": list(best_candidate.get("notes", []) or []),
            },
        }
        if isinstance(best_candidate.get("card_index"), int):
            step["display_index"] = int(best_candidate["card_index"]) + 1
        if str(run_meta.get("reason", "")).strip():
            step["policy_reason"] = str(run_meta["reason"]).strip()
        return step

    return {
        "get_combat_rl_state": get_combat_rl_state,
        "choose_combat_rl_step": choose_combat_rl_step,
    }
