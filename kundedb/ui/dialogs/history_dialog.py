"""Historikk: every change to one customer, newest first."""

from __future__ import annotations

from tkinter import ttk
from typing import TYPE_CHECKING

from ... import repo
from ...models import SHORT_LABELS, Customer
from .. import theme
from ..widgets import scrolled_tree
from .base import Dialog

if TYPE_CHECKING:
    from ..app_window import MainWindow


def _when(text: str) -> str:
    day, _, time = text.partition("T")
    y, m, d = (day.split("-") + ["", "", ""])[:3]
    return f"{d}.{m}.{y} {time[:5]}"


class HistoryDialog(Dialog):
    def __init__(self, app: MainWindow, c: Customer):
        super().__init__(app, f"Historikk – {c.title}", resizable=True, modal=False)
        changes = repo.list_changes(app.conn, c.id)  # type: ignore[arg-type]
        # newest save first; within one save, in the order the fields were written
        changes.sort(key=lambda ch: (ch.changed_at, -ch.id), reverse=True)
        ttk.Label(self.body, text=f"{len(changes)} endring(er). Opprettet {_when(c.created or '')}.",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        frame, tree = scrolled_tree(self.body, [("when", "Tidspunkt", 130), ("who", "Av", 110),
                                                ("field", "Felt", 120), ("old", "Før", 220), ("new", "Etter", 220)],
                                    height=16)
        frame.pack(fill="both", expand=True)
        tree.tag_configure("created", foreground=theme.ACCENT)
        tree.tag_configure("deleted", foreground=theme.RED)
        for ch in changes:
            tree.insert("", "end", values=(_when(ch.changed_at), ch.changed_by or "",
                                           SHORT_LABELS.get(ch.field, ch.field),
                                           " ".join((ch.old_value or "").split()), " ".join((ch.new_value or "").split())),
                        tags=(ch.field,))
        self.add_button("Lukk", self.close, primary=True)
        self.geometry("880x480")
