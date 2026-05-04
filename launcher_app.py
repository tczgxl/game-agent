from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import ctypes
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.simpledialog import askstring

import project_config
import runtime_cleanup
from ui_theme import GUI_XIANG_THEME, apply_ttk_theme


BG_MAIN = GUI_XIANG_THEME["colors"]["bg_base"]
BG_SIDE = GUI_XIANG_THEME["colors"]["bg_surface"]
BG_CARD = GUI_XIANG_THEME["colors"]["bg_surface"]
FG_NORM = GUI_XIANG_THEME["colors"]["text_primary"]
FG_DIM = GUI_XIANG_THEME["colors"]["text_secondary"]
ACCENT = GUI_XIANG_THEME["colors"]["accent_moonlight"]
BTN_BG = GUI_XIANG_THEME["colors"]["bg_highlight"]
BTN_HOV = GUI_XIANG_THEME["colors"]["border"]

INTERACTION_MODE_LABELS = {
    "companion": "陪伴模式",
    "advisor": "建议模式",
    "coach": "教练模式",
    "autopilot": "自动驾驶（持续触发）",
}
INTERACTION_MODE_VALUES = {label: value for value, label in INTERACTION_MODE_LABELS.items()}

SPOILER_LEVEL_LABELS = {
    "none": "无剧透",
    "hint": "轻提示",
    "normal": "正常",
    "explicit": "直说",
}
SPOILER_LEVEL_VALUES = {label: value for value, label in SPOILER_LEVEL_LABELS.items()}

ACTION_PERMISSION_LABELS = {
    "analysis_only": "仅分析",
    "suggest_only": "仅建议",
    "auto_action": "自动执行（仅自动驾驶）",
}
ACTION_PERMISSION_VALUES = {label: value for value, label in ACTION_PERMISSION_LABELS.items()}

ROLE_CARD_HINT_TEXT = (
    "角色卡只写人格和语气，例如冷静、直接、低压力。"
    "不要把剧透策略、模式切换或自动化权限写进角色卡。"
)
INTERACTION_MODE_HINTS = {
    "companion": "友好、低压力的探索风格。",
    "advisor": "默认实用风格，直接给建议。",
    "coach": "战术风格，会给理由和下一步。",
    "autopilot": "持续触发的执行模式，每次只做一步决策，然后等下一次状态变化。",
}
SPOILER_LEVEL_HINTS = {
    "none": "避免直接答案，只做轻提示。",
    "hint": "保留探索感的轻提示。",
    "normal": "清楚解释，但避免不必要剧透。",
    "explicit": "直接说明答案和步骤。",
}
ACTION_PERMISSION_HINTS = {
    "analysis_only": "日常默认：只分析，不执行动作。",
    "suggest_only": "日常默认：给出建议，但不执行。",
    "auto_action": "只给自动驾驶使用，允许持续触发执行动作。",
}
SESSION_SUMMARY_HINTS = {
    True: "保存轻量摘要，减少重复上下文。",
    False: "不保存会话摘要。",
}

WARN_COLOR = GUI_XIANG_THEME["colors"]["warning"]
ERROR_COLOR = GUI_XIANG_THEME["colors"]["danger"]
PATH_FIELD_IS_DIRECTORY = {
    "script_path": False,
    "save_dir": True,
    "adapter_dir": True,
}

STS2_ADAPTER_ID = "slay_the_spire2"


def _adapter_id_from_path(path_value: str) -> str:
    text = str(path_value or "").strip()
    if not text:
        return ""
    normalized = os.path.normpath(project_config.resolve_path(text))
    return os.path.basename(normalized).strip().lower()


def _should_launch_sts2_autoplay(current_data: dict, resolved_current_data: dict) -> bool:
    interaction_mode = str(current_data.get("interaction_mode", "") or "").strip().lower()
    action_permission = str(current_data.get("action_permission", "") or "").strip().lower()
    adapter_id = _adapter_id_from_path(str(resolved_current_data.get("adapter_dir", "") or ""))
    return (
        adapter_id == STS2_ADAPTER_ID
        and interaction_mode == "autopilot"
        and action_permission == "auto_action"
    )


def build_product_summary_text(
    *,
    interaction_mode: str,
    spoiler_level: str,
    action_permission: str,
    session_enabled: bool,
) -> str:
    return "\n".join(
        [
            "当前产品规则",
            f"模式：{INTERACTION_MODE_LABELS[interaction_mode]}。{INTERACTION_MODE_HINTS[interaction_mode]}",
            f"剧透：{SPOILER_LEVEL_LABELS[spoiler_level]}。{SPOILER_LEVEL_HINTS[spoiler_level]}",
            f"权限：{ACTION_PERMISSION_LABELS[action_permission]}。{ACTION_PERMISSION_HINTS[action_permission]}",
            f"会话摘要：{'开启' if session_enabled else '关闭'}。{SESSION_SUMMARY_HINTS[session_enabled]}",
        ]
    )


def compute_path_state(path_value: str, *, expect_directory: bool) -> tuple[str, str]:
    text = str(path_value or "").strip()
    if not text:
        return "空", FG_DIM
    try:
        resolved = project_config.resolve_path(text)
    except Exception:
        return "无效", ERROR_COLOR
    exists = os.path.isdir(resolved) if expect_directory else os.path.isfile(resolved)
    if exists:
        return "正常", ACCENT
    return "缺失", WARN_COLOR


def summarize_diagnostics_brief(diagnostics: list[tuple[str, str]]) -> tuple[str, str]:
    error_count = sum(1 for level, _ in diagnostics if level == "error")
    warn_count = sum(1 for level, _ in diagnostics if level == "warn")
    if error_count:
        badge = f"阻止 ({error_count})"
        color = ERROR_COLOR
    elif warn_count:
        badge = f"警告 ({warn_count})"
        color = WARN_COLOR
    else:
        badge = "就绪"
        color = ACCENT
    return badge, color


def build_overview_text(game_name: str, current_data: dict[str, object] | None) -> str:
    if not game_name or not isinstance(current_data, dict):
        return "请选择一个游戏以查看概览。"
    interaction_mode = str(current_data.get("interaction_mode", "advisor") or "advisor")
    spoiler_level = str(current_data.get("spoiler_level", "normal") or "normal")
    action_permission = str(current_data.get("action_permission", "analysis_only") or "analysis_only")
    features: list[str] = []
    if bool(current_data.get("enable_vision", True)):
        features.append("视觉")
    if bool(current_data.get("enable_voice_input", False)):
        features.append("语音输入")
    if bool(current_data.get("enable_voice_output", False)):
        features.append("语音输出")
    if bool(current_data.get("enable_session_summary", True)):
        features.append("摘要")
    if not features:
        features.append("文本")
    return "\n".join(
        [
            f"游戏：{game_name}",
            f"模式：{interaction_mode}",
            f"剧透：{spoiler_level}",
            f"权限：{action_permission}",
            f"功能：{', '.join(features)}",
        ]
    )


class CompanionLauncher:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Nexus AI Launcher")
        self.root.geometry("900x650")
        self.root.overrideredirect(True)
        self.root.configure(bg=BG_MAIN)
        self._rounded_radius = 18
        self._rounded_size = (0, 0)
        self._drag_offset_x = 0
        self._drag_offset_y = 0

        self.settings = project_config.load_settings()
        self.games_data = project_config.load_game_configs()
        self.current_selected_game: str | None = None
        self.entries: dict[str, tk.Entry] = {}
        self.path_state_labels: dict[str, tk.Label] = {}
        self.suspend_live_refresh = False
        self.autoplay_process: subprocess.Popen[str] | None = None
        self.autoplay_log_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.autoplay_log_pump_scheduled = False
        self.autoplay_log_file_path = ""
        self.autoplay_log_file_offset = 0
        self.autoplay_log_file_polling = False

        self.var_vision = tk.BooleanVar(value=True)
        self.var_voice_in = tk.BooleanVar(value=False)
        self.var_voice_out = tk.BooleanVar(value=False)
        self.var_session_summary = tk.BooleanVar(value=True)
        self.var_interaction_mode = tk.StringVar(value=INTERACTION_MODE_LABELS["advisor"])
        self.var_spoiler_level = tk.StringVar(value=SPOILER_LEVEL_LABELS["normal"])
        self.var_action_permission = tk.StringVar(value=ACTION_PERMISSION_LABELS["analysis_only"])
        self.product_help_var = tk.StringVar(value="")
        self.overview_var = tk.StringVar(value="请选择一个游戏以查看概览。")
        self.health_badge_var = tk.StringVar(value="就绪")
        self.health_text_var = tk.StringVar(value="运行自检以刷新诊断。")
        self.ui_style = ttk.Style()
        apply_ttk_theme(self.ui_style)

        self.setup_ui()
        self.root.bind("<Configure>", self.on_window_configure, add="+")
        self.root.after(0, self.apply_rounded_corners)
        self.bind_setting_traces()
        self.update_product_summary()
        self.refresh_listbox()
        self.select_first_game()

    def bind_hover(self, widget: tk.Widget, bg: str, hover_bg: str, fg: str, hover_fg: str) -> None:
        widget.bind("<Enter>", lambda _event: widget.config(bg=hover_bg, fg=hover_fg))
        widget.bind("<Leave>", lambda _event: widget.config(bg=bg, fg=fg))

    def on_window_drag_start(self, event) -> None:
        self._drag_offset_x = event.x_root - self.root.winfo_x()
        self._drag_offset_y = event.y_root - self.root.winfo_y()

    def on_window_drag_motion(self, event) -> None:
        target_x = event.x_root - self._drag_offset_x
        target_y = event.y_root - self._drag_offset_y
        self.root.geometry(f"+{target_x}+{target_y}")

    def close_window(self) -> None:
        self.stop_autoplay_process(silent=True)
        self.root.destroy()

    def clear_autoplay_log(self, placeholder: str = "") -> None:
        self.autoplay_log_text.configure(state="normal")
        self.autoplay_log_text.delete("1.0", tk.END)
        if placeholder:
            self.autoplay_log_text.insert(tk.END, placeholder + "\n")
        self.autoplay_log_text.configure(state="disabled")
        self.autoplay_log_text.see(tk.END)

    def append_autoplay_log(self, line: str) -> None:
        text = str(line or "").rstrip()
        if not text:
            return
        self.autoplay_log_text.configure(state="normal")
        self.autoplay_log_text.insert(tk.END, text + "\n")
        self.autoplay_log_text.configure(state="disabled")
        self.autoplay_log_text.see(tk.END)

    def _set_autoplay_log_status(self, message: str) -> None:
        self.autoplay_log_title_var.set(str(message or "").strip() or "自动驾驶日志")

    def _drain_autoplay_log_queue(self) -> None:
        self.autoplay_log_pump_scheduled = False
        while True:
            try:
                kind, payload = self.autoplay_log_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "line":
                self.append_autoplay_log(payload)
            elif kind == "status":
                self._set_autoplay_log_status(payload)
            elif kind == "exit":
                self.append_autoplay_log(payload)
                self.autoplay_process = None
                self.btn_stop_autoplay.configure(state="disabled")
                self._set_autoplay_log_status("自动驾驶日志（已停止）")

        if self.autoplay_process is not None:
            self.autoplay_log_pump_scheduled = True
            self.root.after(120, self._drain_autoplay_log_queue)

    def _ensure_autoplay_log_pump(self) -> None:
        if self.autoplay_log_pump_scheduled:
            return
        self.autoplay_log_pump_scheduled = True
        self.root.after(0, self._drain_autoplay_log_queue)

    def _read_autoplay_output(self, process: subprocess.Popen[str]) -> None:
        stream = process.stdout
        if stream is None:
            self.autoplay_log_queue.put(("exit", "[launcher] 自动驾驶进程没有可读输出。"))
            return
        try:
            for raw_line in stream:
                self.autoplay_log_queue.put(("line", raw_line.rstrip("\r\n")))
        finally:
            try:
                stream.close()
            except Exception:
                pass
            return_code = process.wait()
            self.autoplay_log_queue.put(("exit", f"[launcher] 自动驾驶进程已退出，code={return_code}"))

    def stop_autoplay_process(self, silent: bool = False) -> None:
        process = self.autoplay_process
        if process is None:
            return
        if process.poll() is None:
            try:
                process.terminate()
            except Exception:
                pass
        self.autoplay_process = None
        self.btn_stop_autoplay.configure(state="disabled")
        if not silent:
            self.append_autoplay_log("[launcher] 已请求停止自动驾驶。")
            self._set_autoplay_log_status("自动驾驶日志（停止中）")

    def open_autoplay_log_file(self) -> None:
        path = str(self.autoplay_log_file_path or "").strip()
        if not path or not os.path.isfile(path):
            self.status_var.set("自动驾驶日志文件尚未生成")
            return
        subprocess.Popen(["explorer.exe", "/select,", path])
        self.status_var.set("已打开自动驾驶日志文件")

    def _poll_autoplay_log_file(self) -> None:
        self.autoplay_log_file_polling = False
        path = str(self.autoplay_log_file_path or "").strip()
        if path:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    handle.seek(self.autoplay_log_file_offset)
                    chunk = handle.read()
                    self.autoplay_log_file_offset = handle.tell()
                if chunk:
                    self._set_autoplay_log_status("自动驾驶日志（实时刷新中）")
                    for line in chunk.splitlines():
                        if line.strip():
                            self.append_autoplay_log(line)
            except FileNotFoundError:
                pass
            except Exception as error:
                self.append_autoplay_log(f"[launcher] 日志读取失败: {error}")

        process = self.autoplay_process
        if process is not None and process.poll() is None:
            self.autoplay_log_file_polling = True
            self.root.after(180, self._poll_autoplay_log_file)
        elif path:
            self._set_autoplay_log_status("自动驾驶日志（已停止）")

    def _ensure_autoplay_log_file_poll(self) -> None:
        if self.autoplay_log_file_polling:
            return
        self.autoplay_log_file_polling = True
        self.root.after(0, self._poll_autoplay_log_file)

    def on_window_configure(self, _event=None) -> None:
        self.apply_rounded_corners()

    def apply_rounded_corners(self) -> None:
        if sys.platform != "win32":
            return

        width = max(self.root.winfo_width(), 1)
        height = max(self.root.winfo_height(), 1)
        if width <= 1 or height <= 1:
            return
        if (width, height) == self._rounded_size:
            return

        hwnd = self.root.winfo_id()
        radius = self._rounded_radius
        region = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius, radius)
        if region:
            ctypes.windll.user32.SetWindowRgn(hwnd, region, True)
            self._rounded_size = (width, height)

    def setup_ui(self) -> None:
        top_bar = tk.Frame(self.root, bg=BG_SIDE, height=34)
        top_bar.pack(side=tk.TOP, fill=tk.X)
        top_bar.pack_propagate(False)
        top_bar.bind("<ButtonPress-1>", self.on_window_drag_start)
        top_bar.bind("<B1-Motion>", self.on_window_drag_motion)

        top_title = tk.Label(
            top_bar,
            text="NEXUS 启动器",
            font=("Segoe UI", 11, "bold"),
            bg=BG_SIDE,
            fg=ACCENT,
            anchor="w",
        )
        top_title.pack(side=tk.LEFT, padx=(12, 0))
        top_title.bind("<ButtonPress-1>", self.on_window_drag_start)
        top_title.bind("<B1-Motion>", self.on_window_drag_motion)

        drag_area = tk.Frame(top_bar, bg=BG_SIDE)
        drag_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        drag_area.bind("<ButtonPress-1>", self.on_window_drag_start)
        drag_area.bind("<B1-Motion>", self.on_window_drag_motion)

        close_button = tk.Button(
            top_bar,
            text="×",
            bg=BG_SIDE,
            fg=FG_DIM,
            font=("Segoe UI", 11, "bold"),
            bd=0,
            relief="flat",
            cursor="hand2",
            command=self.close_window,
            padx=10,
            pady=0,
        )
        close_button.pack(side=tk.RIGHT, padx=(0, 4), pady=2)
        self.bind_hover(close_button, BG_SIDE, BTN_BG, FG_DIM, FG_NORM)

        self.left_frame = tk.Frame(self.root, bg=BG_SIDE, width=260)
        self.left_frame.pack(side=tk.LEFT, fill=tk.Y)
        self.left_frame.pack_propagate(False)

        tk.Label(
            self.left_frame,
            text="管理游戏 AI 伴侣",
            font=("Segoe UI", 10),
            bg=BG_SIDE,
            fg=FG_DIM,
            anchor="w",
        ).pack(fill=tk.X, padx=20, pady=(14, 14))

        self.game_listbox = tk.Listbox(
            self.left_frame,
            bg=BG_SIDE,
            fg=FG_NORM,
            font=("Segoe UI", 10),
            selectbackground=BTN_BG,
            selectforeground=ACCENT,
            bd=0,
            highlightthickness=0,
            activestyle="none",
        )
        self.game_listbox.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        self.game_listbox.bind("<<ListboxSelect>>", self.on_game_select)

        self.left_bottom_frame = tk.Frame(self.left_frame, bg=BG_SIDE)
        self.left_bottom_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=15, pady=(0, 20))

        self.sidebar_actions = tk.Frame(self.left_bottom_frame, bg=BG_SIDE)
        self.sidebar_actions.pack(fill=tk.X)

        self.add_side_button("添加游戏", self.add_new_game)
        self.add_side_button("打开设置", self.open_settings_file)
        self.add_side_button("运行自检", self.run_self_check)
        self.add_side_button("清理运行时", self.clean_runtime_artifacts)

        self.side_launch_frame = tk.Frame(self.left_bottom_frame, bg=BG_SIDE)
        self.side_launch_frame.pack(fill=tk.X, pady=(16, 0))

        self.btn_save = tk.Button(
            self.side_launch_frame,
            text="保存配置",
            bg=BG_SIDE,
            fg=FG_DIM,
            font=("Segoe UI", 10),
            bd=1,
            relief="solid",
            cursor="hand2",
            command=self.save_current_game,
        )
        self.btn_save.pack(fill=tk.X, pady=(0, 8), ipady=6)
        self.bind_hover(self.btn_save, BG_SIDE, BTN_BG, FG_DIM, FG_NORM)

        self.btn_launch = tk.Button(
            self.side_launch_frame,
            text="启动游戏",
            bg="#00C853",
            fg="#000000",
            font=("Segoe UI", 11, "bold"),
            bd=0,
            relief="flat",
            cursor="hand2",
            command=self.launch_assistant,
        )
        self.btn_launch.pack(fill=tk.X, ipady=9)
        self.bind_hover(self.btn_launch, "#00C853", "#00E676", "#000000", "#000000")

        self.right_frame = tk.Frame(self.root, bg=BG_MAIN)
        self.right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=30, pady=24)

        self.lbl_title = tk.Label(
            self.right_frame,
            text="选择游戏",
            font=("Segoe UI", 22, "bold"),
            bg=BG_MAIN,
            fg=FG_NORM,
            anchor="w",
        )
        self.lbl_title.pack(fill=tk.X, pady=(0, 20))

        self.status_var = tk.StringVar(value="就绪")
        self.status_label = tk.Label(
            self.right_frame,
            textvariable=self.status_var,
            font=("Segoe UI", 9),
            bg=BG_MAIN,
            fg=FG_DIM,
            anchor="w",
        )
        self.status_label.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 8))

        self.summary_strip = tk.Frame(self.right_frame, bg=BG_MAIN)
        self.summary_strip.pack(fill=tk.X, pady=(0, 10))

        self.overview_card = tk.Frame(self.summary_strip, bg=BG_CARD, bd=1, relief="solid")
        self.overview_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(
            self.overview_card,
            text="概览",
            font=("Segoe UI", 9, "bold"),
            bg=BG_CARD,
            fg=FG_DIM,
            anchor="w",
        ).pack(fill=tk.X, padx=10, pady=(8, 2))
        tk.Label(
            self.overview_card,
            textvariable=self.overview_var,
            font=("Consolas", 9),
            bg=BG_CARD,
            fg=FG_NORM,
            anchor="w",
            justify="left",
        ).pack(fill=tk.X, padx=10, pady=(0, 8))

        self.health_card = tk.Frame(self.summary_strip, bg=BG_CARD, bd=1, relief="solid")
        self.health_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(10, 0))
        health_head = tk.Frame(self.health_card, bg=BG_CARD)
        health_head.pack(fill=tk.X, padx=10, pady=(8, 4))
        tk.Label(
            health_head,
            text="健康",
            font=("Segoe UI", 9, "bold"),
            bg=BG_CARD,
            fg=FG_DIM,
            anchor="w",
        ).pack(side=tk.LEFT)
        self.health_badge_label = tk.Label(
            health_head,
            textvariable=self.health_badge_var,
            font=("Consolas", 9, "bold"),
            bg=ACCENT,
            fg=BG_MAIN,
            padx=8,
            pady=2,
        )
        self.health_badge_label.pack(side=tk.RIGHT)
        tk.Label(
            self.health_card,
            textvariable=self.health_text_var,
            font=("Consolas", 9),
            bg=BG_CARD,
            fg=FG_NORM,
            anchor="w",
            justify="left",
        ).pack(fill=tk.X, padx=10, pady=(0, 8))

        self.details_container = tk.Frame(self.right_frame, bg=BG_MAIN)
        self.details_container.pack(fill=tk.BOTH, expand=True)

        self.details_canvas = tk.Canvas(
            self.details_container,
            bg=BG_MAIN,
            bd=0,
            highlightthickness=0,
            relief="flat",
        )
        self.details_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.details_scrollbar = ttk.Scrollbar(
            self.details_container,
            orient="vertical",
            command=self.details_canvas.yview,
            style="Knowledge.Vertical.TScrollbar",
        )
        self.details_scrollbar.pack(side=tk.RIGHT, fill=tk.Y, padx=(8, 0))
        self.details_canvas.configure(yscrollcommand=self.details_scrollbar.set)

        self.details_frame = tk.Frame(self.details_canvas, bg=BG_MAIN)
        self.details_window = self.details_canvas.create_window((0, 0), window=self.details_frame, anchor="nw")
        self.details_frame.bind("<Configure>", self.update_details_scrollregion)
        self.details_canvas.bind("<Configure>", self.resize_details_canvas_window)

        self.root.bind_all("<MouseWheel>", self.on_global_mousewheel, add="+")
        self.root.bind_all("<Button-4>", self.on_global_mousewheel, add="+")
        self.root.bind_all("<Button-5>", self.on_global_mousewheel, add="+")

        self.create_detail_row("script_path", "脚本路径")
        self.create_detail_row("save_dir", "存档目录")
        self.create_detail_row("adapter_dir", "适配器目录")

        tk.Label(
            self.details_frame,
            text="角色卡",
            font=("Segoe UI", 10),
            bg=BG_MAIN,
            fg=FG_DIM,
            anchor="w",
        ).pack(fill=tk.X, pady=(12, 6))

        prompt_frame = tk.Frame(self.details_frame, bg=BG_CARD)
        prompt_frame.pack(fill=tk.BOTH)
        self.txt_prompt = tk.Text(
            prompt_frame,
            height=8,
            bg=BG_CARD,
            fg=FG_NORM,
            font=("Consolas", 10),
            bd=0,
            highlightthickness=0,
            padx=10,
            pady=10,
            wrap=tk.WORD,
        )
        self.txt_prompt.pack(fill=tk.BOTH, expand=True)
        tk.Label(
            self.details_frame,
            text=ROLE_CARD_HINT_TEXT,
            font=("Segoe UI", 9),
            bg=BG_MAIN,
            fg=FG_DIM,
            anchor="w",
            justify="left",
            wraplength=560,
        ).pack_forget()

        tk.Label(
            self.details_frame,
            text="产品规则",
            font=("Segoe UI", 10),
            bg=BG_MAIN,
            fg=FG_DIM,
            anchor="w",
        ).pack_forget()
        tk.Label(
            self.details_frame,
            text="这些选项控制回复风格、剧透边界和动作权限。",
            font=("Segoe UI", 9),
            bg=BG_MAIN,
            fg=FG_DIM,
            anchor="w",
            justify="left",
            wraplength=560,
        ).pack_forget()

        toggle_frame = tk.Frame(self.details_frame, bg=BG_MAIN)
        toggle_frame.pack(fill=tk.X, pady=(14, 10))

        self.create_toggle(toggle_frame, "启用视觉", self.var_vision)
        self.create_toggle(toggle_frame, "启用语音输入", self.var_voice_in)
        self.create_toggle(toggle_frame, "启用语音输出", self.var_voice_out)
        self.create_toggle(toggle_frame, "启用会话摘要", self.var_session_summary)

        self.create_select_row(
            self.details_frame,
            "交互模式",
            self.var_interaction_mode,
            tuple(INTERACTION_MODE_LABELS[value] for value in project_config.INTERACTION_MODES),
        )
        self.create_select_row(
            self.details_frame,
            "剧透等级",
            self.var_spoiler_level,
            tuple(SPOILER_LEVEL_LABELS[value] for value in project_config.SPOILER_LEVELS),
        )
        self.create_select_row(
            self.details_frame,
            "动作权限",
            self.var_action_permission,
            tuple(ACTION_PERMISSION_LABELS[value] for value in project_config.ACTION_PERMISSIONS),
        )
        tk.Label(
            self.details_frame,
            textvariable=self.product_help_var,
            font=("Segoe UI", 9),
            bg=BG_CARD,
            fg=FG_NORM,
            anchor="w",
            justify="left",
            padx=12,
            pady=10,
            wraplength=540,
        ).pack_forget()

        self.autoplay_log_card = tk.Frame(self.right_frame, bg=BG_CARD, bd=1, relief="solid", height=230)
        self.autoplay_log_card.pack(fill=tk.X, pady=(12, 0), side=tk.BOTTOM)
        self.autoplay_log_card.pack_propagate(False)
        self.autoplay_log_title_var = tk.StringVar(value="自动驾驶日志")

        autoplay_head = tk.Frame(self.autoplay_log_card, bg=BG_CARD)
        autoplay_head.pack(fill=tk.X, padx=10, pady=(8, 4))
        tk.Label(
            autoplay_head,
            textvariable=self.autoplay_log_title_var,
            font=("Segoe UI", 9, "bold"),
            bg=BG_CARD,
            fg=FG_DIM,
            anchor="w",
        ).pack(side=tk.LEFT)
        self.btn_stop_autoplay = tk.Button(
            autoplay_head,
            text="停止自动驾驶",
            bg=BTN_BG,
            fg=FG_NORM,
            font=("Segoe UI", 9),
            bd=0,
            relief="flat",
            cursor="hand2",
            state="disabled",
            command=self.stop_autoplay_process,
            padx=10,
            pady=4,
        )
        self.btn_stop_autoplay.pack(side=tk.RIGHT)
        self.bind_hover(self.btn_stop_autoplay, BTN_BG, BTN_HOV, FG_NORM, ACCENT)
        self.btn_open_autoplay_log = tk.Button(
            autoplay_head,
            text="打开日志文件",
            bg=BTN_BG,
            fg=FG_NORM,
            font=("Segoe UI", 9),
            bd=0,
            relief="flat",
            cursor="hand2",
            command=self.open_autoplay_log_file,
            padx=10,
            pady=4,
        )
        self.btn_open_autoplay_log.pack(side=tk.RIGHT, padx=(0, 6))
        self.bind_hover(self.btn_open_autoplay_log, BTN_BG, BTN_HOV, FG_NORM, ACCENT)

        autoplay_body = tk.Frame(self.autoplay_log_card, bg=BG_CARD, height=180)
        autoplay_body.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        autoplay_body.pack_propagate(False)
        self.autoplay_log_text = tk.Text(
            autoplay_body,
            height=12,
            bg=BG_CARD,
            fg=FG_NORM,
            font=("Consolas", 9),
            bd=0,
            highlightthickness=0,
            padx=8,
            pady=8,
            wrap=tk.WORD,
            state="disabled",
        )
        self.autoplay_log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        autoplay_scroll = ttk.Scrollbar(
            autoplay_body,
            orient="vertical",
            command=self.autoplay_log_text.yview,
            style="Knowledge.Vertical.TScrollbar",
        )
        autoplay_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.autoplay_log_text.configure(yscrollcommand=autoplay_scroll.set)
        self.clear_autoplay_log("自动驾驶尚未启动。启动后会在这里显示 LLM 决策轨迹和工具调用摘要。")

    def update_details_scrollregion(self, _event=None) -> None:
        self.details_canvas.configure(scrollregion=self.details_canvas.bbox("all"))

    def resize_details_canvas_window(self, event) -> None:
        self.details_canvas.itemconfigure(self.details_window, width=event.width)

    def bind_setting_traces(self) -> None:
        for variable in (
            self.var_vision,
            self.var_voice_in,
            self.var_voice_out,
            self.var_session_summary,
            self.var_interaction_mode,
            self.var_spoiler_level,
            self.var_action_permission,
        ):
            variable.trace_add("write", self.on_setting_changed)

    def on_setting_changed(self, *_args) -> None:
        if self.suspend_live_refresh:
            return
        self.update_product_summary()
        self.refresh_live_panels()

    def update_product_summary(self, *_args) -> None:
        mode_key = INTERACTION_MODE_VALUES.get(self.var_interaction_mode.get().strip(), "advisor")
        spoiler_key = SPOILER_LEVEL_VALUES.get(self.var_spoiler_level.get().strip(), "normal")
        action_key = ACTION_PERMISSION_VALUES.get(self.var_action_permission.get().strip(), "analysis_only")
        session_enabled = bool(self.var_session_summary.get())
        summary = build_product_summary_text(
            interaction_mode=mode_key,
            spoiler_level=spoiler_key,
            action_permission=action_key,
            session_enabled=session_enabled,
        )
        self.product_help_var.set(summary)

    def is_child_of(self, widget: tk.Widget | None, ancestor: tk.Widget) -> bool:
        current = widget
        while current is not None:
            if current == ancestor:
                return True
            parent_name = current.winfo_parent()
            if not parent_name:
                return False
            try:
                current = current.nametowidget(parent_name)
            except KeyError:
                return False
        return False

    def on_global_mousewheel(self, event) -> str | None:
        widget = event.widget if isinstance(event.widget, tk.Widget) else None
        if widget is None or not self.is_child_of(widget, self.details_canvas):
            return None

        if self.is_child_of(widget, self.txt_prompt):
            return None

        if getattr(event, "delta", 0):
            delta = -int(event.delta / 120)
        elif getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        else:
            delta = 0

        if delta == 0:
            return None

        self.details_canvas.yview_scroll(delta, "units")
        return "break"

    def add_side_button(self, label: str, command) -> None:
        button = tk.Button(
            self.sidebar_actions,
            text=label,
            bg=BTN_BG,
            fg=FG_NORM,
            font=("Segoe UI", 10),
            bd=0,
            relief="flat",
            cursor="hand2",
            command=command,
        )
        button.pack(fill=tk.X, pady=4, ipady=7)
        self.bind_hover(button, BTN_BG, BTN_HOV, FG_NORM, ACCENT)

    def create_toggle(self, parent: tk.Widget, label: str, variable: tk.BooleanVar) -> None:
        colors = GUI_XIANG_THEME["colors"]
        fonts = GUI_XIANG_THEME["fonts"]

        check = tk.Checkbutton(
            parent,
            text=label,
            variable=variable,
            bg=colors["bg_base"],
            fg=colors["text_primary"],
            selectcolor=colors["bg_surface"],
            activebackground=colors["bg_base"],
            activeforeground=colors["accent_moonlight"],
            font=fonts["body"],
            bd=0,
            cursor="hand2",
            anchor="w",
        )
        check.pack(fill=tk.X, pady=4)

    def create_select_row(
        self,
        parent: tk.Widget,
        label_text: str,
        variable: tk.StringVar,
        values: tuple[str, ...],
    ) -> None:
        colors = GUI_XIANG_THEME["colors"]
        fonts = GUI_XIANG_THEME["fonts"]
        row = tk.Frame(parent, bg=colors["bg_base"])
        row.pack(fill=tk.X, pady=8)

        tk.Label(
            row,
            text=label_text,
            width=14,
            anchor="w",
            font=fonts["body"],
            bg=colors["bg_base"],
            fg=colors["text_secondary"],
        ).pack(side=tk.LEFT)

        combo = ttk.Combobox(
            row,
            textvariable=variable,
            values=list(values),
            state="readonly",
            style="Knowledge.TCombobox",
        )
        combo.pack(side=tk.LEFT, fill=tk.X, expand=True)

    def create_detail_row(self, key: str, label_text: str) -> None:
        colors = GUI_XIANG_THEME["colors"]
        fonts = GUI_XIANG_THEME["fonts"]
        row = tk.Frame(self.details_frame, bg=colors["bg_base"])
        row.pack(fill=tk.X, pady=8)

        tk.Label(
            row,
            text=label_text,
            width=14,
            anchor="w",
            font=fonts["body"],
            bg=colors["bg_base"],
            fg=colors["text_secondary"],
        ).pack(side=tk.LEFT)

        input_container = tk.Frame(row, bg=colors["bg_surface"])
        input_container.pack(side=tk.LEFT, fill=tk.X, expand=True)

        entry = tk.Entry(
            input_container,
            bg=colors["bg_surface"],
            fg=colors["text_primary"],
            bd=0,
            font=fonts["code"],
            insertbackground=colors["accent_moonlight"],
        )
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=10, ipady=6)
        self.entries[key] = entry
        entry.bind("<KeyRelease>", lambda _event: self.refresh_live_panels())
        entry.bind("<FocusOut>", lambda _event: self.refresh_live_panels())

        def browse() -> None:
            if "dir" in key:
                path = filedialog.askdirectory(title=f"选择 {label_text}")
            else:
                path = filedialog.askopenfilename(title=f"选择 {label_text}")
            if path:
                entry.delete(0, tk.END)
                entry.insert(0, project_config.compact_path(os.path.abspath(path)))
                self.refresh_live_panels()

        open_button = tk.Button(
            row,
            text="打开",
            bg=colors["bg_highlight"],
            fg=colors["text_primary"],
            bd=0,
            relief="flat",
            cursor="hand2",
            font=fonts["body"],
            command=lambda selected_key=key: self.open_current_path(selected_key),
        )
        open_button.pack(side=tk.RIGHT, padx=(10, 0), ipadx=8, ipady=2)
        self.bind_hover(
            open_button,
            colors["bg_highlight"],
            colors["border"],
            colors["text_primary"],
            colors["accent_moonlight"],
        )

        browse_button = tk.Button(
            row,
            text="浏览",
            bg=colors["bg_highlight"],
            fg=colors["text_primary"],
            bd=0,
            relief="flat",
            cursor="hand2",
            font=fonts["body"],
            command=browse,
        )
        browse_button.pack(side=tk.RIGHT, padx=(10, 0), ipadx=8, ipady=2)
        self.bind_hover(
            browse_button,
            colors["bg_highlight"],
            colors["border"],
            colors["text_primary"],
            colors["accent_moonlight"],
        )

        state_label = tk.Label(
            row,
            text="空",
            font=fonts["caption"],
            bg=colors["bg_base"],
            fg=colors["text_secondary"],
            width=8,
            anchor="e",
        )
        state_label.pack(side=tk.RIGHT, padx=(10, 0))
        self.path_state_labels[key] = state_label

    def open_current_path(self, key: str) -> None:
        entry = self.entries.get(key)
        if entry is None:
            return
        raw_value = entry.get().strip()
        if not raw_value:
            return
        resolved = project_config.resolve_path(raw_value)
        target = resolved if os.path.isdir(resolved) else os.path.dirname(resolved)
        if not target or not os.path.exists(target):
            messagebox.showwarning("路径缺失", f"路径不存在：\n{resolved}")
            return
        try:
            os.startfile(target)  # type: ignore[attr-defined]
        except AttributeError:
            subprocess.Popen(["explorer.exe", target])
        except Exception as exc:
            messagebox.showerror("打开失败", str(exc))

    def refresh_path_state_labels(self) -> None:
        for key, label in self.path_state_labels.items():
            entry = self.entries.get(key)
            if entry is None:
                continue
            state_text, state_color = compute_path_state(
                entry.get().strip(),
                expect_directory=PATH_FIELD_IS_DIRECTORY.get(key, True),
            )
            label.config(text=state_text, fg=state_color)

    def refresh_overview_card(self) -> None:
        self.overview_var.set(build_overview_text(self.current_selected_game or "", self.collect_current_game_data()))

    def refresh_health_card(self, diagnostics: list[tuple[str, str]]) -> None:
        badge_text, badge_color = summarize_diagnostics_brief(diagnostics)
        self.health_badge_var.set(badge_text)
        self.health_badge_label.config(bg=badge_color, fg=BG_MAIN)
        summary, _has_errors = project_config.summarize_diagnostics(diagnostics)
        lines = summary.splitlines()
        self.health_text_var.set("\n".join(lines[:5]) if lines else "暂无诊断。")

    def reset_health_card(self) -> None:
        self.health_badge_var.set("就绪")
        self.health_badge_label.config(bg=ACCENT, fg=BG_MAIN)
        self.health_text_var.set("运行自检以刷新诊断。")

    def refresh_live_panels(self) -> None:
        if self.suspend_live_refresh:
            return
        self.refresh_path_state_labels()
        self.refresh_overview_card()
        self.reset_health_card()

    def refresh_listbox(self) -> None:
        self.game_listbox.delete(0, tk.END)
        for game_name in self.games_data.keys():
            self.game_listbox.insert(tk.END, f"  {game_name}")

    def select_first_game(self) -> None:
        if self.game_listbox.size() == 0:
            return
        self.game_listbox.selection_clear(0, tk.END)
        self.game_listbox.selection_set(0)
        self.game_listbox.event_generate("<<ListboxSelect>>")

    def on_game_select(self, _event) -> None:
        selection = self.game_listbox.curselection()
        if not selection:
            return

        game_name = self.game_listbox.get(selection[0]).strip()
        self.current_selected_game = game_name
        self.suspend_live_refresh = True
        data = self.games_data[game_name]

        self.lbl_title.config(text=game_name)
        self.status_var.set(f"正在编辑：{game_name}")

        for key in ("script_path", "save_dir", "adapter_dir"):
            self.entries[key].delete(0, tk.END)
            self.entries[key].insert(0, project_config.compact_path(str(data.get(key, ""))))

        self.txt_prompt.delete("1.0", tk.END)
        self.txt_prompt.insert(tk.END, data.get("role_card", data.get("ai_prompt", "")))

        self.var_vision.set(bool(data.get("enable_vision", True)))
        self.var_voice_in.set(bool(data.get("enable_voice_input", False)))
        self.var_voice_out.set(bool(data.get("enable_voice_output", False)))
        self.var_session_summary.set(bool(data.get("enable_session_summary", True)))
        self.var_interaction_mode.set(INTERACTION_MODE_LABELS.get(str(data.get("interaction_mode", "advisor")), INTERACTION_MODE_LABELS["advisor"]))
        self.var_spoiler_level.set(SPOILER_LEVEL_LABELS.get(str(data.get("spoiler_level", "normal")), SPOILER_LEVEL_LABELS["normal"]))
        self.var_action_permission.set(
            ACTION_PERMISSION_LABELS.get(str(data.get("action_permission", "analysis_only")), ACTION_PERMISSION_LABELS["analysis_only"])
        )
        self.suspend_live_refresh = False
        self.details_canvas.yview_moveto(0)
        self.refresh_live_panels()

    def collect_current_game_data(self) -> dict[str, object] | None:
        if not self.current_selected_game:
            return None

        role_card_text = self.txt_prompt.get("1.0", tk.END).strip()
        current_stored = dict(self.games_data.get(self.current_selected_game, {}))
        current_stored.update(
            {
                "script_path": self.entries["script_path"].get().strip(),
                "save_dir": self.entries["save_dir"].get().strip(),
                "adapter_dir": self.entries["adapter_dir"].get().strip(),
                "role_card": role_card_text,
                "ai_prompt": role_card_text,
                "enable_vision": self.var_vision.get(),
                "enable_voice_input": self.var_voice_in.get(),
                "enable_voice_output": self.var_voice_out.get(),
                "enable_session_summary": self.var_session_summary.get(),
                "interaction_mode": INTERACTION_MODE_VALUES.get(self.var_interaction_mode.get().strip(), "advisor"),
                "spoiler_level": SPOILER_LEVEL_VALUES.get(self.var_spoiler_level.get().strip(), "normal"),
                "action_permission": ACTION_PERMISSION_VALUES.get(self.var_action_permission.get().strip(), "analysis_only"),
                "enable_ai_action": ACTION_PERMISSION_VALUES.get(self.var_action_permission.get().strip(), "analysis_only")
                == "auto_action",
                "status": "ready",
            }
        )
        return current_stored

    def save_current_game(self, show_message: bool = True) -> bool:
        if not self.current_selected_game:
            messagebox.showwarning("未选择游戏", "请先选择一个游戏。")
            return False

        current_data = self.collect_current_game_data()
        if current_data is None:
            return False

        normalized_data = project_config.normalize_game_entry(
            self.current_selected_game,
            current_data,
        )
        self.games_data[self.current_selected_game] = normalized_data
        project_config.save_game_configs(self.games_data)
        for key in ("script_path", "save_dir", "adapter_dir"):
            self.entries[key].delete(0, tk.END)
            self.entries[key].insert(0, str(normalized_data.get(key, "")))
        self.status_var.set(f"已保存：{self.current_selected_game}")
        self.refresh_live_panels()

        if show_message:
            messagebox.showinfo("已保存", f"已保存 {self.current_selected_game} 的配置。")
        return True

    def add_new_game(self) -> None:
        new_name = askstring("添加游戏", "请输入新的游戏名称：", parent=self.root)
        if not new_name:
            return

        new_name = new_name.strip()
        if not new_name:
            return

        if new_name in self.games_data:
            messagebox.showwarning("名称已存在", f"{new_name} 已存在。")
            return

        self.games_data[new_name] = project_config.normalize_game_entry(new_name, {})
        project_config.save_game_configs(self.games_data)
        self.refresh_listbox()
        index = list(self.games_data.keys()).index(new_name)
        self.game_listbox.selection_clear(0, tk.END)
        self.game_listbox.selection_set(index)
        self.game_listbox.event_generate("<<ListboxSelect>>")

    def open_settings_file(self) -> None:
        settings_path = project_config.ensure_settings_file()
        subprocess.Popen(["notepad.exe", settings_path])
        self.status_var.set("已打开设置文件")

    def run_self_check(self) -> bool:
        if not self.save_current_game(show_message=False):
            return False

        self.settings = project_config.load_settings()
        current_data = self.collect_current_game_data()
        if current_data is None:
            return False

        diagnostics = project_config.collect_game_diagnostics(current_data, self.settings)
        self.refresh_health_card(diagnostics)
        summary, has_errors = project_config.summarize_diagnostics(diagnostics)

        if has_errors:
            messagebox.showerror("自检", summary)
        else:
            messagebox.showinfo("自检", summary)

        self.status_var.set("自检完成")
        return not has_errors

    def clean_runtime_artifacts(self) -> None:
        audit = runtime_cleanup.audit_runtime_artifacts()
        cleanup_candidates = list(audit.get("cleanup_candidates", []) or [])
        if not cleanup_candidates:
            messagebox.showinfo("运行时清理", "未找到可清理项。")
            self.status_var.set("没有可清理的运行时产物")
            return

        preview = runtime_cleanup.render_audit_summary(audit, max_items=10)
        confirmed = messagebox.askyesno(
            "运行时清理",
            preview + "\n\n现在执行清理吗？",
        )
        if not confirmed:
            self.status_var.set("已取消运行时清理")
            return

        result = runtime_cleanup.execute_cleanup(audit)
        failed = list(result.get("failed", []) or [])
        message = runtime_cleanup.render_cleanup_result(result)
        if failed:
            messagebox.showwarning("运行时清理", message)
            self.status_var.set("运行时清理完成，但有失败项")
            return

        messagebox.showinfo("运行时清理", message)
        self.status_var.set("运行时清理完成")

    def launch_assistant(self) -> None:
        if not self.current_selected_game:
            messagebox.showwarning("未选择游戏", "请先选择一个游戏。")
            return

        if not self.save_current_game(show_message=False):
            return

        self.settings = project_config.load_settings()
        current_data = self.collect_current_game_data()
        if current_data is None:
            return

        diagnostics = project_config.collect_game_diagnostics(current_data, self.settings)
        self.refresh_health_card(diagnostics)
        summary, has_errors = project_config.summarize_diagnostics(diagnostics)
        if has_errors:
            messagebox.showerror("启动被阻止", summary)
            self.status_var.set("因自检错误而阻止启动")
            return

        warning_count = sum(1 for level, _ in diagnostics if level == "warn")
        if warning_count:
            proceed = messagebox.askyesno(
                "发现警告",
                f"{summary}\n\n仍要继续启动吗？",
            )
            if not proceed:
                self.status_var.set("已取消启动")
                return

        resolved_current_data = project_config.resolve_game_config_paths(current_data)
        use_sts2_autoplay = _should_launch_sts2_autoplay(current_data, resolved_current_data)
        if use_sts2_autoplay:
            if self.autoplay_process is not None and self.autoplay_process.poll() is None:
                replace = messagebox.askyesno("自动驾驶已运行", "检测到一个自动驾驶进程仍在运行。要停止旧进程并重新启动吗？")
                if not replace:
                    self.status_var.set("保留现有自动驾驶进程")
                    return
                self.stop_autoplay_process(silent=True)

            python_executable = project_config.get_console_python_executable(sys.executable)
            script_path = os.path.join(str(resolved_current_data["adapter_dir"]), "scripts", "run_live_autoplayer.py")
            cmd_args = [
                python_executable,
                "-u",
                script_path,
                "--enable-llm-fallback",
                "--planner-mode",
                "llm_first",
                "--combat-mode",
                "llm",
                "--tool-profile",
                "full",
                "--decision-trace",
                "detailed",
                "--llm-low-confidence-threshold",
                "0.90",
                "--model",
                str(current_data.get("model", "") or ""),
            ]
        else:
            python_executable = project_config.get_gui_python_executable(sys.executable)
            script_path = str(resolved_current_data["script_path"])
            role_card = str(current_data.get("role_card") or current_data.get("ai_prompt", "")).replace("\n", " ")
            cmd_args = [
                python_executable,
                script_path,
                "--save_dir",
                str(resolved_current_data["save_dir"]),
                "--adapter_dir",
                str(resolved_current_data["adapter_dir"]),
                "--role_card",
                role_card,
            ]

            if bool(current_data["enable_vision"]):
                cmd_args.append("--enable_vision")
            if bool(current_data["enable_voice_input"]):
                cmd_args.append("--enable_voice_input")
            if bool(current_data["enable_voice_output"]):
                cmd_args.append("--enable_voice_output")
            if bool(current_data["enable_session_summary"]):
                cmd_args.append("--enable_session_summary")

            cmd_args.extend(
                [
                    "--interaction_mode",
                    str(current_data["interaction_mode"]),
                    "--spoiler_level",
                    str(current_data["spoiler_level"]),
                    "--action_permission",
                    str(current_data["action_permission"]),
                ]
            )

            optional_arg_pairs = (
                ("model", "--model"),
                ("request_visible_messages", "--request_visible_messages"),
                ("persisted_visible_messages", "--persisted_visible_messages"),
                ("restored_visible_messages", "--restored_visible_messages"),
            )
            for key, flag in optional_arg_pairs:
                value = current_data.get(key)
                if value in (None, ""):
                    continue
                cmd_args.extend([flag, str(value)])

            if bool(current_data["enable_ai_action"]):
                cmd_args.append("--enable_ai_action")

        popen_kwargs = {
            "cwd": os.path.dirname(script_path),
            "env": os.environ.copy(),
        }
        adapter_dir_text = str(resolved_current_data.get("adapter_dir", "") or "").lower()
        if "slay_the_spire2" in adapter_dir_text:
            popen_kwargs["env"]["STS2_TOOL_PROFILE"] = "full"
            popen_kwargs["env"]["STS2_DECISION_TRACE"] = "detailed"
        if use_sts2_autoplay:
            log_dir = project_config.get_runtime_data_subdir("autoplay_logs", create=True)
            self.autoplay_log_file_path = os.path.join(log_dir, "sts2_autoplay_live.log")
            self.autoplay_log_file_offset = 0
            try:
                with open(self.autoplay_log_file_path, "w", encoding="utf-8") as handle:
                    handle.write("")
            except Exception:
                pass
            popen_kwargs["env"]["STS2_AUTOPLAY_LOG_FILE"] = self.autoplay_log_file_path
            popen_kwargs.update(project_config.get_hidden_subprocess_kwargs())
        else:
            popen_kwargs.update(project_config.get_hidden_subprocess_kwargs())
        process = subprocess.Popen(cmd_args, **popen_kwargs)
        if use_sts2_autoplay:
            self.autoplay_process = process
            self.btn_stop_autoplay.configure(state="normal")
            self._set_autoplay_log_status("自动驾驶日志（运行中）")
            self.clear_autoplay_log(
                "自动驾驶已启动。\n这里会显示 LLM 决策轨迹、实际调用的 runtime 工具，以及最终动作选择。"
            )
            self._ensure_autoplay_log_file_poll()
        self.status_var.set(f"已启动：{self.current_selected_game}")
        if not use_sts2_autoplay:
            self.root.iconify()
        else:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()


def main() -> None:
    root = tk.Tk()
    app = CompanionLauncher(root)
    app.root.mainloop()


if __name__ == "__main__":
    if project_config.relaunch_with_gui_python_if_needed(__file__):
        raise SystemExit(0)
    main()



