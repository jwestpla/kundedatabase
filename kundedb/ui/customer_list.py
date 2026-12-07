"""The customer list in the left column, drawn on a Canvas (two-line rows, checkbox, status dot).

Only the rows in view are drawn, so thousands of customers stay fast. Click the checkbox (or press Space) to
tick a customer; click elsewhere on a row to open it. Up/Down open the previous/next customer.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from ..models import Customer, Lookups
from . import theme
from .widgets import focus_path, truncate

CHECK_X = 12        # left edge of the checkbox
CHECK_SIZE = 16
TEXT_X = 40
UNCHECKED_BORDER = "#B4BDB0"
NO_STATUS_DOT = "#C9CFC6"


class CustomerList(tk.Frame):
    def __init__(self, master, on_open: Callable[[int], None], on_toggle: Callable[[int], None],
                 on_edit: Callable[[], None]):
        super().__init__(master, background=theme.PANEL)
        self.on_open, self.on_toggle, self.on_edit = on_open, on_toggle, on_edit
        self.customers: list[Customer] = []
        self.checked: set[int] = set()
        self.current: int | None = None
        self.lk: Lookups | None = None
        self.offset = 0          # pixels scrolled
        self.hover: int | None = None
        linespace = theme.Fonts.base.metrics("linespace")
        self.row_h = max(44, linespace * 2 + 14)
        self.canvas = tk.Canvas(self, background=theme.PANEL, highlightthickness=0, bd=0, takefocus=True)
        self.canvas.scrollable = True  # type: ignore[attr-defined]
        self.canvas.wheel = self.wheel  # type: ignore[attr-defined]
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self._scrollbar)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.empty_text = "Ingen kunder i utvalget."
        c = self.canvas
        c.bind("<Configure>", lambda _e: self.redraw())
        c.bind("<Button-1>", self._click)
        c.bind("<Double-Button-1>", lambda e: self.on_edit() if self._row_at(e.y) is not None else None)
        c.bind("<Motion>", self._motion)
        c.bind("<Leave>", lambda _e: self._set_hover(None))
        c.bind("<Up>", lambda _e: self.step(-1) or "break")
        c.bind("<Down>", lambda _e: self.step(1) or "break")
        c.bind("<Home>", lambda _e: self._open_index(0) or "break")
        c.bind("<End>", lambda _e: self._open_index(len(self.customers) - 1) or "break")
        c.bind("<space>", lambda _e: self.toggle_current() or "break")
        c.bind("<FocusIn>", lambda _e: self.redraw())
        c.bind("<FocusOut>", lambda _e: self.redraw())

    # --- Content ------------------------------------------------------------------

    def show(self, customers: list[Customer], checked: set[int], current: int | None, lk: Lookups) -> None:
        self.customers, self.checked, self.current, self.lk = customers, checked, current, lk
        self._clamp()
        self.redraw()

    def set_current(self, current: int | None, see: bool = True) -> None:
        self.current = current
        if see:
            self.see(current)
        self.redraw()

    def index_of(self, customer_id: int | None) -> int | None:
        return next((i for i, c in enumerate(self.customers) if c.id == customer_id), None)

    def see(self, customer_id: int | None) -> None:
        i = self.index_of(customer_id)
        if i is None:
            return
        height = self.canvas.winfo_height()
        top, bottom = i * self.row_h, (i + 1) * self.row_h
        if top < self.offset:
            self.offset = top
        elif bottom > self.offset + height:
            self.offset = bottom - height
        self._clamp()

    # --- Scrolling ----------------------------------------------------------------

    def _total(self) -> int:
        return len(self.customers) * self.row_h

    def _clamp(self) -> None:
        height = max(self.canvas.winfo_height(), 1)
        self.offset = max(0, min(self.offset, max(self._total() - height, 0)))

    def _scrollbar(self, *args) -> None:
        height = max(self.canvas.winfo_height(), 1)
        if args[0] == "moveto":
            self.offset = int(float(args[1]) * self._total())
        elif args[0] == "scroll":
            amount = int(args[1])
            self.offset += amount * (height - self.row_h if args[2] == "pages" else self.row_h)
        self._clamp()
        self.redraw()

    def wheel(self, steps: int) -> None:
        self.offset += steps * max(self.row_h // 3, 8)
        self._clamp()
        self.redraw()

    # --- Drawing ------------------------------------------------------------------

    def redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        width, height = c.winfo_width(), c.winfo_height()
        total = self._total()
        if total <= height:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()
            self.scrollbar.set(self.offset / total, min((self.offset + height) / total, 1.0))
        if not self.customers:
            c.create_text(width // 2, 30, text=self.empty_text, fill=theme.MUTED, font=theme.Fonts.base)
            return
        first = self.offset // self.row_h
        last = min(len(self.customers), (self.offset + height) // self.row_h + 1)
        for i in range(first, last):
            self._draw_row(i, i * self.row_h - self.offset, width)

    def _draw_row(self, i: int, y: int, width: int) -> None:
        c = self.canvas
        cust = self.customers[i]
        h = self.row_h
        selected = cust.id == self.current
        bg = theme.SELECTED if selected else theme.HOVER if cust.id == self.hover else theme.PANEL
        c.create_rectangle(0, y, width, y + h, fill=bg, outline="")
        c.create_line(0, y + h - 1, width, y + h - 1, fill="#EEF0EC")
        if selected:
            c.create_rectangle(0, y, 4, y + h, fill=theme.ACCENT, outline="")
            if focus_path(self.canvas) == str(self.canvas):
                c.create_rectangle(1, y + 1, width - 2, y + h - 2, outline="#B9D3C1")
        # checkbox
        cy = y + h // 2
        x0, y0 = CHECK_X, cy - CHECK_SIZE // 2
        if cust.id in self.checked:
            c.create_rectangle(x0, y0, x0 + CHECK_SIZE, y0 + CHECK_SIZE, fill=theme.ACCENT, outline=theme.ACCENT)
            c.create_line(x0 + 4, cy, x0 + 7, cy + 4, x0 + 12, cy - 4, fill="#FFFFFF", width=2)
        else:
            c.create_rectangle(x0, y0, x0 + CHECK_SIZE, y0 + CHECK_SIZE, fill=theme.PANEL, outline=UNCHECKED_BORDER)
        # status dot on the right
        status = self.lk.status_by_id.get(cust.status_id) if self.lk else None  # type: ignore[arg-type]
        colour = status.fg if status else NO_STATUS_DOT
        r = 4
        c.create_oval(width - 18 - r, cy - r, width - 18 + r, cy + r, fill=colour, outline=colour)
        # texts
        text_w = width - TEXT_X - 32
        title = truncate(theme.Fonts.bold, cust.title, text_w)
        second = cust.place or ("" if not cust.company else cust.full_name or "")
        if second:
            line = theme.Fonts.base.metrics("linespace")
            c.create_text(TEXT_X, cy - line // 2 + 1, text=title, anchor="w", font=theme.Fonts.bold, fill=theme.TEXT)
            c.create_text(TEXT_X, cy + line // 2 + 1, text=truncate(theme.Fonts.small, second, text_w), anchor="w",
                          font=theme.Fonts.small, fill=theme.MUTED)
        else:
            c.create_text(TEXT_X, cy, text=title, anchor="w", font=theme.Fonts.bold, fill=theme.TEXT)

    # --- Events -------------------------------------------------------------------

    def _row_at(self, y: int) -> int | None:
        i = (y + self.offset) // self.row_h
        return i if 0 <= i < len(self.customers) else None

    def _click(self, event) -> None:
        self.canvas.focus_set()
        i = self._row_at(event.y)
        if i is None:
            return
        cid = self.customers[i].id
        if event.x < TEXT_X - 4:
            self.on_toggle(cid)  # type: ignore[arg-type]
        else:
            self.on_open(cid)  # type: ignore[arg-type]

    def _motion(self, event) -> None:
        i = self._row_at(event.y)
        self._set_hover(self.customers[i].id if i is not None else None)
        self.canvas.configure(cursor="hand2" if i is not None else "")

    def _set_hover(self, cid: int | None) -> None:
        if cid != self.hover:
            self.hover = cid
            self.redraw()

    def _open_index(self, i: int) -> None:
        if 0 <= i < len(self.customers):
            self.on_open(self.customers[i].id)  # type: ignore[arg-type]

    def step(self, delta: int) -> None:
        """Open the previous (-1) or next (+1) customer in the list."""
        i = self.index_of(self.current)
        self._open_index(0 if i is None else max(0, min(len(self.customers) - 1, i + delta)))

    def toggle_current(self) -> None:
        if self.current is not None and self.index_of(self.current) is not None:
            self.on_toggle(self.current)
