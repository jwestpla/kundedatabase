"""The "Utvalg av kunder" box: quick criteria (Kommune, a checkbox + combobox per tag category marked as quick
filter, and any tag), "Flere kriterier…", the active Kontroll check, the number of matches, "Kryss av treff" and
"Lagre utvalg". One row when it fits, otherwise the buttons move to a second row."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from ..filters import HAS_TAG, IS, KOMMUNE, Criterion, tag_field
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
        self.check = ttk.Checkbutton(box.left, text=label, variable=self.enabled, command=box.changed)
        self.combo = ttk.Combobox(box.left, textvariable=self.value, state="readonly", width=13)
        self.combo.bind("<<ComboboxSelected>>", lambda _e: self._picked())

    def set_values(self, lk: Lookups) -> None:
        if self.key == KOMMUNE:
            self.ids = dict(self.box.kommune_options)
        elif self.key == ANY_TAG:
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
        if self.key == KOMMUNE:
            return Criterion(KOMMUNE, IS, ids=[vid])
        cat = lk.category_of(vid)
        return Criterion(tag_field(cat), HAS_TAG, ids=[vid]) if cat is not None else None

    def set_from(self, crit: Criterion | None, lk: Lookups) -> None:
        if crit is None or not crit.ids:
            self.enabled.set(False)
            self.value.set("")
            return
        vid = crit.ids[0]
        if self.key == KOMMUNE:
            name = next((label for label, nr in self.box.kommune_options if nr == vid), "")
            if not name:
                from .. import kommuner

                name = kommuner.name(str(vid))
                if name:
                    self.box.kommune_options.append((name, vid))
                    self.combo.configure(values=[label for label, _nr in self.box.kommune_options])
                    self.ids[name] = vid
            self.value.set(name)
            self.enabled.set(bool(name))
            return
        name = lk.tag_label(vid) if self.key == ANY_TAG else (lk.value_by_id[vid].name if vid in lk.value_by_id
                                                               else "")
        self.value.set(name)
        self.enabled.set(bool(name))


class SelectionBox(tk.Frame):
    def __init__(self, master, on_change: Callable[[], None], on_more: Callable[[], None],
                 on_save: Callable[[], None], on_clear_kontroll: Callable[[], None],
                 on_clear_all: Callable[[], None], on_check_hits: Callable[[], None]):
        super().__init__(master, background=theme.PANEL)
        self.on_change = on_change
        # Each widget is laid out by its own parent (no pack(in_=…) into another frame: Tk on macOS can crash
        # when such a frame is destroyed). Two rows = the actions frame is gridded below the criteria.
        self.row = tk.Frame(self, background=theme.PANEL)
        self.row.pack(fill="x")
        self.row.columnconfigure(1, weight=1)
        self.left = tk.Frame(self.row, background=theme.PANEL)
        self.left.grid(row=0, column=0, sticky="w")
        self.actions = tk.Frame(self.row, background=theme.PANEL)
        self.two_rows = False
        self.show_title = True
        self._fitting = False
        self.kommune_options: list[tuple[str, int]] = []  # (label, today's kommunenr) present among the customers
        self.title = ttk.Label(self.left, text="Utvalg av kunder", style="Section.TLabel")
        self.quick: list[_Quick] = []
        self.more = ttk.Button(self.left, text="Flere kriterier…", command=on_more)
        self.kontroll_chip = tk.Frame(self.left, background="#FBEFD9")
        self.kontroll_label = tk.Label(self.kontroll_chip, text="", background="#FBEFD9", foreground=theme.AMBER,
                                       font=theme.Fonts.base, padx=6)
        self.kontroll_label.pack(side="left")
        x = tk.Label(self.kontroll_chip, text="✕", background="#FBEFD9", foreground=theme.AMBER, cursor="hand2",
                     padx=4)
        x.pack(side="left")
        x.bind("<Button-1>", lambda _e: on_clear_kontroll())
        self.clear = ttk.Button(self.actions, text="Nullstill", style="Flat.TButton", command=on_clear_all)
        self.hits = ttk.Label(self.actions, text="", style="Muted.TLabel")
        self.save = ttk.Button(self.actions, text="Lagre utvalg", command=on_save)
        self.check_hits = ttk.Button(self.actions, text="Kryss av treff", command=on_check_hits)
        self.save.pack(side="right", padx=(8, 0))
        self.check_hits.pack(side="right", padx=(8, 0))
        self.hits.pack(side="right", padx=(10, 2))
        self.clear.pack(side="right", padx=(8, 0))
        self.categories: tuple = ()
        self.compact = False
        self._advanced = 0

    def build(self, lk: Lookups, kommune_options: list[tuple[str, int]] | None = None) -> None:
        """(Re)create the quick criteria: Kommune, the tag categories marked as quick filters, and any tag."""
        if kommune_options is not None:
            self.kommune_options = list(kommune_options)
        cats = tuple((c.id, c.name) for c in lk.categories if c.quick_filter)
        if cats != self.categories:
            old = {q.key: (q.enabled.get(), q.value.get()) for q in self.quick}
            for q in self.quick:
                q.check.destroy()
                q.combo.destroy()
            self.quick = ([_Quick(self, KOMMUNE, "Kommune")] + [_Quick(self, cid, name) for cid, name in cats]
                          + [_Quick(self, ANY_TAG, "Tagg")])
            for q in self.quick:
                if q.key in old:
                    q.enabled.set(old[q.key][0])
                    q.value.set(old[q.key][1])
            self.categories = cats
        for q in self.quick:
            q.set_values(lk)
        self._pack()

    def _pack(self) -> None:
        chip = bool(self.kontroll_chip.winfo_manager())
        for w in self.left.winfo_children():
            w.pack_forget()
        if not self.compact and self.show_title:
            self.title.pack(side="left", padx=(0, 14))
        for q in self.quick:
            q.check.pack(side="left", padx=(0, 4))
            q.combo.pack(side="left", padx=(0, 12))
        self.more.pack(side="left")
        if chip:
            self.kontroll_chip.pack(side="left", padx=(12, 0))
        self.actions.grid_forget()
        if self.two_rows:
            self.actions.grid(row=1, column=0, columnspan=2, sticky="e", pady=(8, 0))
        else:
            self.actions.grid(row=0, column=1, sticky="e")

    def fit(self, width: int) -> None:
        """One row when everything fits in `width` pixels – first by dropping the title and narrowing the
        comboboxes – else the buttons go to a second row."""
        if self._fitting or not self.quick:
            return
        per_char = theme.Fonts.base.measure("0")
        chrome = 36  # combobox arrow and padding

        def need(title: bool, combo_chars: int) -> int:
            widgets = ([self.title] if title else []) + [q.check for q in self.quick]
            widgets += [self.more, self.clear, self.hits, self.check_hits, self.save]
            combos = len(self.quick) * (combo_chars * per_char + chrome)
            pads = (14 if title else 0) + 16 * len(self.quick) + 8 * 5 + 12
            if self.kontroll_chip.winfo_manager():
                pads += self.kontroll_chip.winfo_reqwidth() + 12
            return sum(w.winfo_reqwidth() for w in widgets) + combos + pads

        options = [(True, 13, False), (False, 13, False), (False, 10, False), (False, 9, False),
                   (not self.compact, 13, True)]
        title, chars, two = next(((t, c, False) for t, c, _two in options[:4] if need(t, c) <= width), options[4])
        title = title and not self.compact
        if self.compact:
            chars = 9
        changed = (two != self.two_rows or title != self.show_title
                   or (self.quick and int(self.quick[0].combo.cget("width")) != chars))
        if changed:
            self._fitting = True
            try:
                self.two_rows, self.show_title = two, title
                for q in self.quick:
                    q.combo.configure(width=chars)
                self._pack()
            finally:
                self._fitting = False

    def set_compact(self, compact: bool) -> None:
        if compact == self.compact:
            return
        self.compact = compact
        for q in self.quick:
            q.combo.configure(width=9 if compact else 13)
        self._pack()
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
            if crit.field == KOMMUNE:
                target = next((q for q in self.quick if q.key == KOMMUNE), None)
                if target is not None and crit.operator == IS and len(crit.ids) == 1 and KOMMUNE not in used:
                    target.set_from(crit, lk)
                    used.add(KOMMUNE)
                else:
                    rest.append(crit)
                continue
            if crit.field.startswith("tag:") is False:
                rest.append(crit)
                continue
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
        self.check_hits.state(["!disabled"] if hits else ["disabled"])
