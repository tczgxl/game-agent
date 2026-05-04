"""Execution/runtime-layer entry points for the STS2 adapter."""

import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from runtime_exports import build_runtime_exports
from tools_schema import TOOLS

__all__ = [
    "TOOLS",
    "build_runtime_exports",
]
