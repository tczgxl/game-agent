from __future__ import annotations

import json
import sys
from pathlib import Path


ADAPTER_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = ADAPTER_DIR / "skills"
if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

from adapter_paths import get_runtime_file
from wiki_gap import analyze_wiki_gaps, format_wiki_gap_report


def main() -> int:
    report = analyze_wiki_gaps(adapter_dir=str(ADAPTER_DIR))
    markdown = format_wiki_gap_report(report).strip() + "\n"

    json_path = Path(get_runtime_file("wiki_gap_report.json", str(ADAPTER_DIR)))
    md_path = Path(get_runtime_file("wiki_gap_report.md", str(ADAPTER_DIR)))

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")

    print("wiki_gap_report generated")
    print(f"json: {json_path}")
    print(f"md:   {md_path}")
    print(
        "summary: "
        f"total_cases={report.get('total_cases', 0)}, "
        f"unresolved={report.get('unresolved_cases', 0)}, "
        f"recommended_topics={len(report.get('recommended_topics', []))}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
