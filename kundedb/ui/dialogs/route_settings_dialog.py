"""Innstillinger → Ruteplanlegging: the OpenRouteService key (with "Test nøkkel"), the start address (looked up
at Kartverket), default visit length and departure, and how Google Maps links are split.

The key is stored only in the settings table of the local database (data folder). It is shown masked, sent only
in the Authorization header, and never written to the log.
"""

from __future__ import annotations

import re
import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING

from ... import repo
from ...geocode import Geocoder, GeocodeUnavailable
from ...routing_service import OpenRouteService, RoutingError
from .. import theme
from ..worker import Worker
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow

HELP = ("Gratis nøkkel: gå til openrouteservice.org, velg «Sign up» og lag en konto. I «Dashboard» finner du "
        "nøkkelen (API key / token) – kopier den hit og trykk «Test nøkkel». Uten nøkkel bruker programmet "
        "omtrentlige tider (luftlinje).")


class RouteSettingsDialog(Dialog):
    def __init__(self, app: MainWindow):
        super().__init__(app, "Ruteplanlegging")
        self.app = app
        self.worker = Worker(self)
        s = repo.get_settings(app.conn)
        self.key = tk.StringVar(self, s.get("ors_api_key", ""))
        self.source = tk.StringVar(self, s.get("route_source", "ors"))
        self.address = tk.StringVar(self, s.get("start_address", ""))
        self.start = (s.get("start_lat", ""), s.get("start_lon", ""))
        self.visit = tk.StringVar(self, s.get("visit_minutes", "45"))
        self.departure = tk.StringVar(self, s.get("departure", "08:00"))
        self.links = tk.StringVar(self, s.get("google_links", "pc"))
        b = self.body
        b.columnconfigure(1, weight=1)

        ttk.Label(b, text="Kjøretider", style="Section.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(b, text="OpenRouteService (virkelige kjøretider, krever gratis nøkkel)", variable=self.source,
                        value="ors").grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Radiobutton(b, text="Bare omtrentlig (luftlinje × 1,3 i 60 km/t)", variable=self.source,
                        value="estimate").grid(row=2, column=0, columnspan=3, sticky="w")
        ttk.Label(b, text="Nøkkel", style="Field.TLabel").grid(row=3, column=0, sticky="w", pady=(8, 0))
        row = ttk.Frame(b)
        row.grid(row=3, column=1, columnspan=2, sticky="ew", pady=(8, 0))
        self.key_entry = ttk.Entry(row, textvariable=self.key, width=40, show="•")
        self.key_entry.pack(side="left")
        self.show_key = tk.BooleanVar(self, False)
        ttk.Checkbutton(row, text="Vis", variable=self.show_key,
                        command=lambda: self.key_entry.configure(show="" if self.show_key.get() else "•")
                        ).pack(side="left", padx=(6, 0))
        self.test_button = ttk.Button(row, text="Test nøkkel", command=self.test_key)
        self.test_button.pack(side="left", padx=(6, 0))
        self.key_result = ttk.Label(b, text="", style="Small.TLabel", wraplength=520, justify="left")
        self.key_result.grid(row=4, column=1, columnspan=2, sticky="w")
        ttk.Label(b, text=HELP, style="Small.TLabel", wraplength=560, justify="left").grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(4, 12))

        ttk.Label(b, text="Startadresse", style="Section.TLabel").grid(row=6, column=0, columnspan=3, sticky="w")
        ttk.Label(b, text="Adresse", style="Field.TLabel").grid(row=7, column=0, sticky="w", pady=(4, 0))
        row = ttk.Frame(b)
        row.grid(row=7, column=1, columnspan=2, sticky="ew", pady=(4, 0))
        self.address_entry = ttk.Entry(row, textvariable=self.address, width=40)
        self.address_entry.pack(side="left")
        self.address_entry.bind("<Return>", lambda _e: self.find_address())
        self.find_button = ttk.Button(row, text="Finn", command=self.find_address)
        self.find_button.pack(side="left", padx=(6, 0))
        self.address_result = ttk.Label(b, text=self._start_text(), style="Small.TLabel", wraplength=520,
                                        justify="left")
        self.address_result.grid(row=8, column=1, columnspan=2, sticky="w")
        self.address.trace_add("write", lambda *_: self._address_edited())

        ttk.Label(b, text="Standard", style="Section.TLabel").grid(row=9, column=0, columnspan=3, sticky="w",
                                                                   pady=(12, 0))
        row = ttk.Frame(b)
        row.grid(row=10, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Label(row, text="Besøkstid", style="Field.TLabel").pack(side="left")
        ttk.Spinbox(row, textvariable=self.visit, from_=0, to=600, increment=5, width=5).pack(side="left", padx=(6, 2))
        ttk.Label(row, text="min", style="Field.TLabel").pack(side="left", padx=(0, 18))
        ttk.Label(row, text="Avreise", style="Field.TLabel").pack(side="left")
        ttk.Entry(row, textvariable=self.departure, width=6).pack(side="left", padx=(6, 0))
        ttk.Label(b, text="Google Maps-lenker", style="Field.TLabel").grid(row=11, column=0, sticky="w", pady=(10, 0))
        row = ttk.Frame(b)
        row.grid(row=11, column=1, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Radiobutton(row, text="PC (inntil 9 mellomstopp per lenke)", variable=self.links, value="pc").pack(anchor="w")
        ttk.Radiobutton(row, text="Mobil (inntil 3 mellomstopp per lenke)", variable=self.links,
                        value="mobil").pack(anchor="w")
        self.error = ttk.Label(b, text="", style="Red.TLabel")
        self.error.grid(row=12, column=0, columnspan=3, sticky="w", pady=(8, 0))

        self.add_button("Lagre", self.save, primary=True)
        self.add_button("Avbryt", self.close)

    def _start_text(self) -> str:
        lat, lon = self.start
        if lat and lon:
            return f"Lagret punkt: {float(lat):.5f}, {float(lon):.5f}"
        return "Ikke funnet ennå – trykk «Finn»." if self.address.get().strip() else "Ingen startadresse."

    def _address_edited(self) -> None:
        if getattr(self, "_found_text", None) != self.address.get():
            self.start = ("", "")
            self.address_result.configure(text=self._start_text(), foreground=theme.MUTED)

    # --- background lookups ---------------------------------------------------------

    def test_key(self) -> None:
        key = self.key.get().strip()
        if not key:
            self.key_result.configure(text="Lim inn nøkkelen først.", foreground=theme.RED)
            return
        self.test_button.state(["disabled"])
        self.key_result.configure(text="Tester …", foreground=theme.MUTED)
        self.worker.submit(lambda: OpenRouteService(key).test(), self._tested)

    def _tested(self, quota, error) -> None:
        if not self.winfo_exists():
            return
        self.test_button.state(["!disabled"])
        if error is not None:
            msg = str(error) if isinstance(error, RoutingError) else f"Uventet feil: {error}"
            self.key_result.configure(text=msg, foreground=theme.RED)
        else:
            self.key_result.configure(text=f"Nøkkelen virker. {quota.text()}", foreground=theme.ACCENT)

    def find_address(self) -> None:
        text = self.address.get().strip()
        if not text:
            return
        self.find_button.state(["disabled"])
        self.address_result.configure(text="Søker hos Kartverket …", foreground=theme.MUTED)
        self.worker.submit(lambda: Geocoder().find_place(text), self._found)

    def _found(self, result, error) -> None:
        if not self.winfo_exists():
            return
        self.find_button.state(["!disabled"])
        if error is not None:
            msg = str(error) if isinstance(error, GeocodeUnavailable) else f"Uventet feil: {error}"
            self.address_result.configure(text=msg, foreground=theme.RED)
            return
        if result is None:
            self.address_result.configure(text="Fant ikke adressen. Skriv f.eks. «Storgata 1, 3800 Bø».",
                                          foreground=theme.RED)
            return
        (lat, lon), found = result
        self.start = (f"{lat:.6f}", f"{lon:.6f}")
        self._found_text = found
        self.address.set(found)
        self.address_result.configure(text=f"Funnet: {found} ({lat:.5f}, {lon:.5f})", foreground=theme.ACCENT)

    # --- save -------------------------------------------------------------------------

    def save(self) -> None:
        visit = self.visit.get().strip()
        dep = self.departure.get().strip()
        if not visit.isdigit():
            self.error.configure(text="Besøkstid må være et helt antall minutter.")
            return
        m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", dep)
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            self.error.configure(text="Avreise skrives som tt:mm, f.eks. 08:00.")
            return
        repo.save_settings(self.app.conn, {
            "ors_api_key": self.key.get().strip(), "route_source": self.source.get(),
            "start_address": self.address.get().strip(), "start_lat": self.start[0], "start_lon": self.start[1],
            "visit_minutes": str(int(visit)), "departure": f"{int(m.group(1)):02d}:{m.group(2)}",
            "google_links": self.links.get()})
        self.result = True
        self.destroy()
