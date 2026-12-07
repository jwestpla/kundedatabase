"""Flere kriterier…: the full filter builder ([felt] [operator] [verdi], OG/ELLER). Not modal; every change
updates the customer list at once."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING

from ...filters import (
    AND, CONTAINS, ID_FIELDS, KOMMUNE, NO_VALUE, ONE_OF, OR, STATUS, Criterion, FilterSpec, field_options, operators_for, tag_category,
)
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow

DEBOUNCE_MS = 250


class _Row:
    def __init__(self, dialog: FilterBuilder, crit: Criterion):
        self.d = dialog
        lk = dialog.app.lk
        self.options = field_options(lk)
        labels = dict(self.options)
        self.frame = ttk.Frame(dialog.rows)
        self.field = tk.StringVar(self.frame, labels.get(crit.field, self.options[0][1]))
        self.op = tk.StringVar(self.frame, crit.operator)
        self.value = tk.StringVar(self.frame, crit.value)
        self.field_combo = ttk.Combobox(self.frame, textvariable=self.field, values=[l for _k, l in self.options],
                                        state="readonly", width=20)
        self.field_combo.pack(side="left")
        self.op_combo = ttk.Combobox(self.frame, textvariable=self.op, state="readonly", width=13)
        self.op_combo.pack(side="left", padx=6)
        self.entry = ttk.Entry(self.frame, textvariable=self.value, width=26)
        self.choice = ttk.Combobox(self.frame, textvariable=self.value, state="readonly", width=24)
        ttk.Button(self.frame, text="✕", width=3, style="Small.TButton",
                   command=lambda: dialog.remove_row(self)).pack(side="right", padx=(6, 0))
        self.hint = ttk.Label(self.frame, text="", style="Small.TLabel")
        self.ids_by_name: dict[str, int] = {}
        self._setup(crit)
        self.field_combo.bind("<<ComboboxSelected>>", lambda _e: (self._setup(None), dialog.changed(True)))
        self.op_combo.bind("<<ComboboxSelected>>", lambda _e: (self._update_value(), dialog.changed(True)))
        self.choice.bind("<<ComboboxSelected>>", lambda _e: dialog.changed(True))
        self.value.trace_add("write", lambda *_: dialog.changed(False))

    def key(self) -> str:
        return next((k for k, l in self.options if l == self.field.get()), self.options[0][0])

    def _setup(self, crit: Criterion | None) -> None:
        lk = self.d.app.lk
        key = self.key()
        ops = operators_for(key)
        self.op_combo.configure(values=list(ops))
        if self.op.get() not in ops:
            self.op.set(ops[0] if ops[0] != CONTAINS or key not in (STATUS,) else ops[0])
        if key == STATUS:
            self.ids_by_name = {s.name: s.id for s in lk.statuses}
        elif key == KOMMUNE:
            from ... import kommuner

            self.ids_by_name = {k.label: int(k.nr) for k in kommuner.all_kommuner()}
        elif (cat := tag_category(key)) is not None:
            self.ids_by_name = {v.name: v.id for v in lk.values_in(cat)}
        else:
            self.ids_by_name = {}
        self.choice.configure(values=list(self.ids_by_name))
        if crit is not None and crit.ids:
            names = {i: n for n, i in self.ids_by_name.items()}
            self.value.set(names.get(crit.ids[0], ""))
        elif crit is None:
            self.value.set("")
        self._update_value()

    def _update_value(self) -> None:
        for w in (self.entry, self.choice, self.hint):
            w.pack_forget()
        if self.op.get() in NO_VALUE:
            return
        if self.ids_by_name or self.key() in ID_FIELDS or tag_category(self.key()) is not None:
            self.choice.pack(side="left")
        else:
            self.entry.pack(side="left")
            if self.op.get() == ONE_OF:
                self.hint.configure(text="skill verdiene med komma")
                self.hint.pack(side="left", padx=(6, 0))

    def criterion(self) -> Criterion:
        key = self.key()
        if key in ID_FIELDS or tag_category(key) is not None:
            vid = self.ids_by_name.get(self.value.get())
            return Criterion(key, self.op.get(), ids=[vid] if vid is not None else [])
        return Criterion(key, self.op.get(), self.value.get())


class FilterBuilder(Dialog):
    def __init__(self, app: MainWindow):
        super().__init__(app, "Flere kriterier", resizable=True, modal=False)
        self.app = app
        self._pending: str | None = None
        self.row_list: list[_Row] = []
        ttk.Label(self.body, text="Kriteriene her kommer i tillegg til status, hurtigkriteriene og søket. "
                                  "Listen oppdateres mens du skriver.", style="Muted.TLabel").pack(anchor="w")
        self.rows = ttk.Frame(self.body)
        self.rows.pack(fill="x", pady=(10, 0))
        controls = ttk.Frame(self.body)
        controls.pack(fill="x", pady=(8, 0))
        ttk.Button(controls, text="+ Legg til kriterium", command=lambda: self.add_row()).pack(side="left")
        ttk.Label(controls, text="Kombiner:", style="Muted.TLabel").pack(side="left", padx=(16, 4))
        self.combine = tk.StringVar(self, AND)
        ttk.Radiobutton(controls, text="OG (alle må stemme)", variable=self.combine, value=AND,
                        command=lambda: self.changed(True)).pack(side="left")
        ttk.Radiobutton(controls, text="ELLER (minst ett)", variable=self.combine, value=OR,
                        command=lambda: self.changed(True)).pack(side="left", padx=(8, 0))
        self.hits = ttk.Label(self.buttons, text="", style="Muted.TLabel")
        self.hits.pack(side="left")
        self.add_button("Lukk", self.close, primary=True)
        self.add_button("Nullstill", self.clear)
        self.load(app.selection.advanced)

    def load(self, spec: FilterSpec) -> None:
        for r in list(self.row_list):
            r.frame.destroy()
        self.row_list.clear()
        for c in spec.criteria:
            self.add_row(c, notify=False)
        if not self.row_list:
            self.add_row(notify=False)
        self.combine.set(spec.combine)
        self._show_hits()

    def add_row(self, crit: Criterion | None = None, notify: bool = True) -> None:
        row = _Row(self, crit or Criterion("company"))
        row.frame.pack(fill="x", pady=2)
        self.row_list.append(row)
        if notify:
            self.changed(True)

    def remove_row(self, row: _Row) -> None:
        row.frame.destroy()
        self.row_list.remove(row)
        if not self.row_list:
            self.add_row(notify=False)
        self.changed(True)

    def clear(self) -> None:
        self.load(FilterSpec())
        self.changed(True)

    def spec(self) -> FilterSpec:
        return FilterSpec([r.criterion() for r in self.row_list], self.combine.get())

    def changed(self, now: bool) -> None:
        if self._pending:
            self.after_cancel(self._pending)
            self._pending = None
        if now:
            self._fire()
        else:
            self._pending = self.after(DEBOUNCE_MS, self._fire)

    def _fire(self) -> None:
        self._pending = None
        self.app.advanced_changed(self.spec())
        self._show_hits()

    def _show_hits(self) -> None:
        active = len(self.spec().active(self.app.lk))
        self.hits.configure(text=f"{len(self.app.visible)} kunder i utvalget" +
                            (f" · {active} kriterium/kriterier i bruk" if active else " · ingen kriterier i bruk"))
