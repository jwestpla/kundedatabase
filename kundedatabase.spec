# PyInstaller build for Kundedatabase (one-folder: dist/Kundedatabase/Kundedatabase.exe).
#
#   pyinstaller --noconfirm --clean kundedatabase.spec
#
# One-folder rather than one-file: starts faster, no unpacking to %TEMP% on every start, and fewer
# antivirus false alarms. No data files of our own are bundled: the database lives in %APPDATA%\Kundedatabase.
# ttkbootstrap brings its own PyInstaller hook (theme images); reportlab's standard fonts need no files.
# customtkinter is a dependency of tkintermapview that is never imported; it is left out.
import sys
from pathlib import Path

ROOT = Path(SPECPATH)

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    datas=[],
    hiddenimports=["PIL._tkinter_finder"],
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
    console=sys.platform != "win32",  # windowed on Windows; console elsewhere so --selftest prints
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Kundedatabase", upx=False)
