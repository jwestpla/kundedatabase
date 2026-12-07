"""The self-test must never hang: the watchdog ends it with exit code 3 and logs where it stopped."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_watchdog_stops_a_hanging_step(tmp_path):
    code = (
        "import sys, time, app\n"
        "app.STEP_LIMIT_S = 2\n"
        "app._selftest_extra = lambda t, conn, paths: time.sleep(30)\n"
        "sys.exit(app.selftest())\n"
    )
    env = {"KUNDEDB_DATA": str(tmp_path), "PATH": "", "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, timeout=60)
    assert result.returncode == 3
    log = (tmp_path / "selftest.log").read_text(encoding="utf-8")
    assert "TIDSAVBRUDD" in log and "pdf" in log and log.rstrip().endswith("FEIL")
    assert "_selftest_extra" in log or "sleep" in log or "File" in log  # the stack dump


def test_entry_point_is_complete():
    """app.py keeps its start-up helpers (a normal start uses them even though the self-test doesn't)."""
    import app

    for name in ("main", "selftest", "geo_network_test", "_setup_logging", "_show_fatal", "_write_log"):
        assert callable(getattr(app, name)), name
    result = subprocess.run([sys.executable, "app.py", "--version"], cwd=ROOT, capture_output=True, text=True,
                            timeout=60)
    import kundedb

    assert result.returncode == 0 and result.stdout.strip() == kundedb.__version__
