"""Pick a tag for a customer: a category and a value; a new value can be typed (it is created)."""

from __future__ import annotations

import sqlite3
import tkinter as tk
from tkinter import ttk

from ... import lookups
from ...models import Lookups
from ..widgets import show_errors
from .base import Dialog


class TagPicker(Dialog):
    def __init__(self, master, conn: sqlite3.Connection, lk: Lookups):
        super().__init__(master, "Legg til tagg")
        self.conn, self.lk = conn, lk
        self.category = tk.StringVar(self)
        self.value = tk.StringVar(self)
        b = self.body
        ttk.Label(b, text="Kategori", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        self.cat_combo = ttk.Combobox(b, textvariable=self.category, state="readonly", width=24,
                                      values=[c.name for c in lk.categories])
        self.cat_combo.grid(row=1, column=0, sticky="ew", pady=(2, 10))
        ttk.Label(b, text="Verdi (velg, eller skriv en ny)", style="Field.TLabel").grid(row=2, column=0, sticky="w")
        self.value_combo = ttk.Combobox(b, textvariable=self.value, width=24)
        self.value_combo.grid(row=3, column=0, sticky="ew", pady=(2, 0))
        self.cat_combo.bind("<<ComboboxSelected>>", lambda _e: self._fill_values())
        self.value_combo.bind("<Return>", lambda _e: self.ok())
        if lk.categories:
            self.category.set(lk.categories[0].name)
            self._fill_values()
        self.add_button("Legg til", self.ok, primary=True)
        self.add_button("Avbryt", self.close)
        self.value_combo.focus_set()

    def _fill_values(self) -> None:
        cat = self.lk.category_by_name(self.category.get())
        self.value_combo.configure(values=[v.name for v in self.lk.values_in(cat.id)] if cat else [])
        self.value.set("")

    def ok(self) -> None:
        cat = self.lk.category_by_name(self.category.get())
        name = " ".join(self.value.get().split())
        if cat is None:
            show_errors(self, ["Velg en kategori (lag nye under Innstillinger → Tagger)."], "Legg til tagg")
            return
        if not name:
            show_errors(self, ["Velg eller skriv en verdi."], "Legg til tagg")
            return
        try:
            self.result, _created = lookups.get_or_add_value(self.conn, cat.id, name)
        except lookups.LookupEditError as exc:
            show_errors(self, [str(exc)], "Legg til tagg")
            return
        self.destroy()
