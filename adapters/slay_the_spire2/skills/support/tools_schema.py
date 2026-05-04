# tools_schema.py

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_shared_scene_snapshot",
            "description": "Return a compact shared scene snapshot for the current live state.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_phase_snapshot",
            "description": "Return the current phase snapshot, including available actions and pending choice metadata.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_structured_scene_state",
            "description": "Return the structured scene state for the current screen.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_pending_choice",
            "description": "Return the current pending choice payload when the game is waiting for a choice.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_planner_context",
            "description": "Build a state-first planner context with revision guard, local prior, and recommended tool surface.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tool_profile": {
                        "type": "string",
                        "description": "Optional tool profile override: guided, layered, or full.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_planner_handoff",
            "description": "Create a planner handoff packet for the current state, including stale-state guardrails.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tool_profile": {
                        "type": "string",
                        "description": "Optional tool profile override: guided, layered, or full.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_combat_context",
            "description": "Build combat-only context with revision guard and recommended next combat tools.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tool_profile": {
                        "type": "string",
                        "description": "Optional tool profile override: guided, layered, or full.",
                    },
                    "max_steps": {
                        "type": "integer",
                        "description": "Optional preview length for the embedded combat turn plan when full profile is used.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_combat_handoff",
            "description": "Create a combat handoff packet that highlights enemy intents, revision guard, and next tools.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tool_profile": {
                        "type": "string",
                        "description": "Optional tool profile override: guided, layered, or full.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_combat_handoff",
            "description": "Mark a combat handoff as completed and return a structured completion payload.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Short completion summary.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_combat_knowledge",
            "description": "Record a combat lesson or heuristic into runtime case memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "note": {
                        "type": "string",
                        "description": "Combat note or heuristic to record.",
                    },
                    "summary": {
                        "type": "string",
                        "description": "Optional cleaned summary to record instead of the raw note.",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional extra tags.",
                    },
                    "promote_to_rule": {
                        "type": "boolean",
                        "description": "Whether to promote the recorded case into an active rule.",
                    }
                },
                "required": ["note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_event_knowledge",
            "description": "Record an event lesson or heuristic into runtime case memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "note": {
                        "type": "string",
                        "description": "Event note or heuristic to record.",
                    },
                    "summary": {
                        "type": "string",
                        "description": "Optional cleaned summary to record instead of the raw note.",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional extra tags.",
                    },
                    "promote_to_rule": {
                        "type": "boolean",
                        "description": "Whether to promote the recorded case into an active rule.",
                    }
                },
                "required": ["note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_event_handoff",
            "description": "Mark an event handoff as completed and return a structured completion payload.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Short completion summary.",
                    },
                    "chosen_option": {
                        "type": "string",
                        "description": "Optional chosen event option label.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_case_memory",
            "description": "把用户提到的案例或反例记录到运行时 case 记忆中，并可选晋升为主动规则。",
            "parameters": {
                "type": "object",
                "properties": {
                    "case_text": {
                        "type": "string",
                        "description": "用户提供的原始案例记录或简短案例总结。",
                    },
                    "summary": {
                        "type": "string",
                        "description": "可选的整理后总结；不填则使用 case_text。",
                    },
                    "rules": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选的显式规则条目，由案例提炼而来。",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选标签，例如 card_pick、route、map、shop、event、system_behavior。",
                    },
                    "promote_to_rule": {
                        "type": "boolean",
                        "description": "是否同时将该记录提升为 active case_rules。",
                    },
                },
                "required": ["case_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_action",
            "description": "执行一个合法的游戏内动作。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "合法动作名。"},
                    "card_index": {"type": "integer", "description": "需要时填写卡牌索引。"},
                    "target_index": {"type": "integer", "description": "需要时填写目标索引。"},
                    "option_index": {"type": "integer", "description": "需要时填写选项索引。"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_card_pick",
            "description": "对可选卡牌进行排序推荐。",
            "parameters": {
                "type": "object",
                "properties": {
                    "available_cards": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可见卡牌名称。",
                    }
                },
                "required": ["available_cards"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_event_decision",
            "description": "推荐事件中的最佳选项。",
            "parameters": {
                "type": "object",
                "properties": {
                    "event_name": {"type": "string", "description": "当前事件名称。"}
                },
                "required": ["event_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_route_planning",
            "description": "推荐当前地图中的最佳节点。",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_shop_analysis",
            "description": "结合卡组需求、当前金币、商店库存和删牌价值分析当前商店。",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_card_remove",
            "description": "推荐最值得移除的卡牌。",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_run_postmortem",
            "description": "复盘失败对局，将当前卡组与推断出的构筑轴和支援组件进行对比。",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_monster_guide",
            "description": "说明敌人的威胁与应对方式。",
            "parameters": {
                "type": "object",
                "properties": {
                    "monster_names": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可见敌人名称。",
                    },
                    "player_state": {
                        "type": "object",
                        "description": "可选的玩家状态，包含卡组、楼层、血量等，用于构筑感知的对局建议。",
                    }
                },
                "required": ["monster_names"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_combat_action_preview",
            "description": "预览一个可见的战斗动作，并返回结构化的预期格挡、伤害、目标和剩余伤害缺口。",
            "parameters": {
                "type": "object",
                "properties": {
                    "action_name": {
                        "type": "string",
                        "description": "要预览的战斗动作。支持 play_card、end_turn。",
                    },
                    "card_index": {
                        "type": "integer",
                        "description": "当 action_name 为 play_card 时必填。使用当前战斗场景中可见的手牌索引。",
                    },
                    "target_index": {
                        "type": "integer",
                        "description": "可选的目标索引偏好，供需要指定目标的卡牌使用。",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_combat_turn_plan",
            "description": "生成只基于可见信息的 1 到 5 步战斗回合计划，并预测剩余伤害缺口和能量。",
            "parameters": {
                "type": "object",
                "properties": {
                    "max_steps": {
                        "type": "integer",
                        "description": "返回计划的最大步数，建议范围 1 到 5。",
                    }
                },
            },
        },
    },
]
