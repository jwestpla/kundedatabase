"""Lagrede ruter: open or delete a saved route."""

from __future__ import annotations

from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from ... import routes, validation
from ..widgets import scrolled_tree
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow


class RoutesDialog(Dialog):
    def __init__(self, app: MainWindow, panel):
        super().__init__(app, "Lagrede ruter", resizable=True)
        self.app, self.panel = app, panel
        frame, self.tree = scrolled_tree(self.body, [("date", "Dato", 90), ("name", "Navn", 260), ("n", "Stopp", 60)],
                                         height=10, numeric=("n",))
        frame.pack(fill="both", expand=True)
        row = ttk.Frame(self.body)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Åpne", bootstyle="primary", command=self.open).pack(side="left")
        ttk.Button(row, text="Slett…", style="Danger.TButton", command=self.delete).pack(side="left", padx=6)
        self.tree.bind("<Double-1>", lambda _e: self.open())
        self.add_button("Lukk", self.close)
        self.refresh()

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for r in routes.list_routes(self.app.conn):
            self.tree.insert("", "end", iid=str(r.id), values=(validation.format_date(r.date), r.name, r.stops))

    def _selected(self) -> int | None:
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def open(self) -> None:
        rid = self._selected()
        if rid is None:
            return
        plan = routes.load_route(self.app.conn, rid, self.app.by_id)
        if plan is None:
            return
        saved_ids = {r[0] for r in self.app.conn.execute("SELECT customer_id FROM route_stops WHERE route_id = ?", (rid,))}
        missing = [c for cid, c in self.app.by_id.items() if cid in saved_ids and not c.has_coordinates]
        self.destroy()
        if not self.app._map_shown():
            self.app.toggle_map(True)
        self.app.map_panel.ensure_view()
        self.app.map_panel.show_route_tab()
        self.panel.load(plan, missing)

    def delete(self) -> None:
        rid = self._selected()
        if rid is not None and messagebox.askyesno("Slett rute", "Slette den lagrede ruten?", parent=self):
            routes.delete_route(self.app.conn, rid)
            self.refresh()
