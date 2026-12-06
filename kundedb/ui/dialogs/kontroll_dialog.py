"""Kontroll: the data checks with a count each. Clicking a check shows only those customers in the list.
Not modal, so the advisor can fix customers while it stays open."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING

from ... import checks
from .. import theme
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow


class KontrollDialog(Dialog):
    def __init__(self, app: MainWindow):
        super().__init__(app, "Kontroll", modal=False)
        self.app = app
        ttk.Label(self.body, text="Klikk på en kontroll for å vise bare de kundene i listen.",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        self.rows = tk.Frame(self.body, background=theme.PANEL)
        self.rows.pack(fill="both", expand=True)
        self.total = ttk.Label(self.buttons, text="", style="Muted.TLabel")
        self.total.pack(side="left")
        self.add_button("Lukk", self.close, primary=True)
        self.add_button("Vis alle", lambda: self.pick(None))
        self.geometry(f"+{app.winfo_rootx() + 300}+{app.winfo_rooty() + 120}")
        self.refresh()

    def refresh(self) -> None:
        for w in self.rows.winfo_children():
            w.destroy()
        results = self.app.check_results
        for check in checks.CHECKS:
            n = len(results.get(check.key, ()))
            active = self.app.kontroll == check.key
            bg = theme.ACCENT_LIGHT if active else theme.PANEL
            row = tk.Frame(self.rows, background=bg, padx=10, pady=5, cursor="hand2")
            row.pack(fill="x", pady=1)
            name = tk.Label(row, text=check.label, background=bg, font=theme.Fonts.bold if active else theme.Fonts.base,
                            foreground=theme.TEXT, anchor="w", width=22)
            name.grid(row=0, column=0, sticky="w")
            count = tk.Label(row, text=str(n), background=bg, foreground=theme.AMBER if n else theme.MUTED,
                             font=theme.Fonts.bold, width=5, anchor="e")
            count.grid(row=0, column=1, sticky="e")
            desc = tk.Label(row, text=check.description, background=bg, foreground=theme.MUTED, font=theme.Fonts.small,
                            anchor="w")
            desc.grid(row=1, column=0, columnspan=2, sticky="w")
            for w in (row, name, count, desc):
                w.bind("<Button-1>", lambda _e, k=check.key: self.pick(k))
        n_issue = len(checks.customers_with_issues(results))
        self.total.configure(text=f"{n_issue} av {len(self.app.customers)} kunder har minst ett avvik")

    def pick(self, key: str | None) -> None:
        self.app.set_kontroll(key)
        self.refresh()
