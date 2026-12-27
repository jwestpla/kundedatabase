# PyInstaller build for Kundedatabase (one-folder: dist/Kundedatabase/Kundedatabase.exe; on a Mac also
# dist/Kundedatabase.app).
#
#   pyinstaller --noconfirm --clean kundedatabase.spec
#
# One-folder rather than one-file: starts faster, no unpacking to %TEMP% on every start, and fewer
# antivirus false alarms. The only bundled data file is the municipality list; the database lives in
# %APPDATA%\Kundedatabase (Mac: ~/Library/Application Support/Kundedatabase).
# ttkbootstrap brings its own PyInstaller hook (theme images); reportlab's standard fonts need no files.
# customtkinter is a dependency of tkintermapview that is never imported; it is left out.
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH)
VERSION = re.search(r'__version__ = "(.+?)"', (ROOT / "kundedb" / "__init__.py").read_text(encoding="utf-8"))[1]

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "kundedb" / "data" / "kommuner.csv"), "kundedb/data")],
    # reportlab's barcode package (QR codes in the kjøreliste) imports its modules by name at run time.
    hiddenimports=["PIL._tkinter_finder", *collect_submodules("reportlab.graphics.barcode")],
    excludes=["pytest", "_pytest", "PyInstaller", "setuptools", "pip", "customtkinter", "darkdetect"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Kundedatabase",
    console=sys.platform not in ("win32", "darwin"),  # windowed (a Mac .app still prints when run in a terminal)
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Kundedatabase", upx=False)
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Kundedatabase.app",
        bundle_identifier="io.github.jwestpla.kundedatabase",
        version=VERSION,
        info_plist={"CFBundleDevelopmentRegion": "nb"},
    )
