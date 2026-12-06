"""Utvalg → Lagrede utvalg → Administrer…: use, rename or delete saved selections."""

from __future__ import annotations

from tkinter import messagebox, simpledialog, ttk
from typing import TYPE_CHECKING

from ... import selections
from ..widgets import scrolled_tree, show_errors
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow


class SelectionsDialog(Dialog):
    def __init__(self, app: MainWindow):
        super().__init__(app, "Lagrede utvalg", resizable=True)
        self.app = app
        frame, self.tree = scrolled_tree(self.body, [("name", "Navn", 180), ("what", "Kriterier", 420)], height=10)
        frame.pack(fill="both", expand=True)
        row = ttk.Frame(self.body)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Bruk", bootstyle="primary", command=self.use).pack(side="left")
        ttk.Button(row, text="Gi nytt navn…", command=self.rename).pack(side="left", padx=6)
        ttk.Button(row, text="Slett…", style="Danger.TButton", command=self.delete).pack(side="left")
        self.tree.bind("<Double-1>", lambda _e: self.use())
        self.add_button("Lukk", self.close)
        self.refresh()

    def refresh(self) -> None:
        self.saved = {str(s.id): s for s in selections.list_saved(self.app.conn)}
        self.tree.delete(*self.tree.get_children())
        for iid, s in self.saved.items():
            self.tree.insert("", "end", iid=iid, values=(s.name, " · ".join(s.selection.describe(self.app.lk))))

    def _selected(self):
        sel = self.tree.selection()
        return self.saved.get(sel[0]) if sel else None

    def use(self) -> None:
        s = self._selected()
        if s is not None:
            self.app.load_selection(s.selection, s.name)
            self.destroy()

    def rename(self) -> None:
        s = self._selected()
        if s is None:
            return
        name = simpledialog.askstring("Gi nytt navn", "Nytt navn:", initialvalue=s.name, parent=self)
        if name:
            try:
                selections.rename(self.app.conn, s.id, name)
            except selections.SelectionError as exc:
                show_errors(self, [str(exc)], "Gi nytt navn")
            self.refresh()

    def delete(self) -> None:
        s = self._selected()
        if s is not None and messagebox.askyesno("Slett utvalg", f"Slette det lagrede utvalget «{s.name}»?",
                                                 parent=self):
            selections.delete(self.app.conn, s.id)
            self.refresh()
