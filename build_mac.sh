#!/bin/bash
# Bygger Kundedatabase for Mac:
#   dist/Kundedatabase.app                       (programmet)
#   dist/Kundedatabase-<versjon>-<navn>.zip      (det brukerne laster ned; navn = mac eller mac-intel)
# Programmet får samme prosessortype som Python-en som bygger. Krever Python 3.11 med tkinter (python.org).
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3.11}"
[ -x .venv-build/bin/python ] || "$PY" -m venv .venv-build
VPY=.venv-build/bin/python
"$VPY" -m pip install --upgrade pip >/dev/null
"$VPY" -m pip install -r requirements-build.txt

echo "=== Tester ==="
"$VPY" -m pytest -q

echo "=== PyInstaller ==="
"$VPY" -m PyInstaller --noconfirm --clean kundedatabase.spec
codesign --verify --deep --strict dist/Kundedatabase.app

echo "=== Selvtest av programmet i tom datamappe ==="
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT
# The self-test stops itself after 120 s (watchdog, exit code 3) and prints each step as it starts.
KUNDEDB_DATA="$SCRATCH" dist/Kundedatabase.app/Contents/MacOS/Kundedatabase --selftest

VERSION="$("$VPY" -c 'import kundedb; print(kundedb.__version__)')"
case "$("$VPY" -c 'import platform; print(platform.machine())')" in
  arm64) NAME=mac ;;
  *) NAME=mac-intel ;;
esac
ZIP="dist/Kundedatabase-$VERSION-$NAME.zip"
rm -f "$ZIP"
# ditto keeps the symlinks and the signature inside the .app (plain zip -r does not)
ditto -c -k --keepParent dist/Kundedatabase.app "$ZIP"
echo
echo "Ferdig: $ZIP"
