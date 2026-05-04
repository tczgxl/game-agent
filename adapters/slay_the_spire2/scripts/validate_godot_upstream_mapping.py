from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterator


SCRIPT_DIR = Path(__file__).resolve().parent
ADAPTER_DIR = SCRIPT_DIR.parent
SKILLS_DIR = ADAPTER_DIR / "skills"

for path in (SKILLS_DIR, ADAPTER_DIR):
    text = str(path)
    if text not in sys.path:
        sys.path.insert(0, text)

from godot_upstream_compat import (  # noqa: E402
    map_adapter_action_payload_to_upstream,
    map_upstream_action_to_adapter_payload,
    map_upstream_state_to_adapter_state,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Validate how upstream Godot full-run snapshots map into the "
            "current OW adapter state/action contract."
        )
    )
    parser.add_argument("inputs", nargs="+", help="JSON or JSONL upstream snapshot file(s).")
    parser.add_argument("--jsonl-limit", type=int, default=3, help="Max rows to read from each JSONL file.")
    parser.add_argument("--roundtrip-limit", type=int, default=4, help="How many legal actions to show for roundtrip samples.")
    parser.add_argument("--pretty", action="store_true", help="Print the full mapped adapter payload.")
    parser.add_argument("--output-dir", default="", help="Optional directory to write mapped JSON files.")
    return parser.parse_args()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _unwrap_snapshot(payload: Any) -> dict[str, Any]:
    root = payload if isinstance(payload, dict) else {}
    if "state_type" in root:
        return root
    state = root.get("state")
    if isinstance(state, dict) and "state_type" in state:
        return state
    nested_payload = root.get("payload")
    if isinstance(nested_payload, dict):
        nested_state = nested_payload.get("state")
        if isinstance(nested_state, dict) and "state_type" in nested_state:
            return nested_state
        if "state_type" in nested_payload:
            return nested_payload
    raise ValueError("Could not locate an upstream state payload with `state_type`.")


def iter_snapshots(path: Path, *, jsonl_limit: int) -> Iterator[tuple[str, dict[str, Any]]]:
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        count = 0
        with path.open("r", encoding="utf-8") as handle:
            for line_no, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                payload = json.loads(line)
                yield f"{path.name}:line{line_no}", _unwrap_snapshot(payload)
                count += 1
                if jsonl_limit > 0 and count >= jsonl_limit:
                    break
        return

    yield path.name, _unwrap_snapshot(_load_json(path))


def _render_roundtrip(snapshot: dict[str, Any], *, limit: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw_action in list(snapshot.get("legal_actions", []) or []):
        if not isinstance(raw_action, dict):
            continue
        if raw_action.get("is_enabled") is False or raw_action.get("enabled") is False:
            continue
        adapter_action = map_upstream_action_to_adapter_payload(raw_action, snapshot)
        upstream_roundtrip = map_adapter_action_payload_to_upstream(adapter_action, snapshot)
        rows.append(
            {
                "upstream": raw_action,
                "adapter": adapter_action,
                "roundtrip_upstream": upstream_roundtrip,
            }
        )
        if limit > 0 and len(rows) >= limit:
            break
    return rows


def _write_output(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir).resolve() if args.output_dir else None

    for raw_input in args.inputs:
        input_path = Path(raw_input).resolve()
        if not input_path.exists():
            raise FileNotFoundError(f"Input does not exist: {input_path}")

        for sample_index, (label, snapshot) in enumerate(
            iter_snapshots(input_path, jsonl_limit=max(0, int(args.jsonl_limit))),
            start=1,
        ):
            mapped = map_upstream_state_to_adapter_state(snapshot)
            roundtrip = _render_roundtrip(snapshot, limit=max(0, int(args.roundtrip_limit)))

            print("")
            print(f"== {label} ==")
            print(
                json.dumps(
                    {
                        "upstream_state_type": snapshot.get("state_type"),
                        "adapter_screen": mapped.get("screen"),
                        "floor": mapped.get("run", {}).get("floor"),
                        "available_actions": mapped.get("available_actions", []),
                    },
                    ensure_ascii=False,
                )
            )

            if roundtrip:
                print("-- action_roundtrip --")
                print(json.dumps(roundtrip, ensure_ascii=False, indent=2))

            if args.pretty:
                print("-- mapped_state --")
                print(json.dumps(mapped, ensure_ascii=False, indent=2))

            if output_dir is not None:
                base_name = input_path.stem
                if input_path.suffix.lower() == ".jsonl":
                    output_name = f"{base_name}_{sample_index:04d}.adapter.json"
                else:
                    output_name = f"{base_name}.adapter.json"
                output_path = output_dir / output_name
                _write_output(output_path, mapped)
                print(f"-- wrote -- {output_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
