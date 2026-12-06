"""A plain modal dialog: a padded body, a button row, Esc to close, show() waits and returns `result`."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import theme
from ..widgets import grab


class Dialog(tk.Toplevel):
    def __init__(self, master: tk.Misc, title: str, resizable: bool = False, modal: bool = True):
        super().__init__(master)
        self.title(title)
        self.configure(background=theme.PANEL)
        self.transient(master.winfo_toplevel())
        self.resizable(resizable, resizable)
        self.result = None
        self.modal = modal
        self.body = ttk.Frame(self, padding=(18, 16, 18, 8))
        self.body.pack(fill="both", expand=True)
        self.buttons = ttk.Frame(self, padding=(18, 8, 18, 16))
        self.buttons.pack(fill="x")
        self.bind("<Escape>", lambda _e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        top = master.winfo_toplevel()
        self.geometry(f"+{top.winfo_rootx() + 140}+{top.winfo_rooty() + 90}")

    def add_button(self, text: str, command, primary: bool = False, side: str = "right", **kw) -> ttk.Button:
        b = ttk.Button(self.buttons, text=text, command=command, **({"bootstyle": "primary"} if primary else {}), **kw)
        b.pack(side=side, padx=(8, 0) if side == "right" else (0, 8))
        return b

    def close(self) -> None:
        self.destroy()

    def show(self):
        if self.modal:
            grab(self)
        self.focus_set()
        self.wait_window()
        return self.result
