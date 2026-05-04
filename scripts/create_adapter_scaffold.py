from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import project_config


TEMPLATE_DIR = PROJECT_DIR / "adapters" / "_template"
ADAPTERS_DIR = PROJECT_DIR / "adapters"
VALID_ADAPTER_ID_RE = re.compile(r"^[a-z0-9_]+$")


def _default_role_card(game_name: str) -> str:
    return (
        f"You are a grounded, reliable companion for {game_name}. "
        "Stay practical, avoid guessing, and prefer declared tools."
    )


def _build_manifest(
    *,
    adapter_id: str,
    game_name: str,
    role_card: str,
    interaction_mode: str,
    spoiler_level: str,
    action_permission: str,
    save_dir: str,
    enable_vision: bool,
    enable_voice_input: bool,
    enable_voice_output: bool,
    status: str,
) -> dict[str, object]:
    return {
        "schema_version": project_config.ADAPTER_MANIFEST_SCHEMA_VERSION,
        "discoverable": True,
        "adapter_id": adapter_id,
        "game_name": game_name,
        "default_config": {
            "script_path": project_config.project_relative_path("ow_companion_llm.py"),
            "save_dir": save_dir,
            "adapter_dir": project_config.project_relative_path("adapters", adapter_id),
            "role_card": role_card,
            "model": "",
            "request_visible_messages": 4,
            "persisted_visible_messages": 4,
            "restored_visible_messages": 2,
            "enable_voice_input": enable_voice_input,
            "enable_voice_output": enable_voice_output,
            "enable_vision": enable_vision,
            "interaction_mode": interaction_mode,
            "spoiler_level": spoiler_level,
            "action_permission": action_permission,
            "enable_session_summary": True,
            "status": status,
        },
    }


def _render_skills(template_text: str, *, adapter_id: str, game_name: str, window_title: str) -> str:
    tool_name = f"read_{adapter_id}_overview"
    rendered = template_text.replace('WINDOW_TITLE = "Template Adapter"', f'WINDOW_TITLE = "{window_title}"')
    rendered = rendered.replace("read_adapter_overview", tool_name)
    rendered = rendered.replace(
        "Template adapter is connected. Replace this tool with your first real capability.",
        f"{game_name} adapter is connected. Replace this tool with your first real capability.",
    )
    return rendered


def _render_readme(*, adapter_id: str, game_name: str, window_title: str) -> str:
    return "\n".join(
        [
            f"# {game_name}",
            "",
            "This adapter was scaffolded from `adapters/_template`.",
            "",
            "## Identity",
            "",
            f"- `adapter_id`: `{adapter_id}`",
            f"- `game_name`: `{game_name}`",
            f"- `WINDOW_TITLE`: `{window_title}`",
            "",
            "## Next Steps",
            "",
            "1. Replace the example tool in `skills/skills.py` with the first real capability.",
            "2. Fill in `adapter_manifest.json` defaults for this game's runtime needs.",
            "3. Add adapter-specific diagnostics with `collect_adapter_diagnostics()` if needed.",
            f'4. Run `python scripts/validate_adapter_platform.py --game "{game_name}"` before the first runtime session.',
            "",
        ]
    )


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _copy_template(target_dir: Path) -> None:
    shutil.copytree(
        TEMPLATE_DIR,
        target_dir,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a new adapter scaffold from adapters/_template.")
    parser.add_argument("adapter_id", help="Directory name under adapters/. Use lowercase snake_case.")
    parser.add_argument("--game-name", required=True, help="Launcher display name for this adapter.")
    parser.add_argument("--window-title", default="", help="Runtime window title. Defaults to --game-name.")
    parser.add_argument("--role-card", default="", help="Default role card stored in adapter_manifest.json.")
    parser.add_argument("--save-dir", default="", help="Default save dir to place into adapter_manifest.json.")
    parser.add_argument("--interaction-mode", choices=project_config.INTERACTION_MODES, default="advisor")
    parser.add_argument("--spoiler-level", choices=project_config.SPOILER_LEVELS, default="normal")
    parser.add_argument("--action-permission", choices=project_config.ACTION_PERMISSIONS, default="analysis_only")
    parser.add_argument("--status", default="prototype", help="Initial launcher status label.")
    parser.add_argument("--enable-vision", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--enable-voice-input", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--enable-voice-output", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--force", action="store_true", help="Overwrite an existing adapter directory.")
    parser.add_argument("--dry-run", action="store_true", help="Print the generated manifest without writing files.")
    args = parser.parse_args()

    adapter_id = str(args.adapter_id or "").strip().lower()
    if not VALID_ADAPTER_ID_RE.fullmatch(adapter_id):
        raise SystemExit("adapter_id must be lowercase snake_case using only a-z, 0-9, and _.")
    if adapter_id in {"shared", "_template"}:
        raise SystemExit(f"adapter_id `{adapter_id}` is reserved.")

    game_name = str(args.game_name or "").strip()
    if not game_name:
        raise SystemExit("--game-name is required.")

    current_games = project_config.load_game_configs()
    if game_name in current_games and project_config.resolve_path(str(current_games[game_name].get("adapter_dir", ""))).strip() != str((ADAPTERS_DIR / adapter_id).resolve()):
        raise SystemExit(f"game_name `{game_name}` already exists in launcher configs.")

    if not TEMPLATE_DIR.is_dir():
        raise SystemExit(f"template directory missing: {TEMPLATE_DIR}")

    window_title = str(args.window_title or "").strip() or game_name
    role_card = str(args.role_card or "").strip() or _default_role_card(game_name)
    target_dir = ADAPTERS_DIR / adapter_id

    manifest = _build_manifest(
        adapter_id=adapter_id,
        game_name=game_name,
        role_card=role_card,
        interaction_mode=args.interaction_mode,
        spoiler_level=args.spoiler_level,
        action_permission=args.action_permission,
        save_dir=str(args.save_dir or "").strip(),
        enable_vision=bool(args.enable_vision),
        enable_voice_input=bool(args.enable_voice_input),
        enable_voice_output=bool(args.enable_voice_output),
        status=str(args.status or "prototype").strip() or "prototype",
    )

    if args.dry_run:
        print(f"target_dir: {target_dir}")
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0

    if target_dir.exists():
        if not args.force:
            raise SystemExit(f"target adapter already exists: {target_dir}")
        shutil.rmtree(target_dir)

    _copy_template(target_dir)
    (target_dir / "runtime").mkdir(parents=True, exist_ok=True)
    (target_dir / "runtime" / ".gitkeep").write_text("", encoding="utf-8")

    skills_path = target_dir / "skills" / "skills.py"
    skills_text = skills_path.read_text(encoding="utf-8")
    skills_path.write_text(
        _render_skills(
            skills_text,
            adapter_id=adapter_id,
            game_name=game_name,
            window_title=window_title,
        ),
        encoding="utf-8",
    )

    readme_path = target_dir / "README.md"
    readme_path.write_text(
        _render_readme(adapter_id=adapter_id, game_name=game_name, window_title=window_title),
        encoding="utf-8",
    )
    _write_json(target_dir / project_config.ADAPTER_MANIFEST_FILENAME, manifest)

    print(f"created adapter scaffold: {target_dir}")
    print(f'next: python scripts/validate_adapter_platform.py --game "{game_name}"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
