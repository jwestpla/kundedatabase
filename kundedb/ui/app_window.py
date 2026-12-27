"""Main window (design D): toolbar, "Utvalg av kunder", and three columns – status list + customer list,
the customer card, and the map.

All customers are held in memory (a register of a few thousand is small); the selection, Kontroll filter and
quick search are applied in Python. After any write, call data_changed(). The ticked customers are a set of
ids that survives filtering. The open customer is `current`.

Threads: the cyclic garbage collector is switched off and run from the main thread every few seconds, so Tk
objects are never freed from the map's or the geocoder's worker threads (Tk is not thread-safe).
"""

from __future__ import annotations

import gc
import getpass
import logging
import re
import sqlite3
import sys
import webbrowser
from collections import Counter
from datetime import date
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
import tkinter as tk

import ttkbootstrap as tb

from .. import (
    __version__, backup, checks, config, contacts, lookups, mailing, map_export, pdf_card, repo, selections, validation,
)
from ..config import Paths
from ..filters import NO_STATUS, FilterSpec, Selection, search_matches
from ..geocode import google_maps_url
from ..models import Customer
from . import theme
from .customer_card import CustomerCard
from .customer_list import CustomerList
from .map_panel import MapPanel
from .selection_box import SelectionBox
from .status_nav import StatusNav
from .toolbar import Toolbar
from .widgets import bind_wheel, copy_text, focus_path, focus_widget, open_path, show_errors

SEARCH_DEBOUNCE_MS = 200
GC_INTERVAL_MS = 5000
LEFT_WIDTH = 270
MAP_WIDTH, MAP_WIDTH_SMALL = 400, 320
_NUMBER = re.compile(r"(\d+)")
_TEXT_INPUTS = ("Entry", "TEntry", "Text", "TCombobox", "Spinbox", "TSpinbox")


def _sort_key(text: str) -> tuple:
    """Natural, case-insensitive order (2 before 10); empty values last."""
    text = (text or "").strip().casefold()
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in _NUMBER.split(text) if p)
    return (not text, parts)


class MainWindow(tb.App):
    def __init__(self, conn: sqlite3.Connection, paths: Paths, startup_tasks: bool = True, selftest: bool = False):
        super().__init__(title=f"Kundedatabase – versjon {__version__}", theme="bootstrap-light")
        theme.setup(self)
        self.configure(background=theme.BG)
        self.conn = conn
        self.paths = paths
        self.lk = lookups.load(conn)
        self.customers: list[Customer] = []
        self.by_id: dict[int, Customer] = {}
        self.visible: list[Customer] = []
        self.checked: set[int] = set()
        self.current: int | None = None
        self.selection = Selection()
        self.kontroll: str | None = None
        self.check_results: dict[str, set[int]] = {}
        self.only_checked = tk.BooleanVar(self, False)
        self.geocoding = False
        self.kontroll_dialog = None
        self.filter_dialog = None
        self._search_job: str | None = None
        self.settings = repo.get_settings(conn)
        self.selftest = selftest
        self.errors: list[str] = []  # selftest: errors in callbacks are collected instead of shown

        width = min(1440, self.winfo_screenwidth() - 40)
        height = min(880, self.winfo_screenheight() - 90)  # leave room for the Windows taskbar
        self.geometry(f"{width}x{height}+20+10")
        self.minsize(min(960, width), min(560, height))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        self._build_menu()
        bar = theme.panel(self, padding=(theme.PAD + 4, 10))
        bar.grid(row=0, column=0, sticky="ew", padx=theme.GAP, pady=(theme.GAP, 0))
        self.toolbar = Toolbar(bar, {"sort": self.apply_view, "search_enter": self.open_first_hit,
                                      "prev": lambda: self.step(-1), "next": lambda: self.step(1),
                                      "new": self.new_customer, "edit": self.edit_current,
                                     "toggle_map": self.toggle_map}, self.settings.get("show_map", "1") == "1")
        self.toolbar.pack(fill="x")
        box = theme.panel(self, padding=(theme.PAD + 4, 8))
        box.grid(row=1, column=0, sticky="ew", padx=theme.GAP, pady=(theme.GAP, 0))
        self.selection_box = SelectionBox(box, on_change=self._quick_changed, on_more=self.open_filter_builder,
                                          on_save=self.save_selection, on_clear_kontroll=lambda: self.set_kontroll(None),
                                          on_clear_all=self.clear_selection, on_check_hits=self.check_visible)
        self.selection_box.pack(fill="x")
        self._build_main()
        self.status_line = ttk.Label(self, text="", style="Muted.TLabel", background=theme.BG, padding=(theme.GAP + 4, 3))
        self.status_line.grid(row=3, column=0, sticky="ew")

        self.toolbar.search_var.trace_add("write", lambda *_: self._search_soon())
        self._bind_keys()
        bind_wheel(self)
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        if sys.platform == "darwin":
            self.createcommand("::tk::mac::Quit", self.quit_app)  # Cmd+Q: ask about unsaved changes, close properly
        self.bind("<Configure>", self._on_resize, add="+")
        gc.disable()
        self.after(GC_INTERVAL_MS, self._collect_garbage)

        self.selection_box.build(self.lk, [])
        self.data_changed()
        if self.customers:
            self.open_customer(self.visible[0].id if self.visible else self.customers[0].id, check=False)
        else:
            self.set_status("Databasen er tom. Bruk Fil → Importer… eller «+ Ny kunde».")
        self._apply_map_visibility()
        if startup_tasks:
            self.after(300, self._startup_tasks)

    # --- Layout -------------------------------------------------------------------

    def _build_menu(self) -> None:
        mod = "Cmd" if sys.platform == "darwin" else "Ctrl"
        menubar = tk.Menu(self)

        m = tk.Menu(menubar, tearoff=False)
        m.add_command(label="Importer fra Excel…", command=self.import_excel)
        m.add_command(label="Eksporter til Excel…", command=self.export)
        m.add_separator()
        m.add_command(label="Ta backup nå", command=self.backup_now)
        m.add_command(label="Gjenopprett fra backup…", command=self.restore_backup)
        m.add_separator()
        m.add_command(label="Åpne datamappen", command=lambda: open_path(self.paths.data_dir))
        m.add_separator()
        m.add_command(label="Avslutt", command=self.quit_app)
        menubar.add_cascade(label="Fil", menu=m)

        m = tk.Menu(menubar, tearoff=False)
        m.add_command(label="Ny kunde", accelerator="F10", command=self.new_customer)
        m.add_command(label="Rediger", accelerator="F2", command=self.edit_current)
        m.add_command(label="Lagre", accelerator=f"{mod}+S", command=self.save_card)
        m.add_command(label="Slett kunde…", command=self.delete_current)
        m.add_separator()
        m.add_command(label="Kundekort (PDF)…", command=lambda: self.pdf_cards([self.current_customer()]))
        m.add_command(label="Vis i Google Maps", command=lambda: self.open_maps(self.current_customer()))
        m.add_command(label="Hent koordinater for kunden", command=lambda: self.geocode_customer(self.current_customer()))
        m.add_separator()
        m.add_command(label="Eksporter kundens data (GDPR)…", command=self.gdpr_export)
        m.add_command(label="Slett alt om kunden (GDPR)…", command=self.gdpr_delete)
        menubar.add_cascade(label="Kunde", menu=m)

        m = tk.Menu(menubar, tearoff=False)
        m.add_command(label="Lagre utvalg…", command=self.save_selection)
        self.saved_menu = tk.Menu(m, tearoff=False, postcommand=self._fill_saved_menu)
        m.add_cascade(label="Lagrede utvalg", menu=self.saved_menu)
        m.add_command(label="Flere kriterier…", command=self.open_filter_builder)
        m.add_command(label="Nullstill utvalget", command=self.clear_selection)
        m.add_separator()
        m.add_command(label="Kontroll…", command=self.open_kontroll)
        m.add_separator()
        m.add_command(label="Kryss av alle i utvalget", command=self.check_visible)
        m.add_command(label="Fjern alle avkryssinger", command=self.uncheck_all)
        m.add_command(label="Inverter avkrysning i utvalget", command=self.invert_visible)
        m.add_checkbutton(label="Vis bare avkryssede", variable=self.only_checked, command=self.apply_view)
        m.add_separator()
        m.add_command(label="Kopier e-post (avkryssede)", command=self.copy_emails)
        m.add_command(label="Kopier mobilnr. (avkryssede)", command=self.copy_phones)
        m.add_command(label="Kundekort (PDF) for avkryssede…", command=lambda: self.pdf_cards(self.checked_customers()))
        m.add_command(label="Eksporter avkryssede til Excel…", command=lambda: self.export("checked"))
        m.add_command(label="Slett avkryssede…", command=self.delete_checked)
        menubar.add_cascade(label="Utvalg", menu=m)

        m = tk.Menu(menubar, tearoff=False)
        self.map_menu_var = tk.BooleanVar(self, self.settings.get("show_map", "1") == "1")
        m.add_checkbutton(label="Vis kart", variable=self.map_menu_var,
                          command=lambda: self.toggle_map(self.map_menu_var.get()))
        m.add_separator()
        m.add_command(label="Hent manglende koordinater…", command=self.geocode_missing)
        m.add_command(label="Prøv igjen for «ikke funnet»…", command=self.geocode_failed)
        m.add_command(label="Hent på nytt for avkryssede…", command=self.geocode_checked)
        m.add_separator()
        m.add_command(label="Åpne stort kart", command=self.show_big_map)
        m.add_command(label="Eksporter KML…", command=self.export_kml)
        m.add_command(label="Planlegg rute (avkryssede)…", command=self.plan_route)
        menubar.add_cascade(label="Kart", menu=m)

        m = tk.Menu(menubar, tearoff=False)
        m.add_command(label="Statuser og farger…", command=self.edit_statuses)
        m.add_command(label="Tagger…", command=self.edit_tags)
        m.add_command(label="Brukernavn…", command=self.ask_user_name)
        m.add_separator()
        m.add_command(label="Flytt region fra Firma til tagg…", command=lambda: self.region_move(auto=False))
        m.add_command(label="Kart…", command=self.open_settings)
        m.add_command(label="Ruteplanlegging…", command=self.route_settings)
        menubar.add_cascade(label="Innstillinger", menu=m)

        m = tk.Menu(menubar, tearoff=False)
        m.add_command(label="Hurtigtaster", command=self._show_keys)
        m.add_command(label="Om Kundedatabase", command=self._show_about)
        menubar.add_cascade(label="Hjelp", menu=m)
        self.configure(menu=menubar)

    def _build_main(self) -> None:
        main = tk.Frame(self, background=theme.BG)
        main.grid(row=2, column=0, sticky="nsew", padx=theme.GAP, pady=theme.GAP)
        main.rowconfigure(0, weight=1)
        main.columnconfigure(0, minsize=LEFT_WIDTH, weight=0)
        main.columnconfigure(1, weight=1)
        self.main = main

        left = theme.panel(main, padding=0)
        left.grid(row=0, column=0, sticky="nsew")
        left.grid_propagate(False)
        left.configure(width=LEFT_WIDTH)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(3, weight=1)
        self.status_nav = StatusNav(left, on_select=self.set_status_filter, on_kontroll=self.open_kontroll)
        self.status_nav.grid(row=0, column=0, sticky="ew", padx=6, pady=(8, 6))
        tk.Frame(left, background=theme.BORDER, height=1).grid(row=1, column=0, sticky="ew")
        head = tk.Frame(left, background=theme.PANEL, padx=10, pady=6)
        head.grid(row=2, column=0, sticky="ew")
        self.all_var = tk.BooleanVar(self, False)
        self.all_check = ttk.Checkbutton(head, variable=self.all_var, command=self._tick_all_clicked, takefocus=False)
        self.all_check.pack(side="left")
        self.counts = ttk.Label(head, text="", style="Muted.TLabel")
        self.counts.pack(side="left", padx=(2, 0))
        self.list = CustomerList(left, on_open=self.open_customer, on_toggle=self.toggle_check,
                                 on_edit=self.edit_current)
        self.list.grid(row=3, column=0, sticky="nsew")
        tk.Frame(left, background=theme.BORDER, height=1).grid(row=4, column=0, sticky="ew")
        buttons = tk.Frame(left, background=theme.PANEL, padx=10, pady=10)
        buttons.grid(row=5, column=0, sticky="ew")
        buttons.columnconfigure((0, 1), weight=1, uniform="lb")
        ttk.Button(buttons, text="Kopier e-post", command=self.copy_emails).grid(row=0, column=0, sticky="ew",
                                                                                padx=(0, 3))
        ttk.Button(buttons, text="Kopier mobilnr.", command=self.copy_phones).grid(row=0, column=1, sticky="ew",
                                                                                  padx=(3, 0))
        ttk.Button(buttons, text="Eksporter avkryssede til Excel", command=lambda: self.export("checked")).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.route_button = ttk.Button(buttons, text="Planlegg rute", style="primary.Outline.TButton",
                                       command=self.plan_route)
        self.route_button.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        card_panel = theme.panel(main, padding=0)
        card_panel.grid(row=0, column=1, sticky="nsew", padx=(theme.GAP, 0))
        card_panel.rowconfigure(0, weight=1)
        card_panel.columnconfigure(0, weight=1)
        self.card = CustomerCard(card_panel, self)
        self.card.grid(row=0, column=0, sticky="nsew")

        self.map_frame = theme.panel(main, padding=0)
        self.map_frame.rowconfigure(0, weight=1)
        self.map_frame.columnconfigure(0, weight=1)
        self.map_panel = MapPanel(self.map_frame, self)
        self.map_panel.grid(row=0, column=0, sticky="nsew")

    def _map_shown(self) -> bool:
        return bool(self.toolbar.map_var.get())

    def _apply_map_visibility(self) -> None:
        if self._map_shown():
            self.map_frame.grid(row=0, column=2, sticky="nsew", padx=(theme.GAP, 0))
            self.map_panel.ensure_view()
            self._update_map()
        else:
            self.map_frame.grid_remove()
            self.main.columnconfigure(2, minsize=0)
        self._layout()

    def _on_resize(self, event) -> None:
        if event.widget is self:
            self._layout()

    def _layout(self) -> None:
        width = max(self.winfo_width(), 800)
        height = max(self.winfo_height(), 400)
        narrow = width < 1250
        self.toolbar.set_compact(narrow)
        self.selection_box.set_compact(narrow)
        if width != getattr(self, "_fitted_width", None):  # only when the window width changes
            self._fitted_width = width
            self.selection_box.fit(width - 2 * theme.GAP - 2 * (theme.PAD + 4))
        if self.status_nav.compact != (height < 700):
            self.status_nav.set_compact(height < 700)
            self.apply_view()
        map_w = 0
        if self._map_shown():
            map_w = MAP_WIDTH if width >= 1300 else MAP_WIDTH_SMALL
            self.main.columnconfigure(2, minsize=map_w)
            self.map_frame.configure(width=map_w)
            self.map_frame.grid_propagate(False)
        card_w = width - LEFT_WIDTH - map_w - 4 * theme.GAP
        if not self._map_shown() and card_w >= 900:
            layout = "wide"
        elif card_w >= 560:
            layout = "map"
        else:
            layout = "narrow"
        self.card.arrange(layout)

    def toggle_map(self, value: bool | None = None) -> None:
        if value is not None:
            self.toolbar.map_var.set(value)
        shown = self._map_shown()
        self.map_menu_var.set(shown)
        repo.save_settings(self.conn, {"show_map": "1" if shown else "0"})
        self._apply_map_visibility()

    # --- Keys ---------------------------------------------------------------------

    def _bind_keys(self) -> None:
        mods = ("Command", "Control") if sys.platform == "darwin" else ("Control",)
        for mod in mods:
            self.bind(f"<{mod}-f>", lambda _e: self.toolbar.focus_search() or "break")
            self.bind(f"<{mod}-s>", lambda _e: self.save_card() or "break")
            self.bind(f"<{mod}-n>", lambda _e: self.new_customer() or "break")
        self.bind("<F2>", lambda _e: self.edit_current() or "break")
        self.bind("<F10>", lambda _e: self.new_customer() or "break")
        self.bind("<Escape>", self._escape)
        self.bind("<Prior>", lambda e: self._page(e, -1))
        self.bind("<Next>", lambda e: self._page(e, 1))
        self.bind("<space>", self._space)

    def _focus_class(self) -> str:
        if ".popdown" in focus_path(self):
            return "TCombobox"  # an open combobox list: keys belong to it
        w = focus_widget(self)
        return w.winfo_class() if w is not None else ""

    def _escape(self, _e=None):
        if self.card.editing:
            self.cancel_card()
            return "break"
        return None

    def _page(self, _e, delta: int):
        if self._focus_class() in ("Text", "Treeview", "Listbox"):
            return None
        self.step(delta)
        return "break"

    def _space(self, _e=None):
        if self._focus_class() in (*_TEXT_INPUTS, "TButton", "TCheckbutton", "Treeview", "TRadiobutton"):
            return None
        if self.current is not None:
            self.toggle_check(self.current)
        return "break"

    # --- Data and view ------------------------------------------------------------

    def reload_lookups(self) -> None:
        self.lk = lookups.load(self.conn)

    def data_changed(self, select: int | None = None) -> None:
        """Reload everything from the database and redraw."""
        self.reload_lookups()
        self.customers = repo.list_customers(self.conn)
        self.by_id = {c.id: c for c in self.customers}  # type: ignore[misc]
        self.checked.intersection_update(self.by_id)
        self.check_results = checks.run(self.customers, self.lk)
        if select is not None:
            self.current = select
        if self.current not in self.by_id and not (self.card.editing and self.card.is_new):
            self.current = None
        self.selection_box.build(self.lk, self._kommune_options())
        self.apply_view()
        if not self.card.editing:
            self._show_card()
        if self.kontroll_dialog is not None and self.kontroll_dialog.winfo_exists():
            self.kontroll_dialog.refresh()
        self.map_panel.route_panel.customers_changed(self.by_id)

    def _kommune_options(self) -> list[tuple[str, int]]:
        """The municipalities the customers are in, for the Kommune quick criterion."""
        from .. import kommuner

        found = {k.nr: k for c in self.customers if (k := kommuner.lookup(c.kommunenr))}
        return sorted(((k.label, int(k.nr)) for k in found.values()), key=lambda x: x[0].casefold())

    def _show_card(self) -> None:
        c = self.by_id.get(self.current) if self.current is not None else None
        self.card.show(c, repo.last_change(self.conn, c.id) if c else None)  # type: ignore[arg-type]

    def compute_visible(self) -> list[Customer]:
        self.selection.quick = self.selection_box.criteria(self.lk)
        query = self.toolbar.search_var.get()
        issue_ids = self.check_results.get(self.kontroll) if self.kontroll else None
        only_checked = self.only_checked.get()
        out = [c for c in self.customers
               if self.selection.matches(c, self.lk)
               and (issue_ids is None or c.id in issue_ids)
               and (not only_checked or c.id in self.checked)
               and search_matches(c, query, self.lk)]
        key = self.toolbar.sort_key()
        return sorted(out, key=lambda c: (_sort_key(getattr(c, key) or ""), _sort_key(c.title), c.id))

    def apply_view(self) -> None:
        self.visible = self.compute_visible()
        self.list.show(self.visible, self.checked, self.current, self.lk)
        counts = Counter(c.status_id for c in self.customers)
        issues = len(checks.customers_with_issues(self.check_results))
        self.status_nav.show(self.lk, counts, len(self.customers), self.selection.status, issues)
        any_filter = (not self.selection.is_empty(self.lk) or self.kontroll is not None
                      or bool(self.toolbar.search_var.get().strip()) or self.only_checked.get())
        kontroll_label = checks.CHECK_BY_KEY[self.kontroll].label if self.kontroll else None
        self.selection_box.show_state(len(self.visible), len(self.customers),
                                      len(self.selection.advanced.active(self.lk)), kontroll_label, any_filter)
        self._update_counts()
        self._update_position()
        self._update_map()

    def _update_counts(self) -> None:
        n_checked = len(self.checked)
        self.route_button.configure(text=f"Planlegg rute ({n_checked} avkryssede)" if n_checked else "Planlegg rute")
        self.counts.configure(text=f"{len(self.visible)} i utvalg · {n_checked} avkrysset")
        visible_ids = {c.id for c in self.visible}
        ticked = len(visible_ids & self.checked)
        if visible_ids and ticked == len(visible_ids):
            self.all_var.set(True)
            self.all_check.state(["!alternate"])
        elif ticked:
            self.all_var.set(False)
            self.all_check.state(["alternate"])
        else:
            self.all_var.set(False)
            self.all_check.state(["!alternate"])

    def _update_position(self) -> None:
        self.toolbar.show_position(self.list.index_of(self.current), len(self.visible))

    def _update_map(self) -> None:
        if self._map_shown():
            self.map_panel.show(self.visible, self.checked, self.current)

    def _search_soon(self) -> None:
        if self._search_job:
            self.after_cancel(self._search_job)
        self._search_job = self.after(SEARCH_DEBOUNCE_MS, self._run_search)

    def _run_search(self) -> None:
        self._search_job = None
        self.apply_view()

    def open_first_hit(self) -> None:
        if self._search_job:
            self.after_cancel(self._search_job)
            self._run_search()
        if self.visible:
            self.open_customer(self.visible[0].id)  # type: ignore[arg-type]
            self.list.canvas.focus_set()

    def set_status(self, message: str) -> None:
        self.status_line.configure(text=message)

    def user_name(self) -> str:
        return self.settings.get("user_name", "") or getpass.getuser()

    # --- Opening customers and the edit model -------------------------------------

    def current_customer(self) -> Customer | None:
        return self.by_id.get(self.current) if self.current is not None else None

    def confirm_leave(self) -> bool:
        """Before leaving the open customer: ask about unsaved changes. False = stay."""
        if not self.card.editing:
            return True
        if not self.card.is_dirty():
            if self.card.is_new:
                self.card_cancelled_new(quiet=True)
            else:
                self.card.cancel()
            return True
        answer = messagebox.askyesnocancel(
            "Ulagrede endringer", f"Du har endret «{self.card.collected().title}». Lagre endringene?", parent=self)
        if answer is None:
            return False
        if answer:
            return self.card.save()
        if self.card.is_new:
            self.card_cancelled_new(quiet=True)
        else:
            self.card.cancel()
        return True

    def open_customer(self, customer_id: int, check: bool = True) -> None:
        if customer_id == self.current and not self.card.is_new:
            self.list.set_current(customer_id)
            return
        if check and not self.confirm_leave():
            return
        self.current = customer_id
        self._show_card()
        self.list.set_current(customer_id)
        self.map_panel.route_panel.stops.redraw()
        self._update_position()
        self._update_map()
        if self._map_shown():
            self.map_panel.focus_customer(self.current_customer())

    def step(self, delta: int) -> None:
        if self.visible:
            self.list.step(delta)

    def edit_current(self) -> None:
        if self.card.customer is not None and not self.card.editing:
            self.card.start_edit()

    def save_card(self) -> None:
        if self.card.editing:
            self.card.save()

    def cancel_card(self) -> None:
        if self.card.editing and self.card.is_dirty() and not messagebox.askyesno(
                "Avbryt redigering", "Forkaste endringene?", parent=self):
            return
        self.card.cancel()

    def new_customer(self) -> None:
        if not self.confirm_leave():
            return
        self.card.start_new()
        self.list.set_current(None, see=False)
        self._update_position()

    def card_saved(self, c: Customer, was_new: bool) -> None:
        query = self.toolbar.search_var.get()
        if query and not search_matches(c, query, self.lk):
            self.toolbar.search_var.set("")  # make sure the customer is visible
        self.data_changed(select=c.id)
        self.list.set_current(c.id)
        self._update_position()
        n = len(validation.warnings(c))
        self.set_status(f"{'Lagt til' if was_new else 'Lagret'} {c.display_name}." +
                        (f" {n} advarsel(er) – se kortet." if n else ""))
        if c.id not in {v.id for v in self.visible}:
            self.set_status(f"Lagret {c.display_name}. Kunden er ikke med i utvalget som vises nå.")

    def card_cancelled_new(self, quiet: bool = False) -> None:
        self.card.editing = False
        self.card.is_new = False
        if self.current is None and self.visible:
            self.current = self.visible[0].id
        self._show_card()
        self.list.set_current(self.current)
        self._update_position()
        if not quiet:
            self.set_status("Ny kunde ble ikke lagret.")

    def edit_mode_changed(self, editing: bool) -> None:
        self.toolbar.edit.state(["disabled"] if editing or self.card.customer is None else ["!disabled"])

    # --- Ticking ------------------------------------------------------------------

    def toggle_check(self, customer_id: int) -> None:
        self.checked.symmetric_difference_update({customer_id})
        self._after_check_change()

    def _after_check_change(self) -> None:
        if self.only_checked.get():
            self.apply_view()
            return
        self.list.redraw()
        self._update_counts()
        self._update_map()

    def _tick_all_clicked(self) -> None:
        ids = {c.id for c in self.visible}
        if ids and ids <= self.checked:
            self.checked.difference_update(ids)
        else:
            self.checked.update(ids)  # type: ignore[arg-type]
        self._after_check_change()

    def check_visible(self) -> None:
        self.checked.update(c.id for c in self.visible)  # type: ignore[misc]
        self._after_check_change()

    def uncheck_all(self) -> None:
        self.checked.clear()
        self._after_check_change()

    def invert_visible(self) -> None:
        self.checked.symmetric_difference_update(c.id for c in self.visible)  # type: ignore[misc]
        self._after_check_change()

    def checked_customers(self) -> list[Customer]:
        order = {c.id: i for i, c in enumerate(self.visible)}
        return sorted((c for c in self.customers if c.id in self.checked),
                      key=lambda c: (order.get(c.id, len(order)), _sort_key(c.title)))

    # --- Selection ----------------------------------------------------------------

    def set_status_filter(self, key: int | str | None) -> None:
        self.selection.status = key
        self.apply_view()

    def set_kontroll(self, key: str | None) -> None:
        self.kontroll = key
        self.apply_view()
        if key and self.visible and self.current not in {c.id for c in self.visible}:
            self.open_customer(self.visible[0].id)  # type: ignore[arg-type]

    def _quick_changed(self) -> None:
        self.apply_view()

    def clear_selection(self) -> None:
        self.selection = Selection()
        self.selection_box.set_criteria([], self.lk)
        self.kontroll = None
        self.only_checked.set(False)
        self.toolbar.search_var.set("")
        if self.filter_dialog is not None and self.filter_dialog.winfo_exists():
            self.filter_dialog.load(self.selection.advanced)
        self.apply_view()

    def current_selection(self) -> Selection:
        return Selection(self.selection.status, self.selection_box.criteria(self.lk),
                         FilterSpec(list(self.selection.advanced.criteria), self.selection.advanced.combine))

    def open_filter_builder(self) -> None:
        from .dialogs.filter_builder import FilterBuilder

        if self.filter_dialog is not None and self.filter_dialog.winfo_exists():
            self.filter_dialog.lift()
            return
        self.filter_dialog = FilterBuilder(self)

    def advanced_changed(self, spec: FilterSpec) -> None:
        self.selection.advanced = spec
        self.apply_view()

    def save_selection(self) -> None:
        sel = self.current_selection()
        if sel.is_empty(self.lk):
            messagebox.showinfo("Lagre utvalg", "Velg en status eller fyll ut minst ett kriterium først.", parent=self)
            return
        name = simpledialog.askstring("Lagre utvalg", "Navn på utvalget:\n\n" + "\n".join(
            f"• {line}" for line in sel.describe(self.lk)), parent=self)
        name = " ".join((name or "").split())
        if not name:
            return
        existing = selections.find(self.conn, name)
        if existing and not messagebox.askyesno("Lagre utvalg", f"Det finnes allerede et utvalg som heter "
                                                f"«{existing.name}». Erstatte det?", parent=self):
            return
        try:
            selections.save(self.conn, name, sel, replace=True)
        except selections.SelectionError as exc:
            show_errors(self, [str(exc)], "Lagre utvalg")
            return
        self.set_status(f"Utvalget «{name}» er lagret (menyen Utvalg → Lagrede utvalg).")

    def _fill_saved_menu(self) -> None:
        menu = self.saved_menu
        menu.delete(0, "end")
        saved = selections.list_saved(self.conn)
        for s in saved:
            menu.add_command(label=s.name, command=lambda s=s: self.load_selection(s.selection, s.name))
        if not saved:
            menu.add_command(label="(ingen lagrede utvalg)", state="disabled")
        menu.add_separator()
        menu.add_command(label="Administrer…", command=self.manage_selections)

    def load_selection(self, sel: Selection, name: str = "") -> None:
        rest = self.selection_box.set_criteria(sel.quick, self.lk)
        status = sel.status if sel.status in (None, NO_STATUS) or sel.status in self.lk.status_by_id else None
        criteria = [*rest, *sel.advanced.criteria]
        combine = sel.advanced.combine
        if rest and sel.advanced.criteria and combine != "OG":
            criteria = list(sel.advanced.criteria)  # quick criteria never mix with ELLER; keep it simple
        self.selection = Selection(status, [], FilterSpec(criteria, combine))
        self.kontroll = None
        if self.filter_dialog is not None and self.filter_dialog.winfo_exists():
            self.filter_dialog.load(self.selection.advanced)
        self.apply_view()
        if name:
            self.set_status(f"Utvalg: {name} – {len(self.visible)} treff.")

    def manage_selections(self) -> None:
        from .dialogs.selections_dialog import SelectionsDialog

        SelectionsDialog(self)

    def open_kontroll(self) -> None:
        from .dialogs.kontroll_dialog import KontrollDialog

        if self.kontroll_dialog is not None and self.kontroll_dialog.winfo_exists():
            self.kontroll_dialog.lift()
            self.kontroll_dialog.refresh()
            return
        self.kontroll_dialog = KontrollDialog(self)

    # --- Mailing ------------------------------------------------------------------

    def copy_emails(self) -> None:
        customers = self.checked_customers()
        if not customers:
            messagebox.showinfo("Kopier e-post", "Ingen kunder er avkrysset. Kryss av kundene i listen først.",
                                parent=self)
            return
        result = mailing.email_list(customers)
        if result.addresses:
            copy_text(self, result.text)
        self.set_status(result.summary())
        text = result.summary().replace("; ", ".\n")
        if result.addresses:
            text += "\n\nLim inn i Bcc-feltet i e-postprogrammet."
        if result.no_consent:
            names = "\n".join(f"• {c.display_name}" for c in result.no_consent[:10])
            more = f"\n… og {len(result.no_consent) - 10} til" if len(result.no_consent) > 10 else ""
            text += f"\n\nUten samtykke:\n{names}{more}"
        (messagebox.showinfo if result.addresses else messagebox.showwarning)("Kopier e-post", text, parent=self)

    def copy_phones(self) -> None:
        customers = self.checked_customers()
        if not customers:
            messagebox.showinfo("Kopier mobilnr.", "Ingen kunder er avkrysset. Kryss av kundene i listen først.",
                                parent=self)
            return
        text, missing = mailing.phone_list(customers)
        if text:
            copy_text(self, text)
        n = len(text.splitlines()) if text else 0
        self.set_status(f"{n} mobilnr. kopiert (ett per linje)." + (f" {missing} uten mobilnr." if missing else ""))

    # --- Customers ----------------------------------------------------------------

    def delete_current(self) -> None:
        c = self.current_customer()
        if c is None or self.card.is_new:
            return
        if not messagebox.askyesno(
                "Slett kunde", f"Slette «{c.display_name}»?\n\nTagger og kontaktlogg slettes også. Endringshistorikken "
                "beholdes, med en linje om at kunden er slettet.\n\nDette kan ikke angres (men finnes i backupene).",
                icon="warning", parent=self):
            return
        self._delete([c], erase=False)

    def delete_checked(self) -> None:
        customers = self.checked_customers()
        if not customers:
            messagebox.showinfo("Slett avkryssede", "Ingen kunder er avkrysset.", parent=self)
            return
        names = "\n".join(f"• {c.display_name}" for c in customers[:10])
        more = f"\n… og {len(customers) - 10} til" if len(customers) > 10 else ""
        if not messagebox.askyesno("Slett avkryssede kunder",
                                   f"Slette {len(customers)} kunde(r)?\n\n{names}{more}\n\nDette kan ikke angres.",
                                   icon="warning", parent=self):
            return
        self._delete(customers, erase=False)

    def _delete(self, customers: list[Customer], erase: bool) -> None:
        ids = [c.id for c in customers]
        index = self.list.index_of(self.current)
        self.card.editing = False
        repo.delete_customers(self.conn, ids, user=self.user_name(), erase_history=erase)  # type: ignore[arg-type]
        remaining = [c for c in self.visible if c.id not in ids]
        if self.current in ids:
            self.current = remaining[min(index or 0, len(remaining) - 1)].id if remaining else None
        self.data_changed()
        self.set_status(f"Slettet {len(ids)} kunde(r)." if len(ids) > 1 else f"Slettet {customers[0].display_name}.")

    def gdpr_export(self) -> None:
        from .. import gdpr

        c = self.current_customer()
        if c is None:
            return
        name = re.sub(r"[^\w\- ]+", "", c.title).strip() or f"kunde_{c.id}"
        path = filedialog.asksaveasfilename(
            parent=self, title="Eksporter kundens data", initialdir=str(self.paths.export_dir),
            initialfile=f"Kundedata_{name}_{date.today().isoformat()}.xlsx", defaultextension=".xlsx",
            filetypes=[("Excel", "*.xlsx"), ("JSON", "*.json")])
        if not path:
            return
        try:
            data = gdpr.collect(self.conn, c.id)  # type: ignore[arg-type]
            out = gdpr.write_json(path, data) if path.lower().endswith(".json") else gdpr.write_xlsx(path, data)
        except (OSError, LookupError) as exc:
            show_errors(self, [f"Kunne ikke lagre filen:\n{exc}"], "Eksporter kundens data")
            return
        self.set_status(f"Alt om {c.display_name} er lagret i {out.name}.")
        if messagebox.askyesno("Eksporter kundens data", f"Lagret:\n{out}\n\nÅpne filen?", parent=self):
            open_path(out)

    def gdpr_delete(self) -> None:
        c = self.current_customer()
        if c is None or self.card.is_new:
            return
        if not messagebox.askyesno(
                "Slett alt om kunden (GDPR)",
                f"Slette ALT om «{c.display_name}»: kunden, tagger, kontaktlogg og hele endringshistorikken?\n\n"
                "Ingenting som identifiserer kunden blir igjen i databasen. Kunden finnes fortsatt i "
                f"backupene til de byttes ut (de {config.BACKUP_KEEP} siste beholdes).\n\nDette kan ikke angres.",
                icon="warning", parent=self):
            return
        self._delete([c], erase=True)

    def open_maps(self, c: Customer | None) -> None:
        if c is None:
            return
        url = google_maps_url(c)
        if url is None:
            messagebox.showinfo("Vis i Google Maps", "Kunden har verken koordinater eller adresse.", parent=self)
            return
        webbrowser.open(url)
        if not c.has_coordinates:
            self.set_status("Kunden mangler koordinater – Google Maps søker på adressen.")

    def pdf_cards(self, customers: list[Customer | None]) -> None:
        customers = [c for c in customers if c is not None and c.id is not None]
        if not customers:
            messagebox.showinfo("Kundekort (PDF)", "Ingen kunder valgt. Åpne en kunde, eller kryss av flere.",
                                parent=self)
            return
        if len(customers) == 1:
            initial = "Kundekort_" + (re.sub(r"[^\w\- ]+", "", customers[0].title).strip() or str(customers[0].id))
        else:
            initial = f"Kundekort_{len(customers)}_kunder_{date.today().isoformat()}"
        path = filedialog.asksaveasfilename(parent=self, title="Lagre kundekort", defaultextension=".pdf",
                                            initialdir=str(self.paths.export_dir), initialfile=initial + ".pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        try:
            cards = [pdf_card.Card(c, contacts.list_entries(self.conn, c.id, limit=pdf_card.LAST_ENTRIES))  # type: ignore[arg-type]
                     for c in customers]
            out = pdf_card.write_cards(path, cards, self.lk, made_by=self.user_name())  # type: ignore[arg-type]
        except Exception as exc:  # noqa: BLE001 - file locked by a PDF viewer, disk full, …
            show_errors(self, [f"Kunne ikke lage PDF:\n{exc}"], "Kundekort (PDF)")
            return
        self.set_status(f"Kundekort for {len(customers)} kunde(r) lagret: {out.name}.")
        open_path(out)

    def show_history(self, c: Customer) -> None:
        from .dialogs.history_dialog import HistoryDialog

        if c.id is not None:
            HistoryDialog(self, c)

    # --- Coordinates --------------------------------------------------------------

    def _start_geocoding(self, customers: list[Customer], what: str, replace_manual: bool = False) -> None:
        from .dialogs.geocode_dialog import GeocodeDialog

        if self.geocoding:
            messagebox.showinfo("Koordinater", "Et oppslag pågår allerede.", parent=self)
            return
        if not customers:
            messagebox.showinfo("Koordinater", f"Ingen kunder å slå opp ({what}).", parent=self)
            return
        GeocodeDialog(self, customers, replace_manual=replace_manual)

    def geocode_missing(self) -> None:
        todo = [c for c in self.customers if not c.has_coordinates and not c.geocode_failed]
        if todo and len(todo) > 1 and not messagebox.askyesno(
                "Hent manglende koordinater",
                f"Slå opp koordinater for {len(todo)} kunder hos Kartverket?\n\nDet tar omtrent "
                f"{max(1, round(len(todo) * 0.6 / 60))} minutt(er). Du kan stoppe underveis og fortsette senere.",
                parent=self):
            return
        self._start_geocoding(todo, "alle har koordinater eller er forsøkt slått opp")

    def geocode_failed(self) -> None:
        self._start_geocoding([c for c in self.customers if c.geocode_failed], "ingen med «ikke funnet»")

    def geocode_checked(self) -> None:
        customers = self.checked_customers()
        replace_manual = False
        manual = sum(1 for c in customers if c.geocode_source == "manuell")
        if manual:
            answer = messagebox.askyesnocancel(
                "Manuelle koordinater",
                f"{manual} av de avkryssede kundene har koordinater satt manuelt.\n\n"
                "Ja: erstatt dem med oppslag hos Kartverket.\nNei: behold dem (de hoppes over).", parent=self)
            if answer is None:
                return
            replace_manual = answer
            if not answer:
                customers = [c for c in customers if c.geocode_source != "manuell"]
        self._start_geocoding(customers, "ingen kunder er avkrysset", replace_manual)

    def geocode_customer(self, c: Customer | None) -> None:
        if c is None or c.id is None:
            return
        if self.card.editing and self.card.is_dirty():
            messagebox.showinfo("Koordinater", "Lagre endringene først.", parent=self)
            return
        replace_manual = False
        if c.geocode_source == "manuell":
            if not messagebox.askyesno("Manuelle koordinater",
                                       "Kunden har koordinater satt manuelt. Erstatte dem med oppslag hos Kartverket?\n"
                                       "(Finnes ingenting, beholdes de.)", parent=self):
                return
            replace_manual = True
        self._start_geocoding([c], "", replace_manual)

    # --- Excel --------------------------------------------------------------------

    def import_excel(self) -> None:
        from .dialogs.import_dialog import ImportDialog

        if not self.confirm_leave():
            return
        dialog = ImportDialog(self)
        self.wait_window(dialog)
        summary = dialog.summary
        if summary is None:
            return
        self.set_status(f"Importert: {summary.new} nye, {summary.updated} oppdatert.")
        todo = [self.by_id[i] for i in summary.touched_ids
                if i in self.by_id and not self.by_id[i].has_coordinates and not self.by_id[i].geocode_failed]
        if todo and not self.geocoding and messagebox.askyesno(
                "Koordinater", f"{len(todo)} av de importerte kundene mangler koordinater. Slå dem opp nå?\n\n"
                               "(Kan også gjøres senere fra menyen Kart.)", parent=self):
            self._start_geocoding(todo, "")

    def export(self, default: str | None = None) -> None:
        from .dialogs.export_dialog import ExportDialog

        if not self.customers:
            messagebox.showinfo("Eksporter", "Ingen kunder å eksportere.", parent=self)
            return
        if default == "checked" and not self.checked:
            messagebox.showinfo("Eksporter avkryssede", "Ingen kunder er avkrysset.", parent=self)
            return
        ExportDialog(self, default)

    # --- Maps ---------------------------------------------------------------------

    def _map_customers(self, what: str) -> list[Customer] | None:
        """The ticked customers; if none, offer the customers in the list. Warns about missing coordinates."""
        customers = self.checked_customers()
        if not customers:
            visible = list(self.visible)
            if not visible or not messagebox.askyesno(
                    what, f"Ingen kunder er avkrysset. Bruke de {len(visible)} kundene i utvalget?", parent=self):
                return None
            customers = visible
        missing = [c for c in customers if not c.has_coordinates]
        if len(missing) == len(customers):
            messagebox.showwarning(what, "Ingen av kundene har koordinater. Bruk menyen Kart → Hent manglende "
                                         "koordinater først.", parent=self)
            return None
        if missing:
            names = "\n".join(f"• {c.display_name}" for c in missing[:15])
            more = f"\n… og {len(missing) - 15} til" if len(missing) > 15 else ""
            if not messagebox.askokcancel(
                    what, f"{len(missing)} av {len(customers)} kunde(r) mangler koordinater og blir ikke med:\n\n"
                          f"{names}{more}\n\nFortsette med de {len(customers) - len(missing)} andre?",
                    icon="warning", parent=self):
                return None
        return customers

    def show_big_map(self) -> None:
        customers = self._map_customers("Åpne stort kart")
        if customers is None:
            return
        pins, missing, legend = map_export.build_pins(customers, self.lk)
        settings = repo.get_settings(self.conn)
        title = map_export.map_title(len(pins))
        html = map_export.leaflet_html(pins, missing, legend, settings.get("map_source", ""), title)
        try:
            path = map_export.write_map_file(self.paths.export_dir, html)
        except OSError as exc:
            show_errors(self, [f"Kunne ikke skrive kartfilen:\n{exc}"], "Kart")
            return
        webbrowser.open(path.as_uri())
        self.set_status(f"Kart med {len(pins)} kunde(r) åpnet i nettleseren ({path.name}).")

    def export_kml(self) -> None:
        customers = self._map_customers("Eksporter KML")
        if customers is None:
            return
        pins, _missing, legend = map_export.build_pins(customers, self.lk)
        self.paths.export_dir.mkdir(parents=True, exist_ok=True)
        name = filedialog.asksaveasfilename(
            parent=self, title="Eksporter KML", defaultextension=".kml", filetypes=[("KML", "*.kml")],
            initialdir=str(self.paths.export_dir), initialfile=f"Kunder_{date.today().isoformat()}.kml")
        if not name:
            return
        try:
            Path(name).write_text(map_export.kml(pins, legend, f"Kunder {date.today():%d.%m.%Y}"), encoding="utf-8")
        except OSError as exc:
            show_errors(self, [f"Kunne ikke skrive filen:\n{exc}"], "Eksporter KML")
            return
        self.set_status(f"KML med {len(pins)} kunde(r) lagret: {Path(name).name}.")
        messagebox.showinfo(
            "KML lagret", f"{len(pins)} kunde(r) lagret i\n{name}\n\nI Google My Maps (mymaps.google.com): lag et nytt "
                          "kart, trykk «Importer» i et lag og velg filen.", parent=self)

    def plan_route(self) -> None:
        """Open the Rute tab with the ticked customers (those without coordinates are listed there)."""
        customers = self.checked_customers()
        if not customers:
            messagebox.showinfo("Planlegg rute", "Kryss av kundene som skal være med på ruten først (f.eks. med "
                                "«Kryss av treff» i Utvalg av kunder).", parent=self)
            return
        if not self._map_shown():
            self.toggle_map(True)
        self.map_panel.ensure_view()
        self.map_panel.show_route_tab()
        self.map_panel.route_panel.start(customers)

    def route_changed(self) -> None:
        """Called by the route panel after it redraws (hook for later; nothing to update today)."""

    def route_settings(self) -> None:
        from .dialogs.route_settings_dialog import RouteSettingsDialog

        if RouteSettingsDialog(self).show():
            self.settings = repo.get_settings(self.conn)
            self.set_status("Innstillingene for ruteplanlegging er lagret.")

    # --- Settings and lookups -----------------------------------------------------

    def open_settings(self) -> None:
        from .dialogs.settings_dialog import SettingsDialog

        if SettingsDialog(self, self.conn).show():
            self.settings = repo.get_settings(self.conn)
            self.map_panel.set_sources(self.settings.get("map_source"))
            self.set_status("Innstillinger lagret.")

    def ask_user_name(self, first_time: bool = False) -> None:
        current = self.settings.get("user_name", "") or getpass.getuser()
        text = ("Hvilket navn skal stå på endringene du gjør (endringshistorikk og kontaktlogg)?" if first_time
                else "Brukernavn (vises i endringshistorikken og kontaktloggen):")
        name = simpledialog.askstring("Brukernavn", text, initialvalue=current, parent=self)
        if name is None:
            if first_time:
                repo.save_settings(self.conn, {"user_name": current})
                self.settings = repo.get_settings(self.conn)
            return
        name = " ".join(name.split()) or current
        repo.save_settings(self.conn, {"user_name": name})
        self.settings = repo.get_settings(self.conn)
        self.set_status(f"Brukernavn: {name}")

    def edit_statuses(self) -> None:
        from .dialogs.statuses_dialog import StatusesDialog

        if not self.confirm_leave():
            return
        StatusesDialog(self).show()
        self.data_changed()

    def edit_tags(self) -> None:
        from .dialogs.tags_dialog import TagsDialog

        if not self.confirm_leave():
            return
        TagsDialog(self).show()
        self.data_changed()

    def region_move(self, auto: bool) -> None:
        from .dialogs.region_dialog import RegionDialog

        if not self.confirm_leave():
            return
        dialog = RegionDialog(self, auto=auto)
        if dialog.empty:
            dialog.destroy()
            if not auto:
                messagebox.showinfo("Flytt region", "Fant ingen Firma som slutter med «, <region>».", parent=self)
            return
        dialog.show()
        self.data_changed()

    def _startup_tasks(self) -> None:
        try:
            count, notes = selections.import_legacy_file(self.conn, self.paths.filters_file, self.lk)
            if count:
                self.set_status(f"{count} lagret(e) utvalg fra forrige versjon er flyttet inn i databasen."
                                + (f" Ikke flyttet: {'; '.join(notes)}" if notes else ""))
        except Exception:  # noqa: BLE001 - never stop the start for this
            logging.getLogger(__name__).exception("Kunne ikke flytte utvalg.json")
        if not self.settings.get("user_name", "").strip():
            self.ask_user_name(first_time=True)
        if self.settings.get("offer_region_move") == "1":
            repo.save_settings(self.conn, {"offer_region_move": "0"})
            self.settings = repo.get_settings(self.conn)
            self.region_move(auto=True)

    # --- Backup -------------------------------------------------------------------

    def backup_now(self) -> None:
        try:
            path = backup.backup_database(self.paths.db_file, self.paths.backups_dir, config.BACKUP_KEEP,
                                          label="manuell", conn=self.conn)
        except (OSError, sqlite3.Error) as exc:
            show_errors(self, [f"Backup feilet:\n{exc}"], "Ta backup nå")
            return
        self.set_status(f"Backup lagret: {path.name if path else ''}")
        messagebox.showinfo("Ta backup nå", f"Backup lagret i\n{path}\n\nDe {config.BACKUP_KEEP} nyeste backupene "
                                            "beholdes (i tillegg til backupene før oppgraderinger).", parent=self)

    def restore_backup(self) -> None:
        if not self.confirm_leave():
            return
        path = filedialog.askopenfilename(parent=self, title="Gjenopprett fra backup",
                                          initialdir=str(self.paths.backups_dir),
                                          filetypes=[("Database", "*.db"), ("Alle filer", "*.*")])
        if not path:
            return
        info = backup.parse_name(Path(path))
        try:
            backup.check_backup_file(Path(path))
        except backup.RestoreError as exc:
            show_errors(self, [str(exc)], "Gjenopprett")
            return
        if not messagebox.askyesno(
                "Gjenopprett fra backup",
                f"Erstatte hele databasen med backupen fra {info.text()}?\n\nAlt som er endret etter backupen "
                "forsvinner. Databasen slik den er nå lagres først som en egen backup, så du kan angre.",
                icon="warning", parent=self):
            return
        try:
            saved = backup.restore(self.conn, self.paths.db_file, Path(path), self.paths.backups_dir,
                                   config.BACKUP_KEEP)
        except (backup.RestoreError, sqlite3.Error, OSError) as exc:
            show_errors(self, [f"Gjenoppretting feilet:\n{exc}"], "Gjenopprett")
            return
        self.checked.clear()
        self.current = None
        self.data_changed()
        if self.visible:
            self.open_customer(self.visible[0].id, check=False)  # type: ignore[arg-type]
        messagebox.showinfo("Gjenopprett", f"Databasen er gjenopprettet fra {info.text()}.\n\nDatabasen slik den var "
                                           f"før er lagret som\n{saved.name if saved else ''}", parent=self)

    # --- Misc ---------------------------------------------------------------------

    def _collect_garbage(self) -> None:
        gc.collect()
        self.after(GC_INTERVAL_MS, self._collect_garbage)

    def quit_app(self) -> None:
        if not self.confirm_leave():
            return
        self.destroy()

    def destroy(self) -> None:
        """Stop the map threads and cancel pending timers (the map library schedules its own) before closing."""
        self.map_panel.stop()
        self.unbind("<Configure>")
        try:
            # The map is gridded into a tab frame that isn't its parent; take it out before Tk tears things down.
            self.map_panel.map_area.grid_forget()
        except tk.TclError:
            pass
        try:
            for job in self.tk.splitlist(self.tk.call("after", "info")):
                self.tk.call("after", "cancel", job)  # not after_cancel: the widgets clean up their own commands
        except tk.TclError:
            pass
        super().destroy()

    def report_callback_exception(self, exc, val, tb) -> None:
        """Unexpected errors: log them and tell the user, instead of failing silently (no console on Windows)."""
        logging.getLogger(__name__).error("Uventet feil", exc_info=(exc, val, tb))
        if self.selftest:
            self.errors.append(f"{exc.__name__}: {val}")
            return
        key = (exc.__name__, str(val))
        shown = self.__dict__.setdefault("_errors_shown", set())
        if key in shown or getattr(self, "_showing_error", False):
            return  # the same error again (e.g. on every redraw): logged, not shown again
        shown.add(key)
        self._showing_error = True
        try:
            messagebox.showerror(
                "Uventet feil",
                f"Det oppstod en uventet feil:\n{val}\n\nDetaljene er lagret i {self.paths.log_file}.", parent=self)
        finally:
            self._showing_error = False

    def _show_keys(self) -> None:
        mod = "Cmd" if sys.platform == "darwin" else "Ctrl"
        messagebox.showinfo("Hurtigtaster", "\n".join([
            f"{mod}+F\tSøk / hopp til kunde (Enter åpner første treff)",
            "PgUp / PgDn\tForrige / neste kunde i utvalget",
            "↑ / ↓\tForrige / neste kunde (når listen har fokus)",
            "Mellomrom\tKryss av / fjern kryss for åpen kunde",
            "F2\tRediger kunden",
            f"{mod}+S\tLagre",
            "Esc\tAvbryt redigering",
            f"F10 / {mod}+N\tNy kunde",
        ]), parent=self)

    def _show_about(self) -> None:
        messagebox.showinfo(
            "Om Kundedatabase",
            f"Kundedatabase\nVersjon {__version__}\n\nDatamappe: {self.paths.data_dir}\nLogg: {self.paths.log_file}\n\n"
            "Koordinater: Kartverket (Eiendom, Adresse og Stedsnavn API), CC BY 4.0.\n"
            "Kart: © OpenStreetMap-bidragsytere.", parent=self)
