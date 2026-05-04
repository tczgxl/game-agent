from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_PATH = ADAPTER_DIR / "skills" / "skills.py"


def main() -> int:
    text = SKILLS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(SKILLS_PATH))

    top_level_defs = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
    duplicates = {name: count for name, count in Counter(top_level_defs).items() if count > 1}
    if duplicates:
        raise AssertionError(f"duplicate top-level defs found: {duplicates}")

    required_tokens = [
        "import api_layer",
        "import runtime_scope",
        "from execution_layer import TOOLS, build_runtime_exports",
        "_RUNTIME_EXPORTS = build_runtime_exports(globals())",
        '__all__ = [',
    ]
    for token in required_tokens:
        if token not in text:
            raise AssertionError(f"missing expected runtime assembly token: {token}")

    print("verify_skills_structure: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
