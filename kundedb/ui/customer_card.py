"""The customer card in the middle column: header, labelled sections and footer.

Read-only by default. Rediger (F2) makes the fields editable and shows Lagre/Avbryt; Ctrl/Cmd+S saves and Esc
cancels (bound in the main window). Tags are changed in edit mode and saved with the rest; contact log entries
are saved at once, from their own dialog.

Layouts: "map" (2 columns, when the map is shown), "wide" (3 columns, map hidden), "narrow" (1 column, small
windows).
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from datetime import date
from tkinter import ttk
from typing import TYPE_CHECKING

from .. import contacts, db, repo, validation
from ..geocode import format_coordinates, outside_norway, parse_coordinates, parse_number
from ..models import FIELD_LABELS, GEOCODE_SOURCES, Customer
from . import theme
from .widgets import ScrollFrame, copy_text, show_errors

if TYPE_CHECKING:
    from .app_window import MainWindow

NO_STATUS = "(ingen status)"
COORD_HINT = "Høyreklikk stedet i Google Maps, klikk på tallene øverst i menyen og trykk «Lim inn»."


def _coord_text(value: float | None) -> str:
    return "" if value is None else f"{value:.6f}".replace(".", ",")


def _stamp(text: str | None) -> str:
    """'2026-11-24T10:51:00' -> '24.11.2026 10:51'."""
    if not text:
        return ""
    day, _, time = text.partition("T")
    return validation.format_date(day) + (f" {time[:5]}" if time else "")


class _Field:
    """An entry that is read-only (flat) until the card is edited."""

    def __init__(self, master, var: tk.StringVar, width: int = 18):
        self.entry = ttk.Entry(master, textvariable=var, width=width, style="Read.TEntry", state="readonly",
                               takefocus=False)

    def set_editing(self, on: bool) -> None:
        self.entry.configure(state="normal" if on else "readonly", style="TEntry" if on else "Read.TEntry",
                             takefocus=on)


class CustomerCard(tk.Frame):
    def __init__(self, master, app: MainWindow):
        super().__init__(master, background=theme.PANEL)
        self.app = app
        self.customer: Customer | None = None   # as stored (None = nothing open)
        self.editing = False
        self.is_new = False
        self.layout = ""
        self.edit_tags: set[int] = set()
        self.entries: list[contacts.Entry] = []
        self._loading = False
        self.vars = {k: tk.StringVar(self) for k in (*FIELD_LABELS, "status", "lat", "lon", "consent_date",
                                                      "consent_text", "coords_text")}
        self.consent = tk.BooleanVar(self, False)
        self.fields: list[_Field] = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self._build_header()
        self.body = ScrollFrame(self)
        self.body.grid(row=2, column=0, sticky="nsew")
        self.body.inner.configure(padx=theme.PAD, pady=4)
        self._build_sections()
        self._build_footer()
        for key, var in self.vars.items():
            if key not in ("consent_text", "coords_text"):
                var.trace_add("write", lambda *_: self._changed())
        self.consent.trace_add("write", lambda *_: self._consent_changed())
        self.empty = ttk.Label(self, text="Velg en kunde i listen, eller trykk «+ Ny kunde».", style="Muted.TLabel")
        self.show(None)

    # --- Building -----------------------------------------------------------------

    def _build_header(self) -> None:
        head = tk.Frame(self, background=theme.PANEL, padx=theme.PAD + 4, pady=10)
        head.grid(row=0, column=0, sticky="ew")
        head.columnconfigure(2, weight=1)
        self.title = ttk.Label(head, text="", style="Title.TLabel")
        self.title.grid(row=0, column=0, sticky="w")
        self.status_pill = theme.status_label(head, "", theme.PANEL, theme.TEXT)
        self.status_pill.grid(row=0, column=1, sticky="w", padx=(12, 0))
        right = tk.Frame(head, background=theme.PANEL)
        right.grid(row=0, column=3, sticky="e")
        self.stamp = ttk.Label(right, text="", style="Small.TLabel")
        self.stamp.pack(side="left")
        self.history_link = ttk.Label(right, text="Historikk", style="Link.TLabel", cursor="hand2",
                                      font=theme.Fonts.small)
        self.history_link.pack(side="left", padx=(6, 0))
        self.history_link.bind("<Button-1>", lambda _e: self.customer and self.app.show_history(self.customer))
        self.subtitle = ttk.Label(head, text="", style="Muted.TLabel")
        self.subtitle.grid(row=1, column=0, columnspan=4, sticky="w")
        self.warn = ttk.Label(self, text="", style="Amber.TLabel", justify="left")
        self.warn.grid(row=1, column=0, sticky="ew", padx=theme.PAD + 4)
        self.bind("<Configure>", lambda e: self.warn.configure(wraplength=max(e.width - 40, 200)), add="+")
        tk.Frame(self, background=theme.BORDER, height=1).grid(row=1, column=0, sticky="sew")

    def _section(self, title: str) -> ttk.Labelframe:
        frame = ttk.Labelframe(self.body.inner, text=title, padding=(12, 6, 12, 10))
        frame.columnconfigure(1, weight=1)
        return frame

    def _label(self, parent, text: str, row: int) -> None:
        ttk.Label(parent, text=text, style="Field.TLabel").grid(row=row, column=0, sticky="w", padx=(0, 10), pady=2)

    def _entry(self, parent, key: str, row: int, label: str, width: int = 18) -> _Field:
        self._label(parent, label, row)
        f = _Field(parent, self.vars[key], width)
        f.entry.grid(row=row, column=1, sticky="ew", pady=2)
        self.fields.append(f)
        return f

    def _pair(self, parent, keys: tuple[str, str], row: int, label: str, widths=(6, 14)) -> None:
        self._label(parent, label, row)
        box = tk.Frame(parent, background=theme.PANEL)
        box.grid(row=row, column=1, sticky="ew", pady=2)
        box.columnconfigure(1, weight=1)
        a = _Field(box, self.vars[keys[0]], widths[0])
        a.entry.grid(row=0, column=0, sticky="w")
        b = _Field(box, self.vars[keys[1]], widths[1])
        b.entry.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self.fields += [a, b]

    def _build_sections(self) -> None:
        L = FIELD_LABELS
        s = self.s_kunde = self._section("Kunde")
        self._entry(s, "company", 0, L["company"])
        self._entry(s, "full_name", 1, L["full_name"])
        self._entry(s, "org_nr", 2, L["org_nr"])
        self._label(s, "Status", 3)
        self.status_read = _Field(s, self.vars["status"])
        self.status_read.entry.grid(row=3, column=1, sticky="ew", pady=2)
        self.status_combo = ttk.Combobox(s, textvariable=self.vars["status"], state="readonly", width=16)

        s = self.s_adresse = self._section("Adresse og eiendom")
        self._entry(s, "address", 0, L["address"])
        self._pair(s, ("postcode", "place"), 1, "Postnr / sted")
        self._pair(s, ("kommunenr", "gnr_bnr"), 2, "Kommunenr / gnr/bnr")
        self.kommune_label = ttk.Label(s, text="", style="Small.TLabel")
        self.kommune_label.grid(row=3, column=1, sticky="w")
        self.vars["kommunenr"].trace_add("write", lambda *_: self._show_kommune())
        self._label(s, "Koordinater", 4)
        self.coords_read = tk.Frame(s, background=theme.PANEL)
        self.coords_read.columnconfigure(0, weight=1)
        ttk.Label(self.coords_read, textvariable=self.vars["coords_text"]).grid(row=0, column=0, sticky="w")
        self.geocode_button = ttk.Button(self.coords_read, text="Hent på nytt", style="Small.TButton",
                                         command=lambda: self.customer and self.app.geocode_customer(self.customer))
        self.geocode_button.grid(row=0, column=1, sticky="e", padx=(6, 0))
        self.coords_edit = tk.Frame(s, background=theme.PANEL)
        for i, key in enumerate(("lat", "lon")):
            e = ttk.Entry(self.coords_edit, textvariable=self.vars[key], width=10)
            e.grid(row=0, column=i, sticky="w", padx=(0, 4))
            e.bind("<<Paste>>", lambda _e: self.paste_coordinates(quiet=True))
        ttk.Button(self.coords_edit, text="Lim inn", style="Small.TButton",
                   command=self.paste_coordinates).grid(row=0, column=2, padx=(2, 4))
        ttk.Button(self.coords_edit, text="Tøm", style="Small.TButton",
                   command=self.clear_coordinates).grid(row=0, column=3)
        self.coords_read.grid(row=4, column=1, sticky="ew", pady=2)
        self.geo_note = ttk.Label(s, text="", style="Small.TLabel", justify="left")
        self.geo_note.grid(row=5, column=0, columnspan=2, sticky="w", pady=(2, 0))
        s.bind("<Configure>", lambda e: self.geo_note.configure(wraplength=max(e.width - 30, 150)), add="+")

        s = self.s_kontakt = self._section("Kontakt")
        self._entry(s, "phone", 0, "Mobil")
        ttk.Button(s, text="Kopier nr.", style="Small.TButton", command=self.copy_phone).grid(
            row=0, column=2, padx=(6, 0))
        self._entry(s, "email", 1, L["email"])
        self.copy_email_button = ttk.Button(s, text="Kopier e-postadresse", style="Small.TButton",
                                            command=self.copy_email)
        self.copy_email_button.grid(row=1, column=2, padx=(6, 0))
        self._label(s, "Samtykke", 2)
        self.consent_read = _Field(s, self.vars["consent_text"])
        self.consent_read.entry.grid(row=2, column=1, columnspan=2, sticky="ew", pady=2)
        self.consent_edit = tk.Frame(s, background=theme.PANEL)
        ttk.Checkbutton(self.consent_edit, text="Utsendelser på e-post", variable=self.consent).pack(side="left")
        ttk.Label(self.consent_edit, text="dato", style="Field.TLabel").pack(side="left", padx=(10, 4))
        ttk.Entry(self.consent_edit, textvariable=self.vars["consent_date"], width=10).pack(side="left")

        s = self.s_tagger = self._section("Tagger")
        s.columnconfigure(1, weight=1)
        self.tag_rows = tk.Frame(s, background=theme.PANEL)
        self.tag_rows.grid(row=0, column=0, columnspan=3, sticky="ew")
        self.tag_rows.columnconfigure(1, weight=1)
        self.add_tag = ttk.Button(s, text="+ Legg til tagg", style="Flat.TButton", command=self.add_tag_dialog)
        self.add_tag.grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))

        s = self.s_logg = self._section("Kontaktlogg")
        s.columnconfigure(0, weight=1)
        self.log = ttk.Treeview(s, columns=("date", "type", "text", "hours"), show="headings", height=4,
                                selectmode="browse")
        for key, head, width, stretch in (("date", "Dato", 86, False), ("type", "Type", 76, False),
                                          ("text", "Tekst", 200, True), ("hours", "Timer", 52, False)):
            self.log.heading(key, text=head, anchor="w" if key != "hours" else "e")
            self.log.column(key, width=width, minwidth=40, stretch=stretch, anchor="w" if key != "hours" else "e")
        self.log.grid(row=0, column=0, columnspan=2, sticky="nsew")
        self.log.bind("<Double-1>", lambda _e: self.edit_entry())
        self.log.bind("<Return>", lambda _e: self.edit_entry())
        self.log_empty = ttk.Label(s, text="Ingen oppføringer ennå.", style="Small.TLabel")
        self.new_entry_button = ttk.Button(s, text="+ Ny oppføring", style="Flat.TButton", command=self.new_entry)
        self.new_entry_button.grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.log_count = ttk.Label(s, text="", style="Small.TLabel")
        self.log_count.grid(row=2, column=1, sticky="e")

        s = self.s_notater = self._section("Notater")
        s.columnconfigure(0, weight=1)
        self.notes = tk.Text(s, height=4, width=40, wrap="word", font=theme.Fonts.base, relief="flat", bd=0,
                             background=theme.PANEL, highlightthickness=1, highlightbackground=theme.PANEL,
                             highlightcolor=theme.ACCENT, padx=4, pady=4, undo=True)
        self.notes.grid(row=0, column=0, sticky="nsew")
        self.notes.bind("<<Modified>>", self._notes_modified)

        self.sections = (self.s_kunde, self.s_adresse, self.s_kontakt, self.s_tagger, self.s_logg, self.s_notater)

    def _build_footer(self) -> None:
        tk.Frame(self, background=theme.BORDER, height=1).grid(row=3, column=0, sticky="ew")
        foot = tk.Frame(self, background=theme.PANEL, padx=theme.PAD, pady=10)
        foot.grid(row=4, column=0, sticky="ew")
        self.maps_button = ttk.Button(foot, text="Vis i Google Maps", command=lambda: self.app.open_maps(self.customer))
        self.maps_button.pack(side="left")
        self.pdf_button = ttk.Button(foot, text="Kundekort (PDF)", command=lambda: self.app.pdf_cards([self.customer]))
        self.pdf_button.pack(side="left", padx=(8, 0))
        self.save_button = ttk.Button(foot, text="Lagre", bootstyle="primary", command=self.save)
        self.cancel_button = ttk.Button(foot, text="Avbryt", command=self.cancel)
        self.edit_button = ttk.Button(foot, text="Rediger", command=self.start_edit)
        self.delete_button = ttk.Button(foot, text="Slett kunde…", style="Danger.TButton",
                                        command=self.app.delete_current)
        self.footer = foot

    # --- Layout -------------------------------------------------------------------

    def arrange(self, layout: str) -> None:
        if layout == self.layout:
            return
        self.layout = layout
        inner = self.body.inner
        for s in self.sections:
            s.grid_forget()
        for col in range(3):
            inner.columnconfigure(col, weight=0, uniform="")
        k, a, ko, t, lg, n = self.sections
        gap = dict(padx=(0, 0), pady=(0, theme.GAP))
        if layout == "wide":
            places = [(k, 0, 0, 1), (a, 0, 1, 1), (ko, 0, 2, 1), (t, 1, 0, 1), (lg, 1, 1, 2), (n, 2, 0, 3)]
            cols = 3
        elif layout == "narrow":
            places = [(k, 0, 0, 1), (a, 1, 0, 1), (ko, 2, 0, 1), (t, 3, 0, 1), (lg, 4, 0, 1), (n, 5, 0, 1)]
            cols = 1
        else:
            places = [(k, 0, 0, 1), (a, 0, 1, 1), (ko, 1, 0, 1), (t, 1, 1, 1), (lg, 2, 0, 2), (n, 3, 0, 2)]
            cols = 2
        for col in range(cols):
            inner.columnconfigure(col, weight=1, uniform="card")
        for widget, row, col, span in places:
            left = 0 if col == 0 else theme.GAP // 2
            right = 0 if col + span == cols else theme.GAP // 2
            widget.grid(row=row, column=col, columnspan=span, sticky="nsew", padx=(left, right), pady=gap["pady"])

    # --- Showing ------------------------------------------------------------------

    def show(self, c: Customer | None, last: repo.Change | None = None) -> None:
        """Show a stored customer read-only (None: nothing open)."""
        self.customer = c
        self.is_new = False
        self.editing = False
        if c is None:
            self.body.grid_remove()
            self.footer.grid_remove()
            self.empty.grid(row=2, column=0, sticky="n", pady=60)
            self.title.configure(text="Ingen kunde valgt")
            self.status_pill.grid_remove()
            self.subtitle.configure(text="")
            self.stamp.configure(text="")
            self.history_link.pack_forget()
            self.warn.configure(text="")
            return
        self.empty.grid_remove()
        self.body.grid()
        self.footer.grid()
        self._load(c)
        self._show_header(c, last)
        self.entries = contacts.list_entries(self.app.conn, c.id) if c.id else []  # type: ignore[arg-type]
        self._show_log()
        self._set_mode(False)
        self.body.scroll_top()

    def _show_header(self, c: Customer, last: repo.Change | None) -> None:
        lk = self.app.lk
        self.title.configure(text=c.title if not self.is_new else "Ny kunde")
        status = lk.status_by_id.get(c.status_id)  # type: ignore[arg-type]
        if status:
            self.status_pill.configure(text=status.name, background=status.bg, foreground=status.fg)
            self.status_pill.grid()
        else:
            self.status_pill.grid_remove()
        self.subtitle.configure(text=c.full_name if c.company and c.full_name else "")
        if self.is_new:
            self.stamp.configure(text="Ikke lagret ennå")
            self.history_link.pack_forget()
            return
        when = last.changed_at if last else c.updated
        who = f" av {last.changed_by}" if last and last.changed_by else ""
        self.stamp.configure(text=f"Sist endret {_stamp(when)}{who} ·")
        self.history_link.pack(side="left", padx=(6, 0))

    def _load(self, c: Customer) -> None:
        self._loading = True
        for key in FIELD_LABELS:
            self.vars[key].set(getattr(c, key) or "")
        self.vars["status"].set(self.app.lk.status_name(c.status_id) or NO_STATUS)
        self.vars["lat"].set(_coord_text(c.lat))
        self.vars["lon"].set(_coord_text(c.lon))
        self.consent.set(bool(c.consent_mailings))
        self.vars["consent_date"].set(validation.format_date(c.consent_date))
        self.vars["consent_text"].set(("Ja, til utsendelser på e-post" + (
            f" ({validation.format_date(c.consent_date)})" if c.consent_date else "")) if c.consent_mailings else "Nei")
        self.edit_tags = set(c.tag_ids)
        self.notes.configure(state="normal")
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", c.notes or "")
        self.notes.edit_modified(False)
        self.notes.edit_reset()
        self._show_coordinates(c)
        self._show_tags()
        self._loading = False
        self._update_warnings()

    def _show_kommune(self) -> None:
        from .. import kommuner

        nr = self.vars["kommunenr"].get().strip()
        k = kommuner.lookup(nr)
        text = f"Kommune: {k.label} ({k.fylke})" if k and k.label == k.name else (f"Kommune: {k.label}" if k else "")
        if nr and k is None:
            text = "Ukjent kommunenr"
        elif k is not None and k.nr != nr.zfill(4):
            text += f" – nr. {k.nr} i dag"
        self.kommune_label.configure(text=text)

    def _show_coordinates(self, c: Customer) -> None:
        if c.has_coordinates:
            source = GEOCODE_SOURCES.get(c.geocode_source or "", "")
            self.vars["coords_text"].set(f"{format_coordinates(c.lat, c.lon)}  ·  {source}")  # type: ignore[arg-type]
            note = f"Hentet {_stamp(c.geocode_date)}" if c.geocode_date else ""
            if c.geocode_note:
                note += (": " if note else "") + c.geocode_note
            self.geo_note.configure(text=note, foreground=theme.AMBER if c.geocode_source == "postnummer" else theme.MUTED)
        else:
            self.vars["coords_text"].set("⚠ Mangler")
            if c.geocode_failed:
                text = f"{c.geocode_note or 'Ikke funnet'} ({_stamp(c.geocode_date)}). Rett adressen, eller sett " \
                       "koordinatene selv under Rediger."
            else:
                text = "Ikke slått opp ennå. Trykk «Hent på nytt»."
            self.geo_note.configure(text=text, foreground=theme.RED)
        self.geocode_button.state(["!disabled"] if c.id else ["disabled"])

    def _show_tags(self) -> None:
        lk = self.app.lk
        for w in self.tag_rows.winfo_children():
            w.destroy()
        groups = lk.tags_by_category(self.edit_tags)
        if not groups:
            ttk.Label(self.tag_rows, text="Ingen tagger.", style="Small.TLabel").grid(row=0, column=0, sticky="w")
        row = 0
        for cat, values in groups:
            for v in values:
                ttk.Label(self.tag_rows, text=cat.name, style="Field.TLabel").grid(row=row, column=0, sticky="w",
                                                                                     padx=(0, 10), pady=1)
                ttk.Label(self.tag_rows, text=v.name).grid(row=row, column=1, sticky="w", pady=1)
                if self.editing:
                    x = ttk.Button(self.tag_rows, text="×", width=2, style="Flat.TButton",
                                   command=lambda vid=v.id: self.remove_tag(vid))
                    x.grid(row=row, column=2, sticky="e")
                row += 1

    def _show_log(self) -> None:
        lk = self.app.lk
        self.log.delete(*self.log.get_children())
        for e in self.entries:
            t = lk.contact_type_by_id.get(e.type_id)
            self.log.insert("", "end", iid=str(e.id), values=(validation.format_date(e.date), t.name if t else "",
                                                               " ".join((e.text or "").split()),
                                                               contacts.format_hours(e.hours)))
        total = sum(e.hours or 0 for e in self.entries)
        self.log_count.configure(text=f"{len(self.entries)} oppføring(er)" +
                                 (f" · {contacts.format_hours(total)} timer" if total else ""))
        self.new_entry_button.state(["disabled"] if self.is_new else ["!disabled"])
        if not self.entries:
            self.log.grid_remove()
            self.log_empty.grid(row=0, column=0, columnspan=2, sticky="w")
        else:
            self.log_empty.grid_remove()
            self.log.grid()
            self.log.configure(height=min(max(len(self.entries), 3), 6))

    # --- Edit mode ----------------------------------------------------------------

    def _set_mode(self, editing: bool) -> None:
        self.editing = editing
        for f in self.fields:
            f.set_editing(editing)
        if editing:
            self.status_read.entry.grid_remove()
            self.status_combo.configure(values=[NO_STATUS, *(s.name for s in self.app.lk.statuses)])
            self.status_combo.grid(row=3, column=1, sticky="ew", pady=2)
            self.coords_read.grid_remove()
            self.coords_edit.grid(row=4, column=1, sticky="w", pady=2)
            self.consent_read.entry.grid_remove()
            self.consent_edit.grid(row=2, column=1, columnspan=2, sticky="w", pady=2)
            self.notes.configure(state="normal", highlightbackground=theme.BORDER, background=theme.PANEL)
        else:
            self.status_combo.grid_remove()
            self.status_read.entry.grid()
            self.coords_edit.grid_remove()
            self.coords_read.grid()
            self.consent_edit.grid_remove()
            self.consent_read.entry.grid()
            self.notes.configure(state="disabled", highlightbackground=theme.PANEL)
        for b in (self.save_button, self.cancel_button, self.edit_button, self.delete_button):
            b.pack_forget()
        if editing:
            self.save_button.pack(side="right")
            self.cancel_button.pack(side="right", padx=(0, 8))
            if not self.is_new:
                self.delete_button.pack(side="right", padx=(0, 24))
        else:
            self.edit_button.pack(side="right")
            self.delete_button.pack(side="right", padx=(0, 8))
        for b in (self.maps_button, self.pdf_button):
            b.state(["disabled"] if self.is_new else ["!disabled"])
        self._show_tags()
        self.app.edit_mode_changed(editing)

    def start_edit(self) -> None:
        if self.customer is None or self.editing:
            return
        self._set_mode(True)
        self.fields[0].entry.focus_set()
        self.fields[0].entry.icursor("end")

    def start_new(self, template: Customer | None = None) -> None:
        c = template or Customer()
        self.customer = c
        self.is_new = True
        self.empty.grid_remove()
        self.body.grid()
        self.footer.grid()
        self._load(c)
        self._show_header(c, None)
        self.entries = []
        self._show_log()
        self._set_mode(True)
        self.body.scroll_top()
        self.fields[0].entry.focus_set()

    def cancel(self) -> None:
        if not self.editing:
            return
        if self.is_new:
            self.app.card_cancelled_new()
            return
        self._load(self.customer)  # type: ignore[arg-type]
        self._set_mode(False)

    def collected(self) -> Customer:
        base = self.customer or Customer()
        values = {key: self.vars[key].get() for key in FIELD_LABELS}
        status = self.app.lk.status_by_name(self.vars["status"].get())
        return replace(base, **values, status_id=status.id if status else None, tag_ids=frozenset(self.edit_tags),
                       consent_mailings=self.consent.get(), notes=self.notes.get("1.0", "end-1c"))

    def is_dirty(self) -> bool:
        if not self.editing or self.customer is None:
            return False
        if self.is_new:
            c = validation.normalize(self.collected())
            return any(getattr(c, k) for k in (*FIELD_LABELS, "notes", "status_id")) or bool(c.tag_ids)
        try:
            c = self._final()
        except ValueError:
            return True
        stored = repo.get_customer(self.app.conn, self.customer.id) if self.customer.id else None  # type: ignore[arg-type]
        return not repo.same_data(validation.normalize(stored or self.customer), c)

    def _final(self) -> Customer:
        """The edited customer with parsed coordinates and consent date. Raises ValueError (Norwegian text)."""
        c = self.collected()
        o = self.customer or Customer()
        try:
            lat, lon = parse_number(self.vars["lat"].get()), parse_number(self.vars["lon"].get())
        except ValueError:
            raise ValueError("Breddegrad og lengdegrad må være tall (f.eks. 59,66194).") from None
        if (lat is None) != (lon is None):
            raise ValueError("Fyll ut både breddegrad og lengdegrad, eller ingen av dem.")
        if lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180):  # type: ignore[operator]
            raise ValueError("Koordinatene er utenfor gyldig område (breddegrad −90…90, lengdegrad −180…180).")
        lat = round(lat, 6) if lat is not None else None
        lon = round(lon, 6) if lon is not None else None
        if (_coord_text(lat), _coord_text(lon)) == (_coord_text(o.lat), _coord_text(o.lon)) and o.id is not None:
            # Coordinates not touched here: keep what is stored now (a lookup may have finished meanwhile).
            fresh = repo.get_customer(self.app.conn, o.id)
            if fresh is not None:
                c = replace(c, lat=fresh.lat, lon=fresh.lon, geocode_source=fresh.geocode_source,
                            geocode_date=fresh.geocode_date, geocode_note=fresh.geocode_note)
                o = replace(o, lat=fresh.lat, lon=fresh.lon)
                lat, lon = fresh.lat, fresh.lon
        if lat is None:
            if o.has_coordinates:
                c = replace(c, lat=None, lon=None, geocode_source=None, geocode_date=None, geocode_note=None)
        elif (_coord_text(lat), _coord_text(lon)) != (_coord_text(o.lat), _coord_text(o.lon)):
            c = replace(c, lat=lat, lon=lon, geocode_source="manuell", geocode_date=db.now_iso(),
                        geocode_note="Satt manuelt")
        date_text = self.vars["consent_date"].get().strip()
        consent_date = validation.parse_date(date_text) if date_text else None
        if date_text and consent_date is None:
            raise ValueError(f"Samtykkedato «{date_text}» er ikke en dato (dd.mm.åååå).")
        if c.consent_mailings and consent_date is None and not (self.customer and self.customer.consent_mailings):
            consent_date = date.today().isoformat()  # consent given now
        c = replace(c, consent_date=consent_date)
        return validation.normalize(c)

    def save(self) -> bool:
        if not self.editing:
            return True
        try:
            c = self._final()
        except ValueError as exc:
            show_errors(self, [str(exc)])
            return False
        try:
            saved = repo.save_customer(self.app.conn, c, user=self.app.user_name(), lookups=self.app.lk)
        except (LookupError, Exception) as exc:  # noqa: BLE001 - sqlite3.Error or a customer deleted meanwhile
            show_errors(self, [f"Kunne ikke lagre: {exc}"])
            return False
        was_new = self.is_new
        self.is_new = False
        self.editing = False
        self.app.card_saved(saved, was_new)
        return True

    def _changed(self) -> None:
        if not self._loading:
            self.after_idle(self._update_warnings)

    def _notes_modified(self, _e=None) -> None:
        self.notes.edit_modified(False)

    def _consent_changed(self) -> None:
        if not self._loading and self.editing and self.consent.get() and not self.vars["consent_date"].get().strip():
            self.vars["consent_date"].set(date.today().strftime("%d.%m.%Y"))

    def _update_warnings(self) -> None:
        if self.customer is None:
            self.warn.configure(text="")
            return
        w = validation.warnings(validation.normalize(self.collected()))
        self.warn.configure(text="  ".join(f"⚠ {m}" for m in w))
        self.warn.grid_configure(pady=(0, 6) if w else 0)

    # --- Tags ---------------------------------------------------------------------

    def add_tag_dialog(self) -> None:
        if self.customer is None:
            return
        if not self.editing:
            self.start_edit()
        from .dialogs.tag_picker import TagPicker

        vid = TagPicker(self, self.app.conn, self.app.lk).show()
        if vid is not None:
            self.app.reload_lookups()
            self.edit_tags.add(vid)
            self._show_tags()

    def remove_tag(self, value_id: int) -> None:
        self.edit_tags.discard(value_id)
        self._show_tags()

    # --- Contact log --------------------------------------------------------------

    def new_entry(self) -> None:
        if self.customer is None or self.customer.id is None:
            return
        from .dialogs.contact_dialog import ContactDialog

        if ContactDialog(self, self.app, self.customer.id).show():
            self.reload_log()

    def edit_entry(self) -> None:
        sel = self.log.selection()
        if not sel or self.customer is None:
            return
        entry = next((e for e in self.entries if str(e.id) == sel[0]), None)
        if entry is None:
            return
        from .dialogs.contact_dialog import ContactDialog

        if ContactDialog(self, self.app, self.customer.id, entry).show():  # type: ignore[arg-type]
            self.reload_log()

    def reload_log(self) -> None:
        if self.customer and self.customer.id:
            self.entries = contacts.list_entries(self.app.conn, self.customer.id)
            self._show_log()

    # --- Coordinates and contact helpers ------------------------------------------

    def paste_coordinates(self, quiet: bool = False) -> str | None:
        try:
            text = self.clipboard_get()
        except tk.TclError:
            text = ""
        coords = parse_coordinates(text)
        if coords is None:
            if not quiet:
                self.geo_note.configure(text="Fant ingen koordinater på utklippstavlen. " + COORD_HINT,
                                        foreground=theme.RED)
            return None
        lat, lon = round(coords[0], 6), round(coords[1], 6)
        self.vars["lat"].set(_coord_text(lat))
        self.vars["lon"].set(_coord_text(lon))
        note = " – punktet ligger utenfor Norge. Er bredde og lengde byttet om?" if outside_norway(lat, lon) else ""
        self.geo_note.configure(text=f"Satt: {format_coordinates(lat, lon)}{note} (lagres når du trykker Lagre)",
                                foreground=theme.AMBER if note else theme.ACCENT)
        return "break"

    def clear_coordinates(self) -> None:
        self.vars["lat"].set("")
        self.vars["lon"].set("")
        self.geo_note.configure(text="Koordinatene fjernes når du lagrer. " + COORD_HINT, foreground=theme.MUTED)

    def copy_phone(self) -> None:
        phone = self.vars["phone"].get().strip()
        if phone:
            copy_text(self, phone)
            self.app.set_status(f"Kopiert: {phone}")
        else:
            self.app.set_status("Kunden har ikke mobilnummer.")

    def copy_email(self) -> None:
        address = self.vars["email"].get().strip()
        if not address:
            self.app.set_status("Kunden har ikke e-postadresse.")
            return
        copy_text(self, address)
        self.app.set_status(f"Kopiert: {address}")
        self.copy_email_button.configure(text="Kopiert ✓")
        self.after(1500, lambda: self.copy_email_button.winfo_exists()
                   and self.copy_email_button.configure(text="Kopier e-postadresse"))
