from __future__ import annotations


def build_fast_response_format_exports(env: dict) -> dict[str, object]:
    _ = env

    def _normalize_request_text(user_text: str) -> str:
        return "".join(
            ch
            for ch in str(user_text or "").strip().lower()
            if ch.isalnum() or "\u4e00" <= ch <= "\u9fff"
        )

    def _looks_like_map_route_request(user_text: str) -> bool:
        text = str(user_text or "").strip().lower()
        if not text:
            return False

        normalized = _normalize_request_text(text)
        ambiguous_prompts = {
            _normalize_request_text("地图"),
            _normalize_request_text("看地图"),
            _normalize_request_text("当前地图"),
            _normalize_request_text("地图界面"),
            _normalize_request_text("map"),
            _normalize_request_text("route"),
            _normalize_request_text("path"),
            _normalize_request_text("branch"),
            _normalize_request_text("node"),
        }
        if normalized in ambiguous_prompts:
            return False

        explicit_route_words = (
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
            "which route",
            "which path",
            "which branch",
            "where to go",
            "go left",
            "go right",
            "take left",
            "take right",
            "pick left",
            "pick right",
            "route plan",
            "route planning",
        )
        if any(word in text for word in explicit_route_words):
            return True

        short_route_words = (
            "走",
            "去",
            "左",
            "中",
            "右",
        )
        return len(text) <= 8 and any(word in text for word in short_route_words) and any(mark in text for mark in ("?", "？"))

    def _looks_like_simple_decision_request(user_text: str, screen: str) -> bool:
        text = str(user_text or "").strip().lower()
        if not text:
            return False

        if screen == "MAP":
            return _looks_like_map_route_request(text)

        analysis_words = (
            "为什么",
            "分析",
            "详细",
            "展开",
            "解释",
            "构筑",
            "复盘",
            "总结",
            "思路",
        )
        if any(word in text for word in analysis_words):
            return False

        direct_words = (
            "选什么",
            "选哪个",
            "拿什么",
            "拿哪个",
            "删什么",
            "删哪个",
            "升什么",
            "升哪个",
            "怎么选",
            "推荐",
            "走哪",
            "去哪",
            "选路",
            "哪条路",
            "路线怎么选",
            "怎么打",
            "如何打",
            "出哪张",
            "打哪张",
            "该不该结束回合",
            "pick",
            "choose",
            "which",
            "what should i",
        )
        if any(word in text for word in direct_words):
            return True

        if screen in {"EVENT", "REWARD", "CARD_SELECTION", "MAP", "COMBAT"} and len(text) <= 14 and any(
            mark in text for mark in ("?", "？")
        ):
            return True

        short_action_words = (
            "选",
            "拿",
            "删",
            "升",
            "换",
            "变",
            "走",
            "去",
            "出",
            "打",
            "结束",
            "remove",
            "upgrade",
            "transform",
            "map",
            "path",
            "play",
            "end turn",
        )
        return len(text) <= 12 and any(word in text for word in short_action_words)

    def _build_action_line(decision: dict, action_permission: str) -> str:
        if action_permission == "analysis_only":
            return ""

        action_name = str(decision.get("action_name", "")).strip()
        if not action_name:
            return ""

        label = str(decision.get("label", "")).strip()
        if action_name == "end_turn":
            return "操作：手动时直接点【结束回合】。"

        if action_name == "play_card":
            card_name = str(decision.get("card_name", "")).strip() or label.replace("打出 ", "").strip() or "这张牌"
            target_name = str(decision.get("target_name", "")).strip()
            if target_name:
                return f"操作：手动时先打【{card_name}】，目标选【{target_name}】。"
            return f"操作：手动时先打【{card_name}】。"

        if label:
            return f"操作：手动时直接点【{label}】。"

        return ""

    def _build_fast_reply(decision: dict, interaction_mode: str, action_permission: str) -> str:
        custom_reply = str(decision.get("reply_text", "")).strip()
        if custom_reply:
            return custom_reply

        label = decision.get("label", "当前方案")
        reasons = [str(item).strip() for item in decision.get("reasons", []) if str(item).strip()][:2]
        action_line = _build_action_line(decision, action_permission)

        if interaction_mode == "companion":
            prefix = f"这一步推荐：{label}。"
        else:
            prefix = f"推荐：{label}。"

        body = [prefix]
        if reasons:
            body.append("理由：" + " ".join(reasons))
        if action_line:
            body.append(action_line)
        return "\n".join(body)

    return {
        "_looks_like_map_route_request": _looks_like_map_route_request,
        "_looks_like_simple_decision_request": _looks_like_simple_decision_request,
        "_build_action_line": _build_action_line,
        "_build_fast_reply": _build_fast_reply,
    }
