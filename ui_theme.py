from __future__ import annotations

import tkinter as tk
from tkinter import ttk


GUI_XIANG_THEME = {
    "colors": {
        "bg_base": "#1A1B26",
        "bg_surface": "#24283B",
        "bg_highlight": "#292E42",
        "text_primary": "#C0CAF5",
        "text_secondary": "#A9B1D6",
        "accent_moonlight": "#7AA2F7",
        "accent_warning": "#FF9E64",
        "accent_success": "#9ECE6A",
        "warning": "#FF9E64",
        "danger": "#F7768E",
        "border": "#414868",
        "chat_user_bg": "#272D43",
        "chat_ai_bg": "#1F2335",
    },
    "fonts": {
        "h1": ("Segoe UI", 16, "bold"),
        "h2": ("Segoe UI", 12, "bold"),
        "body": ("Segoe UI", 10, "normal"),
        "code": ("Consolas", 10, "normal"),
        "small": ("Segoe UI", 9, "normal"),
        "caption": ("Segoe UI", 9, "normal"),
    },
}


def apply_ttk_theme(style: ttk.Style) -> None:
    """Apply centralized ttk styles for launcher and companion UI."""
    colors = GUI_XIANG_THEME["colors"]
    fonts = GUI_XIANG_THEME["fonts"]

    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(
        "Knowledge.Treeview",
        background=colors["bg_surface"],
        fieldbackground=colors["bg_surface"],
        foreground=colors["text_primary"],
        font=fonts["body"],
        borderwidth=0,
        rowheight=28,
    )
    style.map(
        "Knowledge.Treeview",
        background=[("selected", colors["bg_highlight"])],
        foreground=[("selected", colors["accent_moonlight"])],
    )

    style.configure(
        "Knowledge.Vertical.TScrollbar",
        troughcolor=colors["bg_base"],
        background=colors["border"],
        bordercolor=colors["bg_base"],
        arrowcolor=colors["text_secondary"],
    )

    style.configure(
        "Knowledge.TCombobox",
        fieldbackground=colors["bg_highlight"],
        background=colors["bg_highlight"],
        foreground=colors["text_primary"],
        bordercolor=colors["border"],
        arrowcolor=colors["text_secondary"],
    )
    style.map(
        "Knowledge.TCombobox",
        fieldbackground=[("readonly", colors["bg_highlight"])],
        foreground=[("readonly", colors["text_primary"])],
        selectbackground=[("readonly", colors["bg_highlight"])],
        selectforeground=[("readonly", colors["text_primary"])],
    )


__all__ = [
    "GUI_XIANG_THEME",
    "apply_ttk_theme",
]
