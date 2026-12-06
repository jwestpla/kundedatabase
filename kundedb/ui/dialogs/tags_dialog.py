"""Innstillinger → Tagger: categories (with the quick-filter flag) and their values; add, rename, merge and
delete, with the number of customers that use each value."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import TYPE_CHECKING

from ... import db, lookups
from ...lookups import LookupEditError
from ..widgets import scrolled_tree, show_errors
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow


class CategoryEditor(Dialog):
    def __init__(self, master, title: str, name: str, quick: bool):
        super().__init__(master, title)
        self.name = tk.StringVar(self, name)
        self.quick = tk.BooleanVar(self, quick)
        ttk.Label(self.body, text="Navn", style="Field.TLabel").pack(anchor="w")
        e = ttk.Entry(self.body, textvariable=self.name, width=28)
        e.pack(anchor="w", pady=(2, 10))
        ttk.Checkbutton(self.body, text="Vis som kriterium i «Utvalg av kunder»", variable=self.quick).pack(anchor="w")
        self.add_button("OK", self.ok, primary=True)
        self.add_button("Avbryt", self.close)
        e.focus_set()
        self.bind("<Return>", lambda _e: self.ok())

    def ok(self) -> None:
        self.result = (self.name.get(), self.quick.get())
        self.destroy()


class TagsDialog(Dialog):
    def __init__(self, app: MainWindow):
        super().__init__(app, "Tagger", resizable=True)
        self.app = app
        self.lk = lookups.load(app.conn)
        b = self.body
        b.columnconfigure(1, weight=1)
        b.rowconfigure(1, weight=1)
        ttk.Label(b, text="Kategorier", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(b, text="Tagger i kategorien", style="Section.TLabel").grid(row=0, column=1, sticky="w", padx=(16, 0))
        f1, self.cats = scrolled_tree(b, [("name", "Kategori", 150), ("n", "Tagger", 60), ("quick", "I utvalg", 70)],
                                      height=12, numeric=("n",))
        f1.grid(row=1, column=0, sticky="nsew")
        f2, self.vals = scrolled_tree(b, [("name", "Tagg", 220), ("count", "Kunder", 70)], height=12,
                                      numeric=("count",))
        f2.grid(row=1, column=1, sticky="nsew", padx=(16, 0))
        self.vals.configure(selectmode="extended")
        r1 = ttk.Frame(b)
        r1.grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Button(r1, text="Ny…", command=self.add_category).pack(side="left")
        ttk.Button(r1, text="Endre…", command=self.edit_category).pack(side="left", padx=6)
        ttk.Button(r1, text="Slett…", style="Danger.TButton", command=self.delete_category).pack(side="left")
        r2 = ttk.Frame(b)
        r2.grid(row=2, column=1, sticky="w", pady=(8, 0), padx=(16, 0))
        ttk.Button(r2, text="Ny tagg…", command=self.add_value).pack(side="left")
        ttk.Button(r2, text="Gi nytt navn…", command=self.rename_value).pack(side="left", padx=6)
        ttk.Button(r2, text="Slå sammen…", command=self.merge_values).pack(side="left")
        ttk.Button(r2, text="Slett…", style="Danger.TButton", command=self.delete_values).pack(side="left", padx=6)
        ttk.Label(b, text="Marker flere tagger (Ctrl/Cmd-klikk) for å slå dem sammen. Lagrede utvalg følger med "
                          "når tagger får nytt navn eller slås sammen.", style="Small.TLabel").grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.cats.bind("<<TreeviewSelect>>", lambda _e: self.show_values())
        self.cats.bind("<Double-1>", lambda _e: self.edit_category())
        self.vals.bind("<Double-1>", lambda _e: self.rename_value())
        self.add_button("Lukk", self.close, primary=True)
        self.refresh()

    # --- data -----------------------------------------------------------------------

    def refresh(self, category: int | None = None, values: list[int] = ()) -> None:  # type: ignore[assignment]
        self.lk = lookups.load(self.app.conn)
        self.usage = lookups.tag_usage(self.app.conn)
        current = category if category is not None else self._category_id()
        self.cats.delete(*self.cats.get_children())
        for c in self.lk.categories:
            self.cats.insert("", "end", iid=str(c.id), values=(c.name, len(self.lk.values_in(c.id)),
                                                                "✓" if c.quick_filter else ""))
        if current is None and self.lk.categories:
            current = self.lk.categories[0].id
        if current is not None and self.cats.exists(str(current)):
            self.cats.selection_set(str(current))
        self.show_values(values)

    def _category_id(self) -> int | None:
        sel = self.cats.selection()
        return int(sel[0]) if sel else None

    def _value_ids(self) -> list[int]:
        return [int(i) for i in self.vals.selection()]

    def show_values(self, select: list[int] = ()) -> None:  # type: ignore[assignment]
        self.vals.delete(*self.vals.get_children())
        cid = self._category_id()
        if cid is None:
            return
        for v in self.lk.values_in(cid):
            self.vals.insert("", "end", iid=str(v.id), values=(v.name, self.usage.get(v.id, 0)))
        for vid in select:
            if self.vals.exists(str(vid)):
                self.vals.selection_add(str(vid))

    def _run(self, title: str, fn) -> bool:
        try:
            with db.transaction(self.app.conn):
                fn()
        except LookupEditError as exc:
            show_errors(self, [str(exc)], title)
            return False
        return True

    # --- categories -------------------------------------------------------------------

    def add_category(self) -> None:
        result = CategoryEditor(self, "Ny kategori", "", False).show()
        if result:
            ids: list[int] = []
            if self._run("Ny kategori", lambda: ids.append(lookups.add_category(self.app.conn, *result))):
                self.refresh(ids[0])

    def edit_category(self) -> None:
        cid = self._category_id()
        if cid is None:
            return
        c = self.lk.category_by_id[cid]
        result = CategoryEditor(self, "Endre kategori", c.name, c.quick_filter).show()
        if result and self._run("Endre kategori", lambda: lookups.update_category(self.app.conn, cid, *result)):
            self.refresh(cid)

    def delete_category(self) -> None:
        cid = self._category_id()
        if cid is None:
            return
        c = self.lk.category_by_id[cid]
        users = len({cust for v in self.lk.values_in(cid) for cust in [v.id] if self.usage.get(v.id)})
        n_values = len(self.lk.values_in(cid))
        extra = " Kategorien brukes av programmet (Frukt/Region) og lages på nytt ved behov." if c.role else ""
        if not messagebox.askyesno("Slett kategori", f"Slette kategorien «{c.name}» med {n_values} tagg(er)? "
                                   f"Taggene fjernes fra kundene som har dem ({users} tagg(er) er i bruk).{extra}",
                                   icon="warning", parent=self):
            return
        lookups.delete_category(self.app.conn, cid, user=self.app.user_name())
        self.refresh()

    # --- values -----------------------------------------------------------------------

    def add_value(self) -> None:
        cid = self._category_id()
        if cid is None:
            return
        name = simpledialog.askstring("Ny tagg", f"Ny tagg i «{self.lk.category_by_id[cid].name}»:", parent=self)
        if name:
            ids: list[int] = []
            if self._run("Ny tagg", lambda: ids.append(lookups.add_value(self.app.conn, cid, name))):
                self.refresh(cid, ids)

    def rename_value(self) -> None:
        ids = self._value_ids()
        if len(ids) != 1:
            return
        v = self.lk.value_by_id[ids[0]]
        name = simpledialog.askstring("Gi nytt navn", "Nytt navn:", initialvalue=v.name, parent=self)
        if name and self._run("Gi nytt navn", lambda: lookups.rename_value(self.app.conn, v.id, name)):
            self.refresh(v.category_id, [v.id])

    def merge_values(self) -> None:
        ids = self._value_ids()
        if len(ids) < 2:
            messagebox.showinfo("Slå sammen", "Marker to eller flere tagger (Ctrl/Cmd-klikk) som skal slås sammen.",
                                parent=self)
            return
        names = {self.lk.value_by_id[i].name: i for i in ids}
        picker = _TargetPicker(self, list(names), {n: self.usage.get(i, 0) for n, i in names.items()})
        target_name = picker.show()
        if not target_name:
            return
        target = names[target_name]
        moved: list[int] = []
        if self._run("Slå sammen", lambda: moved.append(lookups.merge_values(
                self.app.conn, [i for i in ids if i != target], target, user=self.app.user_name()))):
            self.refresh(self.lk.category_of(target), [target])
            self.app.set_status(f"Slått sammen til «{target_name}» ({moved[0]} kunde(r) endret).")

    def delete_values(self) -> None:
        ids = self._value_ids()
        if not ids:
            return
        count = sum(self.usage.get(i, 0) for i in ids)
        names = ", ".join(self.lk.value_by_id[i].name for i in ids)
        if not messagebox.askyesno("Slett tagg", f"Slette {names}?\n\nTaggen fjernes fra {count} kunde(r).",
                                   icon="warning", parent=self):
            return
        cid = self._category_id()
        for i in ids:
            lookups.delete_value(self.app.conn, i, user=self.app.user_name())
        self.refresh(cid)


class _TargetPicker(Dialog):
    def __init__(self, master, names: list[str], counts: dict[str, int]):
        super().__init__(master, "Slå sammen tagger")
        ttk.Label(self.body, text="Hvilket navn skal den sammenslåtte taggen ha?").pack(anchor="w")
        best = max(names, key=lambda n: counts.get(n, 0))
        self.choice = tk.StringVar(self, best)
        for n in names:
            ttk.Radiobutton(self.body, text=f"{n}  ({counts.get(n, 0)} kunder)", variable=self.choice,
                            value=n).pack(anchor="w", pady=1)
        self.add_button("Slå sammen", self.ok, primary=True)
        self.add_button("Avbryt", self.close)

    def ok(self) -> None:
        self.result = self.choice.get()
        self.destroy()
