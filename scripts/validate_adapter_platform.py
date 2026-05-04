from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from adapters.shared.adapter_contract import validate_adapter_contract
from project_config import load_game_configs, load_settings, resolve_game_config_paths
from workspace_platform.diagnostics import collect_game_diagnostics_with_contract


def _normalize_level(value: str) -> str:
    return str(value or "").strip().lower() or "info"


def _format_diagnostic(level: str, message: str) -> str:
    return f"[{_normalize_level(level).upper()}] {str(message or '').strip()}"


def _has_errors(diagnostics: list[tuple[str, str]]) -> bool:
    return any(_normalize_level(level) == "error" for level, _message in diagnostics)


def _select_games(all_configs: dict[str, dict], selected_names: list[str]) -> list[tuple[str, dict]]:
    selected = [str(name or "").strip().lower() for name in selected_names if str(name or "").strip()]
    if not selected:
        return list(all_configs.items())

    matched: list[tuple[str, dict]] = []
    missing = set(selected)
    for game_name, game_config in all_configs.items():
        normalized = game_name.strip().lower()
        if normalized in missing:
            matched.append((game_name, game_config))
            missing.remove(normalized)

    if missing:
        available = ", ".join(sorted(all_configs))
        raise SystemExit(f"Unknown game name(s): {', '.join(sorted(missing))}. Available: {available}")
    return matched


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate configured adapters against the shared host runtime contract.")
    parser.add_argument(
        "--game",
        action="append",
        default=[],
        help="Exact launcher game name from adapter manifests or config/games_manager_config.json. Can be passed multiple times.",
    )
    parser.add_argument(
        "--offline-only",
        action="store_true",
        help="Skip adapter live diagnostics and validate only local structure, manifests, files, and Python dependencies.",
    )
    parser.add_argument(
        "--strict-live",
        action="store_true",
        help="Return a non-zero exit code when live adapter diagnostics report errors.",
    )
    args = parser.parse_args()

    game_configs = load_game_configs()
    settings = load_settings()
    selected_games = _select_games(game_configs, args.game)

    has_offline_error = False
    has_live_error = False
    for index, (game_name, raw_config) in enumerate(selected_games):
        resolved_config = resolve_game_config_paths(raw_config)
        offline_contract_report = validate_adapter_contract(
            resolved_config.get("adapter_dir", ""),
            game_config=resolved_config,
            settings=settings,
            run_adapter_diagnostics=False,
        )
        offline_contract_diagnostics = list(offline_contract_report.get("diagnostics", []) or [])

        live_contract_diagnostics: list[tuple[str, str]] = []
        if not args.offline_only:
            live_contract_report = validate_adapter_contract(
                resolved_config.get("adapter_dir", ""),
                game_config=resolved_config,
                settings=settings,
                run_adapter_diagnostics=True,
            )
            live_contract_diagnostics = [
                item for item in list(live_contract_report.get("diagnostics", []) or []) if item not in offline_contract_diagnostics
            ]

        launcher_diagnostics = list(
            collect_game_diagnostics_with_contract(
                raw_config,
                settings,
                contract_report=offline_contract_report,
            )
            or []
        )
        launcher_extra_diagnostics = [item for item in launcher_diagnostics if item not in offline_contract_diagnostics]

        if index:
            print()
        print(f"== {game_name} ==")
        print(f"adapter_dir: {resolved_config.get('adapter_dir', '')}")
        print(f"declared_tools: {len(offline_contract_report.get('declared_tool_names', []) or [])}")
        hooks = offline_contract_report.get("available_hooks", []) or []
        print(f"hooks: {', '.join(hooks) if hooks else '<none>'}")
        skill_groups = offline_contract_report.get("skill_groups", []) or []
        if skill_groups:
            print("skill_groups:")
            for group in skill_groups:
                label = str(group.get("label", "")).strip() or str(group.get("id", "")).strip()
                scope = str(group.get("scope", "")).strip() or "unknown"
                tools = list(group.get("tools", []) or [])
                print(f"  - [{scope}] {label}: {', '.join(tools)}")
        else:
            print("skill_groups: <none>")
        print("offline contract diagnostics:")
        if offline_contract_diagnostics:
            for level, message in offline_contract_diagnostics:
                print(f"  {_format_diagnostic(level, message)}")
            has_offline_error = has_offline_error or _has_errors(offline_contract_diagnostics)
        else:
            print("  <none>")

        print("live dependency diagnostics:")
        if args.offline_only:
            print("  <skipped>")
        elif live_contract_diagnostics:
            for level, message in live_contract_diagnostics:
                print(f"  {_format_diagnostic(level, message)}")
            has_live_error = has_live_error or _has_errors(live_contract_diagnostics)
        else:
            print("  <none>")

        print("launcher-only diagnostics:")
        if launcher_extra_diagnostics:
            for level, message in launcher_extra_diagnostics:
                print(f"  {_format_diagnostic(level, message)}")
            has_offline_error = has_offline_error or _has_errors(launcher_extra_diagnostics)
        else:
            print("  <none>")

    print("")
    print("== Summary ==")
    print(f"offline_errors: {'yes' if has_offline_error else 'no'}")
    print(f"live_errors: {'yes' if has_live_error else 'no'}")
    if args.offline_only:
        print("mode: offline_only")
    elif args.strict_live:
        print("mode: strict_live")
    else:
        print("mode: default_non_strict_live")

    return 1 if has_offline_error or (args.strict_live and has_live_error) else 0


if __name__ == "__main__":
    raise SystemExit(main())
