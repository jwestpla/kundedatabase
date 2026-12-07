"""The right column: tabs Kart | Rute around one embedded map (tkintermapview).

The map shows a pin for every customer in the current selection that has coordinates: the open customer =
orange, ticked = dark green, others = light green; all with a white border. Hovering shows the name, clicking
opens the customer. With a route (the Rute tab) it shows numbered pins in route order and the route line
instead. The map widget is placed in whichever tab is shown (grid(in_=…)), so both tabs share it.

Map sources (map_sources): Kartverket topo (default), Kartverket gråtone, OpenStreetMap. When the chosen
source fails, the next one is used and the panel says so. Without internet the panel says that too; the rest
of the app keeps working.

Threads: tkintermapview downloads tiles in background threads and, as shipped, also makes Tk images there
and runs 25 polling threads. SafeMapView keeps the downloads (at most 2 at a time, as the OpenStreetMap tile
policy asks) in threads that never touch Tk, and makes the images on the main thread.
"""

from __future__ import annotations

import io
import itertools
import time
import tkinter as tk
import webbrowser
from tkinter import ttk
from typing import TYPE_CHECKING

from .. import __version__, config, map_sources, repo
from ..geocode import google_maps_url
from ..models import Customer
from . import theme

if TYPE_CHECKING:
    from .app_window import MainWindow

USER_AGENT = f"Kundedatabase/{__version__} (+https://github.com/jwestpla/kundedatabase)"
WORKERS = 2
TILE_CACHE = 2500
NORWAY = (64.6, 13.0, 4)
FAILS_BEFORE_SWITCH = 4
OFFLINE_TEXT = ("Kartet kan ikke hentes – sjekk internettforbindelsen.\n"
                "Resten av programmet virker som vanlig.")
PIN_OTHER, PIN_CHECKED, PIN_OPEN, PIN_START = "other", "checked", "open", "start"
OTHER_FILL = "#7FB08F"


def _make_classes():
    """SafeMapView and MapMarker, defined on first use so the app starts (and tests run) without tkintermapview."""
    import requests
    from PIL import Image, ImageTk, UnidentifiedImageError
    from tkintermapview import TkinterMapView
    from tkintermapview.canvas_position_marker import CanvasPositionMarker

    class SafeMapView(TkinterMapView):
        def __init__(self, *args, **kwargs):
            self._slots = itertools.count()
            self.last_ok = 0.0
            self.last_error = 0.0
            self.ok_count = 0     # since the last source switch
            self.fail_count = 0
            super().__init__(*args, user_agent=USER_AGENT, **kwargs)

        def use_source(self, source: map_sources.MapSource) -> None:
            self.ok_count = self.fail_count = 0
            self.set_tile_server(source.url, max_zoom=source.max_zoom)

        # --- worker threads: network and PIL only -----------------------------------
        def pre_cache(self):  # tiles are loaded when needed only
            return

        def _download(self, zoom: int, x: int, y: int, session):
            if config.offline():
                self.last_error = time.monotonic()
                self.fail_count += 1
                return False
            url = self.tile_server.replace("{x}", str(x)).replace("{y}", str(y)).replace("{z}", str(zoom))
            try:
                response = session.get(url, timeout=(5, 15))
                if response.status_code == 404:  # no tile there (e.g. far out at sea)
                    self.last_ok = time.monotonic()
                    return None
                response.raise_for_status()
                image = Image.open(io.BytesIO(response.content))
                image.load()
                self.last_ok = time.monotonic()
                self.ok_count += 1
                return image
            except (requests.RequestException, UnidentifiedImageError, OSError):
                self.last_error = time.monotonic()
                self.fail_count += 1
                return False

        def load_images_background(self):
            if next(self._slots) >= WORKERS:
                return  # the base class starts 25 of these
            session = requests.Session()
            session.headers["User-Agent"] = USER_AGENT
            while self.running:
                if not self.image_load_queue_tasks:
                    time.sleep(0.05)
                    continue
                try:
                    task = self.image_load_queue_tasks.pop()
                except IndexError:
                    continue
                (zoom, x, y), canvas_tile = task
                if round(self.zoom) != zoom:
                    continue  # zoomed away meanwhile
                server = self.tile_server
                image = self.get_tile_image_from_cache(zoom, x, y)
                if image is False:
                    image = self._download(zoom, x, y, session)
                    if image is False:
                        time.sleep(1.0)  # failing: don't hammer
                        continue
                if server == self.tile_server:
                    self.image_load_queue_results.append(((zoom, x, y), canvas_tile, image))

        # --- main thread ----------------------------------------------------------------
        def update_canvas_tile_images(self):
            while self.image_load_queue_results and self.running:
                (zoom, x, y), canvas_tile, image = self.image_load_queue_results.pop(0)
                if image is None:
                    image = self.empty_tile_image
                elif not isinstance(image, ImageTk.PhotoImage):
                    image = ImageTk.PhotoImage(image)
                    if len(self.tile_image_cache) > TILE_CACHE:
                        for key in list(self.tile_image_cache)[: TILE_CACHE // 4]:
                            del self.tile_image_cache[key]
                    self.tile_image_cache[f"{zoom}{x}{y}"] = image
                if zoom == round(self.zoom):
                    canvas_tile.set_image(image)
            if self.running:
                self.after(30, self.update_canvas_tile_images)

    class MapMarker(CanvasPositionMarker):
        """A pin that shows its name while the mouse is over it."""

        panel: MapPanel | None = None
        hover_text: str = ""

        def mouse_enter(self, event=None):
            super().mouse_enter(event)
            if self.panel is not None and event is not None:
                self.panel.show_tip(self.hover_text, event.x, event.y)

        def mouse_leave(self, event=None):
            super().mouse_leave(event)
            if self.panel is not None:
                self.panel.hide_tip()

    return SafeMapView, MapMarker


def pin_images(master: tk.Misc) -> dict[str, object]:
    """Pin icons, drawn smooth with PIL (4× then scaled down): coloured disc, white border, thin dark edge."""
    from PIL import Image, ImageDraw, ImageTk

    def disc(size: int, fill: str, text: str = "") -> object:
        k = 4
        s = size * k
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((0, 0, s - 1, s - 1), fill=(20, 30, 25, 110))           # dark edge, visible on light maps
        d.ellipse((k, k, s - 1 - k, s - 1 - k), fill="#FFFFFF")            # white border
        b = 3 * k + k
        d.ellipse((b, b, s - 1 - b, s - 1 - b), fill=fill)
        if text:
            from PIL import ImageFont

            font_size = int(s * (0.5 if len(text) < 2 else 0.42))
            try:
                font = ImageFont.load_default(size=font_size)
            except TypeError:  # Pillow < 10.1
                font = ImageFont.load_default()
            d.text((s / 2, s / 2), text, fill="#FFFFFF", font=font, anchor="mm")
        return ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS), master=master)

    images = {PIN_OTHER: disc(18, OTHER_FILL), PIN_CHECKED: disc(18, theme.ACCENT), PIN_OPEN: disc(24, theme.ORANGE),
              PIN_START: disc(24, theme.TEXT, "S")}
    images["_disc"] = disc  # numbered pins are made on demand
    return images


class MapPanel(tk.Frame):
    def __init__(self, master, app: MainWindow):
        super().__init__(master, background=theme.PANEL, padx=theme.PAD, pady=theme.PAD)
        self.app = app
        self.view = None
        self.marker_class = None
        self.error: str | None = None
        self.markers: dict[int, tuple[str, object]] = {}
        self.ids_shown: frozenset[int] = frozenset()
        self.customers: list[Customer] = []
        self.checked: set[int] = set()
        self.current: int | None = None
        self.images: dict[str, object] = {}
        self.numbered: dict[str, object] = {}
        self.route_mode = False
        self.route_markers: list[object] = []
        self.route_path = None
        self.route_points: list[tuple[float, float]] = []
        self.sources: list[map_sources.MapSource] = []
        self.source_index = 0
        self._notice_job: str | None = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self.tabs = ttk.Notebook(self)
        self.tabs.grid(row=0, column=0, sticky="nsew")
        self.kart_tab = ttk.Frame(self.tabs, padding=(0, 8, 0, 0))
        self.tabs.add(self.kart_tab, text="Kart")
        self.kart_tab.columnconfigure(0, weight=1)
        self.kart_tab.rowconfigure(1, weight=1)

        head = tk.Frame(self.kart_tab, background=theme.PANEL)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        head.columnconfigure(0, weight=1)
        self.header = ttk.Label(head, text="", style="Muted.TLabel")
        self.header.grid(row=0, column=0, sticky="w")
        self.source_var = tk.StringVar(self)
        self.source_combo = ttk.Combobox(head, textvariable=self.source_var, state="readonly", width=17,
                                         values=[s.label for s in map_sources.SOURCES.values()])
        self.source_combo.grid(row=0, column=1, sticky="e")
        self.source_combo.bind("<<ComboboxSelected>>", lambda _e: self.choose_source(self.source_var.get()))
        self.kart_slot = tk.Frame(self.kart_tab, background=theme.PANEL)
        self.kart_slot.grid(row=1, column=0, sticky="nsew")

        # The map area belongs to this panel and is placed into a tab's slot; lifted above the notebook.
        self.map_area = tk.Frame(self, background=theme.BG, highlightthickness=1, highlightbackground=theme.BORDER)
        self.map_area.rowconfigure(0, weight=1)
        self.map_area.columnconfigure(0, weight=1)
        self.message = tk.Label(self.map_area, text="", background="#FFF6E5", foreground=theme.AMBER,
                                font=theme.Fonts.base, justify="left", padx=10, pady=8, wraplength=320)
        self.notice = tk.Label(self.map_area, text="", background="#FFF6E5", foreground=theme.AMBER,
                               font=theme.Fonts.small, justify="left", padx=8, pady=4, wraplength=320)
        self.popup = tk.Frame(self.map_area, background=theme.PANEL, highlightthickness=1,
                              highlightbackground=theme.BORDER, padx=8, pady=6)
        self.popup_title = tk.Label(self.popup, text="", background=theme.PANEL, font=theme.Fonts.bold, anchor="w",
                                    justify="left")
        self.popup_title.pack(anchor="w")
        self.popup_place = tk.Label(self.popup, text="", background=theme.PANEL, foreground=theme.MUTED,
                                    font=theme.Fonts.small, anchor="w")
        self.popup_place.pack(anchor="w")
        link = tk.Label(self.popup, text="Åpne i Google Maps", background=theme.PANEL, foreground=theme.ACCENT,
                        font=theme.Fonts.small, cursor="hand2")
        link.pack(anchor="w", pady=(2, 0))
        link.bind("<Button-1>", lambda _e: self._open_google())
        self.attribution = tk.Label(self.map_area, text="", background="#FFFFFF", foreground=theme.MUTED,
                                    font=theme.Fonts.small, padx=3)
        self.attribution.place(relx=1.0, rely=1.0, anchor="se")

        legend = tk.Frame(self.kart_tab, background=theme.PANEL)
        legend.grid(row=2, column=0, sticky="w", pady=(8, 4))
        self.legend_frame = legend
        buttons = tk.Frame(self.kart_tab, background=theme.PANEL)
        buttons.grid(row=3, column=0, sticky="ew")
        buttons.columnconfigure((0, 1), weight=1, uniform="b")
        self.fit_button = ttk.Button(buttons, text="Vis alle", command=self.fit_all)
        self.fit_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.center_button = ttk.Button(buttons, text="Sentrer på valgt kunde", command=self.center_current)
        self.center_button.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        ttk.Button(buttons, text="Åpne stort kart", command=app.show_big_map).grid(row=1, column=0, sticky="ew",
                                                                                padx=(0, 4), pady=(6, 0))
        ttk.Button(buttons, text="Eksporter KML", command=app.export_kml).grid(row=1, column=1, sticky="ew",
                                                                            padx=(4, 0), pady=(6, 0))
        self.rute_tab = ttk.Frame(self.tabs, padding=(0, 8, 0, 0))
        self.tabs.add(self.rute_tab, text="Rute")
        self.rute_tab.columnconfigure(0, weight=1)
        self.rute_tab.rowconfigure(0, weight=1)
        from .route_panel import RoutePanel

        self.route_panel = RoutePanel(self.rute_tab, app, self)
        self.route_panel.grid(row=0, column=0, sticky="nsew")
        self.tabs.bind("<<NotebookTabChanged>>", lambda _e: self._tab_changed())
        self.place_map(self.kart_slot)

    # --- Tabs ---------------------------------------------------------------------

    def route_tab_active(self) -> bool:
        return self.tabs.select() == str(self.rute_tab)

    def show_route_tab(self) -> None:
        if not self.route_tab_active():
            self.tabs.select(self.rute_tab)
        else:
            self._tab_changed()

    def _tab_changed(self) -> None:
        if self.route_tab_active():
            self.place_map(self.route_panel.map_slot)
            self.route_panel.tab_shown()
        else:
            self.place_map(self.kart_slot)
            self.clear_route()

    # --- Placing the shared map ---------------------------------------------------

    def place_map(self, slot: tk.Misc) -> None:
        self.map_area.grid_forget()
        self.map_area.grid(in_=slot, row=0, column=0, sticky="nsew")
        slot.rowconfigure(0, weight=1)
        slot.columnconfigure(0, weight=1)
        self.map_area.lift()

    # --- Creating the map (only when the panel is first shown) --------------------

    def ensure_view(self) -> None:
        if self.view is not None or self.error:
            return
        try:
            view_class, self.marker_class = _make_classes()
            self.images = pin_images(self)
            self.view = view_class(self.map_area, width=380, height=400, corner_radius=0, bg_color=theme.BG)
        except Exception as exc:  # noqa: BLE001 - a missing package must not stop the app
            self.error = f"Kartet kan ikke vises: {exc}"
            self.message.configure(text=self.error)
            self.message.place(relx=0.5, rely=0.5, anchor="center")
            return
        self.view.grid(row=0, column=0, sticky="nsew")
        self.set_sources(repo.get_setting(self.app.conn, "map_source", map_sources.DEFAULT))
        self.view.set_position(*NORWAY[:2])
        self.view.set_zoom(NORWAY[2])
        self._build_legend()
        for w in (self.message, self.notice, self.popup, self.attribution):
            w.lift()
        self.after(1500, self._watch_network)

    def _build_legend(self) -> None:
        for key, text in ((PIN_OPEN, "Åpen kunde"), (PIN_CHECKED, "Avkrysset"), (PIN_OTHER, "I utvalget")):
            tk.Label(self.legend_frame, image=self.images[key], background=theme.PANEL).pack(side="left")
            ttk.Label(self.legend_frame, text=text, style="Small.TLabel").pack(side="left", padx=(3, 12))

    # --- Map sources and fallback -------------------------------------------------

    def set_sources(self, first: str | None) -> None:
        self.sources = map_sources.fallback_order(first)
        self.source_index = 0
        self._use(self.sources[0])

    def _use(self, source: map_sources.MapSource) -> None:
        self.source_var.set(source.label)
        self.attribution.configure(text=source.attribution)
        if self.view is not None:
            self.view.use_source(source)

    def choose_source(self, label: str) -> None:
        src = map_sources.by_label(label)
        if src is None:
            return
        repo.save_settings(self.app.conn, {"map_source": src.key})
        self.message.place_forget()
        self.set_sources(src.key)

    def _show_notice(self, text: str) -> None:
        self.notice.configure(text=text)
        self.notice.place(relx=0.5, rely=1.0, anchor="s", y=-24)
        self.notice.lift()
        if self._notice_job:
            self.after_cancel(self._notice_job)
        self._notice_job = self.after(8000, self.notice.place_forget)

    def _watch_network(self) -> None:
        if self.view is None or not self.winfo_exists():
            return
        v = self.view
        if v.ok_count == 0 and v.fail_count >= FAILS_BEFORE_SWITCH:
            if self.source_index + 1 < len(self.sources):
                failed = self.sources[self.source_index]
                self.source_index += 1
                nxt = self.sources[self.source_index]
                self._use(nxt)
                self._show_notice(f"{failed.label} svarer ikke – viser {nxt.label}.")
            else:
                self.message.configure(text=OFFLINE_TEXT)
                self.message.place(relx=0.5, rely=0.0, anchor="n", y=10)
                self.message.lift()
        elif v.ok_count:
            self.message.place_forget()
        self.after(1500, self._watch_network)

    # --- Hover tip ----------------------------------------------------------------

    def show_tip(self, text: str, x: int, y: int) -> None:
        if self.view is None or not text:
            return
        c = self.view.canvas
        c.delete("kd_tip")
        t = c.create_text(x + 12, y - 10, text=text, anchor="sw", font=theme.Fonts.small, fill=theme.TEXT,
                          tags=("kd_tip",))
        x0, y0, x1, y1 = c.bbox(t)
        r = c.create_rectangle(x0 - 5, y0 - 3, x1 + 5, y1 + 3, fill="#FFFFFF", outline=theme.BORDER, tags=("kd_tip",))
        c.tag_lower(r, t)

    def hide_tip(self) -> None:
        if self.view is not None:
            self.view.canvas.delete("kd_tip")

    # --- Pins ---------------------------------------------------------------------

    def _add_marker(self, lat: float, lon: float, icon, title: str, customer_id: int | None):
        m = self.marker_class(self.view, (lat, lon), icon=icon,  # type: ignore[misc]
                              command=(lambda _m, i=customer_id: self.app.open_customer(i)) if customer_id else
                              (lambda _m: None), data=customer_id)
        m.panel = self
        m.hover_text = title
        m.draw()
        self.view.canvas_marker_list.append(m)  # type: ignore[union-attr]
        return m

    def show(self, customers: list[Customer], checked: set[int], current: int | None) -> None:
        """The customers in the current selection; refit the view when the set of customers changed."""
        self.customers = customers
        self.checked = checked
        self.current = current
        with_coords = [c for c in customers if c.has_coordinates]
        self.header.configure(text=f"{len(with_coords)} av {len(customers)} i utvalget har koordinater")
        self.center_button.state(["!disabled"] if self._current_customer() else ["disabled"])
        if self.view is None or self.route_mode:
            self._show_popup()
            return
        wanted = {c.id: (PIN_OPEN if c.id == current else PIN_CHECKED if c.id in checked else PIN_OTHER, c)
                  for c in with_coords}
        for cid in list(self.markers):
            kind, marker = self.markers[cid]
            if cid not in wanted or wanted[cid][0] != kind or self._moved(marker, wanted[cid][1]):
                self._remove(marker)
                del self.markers[cid]
        order = {PIN_OTHER: 0, PIN_CHECKED: 1, PIN_OPEN: 2}  # the open customer is drawn last = on top
        for cid, (kind, c) in sorted(wanted.items(), key=lambda kv: order[kv[1][0]]):
            if cid not in self.markers:
                self.markers[cid] = (kind, self._add_marker(c.lat, c.lon, self.images[kind], c.title, cid))  # type: ignore[arg-type]
        if current in self.markers:
            self._raise(self.markers[current][1])
        ids = frozenset(wanted)
        if ids != self.ids_shown:
            self.ids_shown = ids
            self.fit([(c.lat, c.lon) for _k, c in wanted.values()])  # type: ignore[misc]
        self._show_popup()

    def _raise(self, marker) -> None:
        if marker.canvas_icon is not None:
            self.view.canvas.tag_raise(marker.canvas_icon)  # type: ignore[union-attr]

    def _remove(self, marker) -> None:
        """Delete a marker. (tkintermapview's marker.delete() calls canvas.update(), which runs other events in
        the middle of ours and is slow with many pins.)"""
        markers = self.view.canvas_marker_list  # type: ignore[union-attr]
        if marker in markers:
            markers.remove(marker)
        canvas = self.view.canvas  # type: ignore[union-attr]
        for item in (marker.polygon, marker.big_circle, marker.canvas_text, marker.canvas_icon, marker.canvas_image):
            if item is not None:
                canvas.delete(item)
        marker.polygon = marker.big_circle = marker.canvas_text = marker.canvas_icon = marker.canvas_image = None
        marker.deleted = True

    def _clear_selection_markers(self) -> None:
        for _kind, marker in self.markers.values():
            self._remove(marker)
        self.markers.clear()
        self.ids_shown = frozenset()

    @staticmethod
    def _moved(marker, c: Customer) -> bool:
        return tuple(marker.position) != (c.lat, c.lon)

    def fit(self, points: list[tuple[float, float]]) -> None:
        if self.view is None:
            return
        if not points:
            self.view.set_position(*NORWAY[:2])
            self.view.set_zoom(NORWAY[2])
            return
        lats = [p[0] for p in points]
        lons = [p[1] for p in points]
        if len(points) == 1 or (max(lats) - min(lats) < 0.01 and max(lons) - min(lons) < 0.01):
            self.view.set_position(sum(lats) / len(lats), sum(lons) / len(lons))
            self.view.set_zoom(12)
            return
        pad_lat = (max(lats) - min(lats)) * 0.12 + 0.01
        pad_lon = (max(lons) - min(lons)) * 0.12 + 0.01
        self.view.fit_bounding_box((max(lats) + pad_lat, min(lons) - pad_lon), (min(lats) - pad_lat, max(lons) + pad_lon))

    def fit_all(self) -> None:
        if self.route_mode:
            self.fit(self.route_points)
        else:
            self.fit([(c.lat, c.lon) for c in self.customers if c.has_coordinates])  # type: ignore[misc]

    def _current_customer(self) -> Customer | None:
        c = self.app.current_customer()
        return c if c is not None and c.has_coordinates else None

    def center_current(self) -> None:
        c = self._current_customer()
        if self.view is None or c is None:
            return
        self.view.set_position(c.lat, c.lon)
        if self.view.zoom < 12:
            self.view.set_zoom(12)

    def focus_customer(self, c: Customer | None) -> None:
        """Pan to the open customer when it is outside the visible part of the map."""
        if self.view is None or c is None or not c.has_coordinates:
            return
        try:
            top_left = self.view.convert_canvas_coords_to_decimal_coords(0, 0)
            bottom_right = self.view.convert_canvas_coords_to_decimal_coords(self.view.winfo_width(),
                                                                             self.view.winfo_height())
        except Exception:  # noqa: BLE001 - not drawn yet
            return
        inside = bottom_right[0] <= c.lat <= top_left[0] and top_left[1] <= c.lon <= bottom_right[1]  # type: ignore[operator]
        if not inside:
            self.view.set_position(c.lat, c.lon)

    def _show_popup(self) -> None:
        c = next((x for x in self.customers if x.id == self.current), None) or self.app.current_customer()
        if c is None or not c.has_coordinates or self.view is None:
            self.popup.place_forget()
            return
        self.popup_title.configure(text=c.title)
        self.popup_place.configure(text=" ".join(filter(None, (c.postcode, c.place))) or c.address or "")
        self.popup.place(x=8, y=8, anchor="nw")
        self.popup.lift()

    def _open_google(self) -> None:
        c = self.app.current_customer()
        url = google_maps_url(c) if c else None
        if url:
            webbrowser.open(url)

    # --- Route --------------------------------------------------------------------

    def _number_pin(self, n: int):
        key = str(n)
        if key not in self.numbered:
            self.numbered[key] = self.images["_disc"](24, theme.ACCENT, key)  # type: ignore[operator]
        return self.numbered[key]

    def show_route(self, start: tuple[float, float] | None, stops: list[tuple[int, float, float, str]],
                   end: tuple[float, float] | None, line: list[tuple[float, float]], refit: bool = True) -> None:
        """Numbered pins in route order (start = S) and the route line, instead of the selection pins."""
        if self.view is None:
            return
        self.route_mode = True
        self._clear_selection_markers()
        self._clear_route_drawing()
        if len(line) >= 2:
            self.route_path = self.view.set_path(line, color=theme.ACCENT, width=4)
        points: list[tuple[float, float]] = []
        if start:
            self.route_markers.append(self._add_marker(start[0], start[1], self.images[PIN_START], "Start", None))
            points.append(start)
        if end and end != start:
            self.route_markers.append(self._add_marker(end[0], end[1], self.images[PIN_START], "Slutt", None))
            points.append(end)
        for n, (cid, lat, lon, title) in enumerate(stops, start=1):
            self.route_markers.append(self._add_marker(lat, lon, self._number_pin(n), f"{n}. {title}", cid))
            points.append((lat, lon))
        self.route_points = points
        if refit:
            self.fit(points)
        self._show_popup()

    def _clear_route_drawing(self) -> None:
        for m in self.route_markers:
            self._remove(m)
        self.route_markers = []
        if self.route_path is not None:
            self.route_path.delete()
            self.route_path = None

    def clear_route(self) -> None:
        if not self.route_mode:
            return
        self.route_mode = False
        self._clear_route_drawing()
        self.route_points = []
        self.show(self.customers, self.checked, self.current)

    def stop(self) -> None:
        """Stop the tile threads (when the app closes)."""
        if self.view is not None:
            self.view.running = False
