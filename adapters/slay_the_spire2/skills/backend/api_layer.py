"""Public backend-aware API entry points for the STS2 adapter.

This module stays intentionally thin. It gives readers one obvious place to
look for "how we talk to the game" without forcing them to open multiple files
first, while keeping the actual backend selection in `layer0_api.py`.
"""

import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from layer0_api import (
    check_api_available,
    execute_action,
    get_backend_info,
    get_available_actions_details,
    get_client,
    get_game_state,
    get_player_state,
    reset_client,
)
from game_backend import AdapterBackendClient as Sts2Client

__all__ = [
    "Sts2Client",
    "check_api_available",
    "execute_action",
    "get_backend_info",
    "get_available_actions_details",
    "get_client",
    "get_game_state",
    "get_player_state",
    "reset_client",
]
