"""Innstillinger → Statuser og farger: add, rename, recolour, reorder and delete statuses."""

from __future__ import annotations

import tkinter as tk
from tkinter import colorchooser, messagebox, ttk
from typing import TYPE_CHECKING

from ... import db, lookups
from ...lookups import LookupEditError
from .. import theme
from ..widgets import scrolled_tree, show_errors
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow


class StatusEditor(Dialog):
    def __init__(self, master, title: str, name: str, bg: str, fg: str):
        super().__init__(master, title)
        self.name = tk.StringVar(self, name)
        self.bg, self.fg = bg, fg
        b = self.body
        ttk.Label(b, text="Navn", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        entry = ttk.Entry(b, textvariable=self.name, width=28)
        entry.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(2, 10))
        ttk.Button(b, text="Bakgrunnsfarge…", command=lambda: self._pick("bg")).grid(row=2, column=0, sticky="w")
        ttk.Button(b, text="Tekstfarge…", command=lambda: self._pick("fg")).grid(row=2, column=1, sticky="w", padx=6)
        self.preview = theme.status_label(b, name or "Eksempel", bg, fg)
        self.preview.grid(row=2, column=2, sticky="w", padx=(10, 0))
        ttk.Label(b, text="Tekstfargen brukes også for prikken i listen og nålen på kartet.",
                  style="Small.TLabel").grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.name.trace_add("write", lambda *_: self.preview.configure(text=self.name.get() or "Eksempel"))
        self.add_button("OK", self.ok, primary=True)
        self.add_button("Avbryt", self.close)
        entry.focus_set()
        self.bind("<Return>", lambda _e: self.ok())

    def _pick(self, which: str) -> None:
        current = self.bg if which == "bg" else self.fg
        colour = colorchooser.askcolor(color=current, parent=self)[1]
        if colour:
            if which == "bg":
                self.bg = colour.upper()
            else:
                self.fg = colour.upper()
            self.preview.configure(background=self.bg, foreground=self.fg)

    def ok(self) -> None:
        self.result = (self.name.get(), self.bg, self.fg)
        self.destroy()


class StatusesDialog(Dialog):
    def __init__(self, app: MainWindow):
        super().__init__(app, "Statuser og farger", resizable=True)
        self.app = app
        ttk.Label(self.body, text="Statusene vises i listen til venstre, på kundekortet og som «Kategori» i Excel.",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        frame, self.tree = scrolled_tree(self.body, [("name", "Status", 220), ("count", "Kunder", 70)], height=10,
                                         numeric=("count",))
        frame.pack(fill="both", expand=True)
        row = ttk.Frame(self.body)
        row.pack(fill="x", pady=(8, 0))
        for text, cmd in (("Ny…", self.add), ("Endre…", self.edit), ("▲ Opp", lambda: self.move(-1)),
                          ("▼ Ned", lambda: self.move(1))):
            ttk.Button(row, text=text, command=cmd).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="Slett…", style="Danger.TButton", command=self.delete).pack(side="right")
        self.tree.bind("<Double-1>", lambda _e: self.edit())
        self.add_button("Lukk", self.close, primary=True)
        self.refresh()

    def refresh(self, select: int | None = None) -> None:
        lk = lookups.load(self.app.conn)
        usage = lookups.status_usage(self.app.conn)
        self.tree.delete(*self.tree.get_children())
        for s in lk.statuses:
            tag = f"s{s.id}"
            self.tree.tag_configure(tag, background=s.bg, foreground=s.fg)
            self.tree.insert("", "end", iid=str(s.id), values=(s.name, usage.get(s.id, 0)), tags=(tag,))
        if select is not None and self.tree.exists(str(select)):
            self.tree.selection_set(str(select))
        self.lk = lk

    def _selected(self):
        sel = self.tree.selection()
        return self.lk.status_by_id.get(int(sel[0])) if sel else None

    def add(self) -> None:
        result = StatusEditor(self, "Ny status", "", *lookups.NEUTRAL_STATUS_COLOURS).show()
        if result:
            try:
                with db.transaction(self.app.conn):
                    sid = lookups.add_status(self.app.conn, *result)
            except LookupEditError as exc:
                show_errors(self, [str(exc)], "Ny status")
                return
            self.refresh(sid)

    def edit(self) -> None:
        s = self._selected()
        if s is None:
            return
        result = StatusEditor(self, "Endre status", s.name, s.bg, s.fg).show()
        if result:
            try:
                with db.transaction(self.app.conn):
                    lookups.update_status(self.app.conn, s.id, *result)
            except LookupEditError as exc:
                show_errors(self, [str(exc)], "Endre status")
                return
            self.refresh(s.id)

    def move(self, step: int) -> None:
        s = self._selected()
        if s is not None:
            lookups.move_status(self.app.conn, s.id, step)
            self.refresh(s.id)

    def delete(self) -> None:
        s = self._selected()
        if s is None:
            return
        count = lookups.status_usage(self.app.conn).get(s.id, 0)
        move_to = None
        if count:
            others = [x for x in self.lk.statuses if x.id != s.id]
            picker = _MovePicker(self, s.name, count, [x.name for x in others])
            choice = picker.show()
            if choice is None:
                return
            move_to = next((x.id for x in others if x.name == choice), None)
        elif not messagebox.askyesno("Slett status", f"Slette statusen «{s.name}»?", parent=self):
            return
        lookups.delete_status(self.app.conn, s.id, move_to, user=self.app.user_name())
        self.refresh()


class _MovePicker(Dialog):
    def __init__(self, master, name: str, count: int, others: list[str]):
        super().__init__(master, "Slett status")
        ttk.Label(self.body, text=f"{count} kunde(r) har statusen «{name}». Hvilken status skal de få?",
                  wraplength=360, justify="left").pack(anchor="w")
        self.choice = tk.StringVar(self, "(ingen status)")
        ttk.Combobox(self.body, textvariable=self.choice, values=["(ingen status)", *others], state="readonly",
                     width=26).pack(anchor="w", pady=(8, 0))
        self.add_button("Slett og flytt", self.ok, style="Danger.TButton")
        self.add_button("Avbryt", self.close)

    def ok(self) -> None:
        self.result = self.choice.get()
        self.destroy()
