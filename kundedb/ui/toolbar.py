"""The toolbar: Sorter på, quick search, record navigation, the Kart switch, Rediger and + Ny kunde."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from . import theme
from .widgets import PlaceholderEntry

SORT_KEYS: dict[str, str] = {"Firma": "company", "Fullt navn": "full_name", "Postnummer": "postcode"}
SEARCH_HINT = "Søk eller hopp til kunde…"


class Toolbar(tk.Frame):
    def __init__(self, master, actions: dict[str, Callable[[], None]], show_map: bool):
        super().__init__(master, background=theme.PANEL)
        self.sort_var = tk.StringVar(self, "Firma")
        self.search_var = tk.StringVar(self)
        self.map_var = tk.BooleanVar(self, show_map)

        self.sort_label = ttk.Label(self, text="Sorter på", style="Muted.TLabel")
        self.sort_label.pack(side="left")
        self.sort = ttk.Combobox(self, textvariable=self.sort_var, values=list(SORT_KEYS), state="readonly", width=10)
        self.sort.pack(side="left", padx=(6, 14))
        self.sort.bind("<<ComboboxSelected>>", lambda _e: actions["sort"]())
        self.search = PlaceholderEntry(self, SEARCH_HINT, self.search_var, width=26)
        self.search.pack(side="left")
        self.search.bind("<Return>", lambda _e: actions["search_enter"]())
        self.search.bind("<Escape>", lambda _e: self.search_var.set(""))
        self.search.bind("<Down>", lambda _e: actions["search_enter"]())

        nav = tk.Frame(self, background=theme.PANEL)
        nav.pack(side="left", padx=(14, 0))
        self.prev = ttk.Button(nav, text="◀ Forrige", command=actions["prev"])
        self.prev.pack(side="left")
        self.position = ttk.Label(nav, text="", style="Muted.TLabel", width=11, anchor="center")
        self.position.pack(side="left", padx=4)
        self.next = ttk.Button(nav, text="Neste ▶", command=actions["next"])
        self.next.pack(side="left")

        self.new = ttk.Button(self, text="+ Ny kunde (F10)", bootstyle="primary", command=actions["new"])
        self.new.pack(side="right")
        self.edit = ttk.Button(self, text="Rediger (F2)", command=actions["edit"])
        self.edit.pack(side="right", padx=(0, 8))
        self.map_switch = ttk.Checkbutton(self, text="Kart", variable=self.map_var, bootstyle="success-round-toggle",
                                          command=actions["toggle_map"])
        self.map_switch.pack(side="right", padx=(0, 16))

    def set_compact(self, compact: bool) -> None:
        """Shorter labels for narrow windows (a 1366 px laptop at 125 %)."""
        self.prev.configure(text="◀" if compact else "◀ Forrige")
        self.next.configure(text="▶" if compact else "Neste ▶")
        self.edit.configure(text="Rediger" if compact else "Rediger (F2)")
        self.new.configure(text="+ Ny kunde" if compact else "+ Ny kunde (F10)")
        self.search.configure(width=20 if compact else 26)
        self.sort_label.configure(text="Sorter" if compact else "Sorter på")

    def sort_key(self) -> str:
        return SORT_KEYS.get(self.sort_var.get(), "company")

    def show_position(self, index: int | None, count: int) -> None:
        self.position.configure(text=f"{index + 1} av {count}" if index is not None else f"– av {count}")
        self.prev.state(["!disabled"] if index is not None and index > 0 else ["disabled"])
        self.next.state(["!disabled"] if count and (index is None or index < count - 1) else ["disabled"])

    def focus_search(self) -> None:
        self.search.focus_set()
        self.search.select_range(0, "end")
