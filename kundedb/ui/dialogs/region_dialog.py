"""Move ", <region>" from the end of Firma into the Region tag – shown as a preview first; nothing changes
until the user presses the button. Each change is written to the customers' history."""

from __future__ import annotations

from dataclasses import replace
from tkinter import messagebox, simpledialog, ttk
from typing import TYPE_CHECKING

from ... import db, lookups, region, repo
from ...models import ROLE_REGION
from ..widgets import scrolled_tree, show_errors
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow

ON, OFF = "☑", "☐"


class RegionDialog(Dialog):
    def __init__(self, app: MainWindow, auto: bool = False):
        super().__init__(app, "Flytt region fra Firma til tagg", resizable=True)
        self.app = app
        lk = app.lk
        cat = lk.category_by_role(ROLE_REGION)
        known = [v.name for v in lk.values_in(cat.id)] if cat else []
        self.candidates = region.candidates(app.customers, known)
        self.empty = not self.candidates
        if self.empty:
            return
        intro = ("Mange Firma-navn slutter med «, <region>», for eksempel «Hansen Gård, Østafjells». Programmet kan "
                 "flytte regionen til taggen Region og fjerne den fra Firma.\n\nSe over listen. Klikk på ☑/☐ for å "
                 "ta med eller ikke, og dobbeltklikk på regionen for å rette den. Ingenting endres før du trykker "
                 "«Flytt».")
        if auto:
            intro = "Nytt i versjon 0.2: Region som tagg.\n\n" + intro
        ttk.Label(self.body, text=intro, wraplength=760, justify="left").pack(anchor="w", pady=(0, 10))
        frame, self.tree = scrolled_tree(self.body, [("on", "", 34), ("before", "Firma nå", 260),
                                                     ("after", "Firma etter", 220), ("region", "Region", 160)],
                                         height=14)
        frame.pack(fill="both", expand=True)
        self.tree.column("on", stretch=False, anchor="center")
        for i, c in enumerate(self.candidates):
            self.tree.insert("", "end", iid=str(i), values=(ON if c.selected else OFF, c.company, c.new_company,
                                                            c.region))
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<Double-1>", self._edit_region)
        self.tree.bind("<space>", lambda _e: self._toggle(self.tree.focus()) or "break")
        row = ttk.Frame(self.body)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Velg alle", command=lambda: self._set_all(True)).pack(side="left")
        ttk.Button(row, text="Velg ingen", command=lambda: self._set_all(False)).pack(side="left", padx=6)
        self.count = ttk.Label(row, text="", style="Muted.TLabel")
        self.count.pack(side="right")
        ttk.Label(self.body, text="Forslag: regioner som brukes av minst to kunder er valgt. Du kan alltid gjøre "
                                  "dette senere fra Innstillinger → Flytt region fra Firma til tagg.",
                  style="Small.TLabel", wraplength=760, justify="left").pack(anchor="w", pady=(8, 0))
        self.apply_button = self.add_button("Flytt", self.apply, primary=True)
        self.add_button("Ikke nå" if auto else "Avbryt", self.close)
        self.geometry("820x560")
        self._update_count()

    def _click(self, event) -> str | None:
        if self.tree.identify_region(event.x, event.y) == "cell" and self.tree.identify_column(event.x) == "#1":
            self._toggle(self.tree.identify_row(event.y))
            return "break"
        return None

    def _toggle(self, iid: str) -> None:
        if not iid:
            return
        c = self.candidates[int(iid)]
        c.selected = not c.selected
        self.tree.set(iid, "on", ON if c.selected else OFF)
        self._update_count()

    def _set_all(self, on: bool) -> None:
        for i, c in enumerate(self.candidates):
            c.selected = on
            self.tree.set(str(i), "on", ON if on else OFF)
        self._update_count()

    def _edit_region(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        if not iid or self.tree.identify_column(event.x) == "#1":
            return
        c = self.candidates[int(iid)]
        name = simpledialog.askstring("Region", f"Region for «{c.new_company}»:", initialvalue=c.region, parent=self)
        name = " ".join((name or "").split())
        if name:
            c.region = name
            self.tree.set(iid, "region", name)

    def _update_count(self) -> None:
        n = sum(c.selected for c in self.candidates)
        self.count.configure(text=f"{n} av {len(self.candidates)} valgt")
        self.apply_button.configure(text=f"Flytt ({n})")
        self.apply_button.state(["!disabled"] if n else ["disabled"])

    def apply(self) -> None:
        chosen = [c for c in self.candidates if c.selected]
        if not chosen:
            return
        regions = sorted({c.region for c in chosen}, key=str.casefold)
        if not messagebox.askyesno("Flytt region", f"Endre Firma for {len(chosen)} kunde(r) og gi dem taggen Region "
                                   f"({', '.join(regions)})?\n\nEndringene står i kundenes historikk.", parent=self):
            return
        conn = self.app.conn
        user = self.app.user_name()
        try:
            with db.transaction(conn):
                cat = lookups.ensure_role_category(conn, ROLE_REGION, "Region")
                for cand in chosen:
                    c = repo.get_customer(conn, cand.customer_id)
                    if c is None or c.company != cand.company:
                        continue  # changed meanwhile
                    vid, _new = lookups.get_or_add_value(conn, cat, cand.region)
                    repo.save_customer(conn, replace(c, company=cand.new_company, tag_ids=c.tag_ids | {vid}), user=user)
        except Exception as exc:  # noqa: BLE001 - rolled back
            show_errors(self, [f"Ingenting ble endret:\n{exc}"], "Flytt region")
            return
        self.app.set_status(f"Region flyttet til tagg for {len(chosen)} kunde(r).")
        self.result = len(chosen)
        self.destroy()
