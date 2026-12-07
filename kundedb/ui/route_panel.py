"""The Rute tab: plan a day's route through the ticked customers.

Top: start/end/date/departure/visit length (folded into one line until "Endre"), the map (shared with the Kart
tab) with numbered pins and the route line, the totals and "Din rekkefølge … (+N min mot raskeste)", then the
stop list (drag rows, or ↑/↓; lock; remove; double-click the second line to change the visit length), and the
exports.

Travel times come from routes/routing_service: the cache first, OpenRouteService in a worker thread, and the
straight-line estimate for anything missing. The default order is the fastest; manual changes are recalculated at
once (no network: the travel-time table is keyed by coordinates). Fits the 320–400 px right column.
"""

from __future__ import annotations

import re
import tkinter as tk
import webbrowser
from dataclasses import replace
from datetime import date
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import TYPE_CHECKING

from .. import config, repo, routes, validation
from ..models import Customer
from ..routes import END_ADDRESS, END_LABELS, END_LAST, END_START, Place, PlanStop, RoutePlan
from ..routing_service import ESTIMATE_LABEL, OpenRouteService, RoutingError
from . import theme
from .widgets import copy_text, open_path, show_errors, truncate
from .worker import Worker

if TYPE_CHECKING:
    from .app_window import MainWindow

MAP_HEIGHT = 210
ICON_W = 24        # width of each row button (lock, up, down, remove)
NUMBER_X = 16
TEXT_X = 34
OTHER_START = "Annen adresse…"


class StopList(tk.Frame):
    """The stops on a Canvas: two-line rows, number badge, arrival; lock/↑/↓/✕ at the right; drag to move."""

    def __init__(self, panel: RoutePanel):
        super().__init__(panel.body, background=theme.PANEL)
        self.panel = panel
        self.rows: list[routes.ScheduledStop] = []
        self.offset = 0
        self.drag_from: int | None = None
        self.drag_y = 0
        self.dragging = False
        self.row_h = max(44, theme.Fonts.base.metrics("linespace") * 2 + 12)
        self.canvas = tk.Canvas(self, background=theme.PANEL, highlightthickness=0, bd=0, height=4 * self.row_h)
        self.canvas.scrollable = True  # type: ignore[attr-defined]
        self.canvas.wheel = self.wheel  # type: ignore[attr-defined]
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self._scrollbar)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        c = self.canvas
        c.bind("<Configure>", lambda _e: self.redraw())
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._motion)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Double-Button-1>", self._double)

    def show(self, rows: list[routes.ScheduledStop]) -> None:
        self.rows = rows
        self._clamp()
        self.redraw()

    # --- scrolling --------------------------------------------------------------------

    def _total(self) -> int:
        return len(self.rows) * self.row_h

    def _clamp(self) -> None:
        h = max(self.canvas.winfo_height(), 1)
        self.offset = max(0, min(self.offset, max(self._total() - h, 0)))

    def _scrollbar(self, *args) -> None:
        if args[0] == "moveto":
            self.offset = int(float(args[1]) * self._total())
        elif args[0] == "scroll":
            self.offset += int(args[1]) * self.row_h
        self._clamp()
        self.redraw()

    def wheel(self, steps: int) -> None:
        self.offset += steps * max(self.row_h // 3, 8)
        self._clamp()
        self.redraw()

    # --- drawing ----------------------------------------------------------------------

    def redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        total = self._total()
        if total <= h:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()
            self.scrollbar.set(self.offset / total, min((self.offset + h) / total, 1.0))
        if not self.rows:
            c.create_text(w // 2, 24, text="Ingen stopp ennå.", fill=theme.MUTED, font=theme.Fonts.base)
            return
        first = self.offset // self.row_h
        last = min(len(self.rows), (self.offset + h) // self.row_h + 1)
        for i in range(first, last):
            self._row(i, i * self.row_h - self.offset, w)
        if self.dragging and self.drag_from is not None:
            target = self._drop_index(self.drag_y)
            y = target * self.row_h - self.offset
            c.create_line(4, y, w - 4, y, fill=theme.ORANGE, width=3)

    def _row(self, i: int, y: int, w: int) -> None:
        c = self.canvas
        r = self.rows[i]
        cust = r.stop.customer
        h = self.row_h
        current = cust.id == self.panel.app.current
        bg = theme.SELECTED if current else (theme.HOVER if self.dragging and i == self.drag_from else theme.PANEL)
        c.create_rectangle(0, y, w, y + h, fill=bg, outline="")
        c.create_line(0, y + h - 1, w, y + h - 1, fill="#EEF0EC")
        cy = y + h // 2
        line = theme.Fonts.base.metrics("linespace")
        # number badge
        colour = theme.TEXT if r.stop.locked else theme.ACCENT
        c.create_oval(NUMBER_X - 10, cy - 10, NUMBER_X + 10, cy + 10, fill=colour, outline="")
        c.create_text(NUMBER_X, cy, text=str(i + 1), fill="#FFFFFF", font=theme.Fonts.small)
        # buttons on the right: lock, up, down, remove
        bx = w - 4 * ICON_W - 4
        self._icons(bx, cy, r.stop.locked, i)
        # arrival
        arrival = r.arrival.strftime("%H:%M")
        aw = theme.Fonts.bold.measure("00:00") + 8
        c.create_text(bx - 6, cy - line // 2 + 1, text=arrival, anchor="e", font=theme.Fonts.bold, fill=theme.TEXT)
        title = truncate(theme.Fonts.bold, cust.title, bx - TEXT_X - aw - 6)
        c.create_text(TEXT_X, cy - line // 2 + 1, text=title, anchor="w", font=theme.Fonts.bold, fill=theme.TEXT)
        approx = "≈" if r.estimated else ""
        drive = f"{approx}{routes.duration_text(r.drive_s)} kjøring" if r.drive_s else "første stopp"
        visit = self.panel.plan.visit(r.stop) if self.panel.plan else 0
        second = " · ".join(x for x in (cust.place or "", drive, f"besøk {visit} min") if x)
        c.create_text(TEXT_X, cy + line // 2 + 1, text=truncate(theme.Fonts.small, second, bx - TEXT_X - 6),
                      anchor="w", font=theme.Fonts.small, fill=theme.MUTED)

    def _icons(self, x: int, cy: int, locked: bool, i: int) -> None:
        c = self.canvas
        on, off = theme.TEXT, "#A9B0AB"
        # lock: body + shackle
        lx = x + ICON_W // 2
        col = on if locked else off
        c.create_rectangle(lx - 5, cy - 1, lx + 5, cy + 7, fill=col if locked else theme.PANEL, outline=col, width=1.5)
        c.create_arc(lx - 4, cy - 8, lx + 4, cy + 2, start=0, extent=180, style="arc", outline=col, width=1.5)
        if not locked:
            c.create_line(lx + 4, cy - 3, lx + 4, cy - 1, fill=theme.PANEL, width=2)
        ux = x + ICON_W + ICON_W // 2
        up = on if i > 0 else "#D5DAD3"
        c.create_polygon(ux - 5, cy + 3, ux + 5, cy + 3, ux, cy - 4, fill=up, outline="")
        dx = x + 2 * ICON_W + ICON_W // 2
        down = on if i < len(self.rows) - 1 else "#D5DAD3"
        c.create_polygon(dx - 5, cy - 3, dx + 5, cy - 3, dx, cy + 4, fill=down, outline="")
        rx = x + 3 * ICON_W + ICON_W // 2
        c.create_line(rx - 4, cy - 4, rx + 4, cy + 4, fill=theme.RED, width=2)
        c.create_line(rx - 4, cy + 4, rx + 4, cy - 4, fill=theme.RED, width=2)

    # --- events -----------------------------------------------------------------------

    def _index(self, y: int) -> int | None:
        i = (y + self.offset) // self.row_h
        return i if 0 <= i < len(self.rows) else None

    def _button(self, x: int) -> int | None:
        """0 lock, 1 up, 2 down, 3 remove, None = the row itself."""
        bx = self.canvas.winfo_width() - 4 * ICON_W - 4
        if x < bx:
            return None
        k = (x - bx) // ICON_W
        return int(k) if 0 <= k < 4 else None

    def _press(self, e) -> None:
        i = self._index(e.y)
        self.drag_from, self.dragging, self.drag_y = None, False, e.y
        if i is None:
            return
        button = self._button(e.x)
        if button is None:
            self.drag_from = i
            self._press_y = e.y
            return
        self.panel.row_action(i, ("lock", "up", "down", "remove")[button])

    def _motion(self, e) -> None:
        if self.drag_from is None:
            return
        if not self.dragging and abs(e.y - self._press_y) > 6:
            self.dragging = True
            self.canvas.configure(cursor="fleur")
        if self.dragging:
            self.drag_y = e.y
            h = self.canvas.winfo_height()
            if e.y < 10:
                self.wheel(-1)
            elif e.y > h - 10:
                self.wheel(1)
            self.redraw()

    def _drop_index(self, y: int) -> int:
        return max(0, min(len(self.rows), round((y + self.offset) / self.row_h)))

    def _release(self, e) -> None:
        if self.drag_from is None:
            return
        src = self.drag_from
        if self.dragging:
            target = self._drop_index(e.y)
            self.dragging = False
            self.canvas.configure(cursor="")
            self.drag_from = None
            if target not in (src, src + 1):
                self.panel.move_stop(src, target - 1 if target > src else target)
            else:
                self.redraw()
        else:
            self.drag_from = None
            self.panel.app.open_customer(self.rows[src].stop.customer.id)  # type: ignore[arg-type]
            self.redraw()

    def _double(self, e) -> None:
        i = self._index(e.y)
        if i is None or self._button(e.x) is not None:
            return
        line_mid = (i * self.row_h - self.offset) + self.row_h // 2
        if e.y > line_mid:  # the second line: visit length
            self.panel.edit_visit(i)


class RoutePanel(tk.Frame):
    def __init__(self, master, app: MainWindow, map_panel):
        super().__init__(master, background=theme.PANEL)
        self.app = app
        self.map = map_panel
        self.worker = Worker(self)
        self.plan: RoutePlan | None = None
        self.table: routes.TravelTable | None = None
        self.missing: list[Customer] = []
        self.fastest_s: float | None = None
        self.fastest_key: tuple | None = None
        self.line: list[tuple[float, float]] | None = None
        self.gen = 0
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.body = tk.Frame(self, background=theme.PANEL)
        self.body.grid(row=0, column=0, sticky="nsew")
        self.body.columnconfigure(0, weight=1)
        self.body.rowconfigure(6, weight=1)
        self._build()
        self.show_empty()
        self.bind("<Configure>", self._resized, add="+")

    def _resized(self, event=None) -> None:
        """Size the map so the stop list keeps at least three rows (map between 100 and MAP_HEIGHT + 60 px)."""
        try:
            if not self.map_slot.winfo_exists():
                return
            height = self.winfo_height()
            current = int(self.map_slot.cget("height"))
        except tk.TclError:  # closing
            return
        if height < 50:
            return
        others = self.body.winfo_reqheight() - current - self.stops.winfo_reqheight()
        want = height - others - 3 * self.stops.row_h - 8
        h = max(100, min(MAP_HEIGHT + 60, want))
        if abs(current - h) > 4:
            self.map_slot.configure(height=h)

    # --- building ---------------------------------------------------------------------

    def _build(self) -> None:
        b = self.body
        head = tk.Frame(b, background=theme.PANEL)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        head.columnconfigure(0, weight=1)
        self.title = ttk.Label(head, text="Rute", style="Section.TLabel")
        self.title.grid(row=0, column=0, sticky="w")
        ttk.Button(head, text="Lagrede ruter…", style="Small.TButton", command=self.open_saved).grid(row=0, column=1)
        self.clear_button = ttk.Button(head, text="Tøm", style="Small.TButton", command=self.clear)
        self.clear_button.grid(row=0, column=2, padx=(4, 0))

        summary = tk.Frame(b, background=theme.PANEL)
        summary.grid(row=1, column=0, sticky="ew")
        summary.columnconfigure(0, weight=1)
        self.settings_text = ttk.Label(summary, text="", style="Small.TLabel", justify="left")
        self.settings_text.grid(row=0, column=0, sticky="w")
        self.settings_button = ttk.Button(summary, text="Endre ▾", style="Flat.TButton", command=self.toggle_settings)
        self.settings_button.grid(row=0, column=1, sticky="e")


        s = self.settings = tk.Frame(b, background=theme.PANEL)
        s.columnconfigure(1, weight=1)
        self.start_var = tk.StringVar(self)
        self.start_text = tk.StringVar(self)
        self.end_var = tk.StringVar(self, END_LABELS[END_START])
        self.end_text = tk.StringVar(self)
        self.date_var = tk.StringVar(self)
        self.dep_var = tk.StringVar(self)
        self.visit_var = tk.StringVar(self)
        ttk.Label(s, text="Start", style="Field.TLabel").grid(row=0, column=0, sticky="w", pady=2)
        self.start_combo = ttk.Combobox(s, textvariable=self.start_var, state="readonly", width=24)
        self.start_combo.grid(row=0, column=1, sticky="ew", pady=2)
        self.start_combo.bind("<<ComboboxSelected>>", lambda _e: self._update_setting_fields())
        self.start_entry = ttk.Entry(s, textvariable=self.start_text)
        ttk.Label(s, text="Slutt", style="Field.TLabel").grid(row=2, column=0, sticky="w", pady=2)
        self.end_combo = ttk.Combobox(s, textvariable=self.end_var, state="readonly", width=24,
                                      values=list(END_LABELS.values()))
        self.end_combo.grid(row=2, column=1, sticky="ew", pady=2)
        self.end_combo.bind("<<ComboboxSelected>>", lambda _e: self._update_setting_fields())
        self.end_entry = ttk.Entry(s, textvariable=self.end_text)
        row = tk.Frame(s, background=theme.PANEL)
        row.grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 2))
        ttk.Label(row, text="Dato", style="Field.TLabel").pack(side="left")
        ttk.Entry(row, textvariable=self.date_var, width=10).pack(side="left", padx=(4, 8))
        ttk.Label(row, text="Avreise", style="Field.TLabel").pack(side="left")
        ttk.Entry(row, textvariable=self.dep_var, width=5).pack(side="left", padx=(4, 8))
        ttk.Label(row, text="Besøk", style="Field.TLabel").pack(side="left")
        ttk.Spinbox(row, textvariable=self.visit_var, from_=0, to=600, increment=5, width=4).pack(side="left",
                                                                                                 padx=(4, 2))
        ttk.Label(row, text="min", style="Field.TLabel").pack(side="left")
        self.apply_button = ttk.Button(s, text="Bruk", bootstyle="primary", command=self.apply_settings)
        self.apply_button.grid(row=5, column=1, sticky="e", pady=(4, 6))
        self.settings_error = ttk.Label(s, text="", style="Red.TLabel", wraplength=340, justify="left")
        self.settings_error.grid(row=6, column=0, columnspan=2, sticky="w")

        self.map_slot = tk.Frame(b, background=theme.PANEL, height=MAP_HEIGHT)
        self.map_slot.grid(row=3, column=0, sticky="ew", pady=(6, 6))
        self.map_slot.grid_propagate(False)

        info = tk.Frame(b, background=theme.PANEL)
        info.grid(row=4, column=0, sticky="ew")
        info.columnconfigure(0, weight=1)
        self.totals = ttk.Label(info, text="", style="Bold.TLabel", justify="left")
        self.totals.grid(row=0, column=0, columnspan=2, sticky="w")
        self.diff = ttk.Label(info, text="", justify="left")
        self.diff.grid(row=1, column=0, columnspan=2, sticky="w")
        self.source = ttk.Label(info, text="", style="Small.TLabel", justify="left")
        self.source.grid(row=2, column=0, columnspan=2, sticky="w")
        info.bind("<Configure>", lambda e: [w.configure(wraplength=max(e.width - 4, 120))
                                            for w in (self.totals, self.diff, self.source)])
        self.source.configure(font=theme.Fonts.small)

        buttons = tk.Frame(b, background=theme.PANEL)
        buttons.grid(row=5, column=0, sticky="ew", pady=(6, 4))
        buttons.columnconfigure((0, 1), weight=1, uniform="r")
        self.optimise_button = ttk.Button(buttons, text="Optimaliser (raskeste)", bootstyle="primary",
                                          command=lambda: self.optimise(apply=True))
        self.optimise_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.reset_button = ttk.Button(buttons, text="Tilbakestill", command=self.reset)
        self.reset_button.grid(row=0, column=1, sticky="ew", padx=(3, 0))

        self.stops = StopList(self)
        self.stops.grid(row=6, column=0, sticky="nsew")
        self.stops.canvas.configure(height=2 * self.stops.row_h)

        self.missing_frame = tk.Frame(b, background=theme.PANEL)
        self.missing_frame.columnconfigure(0, weight=1)
        self.missing_label = ttk.Label(self.missing_frame, text="", style="Amber.TLabel", justify="left")
        self.missing_label.grid(row=0, column=0, sticky="w")
        ttk.Button(self.missing_frame, text="Hent koordinater", style="Small.TButton",
                   command=self.geocode_missing).grid(row=0, column=1, sticky="e")


        bottom = tk.Frame(b, background=theme.PANEL)
        bottom.grid(row=8, column=0, sticky="ew", pady=(6, 0))
        bottom.columnconfigure((0, 1, 2), weight=1, uniform="e")
        self.export_button = ttk.Menubutton(bottom, text="Eksporter")
        self.export_menu = tk.Menu(self.export_button, tearoff=False, postcommand=self._fill_export_menu)
        self.export_button.configure(menu=self.export_menu)
        self.export_button.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.save_button = ttk.Button(bottom, text="Lagre rute", command=self.save_route)
        self.save_button.grid(row=0, column=1, sticky="ew", padx=3)
        self.visited_button = ttk.Button(bottom, text="Marker besøkt", command=self.mark_visited)
        self.visited_button.grid(row=0, column=2, sticky="ew", padx=(3, 0))
        self.status = ttk.Label(b, text="", style="Small.TLabel")
        self.status.grid(row=9, column=0, sticky="w", pady=(4, 0))
        self.status.grid_remove()
        self.action_widgets = (self.optimise_button, self.reset_button, self.export_button, self.save_button,
                               self.visited_button, self.clear_button)

    # --- settings -----------------------------------------------------------------------

    def _saved_start(self) -> Place | None:
        s = self.app.settings
        try:
            lat, lon = float(s.get("start_lat", "")), float(s.get("start_lon", ""))
        except ValueError:
            return None
        return Place(s.get("start_address") or "Startadresse", lat, lon)

    def _start_choices(self) -> list[str]:
        saved = self._saved_start()
        return ([f"Startadresse: {saved.label}"] if saved else []) + [OTHER_START]

    def toggle_settings(self, show: bool | None = None) -> None:
        shown = self.settings.winfo_ismapped()
        show = (not shown) if show is None else show
        if show:
            self._fill_settings()
            self.settings.grid(row=2, column=0, sticky="ew", pady=(4, 0))
            self.settings_button.configure(text="Skjul ▴")
        else:
            self.settings.grid_remove()
            self.settings_button.configure(text="Endre ▾")

    def _fill_settings(self) -> None:
        p = self.plan or self._new_plan([])
        choices = self._start_choices()
        self.start_combo.configure(values=choices)
        saved = self._saved_start()
        if p.start and saved and (p.start.lat, p.start.lon) == (saved.lat, saved.lon):
            self.start_var.set(choices[0])
        else:
            self.start_var.set(OTHER_START)
            self.start_text.set(p.start.label if p.start else "")
        self.end_var.set(END_LABELS[p.end_mode])
        self.end_text.set(p.end.label if p.end and p.end_mode == END_ADDRESS else "")
        self.date_var.set(validation.format_date(p.date))
        self.dep_var.set(p.departure)
        self.visit_var.set(str(p.visit_minutes))
        self.settings_error.configure(text="")
        self._update_setting_fields()

    def _update_setting_fields(self) -> None:
        if self.start_var.get() == OTHER_START:
            self.start_entry.grid(row=1, column=1, sticky="ew", pady=(0, 2))
        else:
            self.start_entry.grid_remove()
        if self.end_var.get() == END_LABELS[END_ADDRESS]:
            self.end_entry.grid(row=3, column=1, sticky="ew", pady=(0, 2))
        else:
            self.end_entry.grid_remove()

    def _settings_line(self) -> None:
        p = self.plan
        if p is None:
            self.settings_text.configure(text="")
            return
        start = p.start.label.split(",")[0] if p.start else "første kunde"
        end = {END_START: "tilbake", END_LAST: "slutt hos siste",
               END_ADDRESS: f"slutt {p.end.label.split(',')[0] if p.end else '?'}"}[p.end_mode]
        when = date.fromisoformat(p.date)
        self.settings_text.configure(text=f"{start} → {end} · {when:%d.%m} kl. {p.departure} · {p.visit_minutes} min")

    def apply_settings(self) -> None:
        if self.plan is None:
            return
        iso = validation.parse_date(self.date_var.get())
        m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", self.dep_var.get().strip())
        visit = self.visit_var.get().strip()
        errors = []
        if iso is None:
            errors.append("Datoen må skrives som dd.mm.åååå.")
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            errors.append("Avreise skrives som tt:mm.")
        if not visit.isdigit():
            errors.append("Besøkstid må være et helt antall minutter.")
        if errors:
            self.settings_error.configure(text=" ".join(errors))
            return
        self.settings_error.configure(text="")
        self.plan.date = iso  # type: ignore[assignment]
        self.plan.departure = f"{int(m.group(1)):02d}:{m.group(2)}"  # type: ignore[union-attr]
        self.plan.visit_minutes = int(visit)
        end_mode = next(k for k, v in END_LABELS.items() if v == self.end_var.get())
        lookups: list[tuple[str, str]] = []
        start = self.plan.start
        if self.start_var.get() == OTHER_START:
            text = self.start_text.get().strip()
            if not text:
                start = None
            elif not (start and start.label == text):
                lookups.append(("start", text))
        else:
            start = self._saved_start()
        end = self.plan.end
        if end_mode == END_ADDRESS:
            text = self.end_text.get().strip()
            if not text:
                self.settings_error.configure(text="Skriv sluttadressen.")
                return
            if not (end and end.label == text):
                lookups.append(("end", text))
        if lookups:
            self.apply_button.state(["disabled"])
            self.settings_error.configure(text="Søker etter adressen hos Kartverket …", foreground=theme.MUTED)
            self.worker.submit(_find_places, lambda res, err: self._places_found(res, err, start, end, end_mode),
                               lookups)
            return
        self._set_endpoints(start, end, end_mode)

    def _places_found(self, result, error, start, end, end_mode) -> None:
        self.apply_button.state(["!disabled"])
        self.settings_error.configure(foreground=theme.RED)
        if error is not None:
            self.settings_error.configure(text=str(error))
            return
        for which, text, found in result:
            if found is None:
                self.settings_error.configure(text=f"Fant ikke «{text}». Skriv f.eks. «Storgata 1, 3800 Bø».")
                return
            (lat, lon), label = found
            if which == "start":
                start = Place(label, lat, lon)
            else:
                end = Place(label, lat, lon)
        self.settings_error.configure(text="")
        self._set_endpoints(start, end, end_mode)

    def _set_endpoints(self, start: Place | None, end: Place | None, end_mode: str) -> None:
        p = self.plan
        if p is None:
            return
        changed = (start, end, end_mode) != (p.start, p.end, p.end_mode)
        p.start, p.end, p.end_mode = start, end, end_mode
        self.toggle_settings(False)
        self._settings_line()
        if changed:
            self.recompute(points_changed=True, optimise=True)
        else:
            self.render()

    # --- starting a plan ----------------------------------------------------------------

    def _new_plan(self, customers: list[Customer]) -> RoutePlan:
        s = self.app.settings
        try:
            visit = int(s.get("visit_minutes", "45"))
        except ValueError:
            visit = 45
        return RoutePlan("", date.today().isoformat(), s.get("departure", "08:00") or "08:00", visit,
                         self._saved_start(), END_START, None, [PlanStop(c) for c in customers])

    def start(self, customers: list[Customer]) -> None:
        """A new plan through these customers (those without coordinates are listed, not routed)."""
        self.plan = self._new_plan([c for c in customers if c.has_coordinates])
        self.missing = [c for c in customers if not c.has_coordinates]
        self.table = None
        self.fastest_s = self.fastest_key = None
        self.line = None
        self._settings_line()
        if self.plan.start is None:
            self._note("Ingen startadresse: ruten starter hos første kunde. Legg inn startadresse under "
                       "Innstillinger → Ruteplanlegging, eller trykk «Endre».")
        self.recompute(points_changed=True, optimise=True)

    def load(self, plan: RoutePlan, missing: list[Customer] = ()) -> None:  # type: ignore[assignment]
        self.plan = plan
        self.missing = list(missing)
        self.table = None
        self.fastest_s = self.fastest_key = None
        self.line = None
        self._settings_line()
        self.recompute(points_changed=True, optimise=False)

    def clear(self) -> None:
        self.plan = None
        self.table = None
        self.missing = []
        self.gen += 1
        self.show_empty()
        self.map.clear_route()
        self.app.route_changed()

    def show_empty(self) -> None:
        self.title.configure(text="Rute")
        self.settings_text.configure(text="Kryss av kundene i listen og trykk «Planlegg rute», eller åpne en "
                                          "lagret rute.")
        self.totals.configure(text="")
        self.diff.configure(text="")
        self.source.configure(text="")
        self.stops.show([])
        self.missing_frame.grid_remove()
        for w in self.action_widgets:
            w.state(["disabled"])

    def customers_changed(self, by_id: dict[int, Customer]) -> None:
        """After data changes: refresh the stops' customer data; customers that got coordinates join the route."""
        if self.plan is None:
            return
        stops = []
        points_changed = False
        for s in self.plan.stops:
            c = by_id.get(s.customer.id)  # type: ignore[arg-type]
            if c is None or not c.has_coordinates:
                points_changed = True
                continue
            if (c.lat, c.lon) != (s.customer.lat, s.customer.lon):
                points_changed = True
            stops.append(replace(s, customer=c))
        still_missing = []
        for c in self.missing:
            fresh = by_id.get(c.id)  # type: ignore[arg-type]
            if fresh is None:
                continue
            if fresh.has_coordinates:
                stops.append(PlanStop(fresh))
                points_changed = True
            else:
                still_missing.append(fresh)
        self.plan.stops = stops
        self.missing = still_missing
        if points_changed:
            self.recompute(points_changed=True, optimise=False)
        else:
            self.render()

    # --- computing ----------------------------------------------------------------------

    def _service(self) -> OpenRouteService | None:
        s = repo.get_settings(self.app.conn)
        key = s.get("ors_api_key", "").strip()
        if s.get("route_source", "ors") != "ors" or not key or config.offline():
            return None
        try:
            return OpenRouteService(key)
        except RoutingError:
            return None

    def _no_service_note(self) -> str:
        s = self.app.settings
        if s.get("route_source", "ors") != "ors":
            return "valgt i Innstillinger"
        if not s.get("ors_api_key", "").strip():
            return "ingen nøkkel (Innstillinger → Ruteplanlegging)"
        return "ingen nett"

    def _busy(self, text: str) -> None:
        self.status.configure(text=text)
        if text:
            self.status.grid()
        else:
            self.status.grid_remove()

    def _note(self, text: str) -> None:
        self.app.set_status(text)

    def recompute(self, points_changed: bool, optimise: bool) -> None:
        if self.plan is None:
            return
        self.gen += 1
        gen = self.gen
        if points_changed or self.table is None:
            pts = self.plan.points()
            service = self._service()
            known, rows = routes.plan_matrix(self.app.conn, pts, service is not None)
            if rows:
                self._busy(f"Henter kjøretider fra OpenRouteService ({len(rows)} rader) …")
            self.render()  # straight away, with estimates
            self.worker.submit(routes.fetch_missing,
                               lambda res, err: self._got_table(gen, pts, known, res, err, optimise),
                               service, pts, rows)
        else:
            self.after_table(gen, optimise)

    def _got_table(self, gen, pts, known, res, err, optimise) -> None:
        if gen != self.gen or self.plan is None:
            return
        fetched, error = res if res else ({}, err)
        self.table = routes.finish_matrix(self.app.conn, pts, known, fetched, error, self._no_service_note())
        self._busy("")
        self.after_table(gen, optimise)

    def _key(self) -> tuple:
        """What the fastest order depends on: the set of stops, the locks, start and end."""
        p = self.plan
        assert p is not None
        return (tuple(sorted(s.customer.id for s in p.stops)),  # type: ignore[type-var]
                tuple((i, s.customer.id) for i, s in enumerate(p.stops) if s.locked),
                p.start.point if p.start else None, p.end_mode, p.end.point if p.end else None)

    def after_table(self, gen: int, optimise: bool) -> None:
        """Compute the fastest order in a worker (it may take ~2 s); apply it when asked."""
        if self.plan is None or self.table is None:
            return
        snapshot = replace(self.plan, stops=list(self.plan.stops))
        key = self._key()
        if len(snapshot.stops) > 12:
            self._busy("Finner raskeste rekkefølge (inntil 2 sekunder) …")
        self.worker.submit(routes.fastest_order, lambda order, err: self._got_fastest(gen, key, snapshot, order, err,
                                                                                       optimise),
                           snapshot, self.table)
        self.render()

    def _got_fastest(self, gen, key, snapshot, order, err, optimise) -> None:
        if gen != self.gen or self.plan is None or key != self._key():
            return
        self._busy("")
        if err is not None or order is None:
            self._note(f"Kunne ikke optimalisere: {err}")
            return
        self.fastest_s = routes.drive_seconds(snapshot, self.table, order)
        self.fastest_key = key
        if optimise:
            self.plan.stops = [snapshot.stops[i] for i in order]
        self.render()
        self.request_line()

    def optimise(self, apply: bool = True) -> None:
        if self.plan is None:
            return
        self.gen += 1
        self.after_table(self.gen, apply)

    def reset(self) -> None:
        """Remove all locks and own visit lengths, and go back to the fastest order."""
        if self.plan is None:
            return
        for s in self.plan.stops:
            s.locked = False
            s.visit_minutes = None
        self.optimise(apply=True)

    # --- manual changes -----------------------------------------------------------------

    def _changed(self, order_only: bool = True) -> None:
        if order_only and self.fastest_key != self._key():
            self.gen += 1
            self.after_table(self.gen, optimise=False)  # the comparison needs the fastest with the new locks
        self.render()
        self.request_line()

    def row_action(self, i: int, action: str) -> None:
        if self.plan is None:
            return
        stops = self.plan.stops
        if action == "lock":
            stops[i].locked = not stops[i].locked
            self._changed()
        elif action == "up" and i > 0:
            stops[i - 1], stops[i] = stops[i], stops[i - 1]
            self._changed()
        elif action == "down" and i < len(stops) - 1:
            stops[i + 1], stops[i] = stops[i], stops[i + 1]
            self._changed()
        elif action == "remove":
            removed = stops.pop(i)
            self.app.set_status(f"{removed.customer.title} er tatt ut av ruten (fortsatt avkrysset).")
            self.recompute(points_changed=False, optimise=False)
            self.request_line()

    def move_stop(self, src: int, dst: int) -> None:
        if self.plan is None:
            return
        stop = self.plan.stops.pop(src)
        self.plan.stops.insert(dst, stop)
        self._changed()

    def edit_visit(self, i: int) -> None:
        if self.plan is None:
            return
        stop = self.plan.stops[i]
        value = simpledialog.askinteger("Besøkstid", f"Minutter hos {stop.customer.title}:",
                                        initialvalue=self.plan.visit(stop), minvalue=0, maxvalue=600, parent=self)
        if value is not None:
            stop.visit_minutes = None if value == self.plan.visit_minutes else value
            self.render()

    # --- showing ------------------------------------------------------------------------

    def render(self) -> None:
        p = self.plan
        if p is None:
            self.show_empty()
            return
        for w in self.action_widgets:
            w.state(["!disabled"] if p.stops else ["disabled"])
        self.clear_button.state(["!disabled"])
        self.title.configure(text=f"Rute – {len(p.stops)} stopp" + (f" · «{p.name}»" if p.name else ""))
        table = self.table or routes.TravelTable(note="")
        sched = routes.schedule(p, table)
        self.stops.show(sched.stops)
        if p.stops:
            self.totals.configure(text=f"{len(p.stops)} stopp · {sched.drive_m / 1000:.0f} km · "
                                       f"{routes.duration_text(sched.drive_s)} kjøring · ferdig {sched.finish:%H:%M}")
        else:
            self.totals.configure(text="Ingen stopp med koordinater.")
        if self.fastest_s is not None and self.fastest_key == self._key() and p.stops:
            current = routes.drive_seconds(p, table)
            diff = current - self.fastest_s
            self.diff.configure(text=routes.difference_text(current, self.fastest_s),
                                foreground=theme.AMBER if diff > 59 else theme.ACCENT)
        else:
            self.diff.configure(text="Regner ut raskeste rekkefølge …" if p.stops else "", foreground=theme.MUTED)
        label = table.source_label(p.points(), p.start is None) if self.table else "henter …"
        note = table.note if self.table else ""
        self.source.configure(text=f"Kjøretider: {label}" + (f" – {note}" if note else ""),
                              foreground=theme.AMBER if ESTIMATE_LABEL.lower() in label.lower() else theme.MUTED)
        if self.missing:
            names = ", ".join(c.title for c in self.missing)
            width = max(self.missing_frame.winfo_width() - 140, 120)
            self.missing_label.configure(text=truncate(theme.Fonts.base, f"{len(self.missing)} uten koordinater: {names}",
                                                       width))
            self.missing_frame.grid(row=7, column=0, sticky="ew", pady=(4, 0))
        else:
            self.missing_frame.grid_remove()
        self._draw_map(refit=False)
        self.after_idle(self._resized)
        self.app.route_changed()

    def _draw_map(self, refit: bool) -> None:
        p = self.plan
        if p is None or not self.map.route_tab_active():
            return
        stops = [(s.customer.id, s.customer.lat, s.customer.lon, s.customer.title) for s in p.stops]
        end = p.end_place()
        line = self.line if self.line and self._line_key == self._points_key() else self._straight()
        self.map.show_route(p.start.point if p.start else None, stops, end.point if end and p.stops else None, line,
                            refit=refit)

    def _points_key(self) -> tuple:
        return tuple(routes.plan_points(self.plan)[0]) if self.plan else ()

    def _straight(self) -> list[tuple[float, float]]:
        return routes.plan_points(self.plan)[0] if self.plan else []

    _line_key: tuple = ()

    def request_line(self) -> None:
        """The road line: from the cache, or OpenRouteService (worker); straight lines meanwhile or without."""
        if self.plan is None or not self.plan.stops:
            return
        pts = routes.plan_points(self.plan)[0]
        key = tuple(pts)
        if self.table and self.table.source_label(self.plan.points(), self.plan.start is None) == ESTIMATE_LABEL:
            self.line, self._line_key = None, ()
            self._draw_map(refit=False)
            return
        cached = routes.cached_geometry(self.app.conn, pts)
        if cached:
            self.line, self._line_key = cached, key
            self._draw_map(refit=False)
            return
        service = self._service()
        if service is None or len(pts) < 2:
            return

        def done(line, err) -> None:
            if err is not None or not line or self.plan is None or tuple(routes.plan_points(self.plan)[0]) != key:
                return
            routes.store_geometry(self.app.conn, pts, line)
            self.line, self._line_key = line, key
            self._draw_map(refit=False)

        self.worker.submit(_directions, done, service, pts)

    def tab_shown(self) -> None:
        self._draw_map(refit=True)

    # --- missing coordinates ------------------------------------------------------------

    def geocode_missing(self) -> None:
        if self.missing:
            self.app._start_geocoding(list(self.missing), "")

    # --- exports and saving -------------------------------------------------------------

    def _links(self) -> list[routes.LinkPart]:
        per = routes.GOOGLE_WAYPOINTS_MOBILE if self.app.settings.get("google_links") == "mobil" else \
            routes.GOOGLE_WAYPOINTS_PC
        return routes.google_links(*routes.plan_points(self.plan), per_link=per) if self.plan else []  # type: ignore[arg-type]

    def _fill_export_menu(self) -> None:
        m = self.export_menu
        m.delete(0, "end")
        links = self._links()
        for part in links:
            m.add_command(label=f"Åpne i Google Maps – {part.label}", command=lambda u=part.url: webbrowser.open(u))
        for part in links:
            m.add_command(label=f"Kopier lenke – {part.label}", command=lambda u=part.url: self._copy_link(u))
        if links:
            m.add_separator()
        m.add_command(label="Kjøreliste (PDF)…", command=self.export_pdf)
        m.add_command(label="Eksporter rute til Excel…", command=lambda: self._export("xlsx"))
        m.add_command(label="Eksporter rute som GPX…", command=lambda: self._export("gpx"))
        m.add_command(label="Eksporter rute som KML…", command=lambda: self._export("kml"))

    def _copy_link(self, url: str) -> None:
        copy_text(self, url)
        self.app.set_status("Lenken er kopiert.")

    def _filename(self, ext: str) -> str | None:
        p = self.plan
        base = re.sub(r"[^\w\- ]+", "", p.name).strip() if p and p.name else ""
        initial = f"Rute_{base or p.date}.{ext}" if p else f"Rute.{ext}"
        types = {"pdf": ("PDF", "*.pdf"), "xlsx": ("Excel", "*.xlsx"), "gpx": ("GPX", "*.gpx"), "kml": ("KML", "*.kml")}
        self.app.paths.export_dir.mkdir(parents=True, exist_ok=True)
        return filedialog.asksaveasfilename(parent=self, title="Lagre rute", defaultextension=f".{ext}",
                                            initialdir=str(self.app.paths.export_dir), initialfile=initial,
                                            filetypes=[types[ext]]) or None

    def _sched(self) -> routes.Schedule:
        return routes.schedule(self.plan, self.table or routes.TravelTable())  # type: ignore[arg-type]

    def export_pdf(self) -> None:
        from .. import route_pdf

        if not self.plan or not self.plan.stops:
            return
        path = self._filename("pdf")
        if not path:
            return
        label = (self.table or routes.TravelTable()).source_label(self.plan.points(), self.plan.start is None)
        try:
            out = route_pdf.write_driving_list(path, self.plan, self._sched(), self._links(), label,
                                               made_by=self.app.user_name())
        except Exception as exc:  # noqa: BLE001 - file locked, disk full …
            show_errors(self, [f"Kunne ikke lage PDF:\n{exc}"], "Kjøreliste")
            return
        self.app.set_status(f"Kjøreliste lagret: {out.name}")
        open_path(out)

    def _export(self, kind: str) -> None:
        if not self.plan or not self.plan.stops:
            return
        path = self._filename(kind)
        if not path:
            return
        try:
            from pathlib import Path

            if kind == "xlsx":
                out = routes.export_excel(path, self.plan, self._sched(), self._links())
            else:
                text = routes.export_gpx(self.plan, self.line) if kind == "gpx" else routes.export_kml(self.plan,
                                                                                                       self.line)
                out = Path(path)
                out.write_text(text, encoding="utf-8")
        except OSError as exc:
            show_errors(self, [f"Kunne ikke lagre filen:\n{exc}"], "Eksporter rute")
            return
        self.app.set_status(f"Ruten er lagret: {out.name}")

    def save_route(self) -> None:
        if not self.plan or not self.plan.stops:
            return
        name = simpledialog.askstring("Lagre rute", "Navn på ruten:", initialvalue=self.plan.name or
                                      f"Rute {validation.format_date(self.plan.date)}", parent=self)
        if not name or not name.strip():
            return
        self.plan.name = " ".join(name.split())
        routes.save_route(self.app.conn, self.plan)
        self.render()
        self.app.set_status(f"Ruten «{self.plan.name}» er lagret.")

    def open_saved(self) -> None:
        from .dialogs.routes_dialog import RoutesDialog

        RoutesDialog(self.app, self)

    def mark_visited(self) -> None:
        p = self.plan
        if not p or not p.stops:
            return
        when = validation.format_date(p.date)
        if not messagebox.askyesno("Marker som besøkt", f"Lage en oppføring «Besøk» datert {when} i kontaktloggen "
                                   f"for alle {len(p.stops)} stoppene på ruten?", parent=self):
            return
        n = routes.mark_visited(self.app.conn, p, self.app.lk, user=self.app.user_name())
        self.app.card.reload_log()
        self.app.set_status(f"Besøk {when} er lagt i kontaktloggen for {n} kunde(r).")


def _find_places(lookups: list[tuple[str, str]]):
    """Worker: look up start/end addresses at Kartverket."""
    from ..geocode import Geocoder

    g = Geocoder()
    return [(which, text, g.find_place(text)) for which, text in lookups]


def _directions(service: OpenRouteService, pts):
    return service.directions(pts)
