"""The map panel in the right column: an embedded OpenStreetMap map (tkintermapview) with a pin for every
customer in the current selection that has coordinates.

Pins: the open customer = orange ring, ticked = filled green, others = green outline. Clicking a pin opens
that customer. Without internet the panel says so; the rest of the app keeps working.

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

from .. import __version__
from ..geocode import google_maps_url
from ..models import Customer
from . import theme

if TYPE_CHECKING:
    from .app_window import MainWindow

TILE_SERVER = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = f"Kundedatabase/{__version__} (+https://github.com/jwestpla/kundedatabase)"
WORKERS = 2
TILE_CACHE = 2500
NORWAY = (64.6, 13.0, 4)
OFFLINE_TEXT = ("Kartet kan ikke hentes – sjekk internettforbindelsen.\n"
                "Resten av programmet virker som vanlig.")
PIN_OTHER, PIN_CHECKED, PIN_OPEN = "other", "checked", "open"


def _make_view_class():
    """SafeMapView, defined on first use so the app starts (and tests run) without importing tkintermapview."""
    import requests
    from PIL import Image, ImageTk, UnidentifiedImageError
    from tkintermapview import TkinterMapView

    class SafeMapView(TkinterMapView):
        def __init__(self, *args, **kwargs):
            self._slots = itertools.count()
            self.last_ok = 0.0
            self.last_error = 0.0
            super().__init__(*args, user_agent=USER_AGENT, **kwargs)
            self.set_tile_server(TILE_SERVER, max_zoom=19)

        # --- worker threads: network and PIL only -----------------------------------
        def pre_cache(self):  # tiles are loaded when needed only
            return

        def _download(self, zoom: int, x: int, y: int, session):
            url = self.tile_server.replace("{x}", str(x)).replace("{y}", str(y)).replace("{z}", str(zoom))
            try:
                response = session.get(url, timeout=(5, 15))
                if response.status_code == 404:
                    self.last_ok = time.monotonic()
                    return None
                response.raise_for_status()
                image = Image.open(io.BytesIO(response.content))
                image.load()
                self.last_ok = time.monotonic()
                return image
            except (requests.RequestException, UnidentifiedImageError, OSError):
                self.last_error = time.monotonic()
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
                image = self.get_tile_image_from_cache(zoom, x, y)
                if image is False:
                    image = self._download(zoom, x, y, session)
                    if image is False:
                        time.sleep(1.0)  # offline: don't hammer
                        continue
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

    return SafeMapView


def pin_images(master: tk.Misc) -> dict[str, object]:
    """The three pin icons, drawn smooth with PIL (4× then scaled down)."""
    from PIL import Image, ImageDraw, ImageTk

    def circle(size: int, fill: str, outline: str, width: int) -> object:
        k = 4
        img = Image.new("RGBA", (size * k, size * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((k, k, size * k - k, size * k - k), fill=fill, outline=outline, width=width * k)
        return ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS), master=master)

    return {PIN_OTHER: circle(14, "#FFFFFF", theme.ACCENT, 2),
            PIN_CHECKED: circle(14, theme.ACCENT, "#FFFFFF", 2),
            PIN_OPEN: circle(22, "#FFFFFF", theme.ORANGE, 5)}


def route_points(customers: list[Customer], limit: int = 10) -> list[Customer]:
    return [c for c in customers if c.has_coordinates][:limit]


class MapPanel(tk.Frame):
    def __init__(self, master, app: MainWindow):
        super().__init__(master, background=theme.PANEL, padx=theme.PAD, pady=theme.PAD)
        self.app = app
        self.view = None
        self.error: str | None = None
        self.markers: dict[int, tuple[str, object]] = {}
        self.ids_shown: frozenset[int] = frozenset()
        self.customers: list[Customer] = []
        self.current: int | None = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.header = ttk.Label(self, text="", style="Muted.TLabel")
        self.header.grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.holder = tk.Frame(self, background=theme.BG, highlightthickness=1, highlightbackground=theme.BORDER)
        self.holder.grid(row=1, column=0, sticky="nsew")
        self.holder.rowconfigure(0, weight=1)
        self.holder.columnconfigure(0, weight=1)
        self.message = tk.Label(self.holder, text="", background="#FFF6E5", foreground=theme.AMBER,
                                font=theme.Fonts.base, justify="left", padx=10, pady=8, wraplength=320)
        self.popup = tk.Frame(self.holder, background=theme.PANEL, highlightthickness=1,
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
        tk.Label(self.holder, text="© OpenStreetMap-bidragsytere", background="#FFFFFF", foreground=theme.MUTED,
                 font=theme.Fonts.small, padx=3).place(relx=1.0, rely=1.0, anchor="se")

        legend = tk.Frame(self, background=theme.PANEL)
        legend.grid(row=2, column=0, sticky="w", pady=(8, 4))
        self.legend_frame = legend
        buttons = tk.Frame(self, background=theme.PANEL)
        buttons.grid(row=3, column=0, sticky="ew")
        buttons.columnconfigure((0, 1), weight=1, uniform="b")
        ttk.Button(buttons, text="Åpne stort kart", command=app.show_big_map).grid(row=0, column=0, sticky="ew",
                                                                                padx=(0, 4))
        ttk.Button(buttons, text="Eksporter KML", command=app.export_kml).grid(row=0, column=1, sticky="ew",
                                                                            padx=(4, 0))
        ttk.Button(buttons, text="Rute i Google Maps (avkryssede, maks 10)", command=app.route_in_google).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.images: dict[str, object] = {}

    # --- Creating the map (only when the panel is first shown) --------------------

    def ensure_view(self) -> None:
        if self.view is not None or self.error:
            return
        try:
            view_class = _make_view_class()
            self.images = pin_images(self)
            self.view = view_class(self.holder, width=380, height=400, corner_radius=0, bg_color=theme.BG)
        except Exception as exc:  # noqa: BLE001 - a missing package must not stop the app
            self.error = f"Kartet kan ikke vises: {exc}"
            self.message.configure(text=self.error)
            self.message.place(relx=0.5, rely=0.5, anchor="center")
            return
        self.view.grid(row=0, column=0, sticky="nsew")
        self.view.set_position(*NORWAY[:2])
        self.view.set_zoom(NORWAY[2])
        self._build_legend()
        self.message.lift()
        self.popup.lift()
        self.after(1500, self._watch_network)

    def _build_legend(self) -> None:
        for key, text in ((PIN_OPEN, "Åpen kunde"), (PIN_CHECKED, "Avkrysset"), (PIN_OTHER, "I utvalget")):
            tk.Label(self.legend_frame, image=self.images[key], background=theme.PANEL).pack(side="left")
            ttk.Label(self.legend_frame, text=text, style="Small.TLabel").pack(side="left", padx=(3, 12))

    def _watch_network(self) -> None:
        if self.view is None or not self.winfo_exists():
            return
        v = self.view
        offline = v.last_error > v.last_ok and time.monotonic() - v.last_error < 20
        if offline:
            self.message.configure(text=OFFLINE_TEXT)
            self.message.place(relx=0.5, rely=0.0, anchor="n", y=10)
            self.message.lift()
        else:
            self.message.place_forget()
        self.after(1500, self._watch_network)

    # --- Pins ---------------------------------------------------------------------

    def show(self, customers: list[Customer], checked: set[int], current: int | None) -> None:
        """The customers in the current selection; refit the view when the set of customers changed."""
        self.customers = customers
        self.current = current
        with_coords = [c for c in customers if c.has_coordinates]
        self.header.configure(text=f"{len(with_coords)} av {len(customers)} i utvalget har koordinater")
        if self.view is None:
            return
        wanted = {c.id: (PIN_OPEN if c.id == current else PIN_CHECKED if c.id in checked else PIN_OTHER, c)
                  for c in with_coords}
        for cid in list(self.markers):
            kind, marker = self.markers[cid]
            if cid not in wanted or wanted[cid][0] != kind or self._moved(marker, wanted[cid][1]):
                self._remove(marker)
                del self.markers[cid]
        for cid, (kind, c) in sorted(wanted.items(), key=lambda kv: kv[1][0] == PIN_OPEN):
            if cid not in self.markers:
                marker = self.view.set_marker(c.lat, c.lon, text=None, icon=self.images[kind],
                                              command=lambda _m, i=cid: self.app.open_customer(i), data=cid)
                self.markers[cid] = (kind, marker)
        if current in self.markers:
            self._remove(self.markers[current][1])
            c = wanted[current][1]
            self.markers[current] = (PIN_OPEN, self.view.set_marker(  # drawn last = on top
                c.lat, c.lon, icon=self.images[PIN_OPEN], command=lambda _m, i=current: self.app.open_customer(i)))
        ids = frozenset(wanted)
        if ids != self.ids_shown:
            self.ids_shown = ids
            self.fit([w[1] for w in wanted.values()])
        self._show_popup()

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

    @staticmethod
    def _moved(marker, c: Customer) -> bool:
        return tuple(marker.position) != (c.lat, c.lon)

    def fit(self, customers: list[Customer]) -> None:
        if self.view is None:
            return
        if not customers:
            self.view.set_position(*NORWAY[:2])
            self.view.set_zoom(NORWAY[2])
            return
        lats = [c.lat for c in customers]
        lons = [c.lon for c in customers]
        if len(customers) == 1 or (max(lats) - min(lats) < 0.01 and max(lons) - min(lons) < 0.01):
            self.view.set_position(sum(lats) / len(lats), sum(lons) / len(lons))
            self.view.set_zoom(12)
            return
        pad_lat = (max(lats) - min(lats)) * 0.12 + 0.01
        pad_lon = (max(lons) - min(lons)) * 0.12 + 0.01
        self.view.fit_bounding_box((max(lats) + pad_lat, min(lons) - pad_lon),  # type: ignore[operator]
                                   (min(lats) - pad_lat, max(lons) + pad_lon))  # type: ignore[operator]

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
        c = next((x for x in self.customers if x.id == self.current), None)
        if c is None or not c.has_coordinates or self.view is None:
            self.popup.place_forget()
            return
        self.popup_title.configure(text=c.title)
        self.popup_place.configure(text=" ".join(filter(None, (c.postcode, c.place))) or c.address or "")
        self.popup.place(x=8, y=8, anchor="nw")
        self.popup.lift()

    def _open_google(self) -> None:
        c = next((x for x in self.customers if x.id == self.current), None)
        url = google_maps_url(c) if c else None
        if url:
            webbrowser.open(url)

    def stop(self) -> None:
        """Stop the tile threads (when the panel is hidden for good or the app closes)."""
        if self.view is not None:
            self.view.running = False

