from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config  # noqa: E402
from workspace_platform.ui_contract import write_ui_contract_snapshot  # noqa: E402


def main() -> None:
    output_path = Path(project_config.project_path("runtime_data", "ui_contract", "ui_surface_contract.json")).resolve()
    result_path = write_ui_contract_snapshot(output_path)
    print(str(result_path))


if __name__ == "__main__":
    main()
