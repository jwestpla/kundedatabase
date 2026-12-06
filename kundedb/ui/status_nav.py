"""The status list in the left column: Alle kunder, one row per status (coloured dot, count), Uten status,
and the Kontroll link. Clicking a row filters the customer list; the active row is highlighted."""

from __future__ import annotations

import tkinter as tk
from collections import Counter
from tkinter import ttk
from typing import Callable

from ..filters import NO_STATUS
from ..models import Lookups
from . import theme

ALL_DOT = "#9AA19C"


class StatusNav(tk.Frame):
    def __init__(self, master, on_select: Callable[[int | str | None], None], on_kontroll: Callable[[], None]):
        super().__init__(master, background=theme.PANEL)
        self.on_select = on_select
        self.rows_frame = tk.Frame(self, background=theme.PANEL)
        self.rows_frame.pack(fill="x")
        self.kontroll = tk.Label(self, text="", background=theme.PANEL, foreground=theme.AMBER, font=theme.Fonts.base,
                                 anchor="w", cursor="hand2", padx=10, pady=2)
        self.kontroll.pack(fill="x", pady=(4, 0))
        self.kontroll.bind("<Button-1>", lambda _e: on_kontroll())
        self.active: int | str | None = None
        self.compact = False
        self.choice = tk.StringVar(self)
        self.combo = ttk.Combobox(self, textvariable=self.choice, state="readonly")
        self.combo.bind("<<ComboboxSelected>>", lambda _e: self._picked())
        self.keys: dict[str, int | str | None] = {}

    def show(self, lk: Lookups, counts: Counter, total: int, active: int | str | None, issues: int) -> None:
        self.active = active
        for child in self.rows_frame.winfo_children():
            child.destroy()
        rows: list[tuple[int | str | None, str, str, int]] = [(None, "Alle kunder", ALL_DOT, total)]
        rows += [(s.id, s.name, s.fg, counts.get(s.id, 0)) for s in lk.statuses]
        no_status = sum(n for sid, n in counts.items() if sid not in lk.status_by_id)
        if no_status or active == NO_STATUS:
            rows.append((NO_STATUS, "Uten status", "#C9CFC6", no_status))
        self.keys = {f"{name} ({count})": key for key, name, _colour, count in rows}
        self.combo.configure(values=list(self.keys))
        self.choice.set(next((label for label, key in self.keys.items() if key == active), ""))
        if self.compact:
            return
        for key, name, colour, count in rows:
            self._row(key, name, colour, count)
        self.kontroll.configure(text=f"⚠ Kontroll: {issues} avvik" if issues else "✓ Kontroll: ingen avvik",
                                foreground=theme.AMBER if issues else theme.MUTED)

    def set_compact(self, compact: bool) -> None:
        """A dropdown instead of the list on short windows, so the customer list keeps its room."""
        if compact == self.compact:
            return
        self.compact = compact
        if compact:
            self.rows_frame.pack_forget()
            self.combo.pack(fill="x", padx=6, before=self.kontroll)
        else:
            self.combo.pack_forget()
            self.rows_frame.pack(fill="x", before=self.kontroll)

    def _picked(self) -> None:
        self.on_select(self.keys.get(self.choice.get()))

    def _row(self, key, name: str, colour: str, count: int) -> None:
        active = key == self.active
        bg = theme.ACCENT_LIGHT if active else theme.PANEL
        row = tk.Frame(self.rows_frame, background=bg, cursor="hand2")
        row.pack(fill="x", pady=0)
        dot = theme.dot(row, colour, 9, background=bg)
        dot.pack(side="left", padx=(10, 8), pady=4)
        font = theme.Fonts.bold if active else theme.Fonts.base
        name_label = tk.Label(row, text=name, background=bg, foreground=theme.TEXT, font=font, anchor="w")
        name_label.pack(side="left", fill="x", expand=True)
        count_label = tk.Label(row, text=str(count), background=bg, foreground=theme.MUTED, font=theme.Fonts.small)
        count_label.pack(side="right", padx=(4, 10))
        widgets = (row, dot, name_label, count_label)

        def enter(_e) -> None:
            if not active:
                for w in widgets:
                    w.configure(background=theme.HOVER)

        def leave(_e) -> None:
            if not active:
                for w in widgets:
                    w.configure(background=theme.PANEL)

        for w in widgets:
            w.bind("<Button-1>", lambda _e, k=key: self.on_select(k))
            w.bind("<Enter>", enter)
            w.bind("<Leave>", leave)
