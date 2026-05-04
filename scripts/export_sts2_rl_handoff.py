from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Iterable


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_ROOT = PROJECT_ROOT / "share_release"

DEFAULT_RELATIVE_ITEMS: tuple[str, ...] = (
    "adapters/slay_the_spire2/rl",
    "adapters/slay_the_spire2/scripts/run_ow_combat_rl_system.py",
    "adapters/slay_the_spire2/scripts/refresh_combat_rl_pipeline.py",
    "adapters/slay_the_spire2/scripts/export_combat_rl_samples.py",
    "adapters/slay_the_spire2/scripts/train_combat_linear_ranker.py",
    "adapters/slay_the_spire2/scripts/train_combat_mlp_ranker.py",
    "adapters/slay_the_spire2/scripts/evaluate_combat_rl_policy.py",
    "adapters/slay_the_spire2/scripts/runtime_layout.py",
    "adapters/slay_the_spire2/skills/combat_rl.py",
    "adapters/slay_the_spire2/skills/combat_runtime_bridge.py",
    "adapters/slay_the_spire2/system_support.py",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export a minimal STS2 RL handoff package for external AI collaboration."
    )
    parser.add_argument(
        "--output-dir",
        default="",
        help="Optional explicit output directory. Defaults to share_release/ow_sts2_rl_handoff_<timestamp>.",
    )
    parser.add_argument(
        "--zip",
        action="store_true",
        help="Also generate a zip archive alongside the exported folder.",
    )
    return parser.parse_args()


def _normalize_relpath(value: str) -> str:
    return str(Path(value).as_posix()).strip("/")


def _iter_existing_paths(relative_items: Iterable[str]) -> list[Path]:
    collected: list[Path] = []
    for item in relative_items:
        rel = _normalize_relpath(item)
        candidate = (PROJECT_ROOT / rel).resolve()
        if candidate.exists():
            collected.append(candidate)
    return collected


def _copy_path(src: Path, dest_root: Path) -> list[str]:
    src = src.resolve()
    rel = src.relative_to(PROJECT_ROOT)
    target = (dest_root / rel).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)

    copied: list[str] = []
    if src.is_dir():
        shutil.copytree(
            src,
            target,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        for item in target.rglob("*"):
            if item.is_file():
                copied.append(str(item.relative_to(dest_root).as_posix()))
        return copied

    shutil.copy2(src, target)
    copied.append(str(target.relative_to(dest_root).as_posix()))
    return copied


def export_handoff_package(output_dir: Path) -> dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)
    copied_files: list[str] = []
    copied_roots: list[str] = []

    for src in _iter_existing_paths(DEFAULT_RELATIVE_ITEMS):
        copied_roots.append(str(src.relative_to(PROJECT_ROOT).as_posix()))
        copied_files.extend(_copy_path(src, output_dir))

    copied_files = sorted(set(copied_files))
    copied_roots = sorted(set(copied_roots))
    payload = {
        "package_id": "ow_sts2_rl_handoff_v1",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "project_root": str(PROJECT_ROOT),
        "output_dir": str(output_dir),
        "copied_roots": copied_roots,
        "copied_file_count": len(copied_files),
        "copied_files": copied_files,
    }
    manifest_path = output_dir / "rl_handoff_manifest.json"
    manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> int:
    args = parse_args()
    if str(args.output_dir or "").strip():
        output_dir = Path(args.output_dir).resolve()
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_dir = (DEFAULT_OUTPUT_ROOT / f"ow_sts2_rl_handoff_{stamp}").resolve()

    payload = export_handoff_package(output_dir)
    print(f"Exported RL handoff package: {output_dir}")
    print(f"Copied files: {payload['copied_file_count']}")

    if args.zip:
        archive_base = str(output_dir)
        archive_path = shutil.make_archive(archive_base, "zip", root_dir=str(output_dir))
        print(f"Zip archive: {archive_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
