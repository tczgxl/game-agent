from __future__ import annotations

import hashlib
import json
import os

from adapters.shared.runtime_contract import (
    build_scene_snapshot_payload,
    build_scene_snapshot_summary,
    coerce_local_decision,
)
from card_catalog import create_card, query_card_catalog
from case_memory_store import load_run_memory, record_case
from combat_runtime_bridge import (
    build_runtime_combat_bridge_decision,
    should_enable_runtime_combat_bridge,
)
from deck_ops import build_runtime_deck
from runtime_models import build_phase_snapshot
from scene_objects import (
    build_map_analysis_nodes,
    build_reward_analysis_cards,
    build_selection_analysis_cards,
    build_shop_analysis_input,
    build_structured_scene_state,
)
from true_rl_combat_bridge import build_true_rl_combat_bundle


def build_runtime_exports(env: dict) -> dict[str, object]:
    runtime_scope = env["runtime_scope"]
    tools = env["TOOLS"]
    get_game_state_safe = env["_get_game_state_safe"]
    get_player_rule_state = env["_get_player_rule_state"]
    get_rule_remove_budget = env["_get_rule_remove_budget"]
    extract_card_names = env["_extract_card_names"]
    is_remove_selection = env["_is_remove_selection"]
    looks_like_map_route_request = env["_looks_like_map_route_request"]
    looks_like_simple_decision_request = env["_looks_like_simple_decision_request"]
    build_fast_reply = env["_build_fast_reply"]
    build_event_fast_decision = env["_build_event_fast_decision"]
    build_map_fast_decision = env["_build_map_fast_decision"]
    build_combat_fast_decision = env["_build_combat_fast_decision"]
    build_scene_snapshot = env["_build_scene_snapshot"]
    build_fast_hint = env["_build_fast_hint"]
    get_strategic_guidance = env["get_strategic_guidance"]
    scene_note_for_prompt = env["_scene_note_for_prompt"]
    analyze_card_pick = env["analyze_card_pick"]
    expert_card_pick = env["expert_card_pick"]
    expert_card_remove = env["expert_card_remove"]
    expert_route_planning = env["expert_route_planning"]
    recommend_route = env["recommend_route"]
    expert_monster_guide = env["expert_monster_guide"]
    expert_shop_analysis = env["expert_shop_analysis"]
    expert_run_postmortem = env["expert_run_postmortem"]
    build_reward_fast_decision = env["_build_reward_fast_decision"]
    build_selection_fast_decision = env["_build_selection_fast_decision"]

    # Keep fast-path replies conservative: decision builders may still return
    # lower-confidence suggestions for debugging/tooling, but player-facing
    # quick judgments and reply locks should only fire above these floors.
    FAST_RESPONSE_MIN_CONFIDENCE = {
        "EVENT": 0.90,
        "REWARD": 0.90,
        "CARD_SELECTION": 0.90,
        "MAP": 0.90,
        "COMBAT": 0.60,
    }
    PROMPT_HINT_MIN_CONFIDENCE = {
        "EVENT": 0.95,
        "REWARD": 0.92,
        "CARD_SELECTION": 0.92,
        "MAP": 0.90,
    }
    COMBAT_PROMPT_HINT_MIN_CONFIDENCE_BY_SOURCE = {
        "combat_teacher_rollout": 0.75,
        "combat_rl_policy": 0.68,
        "default": 0.95,
    }

    def _resolve_state(request_state) -> dict:
        return request_state if isinstance(request_state, dict) else get_game_state_safe()

    def _build_runtime_combat_fast_decision(
        state: dict,
        *,
        interaction_mode: str = "",
        action_permission: str = "",
    ) -> dict | None:
        if not should_enable_runtime_combat_bridge(
            interaction_mode=interaction_mode,
            action_permission=action_permission,
        ):
            return build_combat_fast_decision(state)

        decision = build_runtime_combat_bridge_decision(
            state,
            interaction_mode=interaction_mode,
            action_permission=action_permission,
            local_builder=build_combat_fast_decision,
            teacher_query=lambda **kwargs: query_combat_teacher_solution(**kwargs),
            rl_query=lambda **kwargs: query_combat_rl_decision(**kwargs),
        )
        return decision if isinstance(decision, dict) else build_combat_fast_decision(state)

    def _format_execute_action_call(reply_lock: dict) -> str:
        if not isinstance(reply_lock, dict):
            return ""

        action_name = str(reply_lock.get("action_name", "")).strip()
        if not action_name:
            return ""

        parts = [f'command="{action_name}"']
        for key in ("card_index", "target_index", "option_index"):
            value = reply_lock.get(key)
            if isinstance(value, int):
                parts.append(f"{key}={value}")
        return f"execute_action({', '.join(parts)})"

    def _compute_scene_local_prior(
        state: dict,
        *,
        interaction_mode: str = "",
        action_permission: str = "",
    ) -> dict | None:
        if not isinstance(state, dict):
            return None

        screen = str(state.get("screen", "UNKNOWN")).upper()
        if screen not in {"EVENT", "REWARD", "CARD_SELECTION", "MAP", "COMBAT"}:
            return None

        if screen == "EVENT":
            decision = build_event_fast_decision(state)
            prompt_hint_threshold = PROMPT_HINT_MIN_CONFIDENCE["EVENT"]
        elif screen == "REWARD":
            decision = build_reward_fast_decision(state)
            prompt_hint_threshold = PROMPT_HINT_MIN_CONFIDENCE["REWARD"]
        elif screen == "CARD_SELECTION":
            decision = build_selection_fast_decision(state)
            prompt_hint_threshold = PROMPT_HINT_MIN_CONFIDENCE["CARD_SELECTION"]
        elif screen == "MAP":
            decision = build_map_fast_decision(state)
            prompt_hint_threshold = PROMPT_HINT_MIN_CONFIDENCE["MAP"]
        else:
            decision = _build_runtime_combat_fast_decision(
                state,
                interaction_mode=interaction_mode,
                action_permission=action_permission,
            )
            source = str((decision or {}).get("source", "") or "").strip()
            prompt_hint_threshold = COMBAT_PROMPT_HINT_MIN_CONFIDENCE_BY_SOURCE.get(
                source,
                COMBAT_PROMPT_HINT_MIN_CONFIDENCE_BY_SOURCE["default"],
            )

        if not isinstance(decision, dict):
            return None

        reply_lock = _build_local_prompt_reply_lock(state, decision)
        if not isinstance(reply_lock, dict):
            return None

        confidence = float(reply_lock.get("confidence", decision.get("confidence", 0.0)) or 0.0)
        return {
            "screen": screen,
            "decision": decision,
            "reply_lock": reply_lock,
            "confidence": round(confidence, 2),
            "prompt_hint_threshold": round(float(prompt_hint_threshold or 0.0), 2),
            "is_high_confidence": confidence >= float(prompt_hint_threshold or 0.0),
        }

    def _build_scene_local_prior_prompt(
        state: dict,
        *,
        interaction_mode: str = "",
        action_permission: str = "",
    ) -> str:
        prior = _compute_scene_local_prior(
            state,
            interaction_mode=interaction_mode,
            action_permission=action_permission,
        )
        if not isinstance(prior, dict):
            return ""

        reply_lock = prior.get("reply_lock") if isinstance(prior.get("reply_lock"), dict) else {}
        label = str(reply_lock.get("recommended_label", "")).strip()
        if not label:
            return ""

        confidence_text = f"{float(prior.get('confidence', 0.0) or 0.0):.2f}"
        decision_kind = str(reply_lock.get("decision_kind", "")).strip() or "local_fast_decision"
        source = str(reply_lock.get("source", "")).strip() or "local_rules"
        reason_summary = str(reply_lock.get("reason_summary", "")).strip()
        action_call = _format_execute_action_call(reply_lock)

        prompt_lines = [
            "Local tactical prior for this live scene:",
            (
                f"- Recommendation: `{label}` "
                f"(decision={decision_kind}, source={source}, confidence={confidence_text})."
            ),
        ]
        if action_call:
            prompt_lines.append(f"- Suggested action call: `{action_call}`.")
        if reason_summary:
            prompt_lines.append(f"- Local reason summary: {reason_summary}")
        if prior.get("is_high_confidence"):
            prompt_lines.append(
                "- This prior is high confidence. Stay aligned unless the visible state clearly contradicts it."
            )
        else:
            prompt_lines.append(
                "- This prior is advisory only. Use it as a starting point, not as a lock."
            )
        return "\n".join(prompt_lines)

    def get_local_scene_prior(
        user_text="",
        request_state=None,
        **_kwargs,
    ):
        _ = user_text
        state = _resolve_state(request_state)
        if not state:
            return None

        prior = _compute_scene_local_prior(
            state,
            interaction_mode=str(_kwargs.get("interaction_mode", "") or "").strip(),
            action_permission=str(_kwargs.get("action_permission", "") or "").strip(),
        )
        if not isinstance(prior, dict):
            return None

        reply_lock = prior.get("reply_lock") if isinstance(prior.get("reply_lock"), dict) else None
        decision = prior.get("decision") if isinstance(prior.get("decision"), dict) else None
        if not isinstance(reply_lock, dict) or not isinstance(decision, dict):
            return None

        payload = {
            "screen": str(prior.get("screen", "")).strip(),
            "confidence": prior.get("confidence"),
            "prompt_hint_threshold": prior.get("prompt_hint_threshold"),
            "is_high_confidence": bool(prior.get("is_high_confidence")),
            "reply_lock": dict(reply_lock),
        }
        action_call = _format_execute_action_call(reply_lock)
        if action_call:
            payload["action_call"] = action_call
        debug_summary = decision.get("debug_summary")
        if isinstance(debug_summary, dict):
            payload["debug_summary"] = debug_summary
        return payload

    def _looks_like_case_record_request(user_text: str) -> bool:
        raw_text = str(user_text or "").strip()
        if not raw_text:
            return False
        normalized = "".join(ch for ch in raw_text.lower() if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")
        keywords = (
            "case记录",
            "记录case",
            "记case",
            "记下case",
            "记为case",
            "badcase记录",
            "这条记成case",
            "记录badcase",
        )
        return any(keyword in normalized for keyword in keywords)

    def _screen_case_tags(screen: str, user_text: str = "") -> set[str]:
        normalized = str(screen or "").strip().upper()
        if normalized in {"REWARD", "CARD_SELECTION"}:
            return {"card_pick"}
        if normalized == "MAP":
            if str(user_text or "").strip() and not looks_like_map_route_request(user_text):
                return set()
            return {"route", "map"}
        if normalized == "SHOP":
            return {"route", "map", "shop", "card_pick"}
        if normalized in {"GAME_OVER", "VICTORY", "DEFEAT"}:
            return {"route", "shop", "card_pick"}
        return set()

    def _build_run_case_guidance(state: dict, user_text: str = "") -> str:
        screen = str(state.get("screen", "UNKNOWN")).upper()
        expected_tags = _screen_case_tags(screen, user_text=user_text)
        if not expected_tags:
            return ""
        memory = load_run_memory()
        seen = set()
        notes: list[str] = []
        for item in list(memory.get("case_rules", []) or []):
            if not isinstance(item, dict):
                continue
            raw_tags = item.get("tags", [])
            item_tags = {
                str(tag).strip().lower()
                for tag in (raw_tags if isinstance(raw_tags, list) else [])
                if str(tag).strip()
            }
            if expected_tags and item_tags and not (expected_tags & item_tags):
                continue
            for raw_note in [item.get("summary", "")] + list(item.get("rules", []) or []):
                note = str(raw_note).strip()
                if not note:
                    continue
                normalized = note.replace(" ", "")
                if normalized in seen:
                    continue
                seen.add(normalized)
                notes.append(note)

        if not notes:
            return ""

        lines = ["已记录 case 规则："]
        for note in notes[:4]:
            lines.append(f"- {note}")
        return "\n".join(lines)

    def _prepend_text_block(text: str, *blocks: str) -> str:
        merged = [str(block).strip() for block in blocks if str(block).strip()]
        base = str(text or "").strip()
        if base:
            merged.append(base)
        return "\n\n".join(merged)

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

    CARD_FACTOR_LABELS = {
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
    CARD_FACTOR_ORDER = [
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
    ROUTE_FACTOR_LABELS = {
        "archetype_adjustment": "主轴方向",
        "port_adjustment": "端口补短",
        "threat_adjustment": "威胁规避",
        "monster_adjustment": "怪物信息",
        "branch_adjustment": "后续分支",
        "relic_adjustment": "遗物联动",
        "node_adjustment": "节点即时价值",
        "base": "节点基础分",
    }
    ROUTE_FACTOR_ORDER = [
        "archetype_adjustment",
        "port_adjustment",
        "threat_adjustment",
        "monster_adjustment",
        "branch_adjustment",
        "relic_adjustment",
        "node_adjustment",
        "base",
    ]
    ROUTE_FACTOR_LABELS.update(
        {
            "constraint_score": "\u7ea6\u675f\u53ef\u884c",
            "growth_score": "\u6210\u957f\u6536\u76ca",
            "next_step_margin_norm": "\u773c\u524d\u4f59\u91cf",
            "boss_margin_norm": "Boss \u4f59\u91cf",
            "path_margin_norm": "\u5168\u7ebf\u4f59\u91cf",
        }
    )
    ROUTE_FACTOR_ORDER = [
        "constraint_score",
        "growth_score",
        "next_step_margin_norm",
        "boss_margin_norm",
        "path_margin_norm",
        "archetype_adjustment",
        "port_adjustment",
        "threat_adjustment",
        "monster_adjustment",
        "branch_adjustment",
        "relic_adjustment",
        "node_adjustment",
        "base",
    ]

    def _build_card_pick_debug_summary(result: dict) -> dict | None:
        if not isinstance(result, dict):
            return None

        recommended = str(result.get("recommended", "")).strip()
        best_option = {}
        all_options = list(result.get("all_options", []) or [])
        for item in all_options:
            if isinstance(item, dict) and str(item.get("card", "")).strip() == recommended:
                best_option = item
                break
        if not best_option and all_options and isinstance(all_options[0], dict):
            best_option = all_options[0]

        summary = {
            "decision_kind": "card_pick",
            "recommended": recommended,
            "final_score": _to_float(result.get("score")),
            "confidence": _to_float(result.get("confidence")),
            "top_gap": _to_float(result.get("top_gap")),
            "reason": str(result.get("reason", "")).strip(),
            "top_options": _build_ranked_preview(all_options, label_key="card", score_key="score"),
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
            label_map=CARD_FACTOR_LABELS,
            ordered_keys=CARD_FACTOR_ORDER,
        )
        if rerank_process:
            summary["rerank_process"] = rerank_process
        return summary

    def _build_route_debug_summary(result: dict) -> dict | None:
        if not isinstance(result, dict):
            return None

        recommended = result.get("recommended")
        if not isinstance(recommended, dict):
            return None

        summary = {
            "decision_kind": "route_planning",
            "recommended": str(recommended.get("display_label", "")).strip(),
            "final_score": _to_float(recommended.get("priority")),
            "confidence": _to_float(result.get("confidence")),
            "top_gap": _to_float(result.get("top_gap")),
            "reason": str(recommended.get("reason", "")).strip(),
            "top_options": _build_ranked_preview(result.get("all_options", []), label_key="display_label", score_key="priority")[:2],
        }
        return summary

    def get_phase_snapshot(request_state=None, **_kwargs):
        state = _resolve_state(request_state)
        if not state:
            return {}
        return build_phase_snapshot(state).to_dict()

    def get_structured_scene_state(request_state=None, **_kwargs):
        state = _resolve_state(request_state)
        if not state:
            return {}
        return build_structured_scene_state(state)

    get_combat_action_preview = env["get_combat_action_preview"]
    get_combat_turn_plan = env["get_combat_turn_plan"]
    get_combat_rl_state = env.get("get_combat_rl_state")
    choose_combat_rl_step = env.get("choose_combat_rl_step")
    build_public_state_hash = env.get("build_public_state_hash")
    build_combat_teacher_solution = env.get("build_combat_teacher_solution")
    build_play_card_preview = env.get("build_play_card_preview")
    build_end_turn_preview = env.get("build_end_turn_preview")
    apply_action_preview = env.get("apply_action_preview")

    def get_pending_choice(request_state=None, **_kwargs):
        snapshot = get_phase_snapshot(request_state=request_state)
        if not isinstance(snapshot, dict):
            return None
        return snapshot.get("pending_choice")

    def get_structured_deck(request_state=None, **_kwargs):
        state = _resolve_state(request_state)
        if not state:
            return {}
        return build_runtime_deck(state).to_dict()

    def get_structured_run_state(request_state=None, **_kwargs):
        state = _resolve_state(request_state)
        if not state:
            return {}
        return {
            "scene_state": build_structured_scene_state(state),
            "phase_snapshot": build_phase_snapshot(state).to_dict(),
            "deck_state": build_runtime_deck(state).to_dict(),
        }

    def _resolve_tool_profile(value: str = "") -> str:
        profile = str(value or os.environ.get("STS2_TOOL_PROFILE", "") or "layered").strip().lower()
        if profile not in {"guided", "layered", "full"}:
            return "layered"
        return profile

    def _state_revision(state: dict) -> str:
        try:
            payload = json.dumps(state, ensure_ascii=False, sort_keys=True, default=str)
        except Exception:
            payload = str(state)
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]

    SCENE_TOOL_POLICY: dict[str, dict[str, list[str]]] = {
        "UNKNOWN": {"primary": [], "auxiliary": []},
        "SELECT_CHARACTER": {"primary": [], "auxiliary": []},
        "SET_ASCENSION": {"primary": [], "auxiliary": []},
        "TIMELINE": {"primary": [], "auxiliary": []},
        "EVENT": {
            "primary": ["query_event_decision"],
            "auxiliary": ["append_event_knowledge", "complete_event_handoff"],
        },
        "REWARD": {"primary": ["query_card_pick"], "auxiliary": []},
        "CARD_SELECTION": {"primary": ["query_card_pick", "query_card_remove"], "auxiliary": []},
        "MAP": {"primary": ["query_route_planning"], "auxiliary": []},
        "SHOP": {"primary": ["query_shop_analysis"], "auxiliary": []},
        "REST": {"primary": [], "auxiliary": []},
        "CHEST": {"primary": [], "auxiliary": []},
        "TREASURE": {"primary": [], "auxiliary": []},
        "COMBAT_REWARD": {"primary": [], "auxiliary": []},
        "COMBAT": {
            "primary": ["query_combat_turn_plan"],
            "auxiliary": [
                "query_monster_guide",
                "query_combat_action_preview",
                "get_combat_context",
                "create_combat_handoff",
                "append_combat_knowledge",
                "complete_combat_handoff",
            ],
        },
        "GAME_OVER": {"primary": ["query_run_postmortem"], "auxiliary": []},
        "VICTORY": {"primary": ["query_run_postmortem"], "auxiliary": []},
        "DEFEAT": {"primary": ["query_run_postmortem"], "auxiliary": []},
        "MODAL": {"primary": [], "auxiliary": []},
    }

    GENERAL_CONTEXT_TOOLS = [
        "get_shared_scene_snapshot",
        "get_phase_snapshot",
        "get_structured_scene_state",
        "get_pending_choice",
        "get_planner_context",
        "create_planner_handoff",
    ]

    def _scene_tool_policy(screen: str) -> dict[str, list[str]]:
        return SCENE_TOOL_POLICY.get(screen, SCENE_TOOL_POLICY["UNKNOWN"])

    def _scene_primary_tools(screen: str) -> list[str]:
        return list(_scene_tool_policy(screen).get("primary", []))

    def _scene_auxiliary_tools(screen: str) -> list[str]:
        return list(_scene_tool_policy(screen).get("auxiliary", []))

    def _tool_surface_names(profile: str, screen: str) -> list[str]:
        primary = _scene_primary_tools(screen)
        auxiliary = _scene_auxiliary_tools(screen)
        if profile == "guided":
            if screen == "COMBAT":
                return ["get_game_state", "get_available_actions", "query_combat_turn_plan", "execute_action"]
            return ["get_game_state", "get_available_actions"] + primary + ["execute_action"]

        layered = GENERAL_CONTEXT_TOOLS + primary + auxiliary
        if profile == "layered":
            layered.append("execute_action")
            return layered

        full = [
            "get_structured_run_state",
            *GENERAL_CONTEXT_TOOLS,
            "get_structured_scene_state",
        ] + primary + auxiliary
        if screen == "COMBAT":
            full.extend(
                [
                    "query_combat_rl_state",
                    "query_true_rl_combat_readiness",
                    "query_public_combat_state",
                    "query_combat_teacher_solution",
                ]
            )
        full.append("execute_action")
        # Preserve order while deduplicating.
        return list(dict.fromkeys(full))

    def get_tool_profile(tool_profile="", request_state=None, **_kwargs):
        state = _resolve_state(request_state)
        screen = str(state.get("screen", "UNKNOWN")).upper()
        profile = _resolve_tool_profile(tool_profile)
        return {
            "profile": profile,
            "screen": screen,
            "tool_surface": _tool_surface_names(profile, screen),
            "state_revision": _state_revision(state) if state else "",
        }

    def get_planner_context(user_text="", request_state=None, tool_profile="", **_kwargs):
        state = _resolve_state(request_state)
        if not state:
            return {}

        profile = _resolve_tool_profile(tool_profile)
        screen = str(state.get("screen", "UNKNOWN")).upper()
        primary_tools = _scene_primary_tools(screen)
        auxiliary_tools = _scene_auxiliary_tools(screen)
        shared_scene_snapshot = get_shared_scene_snapshot(
            user_text=user_text,
            request_state=state,
            **_kwargs,
        )
        local_scene_prior = get_local_scene_prior(
            user_text=user_text,
            request_state=state,
            **_kwargs,
        )
        local_prompt_hints = get_local_prompt_hints(
            user_text=user_text,
            request_state=state,
            **_kwargs,
        )
        payload = {
            "profile": profile,
            "screen": screen,
            "state_revision": _state_revision(state),
            "scene_summary": build_scene_snapshot_summary(shared_scene_snapshot),
            "shared_scene_snapshot": shared_scene_snapshot,
            "pending_choice": get_pending_choice(request_state=state),
            "active_tools": _tool_surface_names(profile, screen),
            "forced_primary_tool": primary_tools[0] if primary_tools else "",
            "scene_primary_tools": primary_tools,
            "scene_auxiliary_tools": auxiliary_tools,
            "local_scene_prior": coerce_local_decision(local_scene_prior, source_kind="scene_prior"),
            "local_prompt_hint": coerce_local_decision(local_prompt_hints, source_kind="prompt_hint"),
            "stale_guard": "Discard indexes and recalculate if state_revision changes.",
        }
        if profile in {"layered", "full"}:
            payload["phase_snapshot"] = get_phase_snapshot(request_state=state)
        if profile == "full":
            payload["structured_scene_state"] = get_structured_scene_state(request_state=state)
            payload["structured_run_state"] = get_structured_run_state(request_state=state)
        return payload

    def create_planner_handoff(user_text="", request_state=None, tool_profile="", **_kwargs):
        context = get_planner_context(
            user_text=user_text,
            request_state=request_state,
            tool_profile=tool_profile,
            **_kwargs,
        )
        if not isinstance(context, dict) or not context:
            return {}

        active_tools = list(context.get("active_tools", []) or [])
        recommended_next_tools = active_tools[:4]
        return {
            "handoff_kind": "planner",
            "profile": context.get("profile"),
            "screen": context.get("screen"),
            "state_revision": context.get("state_revision"),
            "scene_summary": context.get("scene_summary"),
            "recommended_next_tools": recommended_next_tools,
            "instruction": (
                "Refresh state first, keep indexes tied to the current revision, and only act on visible legal choices."
            ),
            "stale_guard": context.get("stale_guard"),
            "context": context,
        }

    def get_combat_context(user_text="", request_state=None, tool_profile="", max_steps=2, **_kwargs):
        state = _resolve_state(request_state)
        if not state:
            return {}
        screen = str(state.get("screen", "UNKNOWN")).upper()
        if screen != "COMBAT":
            return {
                "available": False,
                "error": "not_in_combat",
                "screen": screen,
            }

        profile = _resolve_tool_profile(tool_profile)
        primary_tools = _scene_primary_tools(screen)
        auxiliary_tools = _scene_auxiliary_tools(screen)
        payload = {
            "available": True,
            "profile": profile,
            "screen": screen,
            "state_revision": _state_revision(state),
            "scene_summary": build_scene_snapshot_summary(get_shared_scene_snapshot(user_text=user_text, request_state=state, **_kwargs)),
            "shared_scene_snapshot": get_shared_scene_snapshot(user_text=user_text, request_state=state, **_kwargs),
            "structured_scene_state": get_structured_scene_state(request_state=state),
            "local_scene_prior": coerce_local_decision(
                get_local_scene_prior(user_text=user_text, request_state=state, **_kwargs),
                source_kind="scene_prior",
            ),
            "forced_primary_tool": primary_tools[0] if primary_tools else "",
            "scene_primary_tools": primary_tools,
            "scene_auxiliary_tools": auxiliary_tools,
            "recommended_next_tools": [
                "query_monster_guide",
                "query_combat_turn_plan",
                "query_combat_action_preview",
            ],
            "stale_guard": "If state_revision changes after any action preview, recompute the combat plan.",
        }
        if profile in {"layered", "full"}:
            payload["phase_snapshot"] = get_phase_snapshot(request_state=state)
        if profile == "full":
            turn_plan = query_combat_turn_plan(request_state=state, max_steps=max_steps)
            if isinstance(turn_plan, dict):
                payload["turn_plan_preview"] = {
                    "confidence": turn_plan.get("confidence"),
                    "step_count": len(list(turn_plan.get("steps", []) or [])),
                    "steps": list(turn_plan.get("steps", []) or [])[:2],
                }
        return payload

    def create_combat_handoff(user_text="", request_state=None, tool_profile="", **_kwargs):
        context = get_combat_context(
            user_text=user_text,
            request_state=request_state,
            tool_profile=tool_profile,
            **_kwargs,
        )
        if not isinstance(context, dict) or not context.get("available"):
            return context
        return {
            "handoff_kind": "combat",
            "profile": context.get("profile"),
            "screen": "COMBAT",
            "state_revision": context.get("state_revision"),
            "instruction": (
                "Read enemy intents, estimate the next turn swing, then preview or plan only from currently visible legal actions."
            ),
            "recommended_next_tools": context.get("recommended_next_tools", []),
            "stale_guard": context.get("stale_guard"),
            "context": context,
        }

    def complete_combat_handoff(summary="", chosen_action=None, request_state=None, tool_profile="", **_kwargs):
        state = _resolve_state(request_state)
        profile = _resolve_tool_profile(tool_profile)
        payload = {
            "completed": True,
            "handoff_kind": "combat",
            "profile": profile,
            "screen": str(state.get("screen", "UNKNOWN")).upper() if isinstance(state, dict) else "UNKNOWN",
            "state_revision": _state_revision(state) if isinstance(state, dict) and state else "",
            "summary": str(summary or "").strip(),
        }
        if isinstance(chosen_action, dict):
            payload["chosen_action"] = {
                "action_name": str(chosen_action.get("action_name", "") or "").strip(),
                "label": str(chosen_action.get("label", "") or "").strip(),
                "confidence": chosen_action.get("confidence"),
                "source": str(chosen_action.get("source", "") or "").strip(),
            }
        return payload

    def _append_runtime_knowledge(
        *,
        note: str,
        default_tags: list[str],
        request_state=None,
        **_kwargs,
    ) -> dict:
        state = _resolve_state(request_state)
        summary_text = str(_kwargs.get("summary", "") or note or "").strip()
        if not summary_text:
            return {
                "recorded": False,
                "error": "missing_summary",
            }

        extra_tags = [str(item).strip() for item in list(_kwargs.get("tags", []) or []) if str(item).strip()]
        tags = list(dict.fromkeys(default_tags + extra_tags))
        result = record_case(
            case_text=summary_text,
            source=str(_kwargs.get("source", "runtime_handoff_note") or "runtime_handoff_note").strip(),
            screen=str(state.get("screen", "UNKNOWN")).upper() if isinstance(state, dict) else "UNKNOWN",
            user_text=str(_kwargs.get("user_text", "") or summary_text).strip(),
            tags=tags,
            rules=[str(item).strip() for item in list(_kwargs.get("rules", []) or []) if str(item).strip()],
            promote_to_rule=bool(_kwargs.get("promote_to_rule", True)),
            metadata={
                "state_revision": _state_revision(state) if isinstance(state, dict) and state else "",
                "scene_snapshot": get_shared_scene_snapshot(request_state=state),
            },
        )
        record = result.get("record", {}) if isinstance(result, dict) else {}
        rule = result.get("rule", {}) if isinstance(result, dict) else {}
        return {
            "recorded": True,
            "summary": record.get("summary", summary_text),
            "tags": record.get("tags", tags),
            "record_id": record.get("id", ""),
            "rule_id": rule.get("id", "") if isinstance(rule, dict) else "",
            "promoted_to_rule": bool(rule),
            "state_revision": _state_revision(state) if isinstance(state, dict) and state else "",
        }

    def append_combat_knowledge(note="", request_state=None, **_kwargs):
        return _append_runtime_knowledge(
            note=str(note or "").strip(),
            default_tags=["combat", "handoff"],
            request_state=request_state,
            source="combat_handoff_note",
            **_kwargs,
        )

    def append_event_knowledge(note="", request_state=None, **_kwargs):
        return _append_runtime_knowledge(
            note=str(note or "").strip(),
            default_tags=["event", "handoff"],
            request_state=request_state,
            source="event_handoff_note",
            **_kwargs,
        )

    def complete_event_handoff(summary="", chosen_option="", request_state=None, tool_profile="", **_kwargs):
        state = _resolve_state(request_state)
        return {
            "completed": True,
            "handoff_kind": "event",
            "profile": _resolve_tool_profile(tool_profile),
            "screen": str(state.get("screen", "UNKNOWN")).upper() if isinstance(state, dict) else "UNKNOWN",
            "state_revision": _state_revision(state) if isinstance(state, dict) and state else "",
            "summary": str(summary or "").strip(),
            "chosen_option": str(chosen_option or "").strip(),
        }

    def _shared_scene_title(screen: str, scene_state: dict[str, object]) -> str:
        if screen == "COMBAT":
            enemies = scene_state.get("enemies", []) if isinstance(scene_state.get("enemies"), list) else []
            if enemies and isinstance(enemies[0], dict):
                name = str(enemies[0].get("name", "")).strip()
                if name:
                    return f"Combat - {name}"
            return "Combat"
        if screen == "EVENT":
            event_name = str(scene_state.get("event_name", "")).strip()
            return event_name or "Event"
        if screen == "REWARD":
            return "Reward Choice"
        if screen == "CARD_SELECTION":
            prompt = str(scene_state.get("prompt", "")).strip()
            return prompt or "Card Selection"
        if screen == "SHOP":
            return "Shop"
        if screen == "MAP":
            return "Map Choice"
        return screen.title() if screen else "Scene"

    def _shared_card_summary(card: dict[str, object]) -> str:
        parts: list[str] = []
        cost = card.get("cost")
        card_type = str(card.get("card_type", "")).strip()
        rarity = str(card.get("rarity", "")).strip()
        if isinstance(cost, int):
            parts.append(f"cost {cost}")
        if card_type:
            parts.append(card_type)
        if rarity:
            parts.append(rarity)
        return " | ".join(parts)

    def get_shared_scene_snapshot(user_text="", request_state=None, **_kwargs):
        _ = user_text
        state = _resolve_state(request_state)
        if not state:
            return {}

        screen = str(state.get("screen", "UNKNOWN")).upper()
        scene_state = build_structured_scene_state(state)
        phase_snapshot = build_phase_snapshot(state).to_dict()
        if not isinstance(scene_state, dict) or not isinstance(phase_snapshot, dict):
            return {}

        available_actions = []
        for item in list(phase_snapshot.get("available_actions", []) or [])[:8]:
            if not isinstance(item, dict):
                continue
            action_name = str(item.get("action_name", "")).strip()
            label = str(item.get("label", "")).strip() or action_name.replace("_", " ")
            if not action_name and not label:
                continue
            available_actions.append(
                {
                    "name": action_name or label,
                    "label": label or action_name,
                    "enabled": bool(item.get("enabled", True)),
                }
            )

        choice_groups = []
        pending_choice = phase_snapshot.get("pending_choice", {}) if isinstance(phase_snapshot.get("pending_choice"), dict) else {}
        if pending_choice:
            options = []
            for item in list(pending_choice.get("options", []) or [])[:12]:
                if not isinstance(item, dict):
                    continue
                card = item.get("card", {}) if isinstance(item.get("card"), dict) else {}
                metadata = item.get("metadata", {}) if isinstance(item.get("metadata"), dict) else {}
                label = str(item.get("label", "")).strip() or str(card.get("name", "")).strip()
                description = str(metadata.get("description", "")).strip() or _shared_card_summary(card)
                if not label:
                    continue
                options.append(
                    {
                        "id": str(item.get("option_id", label)).strip() or label,
                        "label": label,
                        "description": description,
                        "enabled": bool(item.get("enabled", True)),
                    }
                )
            if options:
                choice_groups.append(
                    {
                        "title": str(pending_choice.get("prompt", "")).strip() or "Choices",
                        "kind": str(pending_choice.get("source_phase", "")).strip().lower() or "choice",
                        "options": options,
                    }
                )

        entities = []
        resources = []
        floor_value = scene_state.get("floor")
        if isinstance(floor_value, int):
            resources.append({"label": "floor", "value": str(floor_value)})

        if screen == "COMBAT":
            player = state.get("combat", {}).get("player", {}) if isinstance(state.get("combat"), dict) else {}
            current_hp = player.get("current_hp", scene_state.get("current_hp"))
            max_hp = player.get("max_hp", scene_state.get("max_hp"))
            energy = player.get("energy", scene_state.get("energy"))
            block = player.get("block", scene_state.get("block"))
            if isinstance(current_hp, int) and isinstance(max_hp, int):
                resources.append({"label": "hp", "value": f"{current_hp}/{max_hp}"})
            if isinstance(energy, int):
                resources.append({"label": "energy", "value": str(energy)})
            if isinstance(block, int):
                resources.append({"label": "block", "value": str(block)})
            for enemy in list(scene_state.get("enemies", []) or [])[:8]:
                if not isinstance(enemy, dict):
                    continue
                name = str(enemy.get("name", "")).strip()
                current_enemy_hp = enemy.get("current_hp")
                max_enemy_hp = enemy.get("max_hp")
                summary_parts = []
                if isinstance(current_enemy_hp, int) and isinstance(max_enemy_hp, int):
                    summary_parts.append(f"hp {current_enemy_hp}/{max_enemy_hp}")
                intents = enemy.get("intents", []) if isinstance(enemy.get("intents"), list) else []
                if intents:
                    summary_parts.append(f"intents {len(intents)}")
                if name:
                    entities.append({"label": name, "kind": "enemy", "summary": " | ".join(summary_parts)})
        elif screen in {"REWARD", "CARD_SELECTION"}:
            for card in list(scene_state.get("cards", []) or [])[:8]:
                if not isinstance(card, dict):
                    continue
                label = str(card.get("name", "")).strip()
                if label:
                    entities.append({"label": label, "kind": "card", "summary": _shared_card_summary(card)})
        elif screen == "SHOP":
            gold = scene_state.get("gold")
            if isinstance(gold, int):
                resources.append({"label": "gold", "value": str(gold)})
            for entry in list(scene_state.get("entries", []) or [])[:8]:
                if not isinstance(entry, dict):
                    continue
                label = str(entry.get("label", "")).strip()
                price = entry.get("price")
                kind = str(entry.get("item_kind", "")).strip() or "shop_item"
                summary = f"price {price}" if isinstance(price, int) else ""
                if label:
                    entities.append({"label": label, "kind": kind, "summary": summary})
        elif screen == "MAP":
            for node in list(scene_state.get("available_nodes", []) or [])[:8]:
                if not isinstance(node, dict):
                    continue
                room_type = str(node.get("room_type", "")).strip() or "node"
                row = node.get("row")
                col = node.get("col")
                location = []
                if isinstance(row, int):
                    location.append(f"row {row}")
                if isinstance(col, int):
                    location.append(f"col {col}")
                entities.append({"label": room_type, "kind": "map_node", "summary": " | ".join(location)})

        summary = ""
        focus = ""
        if screen == "COMBAT":
            playable_cards = scene_state.get("playable_cards", []) if isinstance(scene_state.get("playable_cards"), list) else []
            enemies = scene_state.get("enemies", []) if isinstance(scene_state.get("enemies"), list) else []
            focus = f"{len(playable_cards)} playable cards / {len(enemies)} visible enemies"
            summary = f"incoming_damage={scene_state.get('incoming_damage', 0)}"
        elif screen == "MAP":
            node_count = scene_state.get("node_count")
            if isinstance(node_count, int):
                focus = f"{node_count} route candidates"
                summary = "Choose the next map node."
        elif screen == "SHOP":
            entry_count = len(list(scene_state.get("entries", []) or []))
            focus = f"{entry_count} shop entries"
            summary = "Evaluate purchases, removals, and gold efficiency."
        elif screen in {"REWARD", "CARD_SELECTION"}:
            card_count = len(list(scene_state.get("cards", []) or []))
            focus = f"{card_count} visible card options"
            summary = str(scene_state.get("prompt", "")).strip() or "Choose a card option."
        elif screen == "EVENT":
            event_name = str(scene_state.get("event_name", "")).strip()
            focus = event_name or "Event choice"
            summary = str(scene_state.get("description", "")).strip()

        metadata = {
            "screen": screen,
            "phase": phase_snapshot.get("phase"),
            "pending_choice": bool(pending_choice),
        }
        return build_scene_snapshot_payload(
            scene_kind=screen.lower() or "unknown",
            title=_shared_scene_title(screen, scene_state),
            summary=summary,
            focus=focus,
            available_actions=available_actions,
            choice_groups=choice_groups,
            entities=entities,
            resources=resources,
            metadata=metadata,
        )

    def _render_combat_runtime_note(state: dict) -> str:
        screen = str(state.get("screen", "UNKNOWN")).upper()
        if screen != "COMBAT":
            return ""

        plan = get_combat_turn_plan(request_state=state, max_steps=3)
        if not isinstance(plan, dict):
            return ""

        steps = list(plan.get("steps", []) or [])
        if not steps:
            return ""

        labels = []
        for step in steps[:4]:
            if not isinstance(step, dict):
                continue
            label = str(step.get("label", step.get("action_name", "action"))).strip() or "action"
            target_name = str(step.get("target_name", "")).strip()
            labels.append(f"{label} -> {target_name}" if target_name else label)

        if not labels:
            return ""

        parts = ["本地战斗推演："]
        parts.append("- 可见行动序列：" + " -> ".join(labels))
        projected_unblocked = plan.get("projected_unblocked")
        remaining_energy = plan.get("remaining_energy")
        if isinstance(projected_unblocked, int):
            parts.append(f"- 预计剩余伤害缺口：{projected_unblocked}")
        if isinstance(remaining_energy, int):
            parts.append(f"- 预计剩余能量：{remaining_energy}")
        notes = [str(item).strip() for item in list(plan.get("notes", []) or []) if str(item).strip()]
        if notes:
            parts.append("- 推演边界：" + " ".join(notes[:2]))
        return "\n".join(parts)

    def get_card_catalog_entry(card_id_or_name="", upgraded=False, pool=None, **_kwargs):
        card = create_card(card_id_or_name, upgraded=bool(upgraded), pool=pool)
        return card.to_dict() if card else None

    def query_card_catalog_entries(
        pool=None,
        rarity=None,
        card_type=None,
        keyword=None,
        removable=None,
        upgradable=None,
        **_kwargs,
    ):
        return [
            card.to_dict()
            for card in query_card_catalog(
                pool=pool,
                rarity=rarity,
                card_type=card_type,
                keyword=keyword,
                removable=removable,
                upgradable=upgradable,
            )
        ]

    def expert_result_text(result, fallback: str) -> str:
        if isinstance(result, dict):
            return str(result.get("sys_msg", fallback))
        text = str(result or "").strip()
        return text or fallback

    def expert_result_payload(result, fallback: str):
        if isinstance(result, dict):
            payload = dict(result)
            payload["sys_msg"] = str(payload.get("sys_msg", fallback) or fallback)
            return payload
        text = str(result or "").strip()
        return text or fallback

    def find_visible_option_index(cards, recommended_name: str) -> int | None:
        target = str(recommended_name or "").strip()
        if not target or not isinstance(cards, list):
            return None

        for index, item in enumerate(cards):
            if not isinstance(item, dict):
                continue
            item_name = str(item.get("name", "")).strip()
            if item_name != target:
                continue
            option_index = item.get("index", index)
            return option_index if isinstance(option_index, int) else index
        return None

    def build_card_pick_reply_lock(state: dict, result: dict, visible_cards) -> dict | None:
        if not isinstance(result, dict):
            return None

        recommended = str(result.get("recommended", "")).strip()
        if not recommended:
            return None

        confidence = float(result.get("confidence", 0.0) or 0.0)
        reason_summary = str(result.get("reason", "")).strip()
        option_index = find_visible_option_index(visible_cards, recommended)
        reply_lock = {
            "decision_kind": "card_pick",
            "recommended_label": recommended,
            "confidence": round(confidence, 2),
            "reason_summary": reason_summary,
            "top_gap": result.get("top_gap"),
            "score": result.get("score"),
            "dual_score_agreement": bool(result.get("dual_score_agreement")),
            "triple_score_agreement": bool(result.get("triple_score_agreement")),
        }
        dual_score_summary = result.get("dual_score_summary")
        if isinstance(dual_score_summary, dict):
            reply_lock["build_top"] = dual_score_summary.get("build_top")
            reply_lock["port_top"] = dual_score_summary.get("port_top")
        score_summary = result.get("score_summary")
        if isinstance(score_summary, dict):
            reply_lock["threat_top"] = score_summary.get("threat_top")
        if option_index is not None:
            reply_lock["option_index"] = option_index

        reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
        available_actions = set(state.get("available_actions", []) if isinstance(state.get("available_actions"), list) else [])
        if recommended in {"跳过", "skip"} and "skip_reward_cards" in available_actions and reward.get("pending_card_choice"):
            reply_lock["action_name"] = "skip_reward_cards"
            return reply_lock

        screen = str(state.get("screen", "UNKNOWN")).upper()
        if screen == "REWARD":
            reply_lock["action_name"] = "choose_reward_card"
        elif screen == "CARD_SELECTION":
            reply_lock["action_name"] = "select_deck_card"
        return reply_lock

    def build_route_reply_lock(result: dict) -> dict | None:
        if not isinstance(result, dict):
            return None

        recommended = result.get("recommended")
        if not isinstance(recommended, dict):
            return None

        label = str(recommended.get("display_label", "") or recommended.get("type", "")).strip()
        option_index = recommended.get("option_index")
        confidence = float(result.get("confidence", 0.0) or 0.0)
        if not label or not isinstance(option_index, int):
            return None

        reason_summary = str(recommended.get("reason", "")).strip()[:240]
        return {
            "decision_kind": "route_planning",
            "recommended_label": label,
            "option_index": option_index,
            "confidence": round(confidence, 2),
            "top_gap": result.get("top_gap"),
            "reason_summary": reason_summary,
        }

    def _build_player_status_line(player_state: dict) -> str:
        if not isinstance(player_state, dict):
            return ""

        parts = []
        floor = player_state.get("floor")
        hp = player_state.get("hp")
        max_hp = player_state.get("max_hp")
        gold = player_state.get("gold")
        relics = player_state.get("relics", [])
        deck = player_state.get("deck", [])

        if isinstance(floor, int):
            parts.append(f"楼层 {floor}")
        if isinstance(hp, int) and isinstance(max_hp, int):
            parts.append(f"血量 {hp}/{max_hp}")
        if isinstance(gold, int):
            parts.append(f"金币 {gold}")
        if isinstance(relics, list):
            parts.append(f"遗物 {len(relics)}")
        if isinstance(deck, list) and deck:
            parts.append(f"牌组 {len(deck)}")

        if not parts:
            return ""
        return "当前现状：" + " | ".join(parts)

    def get_dynamic_context(
        save_dir="",
        adapter_dir="",
        allow_ai_action=False,
        action_permission="analysis_only",
        user_text="",
        request_state=None,
        **_kwargs,
    ) -> str:
        try:
            raw_state = _resolve_state(request_state)
            screen = str(raw_state.get("screen", "UNKNOWN")).upper()
            include_operational_details = action_permission != "analysis_only"

            action_lines = [
                "You are an STS2 tactical assistant.",
                get_strategic_guidance(raw_state),
                "",
                build_scene_snapshot(raw_state, include_operational_details=include_operational_details),
            ]

            scene_note = scene_note_for_prompt(screen, include_operational_details)
            if scene_note:
                action_lines.extend(["", f"Scene note: {scene_note}"])

            fast_hint = build_fast_hint(raw_state)
            if fast_hint:
                action_lines.extend(
                    [
                        "",
                        fast_hint,
                        "Reuse the fast expert note unless extra certainty is still needed.",
                    ]
                )

            local_prior_prompt = _build_scene_local_prior_prompt(
                raw_state,
                interaction_mode=str(_kwargs.get("interaction_mode", "") or "").strip(),
                action_permission=action_permission,
            )
            if local_prior_prompt:
                action_lines.extend(["", local_prior_prompt])

            combat_runtime_note = _render_combat_runtime_note(raw_state)
            if combat_runtime_note:
                action_lines.extend(["", combat_runtime_note])

            run_case_guidance = _build_run_case_guidance(raw_state, user_text=user_text)
            if run_case_guidance:
                action_lines.extend(["", run_case_guidance])

            action_lines.extend(
                [
                    "",
                    "When a local high-confidence recommendation or reply lock exists, keep the final answer aligned with it unless the visible state clearly contradicts it.",
                ]
            )

            if _looks_like_case_record_request(user_text):
                action_lines.extend(
                    [
                        "",
                        "If the user explicitly asks to record a case, call record_case_memory first.",
                        "Keep the case summary short, retain concrete heuristics, and then confirm what was recorded.",
                    ]
                )

            if allow_ai_action:
                action_lines.append("When the best action is clear, you may call execute_action.")
            elif action_permission == "suggest_only":
                action_lines.append(
                    "AI action tools are disabled. Suggest card names, options or board positions in plain text. "
                    "Only include exact command arguments when the player explicitly asks for them."
                )
            else:
                action_lines.append(
                    "AI action is disabled. Analyze only; explain visible choices in plain player language."
                )

            action_lines.extend(["", "Player-facing reply contract:"])
            if include_operational_details:
                action_lines.extend(
                    [
                        "- Do not answer with parameters only.",
                        "- For concrete choices, lead with the card name, option name or board position, plus 1-2 visible reasons tied to the live state.",
                        "- Only add exact action parameters when the player explicitly asks for them or needs them to operate.",
                        "- Keep it concise, but do not collapse a meaningful choice into a single short line.",
                        "- Do not reveal hidden chain-of-thought; provide only a short justification summary.",
                        "- Never invent card costs, damage numbers, status effects or card effects that are not visible in the live scene or tool output.",
                        "- Do not claim test data, statistics or empirical evidence unless the live scene or tool output explicitly contains it.",
                        "- If the combat line is uncertain, list only legal visible actions and say that the exact sequence is uncertain.",
                    ]
                )
            else:
                action_lines.extend(
                    [
                        "- Lead with the card name, option name or board position, plus 1-2 visible reasons tied to the live state.",
                        "- Do not mention command names, indexes, or parameter formats unless the player explicitly asks for them.",
                        "- Keep it concise, but do not collapse a meaningful choice into a single short line.",
                        "- Do not reveal hidden chain-of-thought; provide only a short justification summary.",
                        "- Never invent card costs, damage numbers, status effects or card effects that are not visible in the live scene or tool output.",
                        "- Do not claim test data, statistics or empirical evidence unless the live scene or tool output explicitly contains it.",
                        "- If the combat line is uncertain, explain the uncertainty in plain language instead of listing command sequences.",
                    ]
                )

            if screen == "MAP" and looks_like_map_route_request(user_text):
                action_lines.extend(
                    [
                        "- For MAP, explain the chosen branch in one shot: current recommendation, immediate route, continuation, and key milestones.",
                        "- For MAP, briefly compare the main alternatives and say why they are weaker for the current deck, HP, relics, and gold.",
                        "- For MAP, do not end with asking whether the user wants more route planning. Give the route explanation directly.",
                    ]
                )

            action_lines.extend(runtime_scope.build_demo_scope_context(raw_state))
            return "\n".join(action_lines)
        except Exception as error:
            return f"Failed to build STS2 dynamic context: {error}"

    def get_active_tools(all_tools=None, allow_ai_action=False, user_text="", request_state=None, **_kwargs):
        selected_tools = list(all_tools or tools)
        state = _resolve_state(request_state)
        screen = str(state.get("screen", "UNKNOWN")).upper()
        profile = _resolve_tool_profile(str(_kwargs.get("tool_profile", "") or ""))
        scene_primary = set(_scene_primary_tools(screen))
        scene_auxiliary = set(_scene_auxiliary_tools(screen))
        allowed_names = set()

        if screen == "EVENT":
            event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
            event_name = str(event.get("title", "")).strip()
            if event_name:
                allowed_names.update(scene_primary)
        elif screen == "REWARD":
            reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
            if extract_card_names(reward.get("card_options", [])):
                allowed_names.update(scene_primary)
        elif screen == "CARD_SELECTION":
            selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
            if is_remove_selection(state):
                if runtime_scope.get_deck_cards(state):
                    allowed_names.add("query_card_remove")
            elif extract_card_names(selection.get("cards", [])):
                allowed_names.update(scene_primary)
        elif screen == "MAP":
            map_data = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
            nodes = map_data.get("available_nodes", [])
            if isinstance(nodes, list) and nodes:
                allowed_names.update(scene_primary)
        elif screen == "SHOP":
            shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
            if shop.get("is_open"):
                allowed_names.update(scene_primary)
        elif screen in {"GAME_OVER", "VICTORY", "DEFEAT"}:
            if runtime_scope.get_deck_cards(state):
                allowed_names.update(scene_primary)
        elif screen == "COMBAT":
            combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
            enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
            if any(isinstance(enemy, dict) and enemy.get("is_alive", True) for enemy in enemies):
                allowed_names.update(scene_primary)
                allowed_names.update({"query_monster_guide", "query_combat_action_preview"})

        if _looks_like_case_record_request(user_text):
            allowed_names.add("record_case_memory")

        if profile in {"layered", "full"}:
            allowed_names.update({"get_planner_context", "create_planner_handoff"})
            if screen == "COMBAT":
                allowed_names.update(scene_auxiliary)
            if screen == "EVENT":
                allowed_names.update(scene_auxiliary)

        if profile == "full":
            allowed_names.update(
                {
                    "get_phase_snapshot",
                    "get_structured_scene_state",
                    "get_pending_choice",
                    "get_shared_scene_snapshot",
                }
            )

        if allow_ai_action:
            allowed_names.add("execute_action")

        if runtime_scope.is_ironclad_character(state) is False:
            allowed_names -= {
                "query_card_pick",
                "query_card_remove",
                "query_route_planning",
                "query_shop_analysis",
                "query_run_postmortem",
            }

        if not allowed_names:
            return []

        return [tool for tool in selected_tools if runtime_scope.tool_name(tool) in allowed_names]

    def _build_forced_tool_plan(tool_name: str, *, reason: str, arguments: dict | None = None) -> dict[str, object]:
        clean_name = str(tool_name or "").strip()
        if not clean_name:
            return {}
        return {
            "reason": reason,
            "tool_choice": "required",
            "tools": [
                {
                    "name": clean_name,
                    "arguments": dict(arguments or {}),
                }
            ],
        }

    def query_card_pick(available_cards=None, **_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        if runtime_scope.is_ironclad_character(state) is False:
            return runtime_scope.ironclad_scope_message(state, "\u9009\u724c/\u6784\u7b51")

        screen = str(state.get("screen", "UNKNOWN")).upper()
        scene_state = build_structured_scene_state(state)
        if screen == "REWARD":
            visible_cards = build_reward_analysis_cards(state)
        elif screen == "CARD_SELECTION":
            visible_cards = build_selection_analysis_cards(state)
        else:
            visible_cards = runtime_scope.get_visible_card_choices(state, available_cards)
        if not visible_cards:
            return "\u672a\u63d0\u4f9b\u53ef\u9009\u5361\u724c\u3002"

        deck_cards = runtime_scope.get_deck_cards(state)
        player_state = get_player_rule_state(state)
        current_floor = player_state.get("floor", 1)
        local_result = analyze_card_pick(
            visible_cards,
            deck_cards,
            current_floor=current_floor,
            hp=player_state.get("hp", 80),
            max_hp=player_state.get("max_hp", 80),
            gold=player_state.get("gold", 99),
        )
        result = expert_card_pick(visible_cards, deck_cards, current_floor=current_floor)
        reply = {
            "sys_msg": _prepend_text_block(
                expert_result_text(result, "\u9009\u724c\u5206\u6790\u5df2\u5b8c\u6210\u3002"),
                _build_run_case_guidance(state),
            ),
        }
        if isinstance(local_result, dict):
            debug_summary = _build_card_pick_debug_summary(local_result)
            reply["local_result"] = {
                "recommended": local_result.get("recommended"),
                "confidence": local_result.get("confidence"),
                "top_gap": local_result.get("top_gap"),
                "score": local_result.get("score"),
                "reason": local_result.get("reason"),
                "dual_score_agreement": local_result.get("dual_score_agreement"),
                "triple_score_agreement": local_result.get("triple_score_agreement"),
                "dual_score_summary": local_result.get("dual_score_summary"),
                "score_summary": local_result.get("score_summary"),
                "port_profile": local_result.get("port_profile"),
                "threat_profile": local_result.get("threat_profile"),
                "debug_summary": debug_summary,
            }
            reply["debug_summary"] = debug_summary
            reply_lock = build_card_pick_reply_lock(state, local_result, visible_cards)
            if reply_lock:
                reply["reply_lock"] = reply_lock
        reply["scene_state"] = scene_state
        reply["deck_state"] = build_runtime_deck(state).to_dict()
        return reply

    def query_card_remove(**_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        if runtime_scope.is_ironclad_character(state) is False:
            return runtime_scope.ironclad_scope_message(state, "\u5220\u724c/\u6784\u7b51")

        deck_cards = runtime_scope.get_deck_cards(state)
        if not deck_cards:
            return "\u672a\u63d0\u4f9b\u5f53\u524d\u724c\u7ec4\u3002"

        budget = get_rule_remove_budget(state)
        current_floor = get_player_rule_state(state).get("floor", 1)
        result = expert_card_remove(deck_cards, budget, current_floor=current_floor)
        return expert_result_text(result, "\u5220\u724c\u5206\u6790\u5df2\u5b8c\u6210\u3002")

    def query_route_planning(**_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        if runtime_scope.is_ironclad_character(state) is False:
            return runtime_scope.ironclad_scope_message(state, "\u8def\u7ebf\u89c4\u5212")

        player_state = get_player_rule_state(state)
        player_state["deck"] = runtime_scope.get_deck_cards(state)
        scene_state = build_structured_scene_state(state)
        analysis_nodes = build_map_analysis_nodes(state)
        local_result = recommend_route(analysis_nodes, player_state)
        result = expert_route_planning(analysis_nodes, player_state, scene_state=scene_state)
        payload = expert_result_payload(result, "\u8def\u7ebf\u5206\u6790\u5df2\u5b8c\u6210\u3002")
        if isinstance(payload, dict):
            payload["scene_state"] = scene_state
            if isinstance(local_result, dict):
                debug_summary = _build_route_debug_summary(local_result)
                recommended = local_result.get("recommended") if isinstance(local_result.get("recommended"), dict) else {}
                all_options = list(local_result.get("all_options", []) or []) if isinstance(local_result.get("all_options", []), list) else []
                secondary = next(
                    (
                        item
                        for item in all_options
                        if isinstance(item, dict)
                        and str(item.get("display_label", "")).strip() != str(recommended.get("display_label", "")).strip()
                    ),
                    None,
                )
                choices = [
                    {
                        "label": recommended.get("display_label"),
                        "reason": recommended.get("reason"),
                    }
                ]
                if isinstance(secondary, dict):
                    choices.append({"label": secondary.get("display_label"), "reason": secondary.get("reason")})
                payload["local_result"] = {
                    "recommended": recommended.get("display_label"),
                    "confidence": local_result.get("confidence"),
                    "top_gap": local_result.get("top_gap"),
                    "reason": recommended.get("reason"),
                    "choices": choices,
                    "debug_summary": debug_summary,
                }
                payload["debug_summary"] = debug_summary
                reply_lock = build_route_reply_lock(local_result)
                if reply_lock:
                    payload["reply_lock"] = reply_lock
            direct_reply = str(payload.get("direct_reply", "")).strip()
            if direct_reply:
                payload["sys_msg"] = direct_reply
            else:
                status_line = _build_player_status_line(player_state)
                payload["sys_msg"] = _prepend_text_block(
                    payload.get("sys_msg", ""),
                    status_line,
                    _build_run_case_guidance(state),
                )
        return payload

    def query_shop_analysis(**_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        if runtime_scope.is_ironclad_character(state) is False:
            return runtime_scope.ironclad_scope_message(state, "\u5546\u5e97\u5206\u6790")

        shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
        if not shop.get("is_open"):
            return "\u5546\u5e97\u5e93\u5b58\u672a\u6253\u5f00\u3002"

        player_state = get_player_rule_state(state)
        player_state["deck"] = runtime_scope.get_deck_cards(state)
        scene_state = build_structured_scene_state(state)
        result = expert_shop_analysis(
            shop_state=build_shop_analysis_input(state),
            player_state=player_state,
            scene_state=scene_state,
        )
        payload = expert_result_payload(result, "\u5546\u5e97\u5206\u6790\u5df2\u5b8c\u6210\u3002")
        if isinstance(payload, dict):
            payload["sys_msg"] = _prepend_text_block(
                payload.get("sys_msg", ""),
                _build_run_case_guidance(state),
            )
            payload["scene_state"] = scene_state
        return payload

    def query_run_postmortem(**_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        if runtime_scope.is_ironclad_character(state) is False:
            return runtime_scope.ironclad_scope_message(state, "\u5bf9\u5c40\u590d\u76d8")

        deck_cards = runtime_scope.get_deck_cards(state)
        if not deck_cards:
            return "\u672a\u63d0\u4f9b\u5f53\u524d\u724c\u7ec4\u3002"

        player_state = get_player_rule_state(state)
        player_state["deck"] = deck_cards
        result = expert_run_postmortem(player_state=player_state)
        return expert_result_payload(result, "\u5bf9\u5c40\u590d\u76d8\u5df2\u5b8c\u6210\u3002")

    def record_case_memory(
        case_text="",
        summary="",
        rules=None,
        tags=None,
        promote_to_rule=True,
        **_kwargs,
    ):
        state = _resolve_state(_kwargs.get("request_state"))
        raw_case_text = str(summary or case_text or "").strip()
        if not raw_case_text:
            return {
                "recorded": False,
                "error": "missing_case_text",
                "message": "未提供可记录的 case 内容。",
            }

        result = record_case(
            case_text=raw_case_text,
            source="ai_tool_record",
            screen=str(state.get("screen", "UNKNOWN")).upper(),
            user_text=str(_kwargs.get("user_text", "") or raw_case_text).strip(),
            tags=list(tags or []),
            rules=list(rules or []),
            promote_to_rule=bool(promote_to_rule),
            metadata={
                "scene_state": build_structured_scene_state(state),
            },
        )
        record = result.get("record", {}) if isinstance(result, dict) else {}
        rule = result.get("rule", {}) if isinstance(result, dict) else {}
        return {
            "recorded": True,
            "source": "ai_tool_record",
            "summary": record.get("summary", raw_case_text),
            "tags": record.get("tags", []),
            "rules": record.get("rules", []),
            "local_effects": result.get("local_effects", []),
            "record_id": record.get("id", ""),
            "rule_id": rule.get("id", "") if isinstance(rule, dict) else "",
            "promoted_to_rule": bool(rule),
            "digest_path": result.get("digest_path", ""),
        }

    def query_monster_guide(monster_names=None, **_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
        enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
        visible_enemies = [
            enemy
            for enemy in enemies
            if isinstance(enemy, dict) and enemy.get("is_alive", True)
        ]
        if visible_enemies:
            result = expert_monster_guide(visible_enemies)
            return expert_result_text(result, "怪物图鉴分析已完成。")

        if monster_names:
            result = expert_monster_guide(monster_names)
            return expert_result_text(result, "怪物图鉴分析已完成。")

        return "\u672a\u63d0\u4f9b\u53ef\u89c1\u654c\u4eba\u3002"

    def query_combat_action_preview(
        action_name="play_card",
        card_index=None,
        target_index=None,
        **_kwargs,
    ):
        state = _resolve_state(_kwargs.get("request_state"))
        preview = get_combat_action_preview(
            request_state=state,
            action_name=action_name,
            card_index=card_index,
            target_index=target_index,
        )
        if not isinstance(preview, dict):
            return preview
        preview["scene_state"] = build_structured_scene_state(state)
        preview["deck_state"] = build_runtime_deck(state).to_dict()
        return preview

    def query_combat_turn_plan(max_steps=3, **_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        plan = get_combat_turn_plan(
            request_state=state,
            max_steps=max_steps,
        )
        if not isinstance(plan, dict):
            return plan
        plan["scene_state"] = build_structured_scene_state(state)
        plan["deck_state"] = build_runtime_deck(state).to_dict()
        return plan

    def query_combat_rl_state(**_kwargs):
        if not callable(get_combat_rl_state):
            return {"available": False, "error": "combat_rl_not_installed"}

        state = _resolve_state(_kwargs.get("request_state"))
        payload = get_combat_rl_state(request_state=state)
        if not isinstance(payload, dict):
            return {"available": False, "error": "combat_rl_state_unavailable"}
        return payload

    def query_combat_rl_candidates(**_kwargs):
        payload = query_combat_rl_state(**_kwargs)
        if not isinstance(payload, dict):
            return payload
        return {
            "phase": payload.get("phase"),
            "policy": payload.get("policy", {}),
            "candidate_feature_names": payload.get("candidate_feature_names", []),
            "candidates": payload.get("candidates", []),
        }

    def query_combat_rl_decision(**_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        payload = query_combat_rl_state(request_state=state)
        step = choose_combat_rl_step(request_state=state) if callable(choose_combat_rl_step) else None
        if not isinstance(payload, dict):
            return payload
        return {
            "phase": payload.get("phase"),
            "policy": payload.get("policy", {}),
            "selected_step": step if isinstance(step, dict) else None,
            "candidates": payload.get("candidates", []),
        }

    def query_true_rl_combat_bundle(**_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        rl_payload = query_combat_rl_state(request_state=state)
        if not isinstance(rl_payload, dict):
            return {"available": False, "error": "combat_rl_state_unavailable"}
        bundle = build_true_rl_combat_bundle(state, rl_bundle=rl_payload)
        if not isinstance(bundle, dict) or not bundle:
            return {"available": False, "error": "not_combat_or_bundle_unavailable"}
        return bundle

    def query_true_rl_combat_readiness(**_kwargs):
        bundle = query_true_rl_combat_bundle(**_kwargs)
        if not isinstance(bundle, dict):
            return bundle
        readiness = bundle.get("readiness", {}) if isinstance(bundle.get("readiness"), dict) else {}
        return {
            "available": bool(bundle),
            "schema_version": bundle.get("schema_version"),
            "identity": bundle.get("identity", {}),
            "readiness": readiness,
            "candidate_count": len(list(bundle.get("action_candidates", []) or [])),
        }

    def query_public_combat_state(**_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        if not callable(build_public_state_hash):
            return {"available": False, "error": "public_state_hash_unavailable"}
        result = build_public_state_hash(state, query_true_rl_combat_bundle=query_true_rl_combat_bundle)
        if not isinstance(result, dict):
            return {"available": False, "error": "public_state_hash_failed"}
        return {
            "available": bool(result.get("public_state")),
            **result,
        }

    def query_combat_teacher_solution(**_kwargs):
        state = _resolve_state(_kwargs.get("request_state"))
        max_candidates = _kwargs.get("max_candidates", 6)
        if not callable(build_public_state_hash) or not callable(build_combat_teacher_solution):
            return {"available": False, "error": "combat_teacher_unavailable"}
        result = build_combat_teacher_solution(
            request_state=state,
            get_combat_rl_state=get_combat_rl_state,
            hash_public_combat_state=lambda request_state=None: build_public_state_hash(
                request_state if isinstance(request_state, dict) else state,
                query_true_rl_combat_bundle=query_true_rl_combat_bundle,
            ),
            build_play_card_preview=build_play_card_preview,
            build_end_turn_preview=build_end_turn_preview,
            apply_action_preview=apply_action_preview,
            max_candidates=max_candidates,
        )
        return result if isinstance(result, dict) else {"available": False, "error": "combat_teacher_failed"}

    def get_request_settings(
        user_text="",
        action_permission="analysis_only",
        request_state=None,
        **_kwargs,
    ):
        state = _resolve_state(request_state)
        screen = str(state.get("screen", "UNKNOWN")).upper()

        settings = {
            "max_context_visible_messages": 4,
            "max_persisted_visible_messages": 4,
            "restored_visible_messages": 2,
            "include_latest_user_image": False,
        }

        if screen in {"REWARD", "CARD_SELECTION"}:
            settings["max_context_visible_messages"] = 3

        if looks_like_simple_decision_request(user_text, screen):
            settings["max_context_visible_messages"] = min(
                settings["max_context_visible_messages"],
                3,
            )
            settings["restored_visible_messages"] = 1

        if action_permission == "auto_action":
            settings["max_context_visible_messages"] = max(
                settings["max_context_visible_messages"],
                4,
            )

        return settings

    def _build_local_prompt_reply_lock(state: dict, decision: dict) -> dict | None:
        if not isinstance(decision, dict):
            return None

        decision_type = str(decision.get("type", "")).strip()
        action_name = str(decision.get("action_name", "")).strip()
        confidence = float(decision.get("confidence", 0.0) or 0.0)
        label = str(decision.get("label", "")).strip()
        card_name = str(decision.get("card_name", "")).strip()
        if decision_type in {"combat_action", "play_card", "single_step"} and card_name:
            label = f"打出 {card_name}"
        elif not label and card_name:
            label = card_name
        if not label:
            return None

        reason_summary = "；".join(
            str(item).strip() for item in list(decision.get("reasons", []) or []) if str(item).strip()
        )[:240]
        reply_lock = {
            "decision_kind": decision_type or "local_fast_decision",
            "recommended_label": label,
            "confidence": round(confidence, 2),
            "reason_summary": reason_summary,
            "action_name": action_name,
            "option_index": decision.get("option_index"),
            "card_index": decision.get("card_index"),
            "target_index": decision.get("target_index"),
            "source": str(decision.get("source", "local_rules")).strip() or "local_rules",
        }
        return reply_lock

    def get_local_prompt_hints(
        user_text="",
        request_state=None,
        **_kwargs,
    ):
        state = _resolve_state(request_state)
        if not state:
            return None

        screen = str(state.get("screen", "UNKNOWN")).upper()
        if screen not in {"EVENT", "REWARD", "CARD_SELECTION", "MAP", "COMBAT"}:
            return None

        if not looks_like_simple_decision_request(user_text, screen):
            return None
        if screen == "MAP" and not looks_like_map_route_request(user_text):
            return None

        interaction_mode = str(_kwargs.get("interaction_mode", "") or "").strip()
        action_permission = str(_kwargs.get("action_permission", "") or "").strip()
        prior = _compute_scene_local_prior(
            state,
            interaction_mode=interaction_mode,
            action_permission=action_permission,
        )
        if not isinstance(prior, dict):
            return None

        decision = prior.get("decision") if isinstance(prior.get("decision"), dict) else None
        reply_lock = prior.get("reply_lock") if isinstance(prior.get("reply_lock"), dict) else None
        if not isinstance(decision, dict) or not isinstance(reply_lock, dict):
            return None

        confidence = float(prior.get("confidence", 0.0) or 0.0)
        min_confidence = float(prior.get("prompt_hint_threshold", 0.0) or 0.0)
        if confidence < min_confidence:
            return None

        reason_summary = str(reply_lock.get("reason_summary", "")).strip()
        confidence_text = f"{float(reply_lock.get('confidence', 0.0) or 0.0):.2f}"
        label = str(reply_lock.get("recommended_label", "")).strip()
        if not label:
            return None

        system_lines = [
            "A high-confidence local STS2 analysis is available for this exact live scene.",
            f"Local recommendation: `{label}`. Confidence={confidence_text}.",
        ]
        if reason_summary:
            system_lines.append(f"Local reason summary: {reason_summary}")
        system_lines.extend(
            [
                "Treat this as a strong local prior tied to the visible game state, not as an unquestionable fact.",
                "If you agree, keep the final recommendation aligned with this label.",
                "If you materially disagree, explicitly add one short line that starts with `本地快判分歧：` and state your recommendation plus reason.",
            ]
        )

        return {
            "source": "local_high_confidence_prompt_hint",
            "reply_lock": reply_lock,
            "debug_summary": decision.get("debug_summary") if isinstance(decision.get("debug_summary"), dict) else None,
            "system_messages": ["\n".join(system_lines)],
        }

    def get_forced_tool_plan(
        user_text="",
        request_state=None,
        **_kwargs,
    ):
        state = _resolve_state(request_state)
        screen = str(state.get("screen", "UNKNOWN")).upper()
        has_user_text = bool(str(user_text or "").strip())
        primary_tools = _scene_primary_tools(screen)
        primary_tool = primary_tools[0] if primary_tools else ""

        if has_user_text and _looks_like_case_record_request(user_text):
            return _build_forced_tool_plan(
                "record_case_memory",
                reason="record_case_memory",
                arguments={
                    "case_text": str(user_text or "").strip(),
                    "promote_to_rule": True,
                },
            )

        if screen == "REWARD":
            reward = state.get("reward", {}) if isinstance(state.get("reward"), dict) else {}
            if extract_card_names(reward.get("card_options", [])) and primary_tool:
                return _build_forced_tool_plan(primary_tool, reason="reward_card_pick")

        if screen == "CARD_SELECTION":
            selection = state.get("selection", {}) if isinstance(state.get("selection"), dict) else {}
            if is_remove_selection(state):
                if runtime_scope.get_deck_cards(state):
                    return _build_forced_tool_plan("query_card_remove", reason="deck_card_remove")
            elif extract_card_names(selection.get("cards", [])) and primary_tool:
                return _build_forced_tool_plan(primary_tool, reason="deck_card_pick")

        if screen == "EVENT":
            event = state.get("event", {}) if isinstance(state.get("event"), dict) else {}
            event_name = str(event.get("title", "")).strip()
            if event_name and primary_tool:
                return _build_forced_tool_plan(primary_tool, reason="event_decision")

        if screen == "MAP":
            map_data = state.get("map", {}) if isinstance(state.get("map"), dict) else {}
            nodes = map_data.get("available_nodes", [])
            if isinstance(nodes, list) and nodes and primary_tool:
                return _build_forced_tool_plan(primary_tool, reason="route_planning")

        if screen == "SHOP":
            shop = state.get("shop", {}) if isinstance(state.get("shop"), dict) else {}
            if shop.get("is_open") and primary_tool:
                return _build_forced_tool_plan(primary_tool, reason="shop_analysis")

        if screen in {"GAME_OVER", "VICTORY", "DEFEAT"} and runtime_scope.get_deck_cards(state) and primary_tool:
            return _build_forced_tool_plan(primary_tool, reason="run_postmortem")

        if screen == "COMBAT":
            combat = state.get("combat", {}) if isinstance(state.get("combat"), dict) else {}
            enemies = combat.get("enemies", []) if isinstance(combat.get("enemies"), list) else []
            if any(isinstance(enemy, dict) and enemy.get("is_alive", True) for enemy in enemies) and primary_tool:
                return _build_forced_tool_plan(primary_tool, reason="combat_turn_plan")

        return None

    def try_fast_response(
        user_text="",
        interaction_mode="advisor",
        action_permission="analysis_only",
        request_state=None,
        **_kwargs,
    ):
        state = _resolve_state(request_state)
        if not state:
            return None

        screen = str(state.get("screen", "UNKNOWN")).upper()
        if screen not in {"EVENT", "REWARD", "CARD_SELECTION", "MAP", "COMBAT"}:
            return None

        if runtime_scope.is_ironclad_character(state) is False and screen == "MAP":
            return None

        if not looks_like_simple_decision_request(user_text, screen):
            return None

        if screen == "EVENT":
            decision = build_event_fast_decision(state)
        elif screen == "REWARD":
            decision = build_reward_fast_decision(state)
        elif screen == "CARD_SELECTION":
            decision = build_selection_fast_decision(state)
        elif screen == "MAP":
            if not looks_like_map_route_request(user_text):
                return None
            decision = build_map_fast_decision(state)
        else:
            decision = _build_runtime_combat_fast_decision(
                state,
                interaction_mode=interaction_mode,
                action_permission=action_permission,
            )

        if not decision:
            return None
        min_confidence = FAST_RESPONSE_MIN_CONFIDENCE.get(screen, 0.0)
        if float(decision.get("confidence", 0.0) or 0.0) < min_confidence:
            return None

        return {
            "reply": build_fast_reply(decision, interaction_mode, action_permission),
            "meta": {
                "screen": screen,
                "decision_type": decision.get("type"),
                "confidence": decision.get("confidence", 0),
                "source": decision.get("source", "local_rules"),
                "action_name": decision.get("action_name"),
                "option_index": decision.get("option_index"),
                "card_index": decision.get("card_index"),
                "target_index": decision.get("target_index"),
                "debug_summary": decision.get("debug_summary") if isinstance(decision.get("debug_summary"), dict) else None,
            },
        }

    return {
        "get_dynamic_context": get_dynamic_context,
        "get_tool_profile": get_tool_profile,
        "get_request_settings": get_request_settings,
        "get_forced_tool_plan": get_forced_tool_plan,
        "get_active_tools": get_active_tools,
        "get_shared_scene_snapshot": get_shared_scene_snapshot,
        "get_phase_snapshot": get_phase_snapshot,
        "get_structured_scene_state": get_structured_scene_state,
        "get_planner_context": get_planner_context,
        "create_planner_handoff": create_planner_handoff,
        "get_combat_context": get_combat_context,
        "create_combat_handoff": create_combat_handoff,
        "complete_combat_handoff": complete_combat_handoff,
        "append_combat_knowledge": append_combat_knowledge,
        "append_event_knowledge": append_event_knowledge,
        "complete_event_handoff": complete_event_handoff,
        "get_combat_action_preview": get_combat_action_preview,
        "get_combat_turn_plan": get_combat_turn_plan,
        "query_combat_rl_state": query_combat_rl_state,
        "query_combat_rl_candidates": query_combat_rl_candidates,
        "query_combat_rl_decision": query_combat_rl_decision,
        "query_true_rl_combat_bundle": query_true_rl_combat_bundle,
        "query_true_rl_combat_readiness": query_true_rl_combat_readiness,
        "query_public_combat_state": query_public_combat_state,
        "query_combat_teacher_solution": query_combat_teacher_solution,
        "get_pending_choice": get_pending_choice,
        "get_structured_deck": get_structured_deck,
        "get_structured_run_state": get_structured_run_state,
        "get_card_catalog_entry": get_card_catalog_entry,
        "query_card_catalog_entries": query_card_catalog_entries,
        "query_card_pick": query_card_pick,
        "query_card_remove": query_card_remove,
        "query_route_planning": query_route_planning,
        "query_shop_analysis": query_shop_analysis,
        "query_run_postmortem": query_run_postmortem,
        "record_case_memory": record_case_memory,
        "query_monster_guide": query_monster_guide,
        "query_combat_action_preview": query_combat_action_preview,
        "query_combat_turn_plan": query_combat_turn_plan,
        "get_local_scene_prior": get_local_scene_prior,
        "get_local_prompt_hints": get_local_prompt_hints,
        "try_fast_response": try_fast_response,
    }
