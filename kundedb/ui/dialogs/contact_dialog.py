"""A contact log entry (new or edit): date, type, text, hours. Saved at once."""

from __future__ import annotations

import sqlite3
import tkinter as tk
from datetime import date
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from ... import contacts, validation
from ...contacts import Entry, EntryError
from .. import theme
from ..widgets import show_errors
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow


class ContactDialog(Dialog):
    def __init__(self, master, app: MainWindow, customer_id: int, entry: Entry | None = None):
        super().__init__(master, "Ny oppføring i kontaktloggen" if entry is None else "Rediger oppføring")
        self.app, self.customer_id, self.entry = app, customer_id, entry
        lk = app.lk
        self.date = tk.StringVar(self, validation.format_date(entry.date) if entry else date.today().strftime("%d.%m.%Y"))
        types = [t.name for t in lk.contact_types]
        current = lk.contact_type_by_id.get(entry.type_id).name if entry and entry.type_id in lk.contact_type_by_id \
            else (types[0] if types else "")
        self.type = tk.StringVar(self, current)
        self.hours = tk.StringVar(self, contacts.format_hours(entry.hours) if entry else "")
        b = self.body
        row = ttk.Frame(b)
        row.grid(row=0, column=0, sticky="w")
        for i, (label, widget) in enumerate((
                ("Dato", ttk.Entry(row, textvariable=self.date, width=11)),
                ("Type", ttk.Combobox(row, textvariable=self.type, values=types, state="readonly", width=10)),
                ("Timer (valgfritt)", ttk.Entry(row, textvariable=self.hours, width=7)))):
            ttk.Label(row, text=label, style="Field.TLabel").grid(row=0, column=i, sticky="w", padx=(0, 14))
            widget.grid(row=1, column=i, sticky="w", padx=(0, 14), pady=(2, 10))
        ttk.Label(b, text="Tekst", style="Field.TLabel").grid(row=1, column=0, sticky="w")
        self.text = tk.Text(b, width=56, height=7, wrap="word", font=theme.Fonts.base, relief="flat",
                            highlightthickness=1, highlightbackground=theme.BORDER, highlightcolor=theme.ACCENT,
                            padx=6, pady=4)
        self.text.grid(row=2, column=0, sticky="nsew", pady=(2, 0))
        self.text.insert("1.0", entry.text or "" if entry else "")
        if entry and entry.created_by:
            ttk.Label(b, text=f"Registrert av {entry.created_by}", style="Small.TLabel").grid(row=3, column=0,
                                                                                           sticky="w", pady=(6, 0))
        self.add_button("Lagre", self.save, primary=True)
        self.add_button("Avbryt", self.close)
        if entry:
            self.add_button("Slett oppføringen", self.delete, side="left", style="Danger.TButton")
        self.text.focus_set()
        self.bind("<Control-Return>", lambda _e: self.save())
        self.bind("<Command-Return>", lambda _e: self.save())

    def save(self) -> None:
        lk = self.app.lk
        iso = validation.parse_date(self.date.get())
        t = next((t for t in lk.contact_types if t.name == self.type.get()), None)
        try:
            if iso is None:
                raise EntryError("Datoen må være en gyldig dato (dd.mm.åååå).")
            if t is None:
                raise EntryError("Velg en type.")
            hours = contacts.parse_hours(self.hours.get())
            e = Entry(self.entry.id if self.entry else None, self.customer_id, iso, t.id,
                      self.text.get("1.0", "end-1c"), hours,
                      self.entry.created_by if self.entry else self.app.user_name())
            contacts.save_entry(self.app.conn, e)
        except (EntryError, sqlite3.Error) as exc:
            show_errors(self, [str(exc)], "Kontaktlogg")
            return
        self.result = True
        self.destroy()

    def delete(self) -> None:
        if self.entry and messagebox.askyesno("Slett oppføring", "Slette denne oppføringen i kontaktloggen?",
                                              icon="warning", parent=self):
            contacts.delete_entry(self.app.conn, self.entry.id)  # type: ignore[arg-type]
            self.result = True
            self.destroy()
