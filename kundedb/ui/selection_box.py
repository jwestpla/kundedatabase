"""The "Utvalg av kunder" box: one row of quick criteria (a checkbox + combobox per tag category marked as quick
filter, plus any tag), "Flere kriterier…", the active Kontroll check, the number of matches and "Lagre utvalg"."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from ..filters import HAS_TAG, Criterion, tag_field
from ..models import Lookups
from . import theme

ANY_TAG = "any"


class _Quick:
    """One quick criterion: checkbox + combobox of tag values (one category, or all tags)."""

    def __init__(self, box: SelectionBox, key: int | str, label: str):
        self.box, self.key = box, key
        self.enabled = tk.BooleanVar(box, False)
        self.value = tk.StringVar(box)
        self.ids: dict[str, int] = {}
        self.check = ttk.Checkbutton(box.row, text=label, variable=self.enabled, command=box.changed)
        self.combo = ttk.Combobox(box.row, textvariable=self.value, state="readonly", width=13)
        self.combo.bind("<<ComboboxSelected>>", lambda _e: self._picked())

    def set_values(self, lk: Lookups) -> None:
        if self.key == ANY_TAG:
            self.ids = {lk.tag_label(v.id): v.id for v in lk.values}
        else:
            self.ids = {v.name: v.id for v in lk.values_in(self.key)}  # type: ignore[arg-type]
        self.combo.configure(values=list(self.ids), state="readonly" if self.ids else "disabled")
        self.check.state(["!disabled"] if self.ids else ["disabled"])
        if self.value.get() not in self.ids:
            self.value.set("")
            self.enabled.set(False)

    def _picked(self) -> None:
        self.enabled.set(bool(self.value.get()))
        self.box.changed()

    def criterion(self, lk: Lookups) -> Criterion | None:
        vid = self.ids.get(self.value.get())
        if not self.enabled.get() or vid is None:
            return None
        cat = lk.category_of(vid)
        return Criterion(tag_field(cat), HAS_TAG, ids=[vid]) if cat is not None else None

    def set_from(self, crit: Criterion | None, lk: Lookups) -> None:
        if crit is None or not crit.ids:
            self.enabled.set(False)
            self.value.set("")
            return
        vid = crit.ids[0]
        name = lk.tag_label(vid) if self.key == ANY_TAG else (lk.value_by_id[vid].name if vid in lk.value_by_id
                                                               else "")
        self.value.set(name)
        self.enabled.set(bool(name))


class SelectionBox(tk.Frame):
    def __init__(self, master, on_change: Callable[[], None], on_more: Callable[[], None],
                 on_save: Callable[[], None], on_clear_kontroll: Callable[[], None],
                 on_clear_all: Callable[[], None]):
        super().__init__(master, background=theme.PANEL)
        self.on_change = on_change
        self.row = tk.Frame(self, background=theme.PANEL)
        self.row.pack(fill="x")
        self.title = ttk.Label(self.row, text="Utvalg av kunder", style="Section.TLabel")
        self.quick: list[_Quick] = []
        self.more = ttk.Button(self.row, text="Flere kriterier…", command=on_more)
        self.kontroll_chip = tk.Frame(self.row, background="#FBEFD9")
        self.kontroll_label = tk.Label(self.kontroll_chip, text="", background="#FBEFD9", foreground=theme.AMBER,
                                       font=theme.Fonts.base, padx=6)
        self.kontroll_label.pack(side="left")
        x = tk.Label(self.kontroll_chip, text="✕", background="#FBEFD9", foreground=theme.AMBER, cursor="hand2",
                     padx=4)
        x.pack(side="left")
        x.bind("<Button-1>", lambda _e: on_clear_kontroll())
        self.clear = ttk.Button(self.row, text="Nullstill", style="Flat.TButton", command=on_clear_all)
        self.hits = ttk.Label(self.row, text="", style="Muted.TLabel")
        self.save = ttk.Button(self.row, text="Lagre utvalg", command=on_save)
        self.categories: tuple = ()
        self.compact = False
        self._advanced = 0

    def build(self, lk: Lookups) -> None:
        """(Re)create the quick criteria from the tag categories marked as quick filters."""
        cats = tuple((c.id, c.name) for c in lk.categories if c.quick_filter)
        if cats != self.categories:
            old = {q.key: (q.enabled.get(), q.value.get()) for q in self.quick}
            for q in self.quick:
                q.check.destroy()
                q.combo.destroy()
            self.quick = [_Quick(self, cid, name) for cid, name in cats] + [_Quick(self, ANY_TAG, "Tagg")]
            for q in self.quick:
                if q.key in old:
                    q.enabled.set(old[q.key][0])
                    q.value.set(old[q.key][1])
            self.categories = cats
        for q in self.quick:
            q.set_values(lk)
        for w in self.row.winfo_children():
            w.pack_forget()
        if not self.compact:
            self.title.pack(side="left", padx=(0, 14))
        for q in self.quick:
            q.check.pack(side="left", padx=(0, 4))
            q.combo.pack(side="left", padx=(0, 12))
        self.more.pack(side="left")
        self.save.pack(side="right")
        self.hits.pack(side="right", padx=(10, 10))
        self.clear.pack(side="right")

    def set_compact(self, compact: bool) -> None:
        if compact == self.compact:
            return
        self.compact = compact
        for q in self.quick:
            q.combo.configure(width=10 if compact else 13)
        if self.categories or self.quick:
            if compact:
                self.title.pack_forget()
            else:
                self.title.pack(side="left", padx=(0, 14), before=self.quick[0].check if self.quick else None)
        self._more_text()

    def _more_text(self) -> None:
        base = "Flere" if self.compact else "Flere kriterier"
        self.more.configure(text=f"{base} ({self._advanced})…" if self._advanced else f"{base}…")

    def changed(self) -> None:
        self.on_change()

    def criteria(self, lk: Lookups) -> list[Criterion]:
        return [c for q in self.quick if (c := q.criterion(lk)) is not None]

    def set_criteria(self, criteria: list[Criterion], lk: Lookups) -> list[Criterion]:
        """Put quick criteria into the checkboxes; returns those that don't fit (they go to Flere kriterier)."""
        rest = []
        used: set = set()
        for crit in criteria:
            cat = lk.category_of(crit.ids[0]) if crit.ids else None
            target = next((q for q in self.quick if q.key == cat and q.key not in used), None) if (
                crit.operator == HAS_TAG and len(crit.ids) == 1) else None
            if target is None and crit.operator == HAS_TAG and len(crit.ids) == 1:
                target = next((q for q in self.quick if q.key == ANY_TAG and q.key not in used), None)
            if target is None:
                rest.append(crit)
                continue
            target.set_from(crit, lk)
            used.add(target.key)
        for q in self.quick:
            if q.key not in used:
                q.set_from(None, lk)
        return rest

    def show_state(self, hits: int, total: int, advanced: int, kontroll: str | None, any_filter: bool) -> None:
        self.hits.configure(text=f"{hits} treff" if any_filter else f"{total} kunder")
        self._advanced = advanced
        self._more_text()
        if advanced:
            self.more.configure(style="primary.Outline.TButton")
        else:
            self.more.configure(style="TButton")
        if kontroll:
            self.kontroll_label.configure(text=f"Kontroll: {kontroll}")
            if not self.kontroll_chip.winfo_ismapped():
                self.kontroll_chip.pack(side="left", padx=(12, 0), after=self.more)
        else:
            self.kontroll_chip.pack_forget()
        self.clear.state(["!disabled"] if any_filter else ["disabled"])
