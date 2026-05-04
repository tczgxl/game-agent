"""Decision-layer imports for the STS2 adapter.

Use this module when the question is "how do we decide" instead of
"how do we call the game API" or "how do we expose tools to the runtime".
"""

import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from knowledge.card_rating import (
    recommend_card_pick as analyze_card_pick,
    recommend_card_remove as analyze_card_remove,
    recommend_card_upgrade as analyze_card_upgrade,
)
from knowledge.event_priority import get_event_priority
from knowledge.knowledge_engine import (
    query_card_pick as expert_card_pick,
    query_card_remove as expert_card_remove,
    query_event_decision as expert_event_decision,
    query_monster_guide as expert_monster_guide,
    query_route_planning as expert_route_planning,
    query_run_postmortem as expert_run_postmortem,
    query_shop_analysis as expert_shop_analysis,
)
from knowledge.route_priority import get_route_strategy, recommend_route
from runtime_scope import (
    build_demo_scope_context,
    get_current_character_info,
    get_deck_cards,
    get_visible_card_choices,
    ironclad_scope_message,
    is_ironclad_character,
    normalize_scope_text,
    tool_name,
)

__all__ = [
    "analyze_card_pick",
    "analyze_card_remove",
    "analyze_card_upgrade",
    "build_demo_scope_context",
    "expert_card_pick",
    "expert_card_remove",
    "expert_event_decision",
    "expert_monster_guide",
    "expert_route_planning",
    "expert_run_postmortem",
    "expert_shop_analysis",
    "get_current_character_info",
    "get_deck_cards",
    "get_event_priority",
    "get_route_strategy",
    "recommend_route",
    "get_visible_card_choices",
    "ironclad_scope_message",
    "is_ironclad_character",
    "normalize_scope_text",
    "tool_name",
]
