from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from combat_rl import LinearCandidateRanker, MlpCandidateRanker


RUNTIME_DIR = Path(__file__).resolve().parent
GLOBAL_POLICY_PATH = RUNTIME_DIR / "combat_mlp_ranker_policy.json"

ROUTES: list[dict[str, Any]] = [
    {
        "route_id": "lagavulin_setup_window",
        "observation_flag": "encounter_is_lagavulin_setup_window",
        "match_tokens": ("lagavulin_setup_window",),
        "policy_path": RUNTIME_DIR / "combat_mlp_ranker_policy_lagavulin_setup_window.json",
    },
]

_POLICY_CACHE: dict[str, dict[str, Any]] = {}


def _load_policy(path: Path) -> Any:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"Policy JSON root must be an object: {path}")

    policy_type = str(payload.get("type", "linear_candidate_ranker") or "linear_candidate_ranker").strip()
    if policy_type == "linear_candidate_ranker":
        return LinearCandidateRanker(payload)
    if policy_type == "mlp_candidate_ranker":
        return MlpCandidateRanker(payload)
    raise RuntimeError(f"Unsupported routed policy type `{policy_type}` at {path}")


def _load_cached_policy(path: Path) -> Any | None:
    resolved = path.resolve()
    if not resolved.exists():
        return None

    stat = resolved.stat()
    cache_key = str(resolved)
    cached = _POLICY_CACHE.get(cache_key, {})
    if cached.get("mtime") == stat.st_mtime and cached.get("policy") is not None:
        return cached.get("policy")

    policy = _load_policy(resolved)
    _POLICY_CACHE[cache_key] = {
        "mtime": stat.st_mtime,
        "policy": policy,
    }
    return policy


def _normalized_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _observation_scalars(observation: dict[str, Any]) -> dict[str, Any]:
    return observation.get("scalars", {}) if isinstance(observation.get("scalars"), dict) else {}


def _route_matches(route: dict[str, Any], observation: dict[str, Any], candidates: list[dict[str, Any]], context: dict[str, Any]) -> bool:
    scalars = _observation_scalars(observation)
    observation_flag = str(route.get("observation_flag", "") or "").strip()
    if observation_flag and float(scalars.get(observation_flag, 0.0) or 0.0) > 0.5:
        return True

    tokens = {_normalized_text(token) for token in list(route.get("match_tokens", []) or []) if _normalized_text(token)}
    if not tokens:
        return False

    metadata = context.get("metadata", {}) if isinstance(context.get("metadata"), dict) else {}
    metadata_values = {
        _normalized_text(metadata.get("teacher_encounter_profile_id")),
        _normalized_text(metadata.get("encounter_profile_id")),
        _normalized_text(metadata.get("encounter_signature")),
    }
    if metadata_values & tokens:
        return True

    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        preview = candidate.get("preview", {}) if isinstance(candidate.get("preview"), dict) else {}
        matchup_tags = {
            _normalized_text(tag)
            for tag in list(preview.get("matchup_tags", []) or [])
            if _normalized_text(tag)
        }
        if matchup_tags & tokens:
            return True
    return False


class EncounterAwareCombatPolicyRouter:
    policy_name = "combat_policy_router_v1"
    policy_type = "python_policy_router"

    def score_candidates(
        self,
        observation: dict[str, Any],
        candidates: list[dict[str, Any]],
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resolved_context = context if isinstance(context, dict) else {}

        for route in ROUTES:
            if not _route_matches(route, observation, candidates, resolved_context):
                continue
            policy = _load_cached_policy(Path(route["policy_path"]))
            if policy is None:
                continue
            result = policy.score_candidates(observation, candidates, resolved_context)
            routed = dict(result or {})
            routed["policy_name"] = self.policy_name
            routed["policy_type"] = self.policy_type
            routed["router_selected_policy"] = str(route.get("route_id", "") or "")
            routed["router_policy_path"] = str(Path(route["policy_path"]).resolve())
            return routed

        fallback_policy = _load_cached_policy(GLOBAL_POLICY_PATH)
        if fallback_policy is None:
            return {
                "scores": [],
                "policy_name": self.policy_name,
                "policy_type": self.policy_type,
                "confidence": 0.0,
                "router_selected_policy": "missing_global_policy",
                "router_policy_path": str(GLOBAL_POLICY_PATH.resolve()),
            }
        result = fallback_policy.score_candidates(observation, candidates, resolved_context)
        routed = dict(result or {})
        routed["policy_name"] = self.policy_name
        routed["policy_type"] = self.policy_type
        routed["router_selected_policy"] = "global_default"
        routed["router_policy_path"] = str(GLOBAL_POLICY_PATH.resolve())
        return routed


POLICY = EncounterAwareCombatPolicyRouter()
