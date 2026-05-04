from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import project_config
from adapters.shared.runtime_observability import (
    RequestPoint,
    build_request_metrics_summary,
    build_request_points as shared_build_request_points,
    load_request_log_entries,
)


ADAPTERS_DIR = Path(project_config.ADAPTERS_DIR)
DEFAULT_OUTPUT_DIR = Path(project_config.get_request_metrics_dashboard_dir())

IMAGE_SIZE = (1680, 1080)
PAGE_BG = "#0B1020"
PANEL_BG = "#121A30"
PANEL_BORDER = "#243453"
GRID_COLOR = "#2D3F63"
TEXT_PRIMARY = "#EAF1FF"
TEXT_MUTED = "#93A5C6"
ACCENT_BLUE = "#59A8FF"
ACCENT_CYAN = "#58D1C9"
ACCENT_ORANGE = "#FFB25B"
ACCENT_RED = "#FF7070"
ACCENT_PURPLE = "#B48CFF"
ACCENT_GREEN = "#78D483"
ACCENT_YELLOW = "#F3D36A"

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render a recent request dashboard for token usage and response latency."
    )
    parser.add_argument("--log-file", default="", help="Explicit path to a ceshi.json log file.")
    parser.add_argument(
        "--adapter-dir",
        default="",
        help="Adapter directory that contains runtime/ceshi.json. Used when --log-file is omitted.",
    )
    parser.add_argument("--tail", type=int, default=12, help="Number of latest requests to visualize.")
    parser.add_argument("--output", default="", help="Optional output PNG path.")
    parser.add_argument("--title", default="", help="Optional dashboard title override.")
    return parser.parse_args()
def _resolve_log_path(args: argparse.Namespace) -> Path:
    if str(args.log_file or "").strip():
        candidate = Path(str(args.log_file).strip()).expanduser()
        if not candidate.is_absolute():
            candidate = (PROJECT_ROOT / candidate).resolve()
        return candidate

    if str(args.adapter_dir or "").strip():
        candidate = Path(str(args.adapter_dir).strip()).expanduser()
        if not candidate.is_absolute():
            candidate = (PROJECT_ROOT / candidate).resolve()
        if candidate.is_dir():
            return (candidate / "runtime" / "ceshi.json").resolve()
        return candidate.resolve()

    candidates = [
        path
        for path in ADAPTERS_DIR.glob("*/runtime/ceshi.json")
        if path.exists() and path.stat().st_size > 5
    ]
    if not candidates:
        raise FileNotFoundError("No adapter runtime log was found under adapters/*/runtime/ceshi.json.")
    return max(candidates, key=lambda item: item.stat().st_mtime).resolve()


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path.resolve())


def _cleanup_old_dashboards(output_dir: Path) -> None:
    if not output_dir.exists():
        return
    patterns = (
        "*recent_request_dashboard*.png",
        "*recent_request_dashboard*.json",
    )
    for pattern in patterns:
        for item in output_dir.glob(pattern):
            if not item.is_file():
                continue
            try:
                item.unlink()
            except OSError:
                continue
def _font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = []
    if bold:
        candidates.extend(
            [
                r"C:\Windows\Fonts\msyhbd.ttc",
                r"C:\Windows\Fonts\segoeuib.ttf",
                r"C:\Windows\Fonts\arialbd.ttf",
            ]
        )
    else:
        candidates.extend(
            [
                r"C:\Windows\Fonts\msyh.ttc",
                r"C:\Windows\Fonts\segoeui.ttf",
                r"C:\Windows\Fonts\arial.ttf",
            ]
        )
    for candidate in candidates:
        path = Path(candidate)
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _measure(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    if not text:
        return (0, 0)
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    return right - left, bottom - top


def _rounded_panel(draw: ImageDraw.ImageDraw, rect: tuple[int, int, int, int]) -> None:
    draw.rounded_rectangle(rect, radius=24, fill=PANEL_BG, outline=PANEL_BORDER, width=2)


def _inner_rect(rect: tuple[int, int, int, int], padding: int) -> tuple[int, int, int, int]:
    left, top, right, bottom = rect
    return (left + padding, top + padding, right - padding, bottom - padding)


def _draw_panel_header(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    title: str,
    subtitle: str = "",
) -> tuple[int, int, int, int]:
    _rounded_panel(draw, rect)
    title_font = _font(26, bold=True)
    subtitle_font = _font(15)
    left, top, right, bottom = rect
    draw.text((left + 22, top + 18), title, font=title_font, fill=TEXT_PRIMARY)
    if subtitle:
        draw.text((left + 22, top + 52), subtitle, font=subtitle_font, fill=TEXT_MUTED)
    return (left + 18, top + 84, right - 18, bottom - 16)


def _nice_max(value: float) -> float:
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    fraction = value / (10 ** exponent)
    if fraction <= 1:
        nice = 1
    elif fraction <= 2:
        nice = 2
    elif fraction <= 5:
        nice = 5
    else:
        nice = 10
    return nice * (10 ** exponent)


def _draw_axes(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    y_max: float,
    y_suffix: str = "",
    x_labels: list[str] | None = None,
) -> tuple[tuple[int, int, int, int], list[float], list[float]]:
    left, top, right, bottom = rect
    plot = (left + 56, top + 6, right - 14, bottom - 42)
    plot_left, plot_top, plot_right, plot_bottom = plot
    grid_steps = 4
    label_font = _font(13)

    for step in range(grid_steps + 1):
        y = plot_bottom - ((plot_bottom - plot_top) * step / grid_steps)
        draw.line((plot_left, y, plot_right, y), fill=GRID_COLOR, width=1)
        value = y_max * step / grid_steps
        label = f"{int(round(value))}{y_suffix}"
        width, height = _measure(draw, label, label_font)
        draw.text((plot_left - 10 - width, y - height / 2), label, font=label_font, fill=TEXT_MUTED)

    draw.line((plot_left, plot_top, plot_left, plot_bottom), fill=PANEL_BORDER, width=2)
    draw.line((plot_left, plot_bottom, plot_right, plot_bottom), fill=PANEL_BORDER, width=2)

    xs: list[float] = []
    labels = x_labels or []
    count = max(1, len(labels))
    for index in range(count):
        if count == 1:
            x = (plot_left + plot_right) / 2
        else:
            x = plot_left + ((plot_right - plot_left) * index / (count - 1))
        xs.append(x)
        if labels:
            label = labels[index]
            width, _height = _measure(draw, label, label_font)
            draw.text((x - width / 2, plot_bottom + 10), label, font=label_font, fill=TEXT_MUTED)
    return plot, xs, [plot_top, plot_bottom]


def _series_points(values: list[float], plot: tuple[int, int, int, int], y_max: float) -> list[tuple[float, float]]:
    plot_left, plot_top, plot_right, plot_bottom = plot
    if not values:
        return []
    points: list[tuple[float, float]] = []
    count = len(values)
    for index, value in enumerate(values):
        if count == 1:
            x = (plot_left + plot_right) / 2
        else:
            x = plot_left + ((plot_right - plot_left) * index / (count - 1))
        ratio = 0.0 if y_max <= 0 else max(0.0, min(1.0, value / y_max))
        y = plot_bottom - ratio * (plot_bottom - plot_top)
        points.append((x, y))
    return points


def _draw_line_chart(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    title: str,
    x_labels: list[str],
    series: list[tuple[str, list[float], str]],
    y_suffix: str = "",
) -> None:
    body = _draw_panel_header(draw, rect, title)
    all_values = [value for _name, values, _color in series for value in values]
    y_max = _nice_max(max(all_values) * 1.15 if all_values else 1.0)
    plot, _xs, _ys = _draw_axes(draw, body, y_max, y_suffix=y_suffix, x_labels=x_labels)

    legend_font = _font(13)
    legend_x = plot[0] + 4
    legend_y = body[1] - 24
    for name, _values, color in series:
        draw.rounded_rectangle((legend_x, legend_y + 4, legend_x + 10, legend_y + 14), radius=3, fill=color)
        draw.text((legend_x + 16, legend_y), name, font=legend_font, fill=TEXT_MUTED)
        legend_x += 16 + _measure(draw, name, legend_font)[0] + 18

    for _name, values, color in series:
        points = _series_points(values, plot, y_max)
        if len(points) >= 2:
            draw.line(points, fill=color, width=4)
        for x, y in points:
            draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=color, outline=PAGE_BG)


def _draw_grouped_bar_chart(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    title: str,
    x_labels: list[str],
    series: list[tuple[str, list[float], str]],
    y_suffix: str = "",
) -> None:
    body = _draw_panel_header(draw, rect, title)
    all_values = [value for _name, values, _color in series for value in values]
    y_max = _nice_max(max(all_values) * 1.15 if all_values else 1.0)
    plot, _xs, _ys = _draw_axes(draw, body, y_max, y_suffix=y_suffix, x_labels=x_labels)
    plot_left, plot_top, plot_right, plot_bottom = plot
    count = max(1, len(x_labels))
    groups = max(1, len(series))
    slot = (plot_right - plot_left) / count
    group_width = min(56, slot * 0.7)
    bar_width = max(8, group_width / max(1, groups))

    legend_font = _font(13)
    legend_x = plot_left + 4
    legend_y = body[1] - 24
    for name, _values, color in series:
        draw.rounded_rectangle((legend_x, legend_y + 4, legend_x + 10, legend_y + 14), radius=3, fill=color)
        draw.text((legend_x + 16, legend_y), name, font=legend_font, fill=TEXT_MUTED)
        legend_x += 16 + _measure(draw, name, legend_font)[0] + 18

    for series_index, (_name, values, color) in enumerate(series):
        for index, value in enumerate(values):
            center_x = plot_left + slot * index + slot / 2
            left = center_x - group_width / 2 + bar_width * series_index
            right = left + bar_width - 4
            ratio = 0.0 if y_max <= 0 else max(0.0, min(1.0, value / y_max))
            top = plot_bottom - ratio * (plot_bottom - plot_top)
            draw.rounded_rectangle((left, top, right, plot_bottom), radius=6, fill=color)


def _draw_stacked_bar_chart(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    title: str,
    x_labels: list[str],
    series: list[tuple[str, list[float], str]],
    y_suffix: str = "",
) -> None:
    body = _draw_panel_header(draw, rect, title)
    totals = [sum(values[index] for _name, values, _color in series) for index in range(len(x_labels))]
    y_max = _nice_max(max(totals) * 1.15 if totals else 1.0)
    plot, _xs, _ys = _draw_axes(draw, body, y_max, y_suffix=y_suffix, x_labels=x_labels)
    plot_left, plot_top, plot_right, plot_bottom = plot
    count = max(1, len(x_labels))
    slot = (plot_right - plot_left) / count
    bar_width = min(42, slot * 0.55)

    legend_font = _font(13)
    legend_x = plot_left + 4
    legend_y = body[1] - 24
    for name, _values, color in series:
        draw.rounded_rectangle((legend_x, legend_y + 4, legend_x + 10, legend_y + 14), radius=3, fill=color)
        draw.text((legend_x + 16, legend_y), name, font=legend_font, fill=TEXT_MUTED)
        legend_x += 16 + _measure(draw, name, legend_font)[0] + 18

    for index in range(count):
        center_x = plot_left + slot * index + slot / 2
        left = center_x - bar_width / 2
        right = center_x + bar_width / 2
        current_bottom = plot_bottom
        for _name, values, color in series:
            value = values[index]
            ratio = 0.0 if y_max <= 0 else max(0.0, min(1.0, value / y_max))
            top = current_bottom - ratio * (plot_bottom - plot_top)
            draw.rounded_rectangle((left, top, right, current_bottom), radius=6, fill=color)
            current_bottom = top


def _draw_scatter_chart(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    title: str,
    points: list[RequestPoint],
) -> None:
    body = _draw_panel_header(draw, rect, title, "Each dot is one recent request")
    left, top, right, bottom = body
    plot = (left + 56, top + 10, right - 12, bottom - 42)
    plot_left, plot_top, plot_right, plot_bottom = plot
    draw.line((plot_left, plot_top, plot_left, plot_bottom), fill=PANEL_BORDER, width=2)
    draw.line((plot_left, plot_bottom, plot_right, plot_bottom), fill=PANEL_BORDER, width=2)

    max_x = _nice_max(max((point.total_tokens for point in points), default=1) * 1.15)
    max_y = _nice_max(max((point.total_ms for point in points), default=1.0) * 1.15)
    label_font = _font(13)
    for step in range(5):
        x = plot_left + (plot_right - plot_left) * step / 4
        y = plot_bottom - (plot_bottom - plot_top) * step / 4
        draw.line((x, plot_top, x, plot_bottom), fill=GRID_COLOR, width=1)
        draw.line((plot_left, y, plot_right, y), fill=GRID_COLOR, width=1)
        x_label = f"{int(round(max_x * step / 4))}"
        y_label = f"{int(round(max_y * step / 4))} ms"
        x_width, _ = _measure(draw, x_label, label_font)
        y_width, y_height = _measure(draw, y_label, label_font)
        draw.text((x - x_width / 2, plot_bottom + 10), x_label, font=label_font, fill=TEXT_MUTED)
        draw.text((plot_left - 10 - y_width, y - y_height / 2), y_label, font=label_font, fill=TEXT_MUTED)

    for point in points:
        x_ratio = 0.0 if max_x <= 0 else point.total_tokens / max_x
        y_ratio = 0.0 if max_y <= 0 else point.total_ms / max_y
        x = plot_left + x_ratio * (plot_right - plot_left)
        y = plot_bottom - y_ratio * (plot_bottom - plot_top)
        color = ACCENT_CYAN if point.token_source.startswith("responses") or point.token_source.startswith("chat") else ACCENT_ORANGE
        draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill=color, outline=PAGE_BG, width=2)
        draw.text((x + 10, y - 10), f"#{point.index}", font=label_font, fill=TEXT_MUTED)

    caption_font = _font(14)
    draw.text((plot_left, top - 28), "X = total tokens, Y = total latency", font=caption_font, fill=TEXT_MUTED)


def _draw_summary_panel(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    points: list[RequestPoint],
    log_path: Path,
) -> None:
    body = _draw_panel_header(draw, rect, "Summary", _display_path(log_path))
    left, top, right, bottom = body
    title_font = _font(18, bold=True)
    text_font = _font(16)

    entry_count = len(points)
    api_rows = sum(1 for point in points if not point.token_source.startswith("estimated"))
    estimated_rows = entry_count - api_rows
    avg_total_ms = round(sum(point.total_ms for point in points) / entry_count, 1) if points else 0.0
    avg_total_tokens = round(sum(point.total_tokens for point in points) / entry_count, 1) if points else 0.0
    avg_output_tps = round(sum(point.output_tokens_per_sec for point in points) / entry_count, 2) if points else 0.0
    latest = points[-1] if points else None
    response_breakdown = Counter(point.response_path or "unknown" for point in points)

    lines = [
        f"Requests visualized: {entry_count}",
        f"Average total latency: {avg_total_ms} ms",
        f"Average total tokens: {avg_total_tokens}",
        f"Average output throughput: {avg_output_tps} tok/s",
        f"Rows with real API usage: {api_rows}",
        f"Rows using fallback estimate: {estimated_rows}",
    ]
    if latest:
        lines.extend(
            [
                f"Latest request: {latest.label}  ({latest.total_tokens} tok, {latest.total_ms} ms)",
                f"Latest response path: {latest.response_path or 'unknown'}",
            ]
        )

    y = top + 4
    draw.text((left, y), "Highlights", font=title_font, fill=TEXT_PRIMARY)
    y += 34
    for line in lines:
        draw.text((left, y), line, font=text_font, fill=TEXT_MUTED)
        y += 28

    y += 8
    draw.text((left, y), "Response Path Mix", font=title_font, fill=TEXT_PRIMARY)
    y += 34
    for name, count in response_breakdown.most_common(4):
        ratio = count / max(1, entry_count)
        bar_right = left + 260 * ratio
        draw.rounded_rectangle((left, y + 8, left + 260, y + 22), radius=6, fill="#1C2842")
        draw.rounded_rectangle((left, y + 8, bar_right, y + 22), radius=6, fill=ACCENT_PURPLE)
        draw.text((left + 272, y), f"{name}: {count}", font=text_font, fill=TEXT_MUTED)
        y += 30

    y += 10
    note = "Legacy rows without usage fields use a rough estimate, especially for older image requests."
    draw.text((left, min(y, bottom - 24)), note, font=_font(13), fill=TEXT_MUTED)


def render_dashboard(points: list[RequestPoint], log_path: Path, title: str) -> Image.Image:
    image = Image.new("RGB", IMAGE_SIZE, PAGE_BG)
    draw = ImageDraw.Draw(image)

    title_font = _font(36, bold=True)
    subtitle_font = _font(17)
    draw.text((48, 34), title, font=title_font, fill=TEXT_PRIMARY)
    source_breakdown = Counter(point.token_source for point in points)
    subtitle = (
        f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  |  tail={len(points)}  |  "
        f"token_sources={dict(source_breakdown)}"
    )
    draw.text((48, 82), subtitle, font=subtitle_font, fill=TEXT_MUTED)

    panel_gap = 24
    panel_width = (IMAGE_SIZE[0] - 48 * 2 - panel_gap * 2) // 3
    panel_height = (IMAGE_SIZE[1] - 132 - 40 - panel_gap) // 2

    panels: list[tuple[int, int, int, int]] = []
    for row in range(2):
        for col in range(3):
            left = 48 + col * (panel_width + panel_gap)
            top = 132 + row * (panel_height + panel_gap)
            panels.append((left, top, left + panel_width, top + panel_height))

    labels = [point.label for point in points]
    total_tokens = [point.total_tokens for point in points]
    total_ms = [point.total_ms for point in points]
    prompt_tokens = [point.prompt_tokens for point in points]
    completion_tokens = [point.completion_tokens for point in points]
    first_stage_ms = [point.first_model_ms for point in points]
    tool_stage_ms = [point.tool_total_ms for point in points]
    second_stage_ms = [point.second_model_ms for point in points]
    model_stage_ms = [round(point.first_model_ms + point.second_model_ms, 1) for point in points]
    throughput = [point.output_tokens_per_sec for point in points]

    _draw_line_chart(
        draw,
        panels[0],
        "Total Tokens",
        labels,
        [
            ("total", total_tokens, ACCENT_BLUE),
            ("completion", completion_tokens, ACCENT_CYAN),
        ],
    )
    _draw_line_chart(
        draw,
        panels[1],
        "Total Latency",
        labels,
        [
            ("total ms", total_ms, ACCENT_RED),
            ("model ms", model_stage_ms, ACCENT_PURPLE),
        ],
        y_suffix=" ms",
    )
    _draw_grouped_bar_chart(
        draw,
        panels[2],
        "Prompt vs Completion",
        labels,
        [
            ("prompt", prompt_tokens, ACCENT_ORANGE),
            ("completion", completion_tokens, ACCENT_CYAN),
        ],
    )
    _draw_stacked_bar_chart(
        draw,
        panels[3],
        "Latency Breakdown",
        labels,
        [
            ("first", first_stage_ms, ACCENT_BLUE),
            ("tools", tool_stage_ms, ACCENT_YELLOW),
            ("second", second_stage_ms, ACCENT_PURPLE),
        ],
        y_suffix=" ms",
    )
    _draw_scatter_chart(draw, panels[4], "Tokens vs Latency", points)
    _draw_summary_panel(draw, panels[5], points, log_path)

    return image


def build_summary(points: list[RequestPoint], log_path: Path, output_png: Path) -> dict[str, Any]:
    summary = build_request_metrics_summary(points)
    latest = summary.get("latest", {}) if isinstance(summary.get("latest"), dict) else {}
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "log_path": _display_path(log_path),
        "output_png": _display_path(output_png),
        "tail_count": int(summary.get("tail_count", len(points)) or 0),
        "token_source_breakdown": dict(summary.get("token_source_breakdown", {}) or {}),
        "response_path_breakdown": dict(summary.get("response_path_breakdown", {}) or {}),
        "latest": latest,
        "points": [
            {
                "index": point.index,
                "label": point.label,
                "timestamp": point.timestamp,
                "request_id": point.request_id,
                "response_path": point.response_path,
                "prompt_tokens": point.prompt_tokens,
                "completion_tokens": point.completion_tokens,
                "total_tokens": point.total_tokens,
                "token_source": point.token_source,
                "total_ms": point.total_ms,
                "first_model_ms": point.first_model_ms,
                "tool_total_ms": point.tool_total_ms,
                "second_model_ms": point.second_model_ms,
                "output_tokens_per_sec": point.output_tokens_per_sec,
            }
            for point in points
        ],
    }


def main() -> int:
    args = parse_args()
    log_path = _resolve_log_path(args)
    entries = load_request_log_entries(log_path)
    if not entries:
        raise SystemExit(f"No log entries found in {log_path}")

    points = shared_build_request_points(entries, args.tail)
    adapter_name = log_path.parents[1].name if log_path.name.lower() == "ceshi.json" else log_path.stem
    title = str(args.title or "").strip() or f"{adapter_name} Recent Request Dashboard"

    output_text = str(args.output or "").strip()
    if output_text:
        output_png = Path(output_text)
        if not output_png.is_absolute():
            output_png = (PROJECT_ROOT / output_png).resolve()
    else:
        DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        output_png = (DEFAULT_OUTPUT_DIR / f"{adapter_name}_recent_request_dashboard.png").resolve()
    output_png.parent.mkdir(parents=True, exist_ok=True)
    _cleanup_old_dashboards(output_png.parent)
    output_json = output_png.with_suffix(".json")

    image = render_dashboard(points, log_path, title)
    image.save(output_png)

    summary = build_summary(points, log_path, output_png)
    output_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
