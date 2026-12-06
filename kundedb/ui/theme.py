"""The look: a ttkbootstrap theme built from the agreed colours, fonts and a few named styles.

Panels are white (the theme background); the window background between panels is BG. Plain ttk buttons get a
calm outlined look; use bootstyle="primary" for the one main action and style="Danger.TButton" for delete.
"""

from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

BG = "#F5F6F3"        # window background, gaps between panels
PANEL = "#FFFFFF"     # panels
BORDER = "#DDE1DA"
TEXT = "#1B2420"
MUTED = "#5C6862"     # secondary text
ACCENT = "#2E6B45"    # primary buttons, checkboxes, active items
ACCENT_LIGHT = "#E6F0E9"  # active status
SELECTED = "#EAF3EC"  # selected row
HOVER = "#F3F5F1"
AMBER = "#8A5300"     # warnings
RED = "#A1352A"       # delete
ORANGE = "#D9822B"    # the open customer on the map
GAP = 8               # space between panels
PAD = 12              # padding inside panels

THEME_NAME = "kundedb"
_COLOURS = dict(primary=ACCENT, secondary=MUTED, success=ACCENT, info="#284B7A", warning=AMBER, danger=RED,
                light=BG, dark=TEXT, bg=PANEL, fg=TEXT, selectbg=SELECTED, selectfg=TEXT, border=BORDER,
                inputfg=TEXT, inputbg=PANEL, active=ACCENT_LIGHT)


class Fonts:
    base: tkfont.Font
    bold: tkfont.Font
    small: tkfont.Font
    title: tkfont.Font
    section: tkfont.Font
    size: int = 13


def base_size() -> int:
    """≈13 px: 13 pt on macOS (Tk points = pixels there), 10 pt on Windows/Linux (96 dpi)."""
    return 13 if sys.platform == "darwin" else 10


def setup(root: tk.Misc) -> None:
    """Register and use the theme on a ttkbootstrap root, set the fonts and the named styles."""
    import ttkbootstrap as tb
    from ttkbootstrap.style.engine import Style
    from ttkbootstrap.style.theme import ThemeDefinition

    tb.enable_global_api()  # plain tkinter.ttk widgets accept bootstyle=
    style = Style.get_instance()
    if THEME_NAME not in style.theme_names():
        style.register_theme(ThemeDefinition(THEME_NAME, _COLOURS, "light"))
    style.theme_use(THEME_NAME)

    size = base_size()
    Fonts.size = size
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(size=size)
        except tk.TclError:
            pass
    family = tkfont.nametofont("TkDefaultFont").actual("family")
    Fonts.base = tkfont.nametofont("TkDefaultFont")
    Fonts.bold = tkfont.Font(root=root, family=family, size=size, weight="bold")
    Fonts.small = tkfont.Font(root=root, family=family, size=max(size - 2, 8))
    Fonts.title = tkfont.Font(root=root, family=family, size=size + 7, weight="bold")
    Fonts.section = tkfont.Font(root=root, family=family, size=size, weight="bold")

    # ttkbootstrap builds a widget class's styles the first time one is created: build them now, so the
    # changes below are not overwritten later.
    probe = ttk.Frame(root)
    for cls in (ttk.Button, ttk.Label, ttk.Checkbutton, ttk.Radiobutton, ttk.Entry, ttk.Combobox, ttk.Treeview,
                ttk.Labelframe, ttk.Scrollbar, ttk.Separator, ttk.Spinbox):
        cls(probe).destroy()
    for bootstyle in ("primary", "primary-outline"):
        ttk.Button(probe, bootstyle=bootstyle).destroy()
    ttk.Checkbutton(probe, bootstyle="success-round-toggle").destroy()
    probe.destroy()

    s = ttk.Style(root)
    s.configure("App.TFrame", background=BG)
    s.configure("Panel.TFrame", background=PANEL)
    s.configure("TLabel", background=PANEL, foreground=TEXT)
    s.configure("Muted.TLabel", foreground=MUTED)
    s.configure("Small.TLabel", foreground=MUTED, font=Fonts.small)
    s.configure("Bold.TLabel", font=Fonts.bold)
    s.configure("Title.TLabel", font=Fonts.title)
    s.configure("Section.TLabel", font=Fonts.section)
    s.configure("Amber.TLabel", foreground=AMBER)
    s.configure("Red.TLabel", foreground=RED)
    s.configure("Link.TLabel", foreground=ACCENT)
    s.configure("Field.TLabel", foreground=MUTED, font=Fonts.small)

    calm = dict(background=PANEL, foreground=TEXT, bordercolor=BORDER, lightcolor=PANEL, darkcolor=PANEL,
                relief="flat", borderwidth=1, padding=(12, 5), focusthickness=0, focuscolor=PANEL)
    s.configure("TButton", **calm)
    s.map("TButton", background=[("pressed", "!disabled", ACCENT_LIGHT), ("active", "!disabled", HOVER)],
          bordercolor=[("pressed", "!disabled", ACCENT), ("active", "!disabled", "#C5CCC2")],
          lightcolor=[("active", HOVER)], darkcolor=[("active", HOVER)],
          foreground=[("disabled", "#A9B0AB")])
    s.configure("Danger.TButton", **{**calm, "foreground": RED, "bordercolor": "#E5C4BF"})
    s.map("Danger.TButton", background=[("pressed", "!disabled", "#F6DEDA"), ("active", "!disabled", "#FBEDEB")],
          bordercolor=[("active", "!disabled", RED)], foreground=[("disabled", "#A9B0AB")])
    s.configure("Small.TButton", **{**calm, "padding": (6, 2)})
    s.map("Small.TButton", background=[("active", "!disabled", HOVER)], foreground=[("disabled", "#A9B0AB")])
    s.configure("Flat.TButton", **{**calm, "bordercolor": PANEL, "padding": (6, 3), "foreground": ACCENT})
    s.map("Flat.TButton", background=[("active", "!disabled", HOVER)], bordercolor=[("active", "!disabled", HOVER)],
          foreground=[("disabled", "#A9B0AB")])
    s.configure("primary.TButton", padding=(14, 5), focusthickness=0)

    flat = dict(fieldbackground=PANEL, background=PANEL, bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL,
                foreground=TEXT, padding=(1, 2))
    s.configure("Read.TEntry", **flat)
    s.map("Read.TEntry", fieldbackground=[("readonly", PANEL), ("disabled", PANEL)],
          bordercolor=[("readonly", PANEL), ("focus", PANEL)], lightcolor=[("readonly", PANEL), ("focus", PANEL)],
          darkcolor=[("readonly", PANEL), ("focus", PANEL)], foreground=[("readonly", TEXT), ("disabled", TEXT)])
    s.configure("TEntry", padding=(5, 3))
    s.configure("TLabelframe", background=PANEL, bordercolor=BORDER, relief="solid", borderwidth=1)
    s.configure("TLabelframe.Label", background=PANEL, foreground=ACCENT, font=Fonts.section)
    s.configure("TCheckbutton", background=PANEL)
    s.configure("TRadiobutton", background=PANEL)
    linespace = Fonts.base.metrics("linespace")
    s.configure("Treeview", rowheight=linespace + 10, background=PANEL, fieldbackground=PANEL,
                bordercolor=BORDER, borderwidth=0)
    s.configure("Treeview.Heading", font=Fonts.small, foreground=MUTED, background=PANEL, bordercolor=BORDER,
                relief="flat")
    s.map("Treeview", background=[("selected", SELECTED)], foreground=[("selected", TEXT)])
    root.option_add("*Text.font", "TkDefaultFont")
    root.option_add("*Menu.font", "TkMenuFont")


def panel(master: tk.Misc, padding: int | tuple = PAD, **kw) -> tk.Frame:
    """A white panel with a 1 px border (tk.Frame, so the border colour is exact)."""
    frame = tk.Frame(master, background=PANEL, highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=BORDER, bd=0, **kw)
    if padding:
        px, py = (padding, padding) if isinstance(padding, int) else padding
        frame.configure(padx=px, pady=py)
    return frame


def dot(master: tk.Misc, colour: str, size: int = 10, background: str = PANEL) -> tk.Canvas:
    """A small filled circle (status colour)."""
    c = tk.Canvas(master, width=size + 2, height=size + 2, background=background, highlightthickness=0, bd=0)
    c.create_oval(1, 1, size + 1, size + 1, fill=colour, outline=colour)
    return c


def status_label(master: tk.Misc, name: str, bg: str, fg: str) -> tk.Label:
    """A coloured status pill."""
    return tk.Label(master, text=name, background=bg, foreground=fg, font=Fonts.bold, padx=10, pady=2, bd=0)
