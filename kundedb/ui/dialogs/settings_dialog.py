"""Innstillinger → Kart: which free background map to use (the map in the window and the large map)."""

from __future__ import annotations

import sqlite3
import tkinter as tk
from tkinter import ttk

from ... import map_sources, repo
from ..widgets import GREY, EditDialog


class SettingsDialog(EditDialog):
    def __init__(self, master, conn: sqlite3.Connection):
        super().__init__(master, "Kart")
        self.conn = conn
        settings = repo.get_settings(conn)
        f = self.form
        self.source = tk.StringVar(value=map_sources.get(settings.get("map_source")).label)
        f.custom("map_source", "Bakgrunnskart",
                 ttk.Combobox(f, textvariable=self.source, values=[s.label for s in map_sources.SOURCES.values()],
                              state="readonly", width=30))
        ttk.Label(self.extra, foreground=GREY, wraplength=480, justify="left", text=(
            "Gjelder kartet i vinduet og det store kartet i nettleseren. Kartverkets kart er standard. Får programmet "
            "ikke hentet kartet, prøver det de andre i rekkefølge: Kartverket topo, Kartverket gråtone, "
            "OpenStreetMap. Alle er gratis og krever ingen nøkkel.")).pack(anchor="w")

    def save(self) -> bool | None:
        src = map_sources.by_label(self.source.get()) or map_sources.get(None)
        repo.save_settings(self.conn, {"map_source": src.key})
        return None
