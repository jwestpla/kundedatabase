"""Entry point: python app.py   (packaged: Kundedatabase.exe)

    --selftest   check the installation without user interaction (database, Excel round trip, map/KML,
                 PDF, main window with the map panel, and dialogs);
                 writes selftest.log in the data folder and exits with 0 (OK) or 1 (error)
    --geotest    look up one public test address at Kartverket over HTTPS; writes geotest.log, exit 0/1
    --version    print the version
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
import traceback
from logging.handlers import RotatingFileHandler

if sys.version_info < (3, 11):
    sys.exit("Kundedatabase krever Python 3.11 eller nyere.")

try:
    import tkinter as tk
    from tkinter import messagebox
except ModuleNotFoundError:
    sys.exit(
        "Denne Python-installasjonen mangler tkinter. Bruk Python fra python.org, eller "
        f"installer Tk-støtte (Homebrew: brew install python-tk@{sys.version_info[0]}.{sys.version_info[1]})."
    )

from kundedb import __version__, config, db


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--version" in args:
        print(__version__)
        return 0
    if "--selftest" in args:
        return selftest()
    if "--geotest" in args:
        return geo_network_test()

    paths = config.get_paths()
    try:
        config.ensure_dirs(paths)
    except OSError as exc:
        _show_fatal(f"Kunne ikke opprette datamappen\n{paths.data_dir}\n\n{exc}")
        return 1
    _setup_logging(paths)
    log = logging.getLogger("kundedatabase")
    log.info("Start versjon %s (pakket=%s), data i %s", __version__, config.is_frozen(), paths.data_dir)
    try:
        conn = db.open_database(paths.db_file, paths.backups_dir, config.BACKUP_KEEP)
    except Exception as exc:
        log.exception("Kunne ikke åpne databasen")
        _show_fatal(f"Kunne ikke åpne databasen\n{paths.db_file}\n\n{exc}")
        return 1

    from kundedb.ui.app_window import MainWindow

    window = MainWindow(conn, paths)
    try:
        window.mainloop()
    finally:
        conn.close()
    return 0


SELFTEST_LIMIT_S = 120  # the whole self-test
STEP_LIMIT_S = 60       # one step


class _Selftest:
    """Writes each step to selftest.log as it starts, and a watchdog thread that ends the process (exit code 3,
    with a stack dump of all threads in the log) when a step or the whole test takes too long – so a hang on a
    build machine shows where it stopped instead of blocking for ever."""

    def __init__(self, path):
        self.path = path
        self.started = time.monotonic()
        self.step_name = "oppstart"
        self.step_started = self.started
        self.done = threading.Event()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")

    def line(self, text: str) -> None:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(text + "\n")
        if sys.stdout is not None:
            print(text, flush=True)

    def step(self, name: str) -> None:
        self.step_name, self.step_started = name, time.monotonic()
        self.line(f"[{time.monotonic() - self.started:5.1f}s] {name}")

    def watch(self) -> None:
        def run() -> None:
            while not self.done.wait(1.0):
                now = time.monotonic()
                over = (now - self.step_started > STEP_LIMIT_S and f"steget «{self.step_name}» tok over {STEP_LIMIT_S} s"
                        or now - self.started > SELFTEST_LIMIT_S and f"selvtesten tok over {SELFTEST_LIMIT_S} s")
                if over:
                    import faulthandler

                    self.line(f"TIDSAVBRUDD: {over}. Tråder:")
                    with open(self.path, "a", encoding="utf-8") as f:
                        faulthandler.dump_traceback(file=f, all_threads=True)
                    self.line("FEIL")
                    os._exit(3)

        threading.Thread(target=run, daemon=True, name="selvtest-vakt").start()


def _no_dialogs() -> None:
    """In the self-test any message box or file dialog is an error (nobody is there to close it)."""
    from tkinter import filedialog, simpledialog

    def fail(*args, **kwargs):
        raise RuntimeError(f"Uventet dialog i selvtesten: {args[:2]}")

    for module, names in ((messagebox, ("showinfo", "showwarning", "showerror", "askyesno", "askyesnocancel",
                                        "askokcancel", "askquestion", "askretrycancel")),
                          (filedialog, ("askopenfilename", "asksaveasfilename", "askdirectory")),
                          (simpledialog, ("askstring", "askinteger", "askfloat"))):
        for name in names:
            setattr(module, name, fail)


def selftest() -> int:
    """Headless check of a (packaged) installation, in a scratch database next to the real one. No network."""
    os.environ[config.OFFLINE_ENV] = "1"
    paths = config.get_paths()
    t = _Selftest(paths.data_dir / "selftest.log")
    t.watch()
    for text in (f"Kundedatabase {__version__} selvtest", f"pakket={config.is_frozen()} python={sys.version.split()[0]}",
                 f"program={sys.executable}", f"datamappe={paths.data_dir}"):
        t.line(text)
    code = 1
    try:
        t.step("database")
        config.ensure_dirs(paths)
        from kundedb import excel_io, lookups, pdf_card, repo
        from kundedb.models import Customer

        test_db = paths.data_dir / "selvtest.db"
        test_db.unlink(missing_ok=True)
        conn = db.connect(test_db)
        db.migrate(conn)
        lk = lookups.load(conn)
        c = repo.save_customer(conn, Customer(company="Selvtest AS", full_name="Test Testesen", postcode="150",
                                              kommunenr="301", org_nr="923609016", gnr_bnr="12/3",
                                              status_id=lk.statuses[0].id,
                                              tag_ids={lk.values_in(lk.category_by_name("Frukt").id)[0].id}))
        t.step("excel")
        xlsx = excel_io.export_customers(paths.export_dir / "selvtest.xlsx", repo.list_customers(conn), lk)
        summary = excel_io.import_customers(conn, excel_io.read_sheet(xlsx, lk=lk), excel_io.MERGE)
        t.line(f"excel: {xlsx.stat().st_size} byte, ny={summary.new} uendret={summary.unchanged}")
        if summary.unchanged != 1 or repo.get_customer(conn, c.id).postcode != "0150":
            raise RuntimeError("Excel-eksport/import gir ikke samme kunde tilbake")

        t.step("kart og KML")
        repo.save_geocode(conn, c.id, c.address_key(), 59.9, 10.75, "adresse", "selvtest")
        from kundedb import map_export

        pins, missing, legend = map_export.build_pins(repo.list_customers(conn), lk)
        html = map_export.leaflet_html(pins, missing, legend, title="Selvtest")
        kml = map_export.kml(pins, legend)
        t.line(f"kart: {len(pins)} pin, HTML {len(html)} tegn, KML {len(kml)} tegn")
        t.step("pdf")
        pdf = pdf_card.write_cards(paths.export_dir / "selvtest.pdf", [pdf_card.Card(repo.get_customer(conn, c.id), [])],
                                   lk)
        t.line(f"pdf: {pdf.stat().st_size} byte")
        repo.save_settings(conn, {"user_name": "Selvtest", "offer_region_move": "0"})
        extra = _selftest_extra(t, conn, paths)

        t.step("pakker")
        import importlib

        for module in ("PIL.ImageTk", "requests", "tkintermapview", "ttkbootstrap", "reportlab"):
            importlib.import_module(module)  # bundled? (the map, the look, PDF)

        t.step("hovedvindu")
        _no_dialogs()
        from kundedb.ui.app_window import MainWindow
        from kundedb.ui.dialogs.export_dialog import ExportDialog
        from kundedb.ui.dialogs.settings_dialog import SettingsDialog

        window = MainWindow(conn, paths, startup_tasks=False, selftest=True)
        window.update()
        t.step("kartpanel (uten nett)")
        window.toggle_map(True)
        window.update()
        if window.map_panel.view is None:
            raise RuntimeError(f"Kartpanelet kunne ikke lages: {window.map_panel.error}")
        t.step("dialoger")
        window.open_filter_builder()
        window.open_kontroll()
        window.card.start_edit()
        window.card.cancel()
        window.update()
        for dialog in (ExportDialog(window), SettingsDialog(window, conn)):
            dialog.update()
            dialog.destroy()
        _selftest_window_extra(t, window)
        window.update()
        if window.errors:
            raise RuntimeError(f"Feil i vinduet: {window.errors[0]}")
        t.line(f"vindu: {window.title()} – {len(window.customers)} kunde(r), kart={window.map_panel.view is not None}")
        t.step("avslutter")
        window.destroy()
        conn.close()
        test_db.unlink(missing_ok=True)
        for f in (xlsx, pdf, *extra):
            f.unlink(missing_ok=True)
        t.line("OK")
        code = 0
    except Exception:
        t.line(traceback.format_exc())
        t.line("FEIL")
    t.done.set()
    return code


def _selftest_extra(t: _Selftest, conn, paths) -> list:
    """Kommune list, route planning (estimate, no network), Google links and the driving list (PDF)."""
    from kundedb import kommuner, repo, route_pdf, routes
    from kundedb.models import Customer

    t.step("kommuner")
    if kommuner.name("4020") != "Midt-Telemark" or kommuner.lookup("0821").nr != "4020":
        raise RuntimeError("Kommunelisten (kommuner.csv) mangler eller er feil")
    t.step("ruteplanlegging (uten nett)")
    stops = []
    for i, (lat, lon) in enumerate(((59.41, 9.07), (59.45, 9.02), (59.38, 9.15))):
        c = repo.save_customer(conn, Customer(company=f"Selvtest rute {i + 1}", kommunenr="4020"))
        repo.save_geocode(conn, c.id, c.address_key(), lat, lon, "adresse", "selvtest")
        stops.append(routes.PlanStop(repo.get_customer(conn, c.id)))
    plan = routes.RoutePlan("Selvtest", start=routes.Place("Start", 59.40, 9.10), stops=stops)
    known, rows = routes.plan_matrix(conn, plan.points(), use_service=False)
    table = routes.finish_matrix(conn, plan.points(), known, {}, None, "selvtest")
    order = routes.fastest_order(plan, table)
    plan.stops = [plan.stops[i] for i in order]
    sched = routes.schedule(plan, table)
    links = routes.google_links(*routes.plan_points(plan))
    pdf = route_pdf.write_driving_list(paths.export_dir / "selvtest_rute.pdf", plan, sched, links, "selvtest")
    gpx = routes.export_gpx(plan)
    t.line(f"rute: {len(sched.stops)} stopp, {sched.drive_m / 1000:.0f} km, {len(links)} lenke(r), "
           f"pdf {pdf.stat().st_size} byte, gpx {len(gpx)} tegn")
    return [pdf]


def _selftest_window_extra(t: _Selftest, window) -> None:
    """The route panel in the window (estimates, no network)."""
    t.step("rutepanel")
    window.check_visible()
    window.plan_route()
    panel = window.map_panel.route_panel
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and not (panel.plan and panel.fastest_key == panel._key()):
        window.update()
        time.sleep(0.05)
    if not panel.plan or not panel.plan.stops or panel.fastest_key != panel._key():
        raise RuntimeError("Rutepanelet fant ikke raskeste rekkefølge")
    t.line(f"rutepanel: {len(panel.plan.stops)} stopp – {panel.totals.cget('text')}")

    # An open combobox list has focus in a widget tkinter doesn't know ('….popdown.f.l'); focus_get() and
    # winfo_containing() raise KeyError there (seen on Windows in v0.2/v0.3.0). Redraws, keys and the wheel
    # handler must cope.
    t.step("åpen nedtrekksliste")
    from kundedb.ui.widgets import focus_path, widget_at

    combo = window.toolbar.sort
    window.tk.call("ttk::combobox::Post", combo)
    try:
        window.update()
        listbox = f"{combo}.popdown.f.l"
        window.list.redraw()
        window._focus_class()
        window._layout()
        x = int(window.tk.call("winfo", "rootx", listbox)) + 5
        y = int(window.tk.call("winfo", "rooty", listbox)) + 5
        widget_at(window, x, y)
        t.line(f"fokus i {focus_path(window) or '(ingen)'}")
    finally:
        window.tk.call("ttk::combobox::Unpost", combo)
    window.update()


def geo_network_test() -> int:
    """Reach Kartverket over HTTPS with a public test address (needs internet; not part of --selftest)."""
    from kundedb.geocode import Geocoder
    from kundedb.models import Customer

    paths = config.get_paths()
    lines = [f"Kundedatabase {__version__} geotest"]
    code = 1
    try:
        result = Geocoder().geocode(Customer(address="Karl Johans gate 1", postcode="0154"))
        lines.append(f"{result.source}: {result.lat}, {result.lon} – {result.note}")
        code = 0 if result.found else 1
    except Exception as exc:  # noqa: BLE001
        lines.append(f"{type(exc).__name__}: {exc}")
    lines.append("OK" if code == 0 else "FEIL")
    return _write_log(paths, "geotest.log", lines, code)


def _write_log(paths: config.Paths, name: str, lines: list[str], code: int) -> int:
    text = "\n".join(lines) + "\n"
    try:
        paths.data_dir.mkdir(parents=True, exist_ok=True)
        (paths.data_dir / name).write_text(text, encoding="utf-8")
    except OSError:
        pass
    if sys.stdout is not None:
        print(text, end="")
    return code


def _setup_logging(paths: config.Paths) -> None:
    handler = RotatingFileHandler(paths.log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    # A windowed exe has no console: give print/tracebacks somewhere harmless to go.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    sys.excepthook = lambda *exc: logging.getLogger("kundedatabase").critical("Ufanget feil", exc_info=exc)


def _show_fatal(message: str) -> None:
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("Kundedatabase", message, parent=root)
    root.destroy()


if __name__ == "__main__":
    sys.exit(main())
