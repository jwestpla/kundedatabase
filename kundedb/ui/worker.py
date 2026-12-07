"""Run slow work (network, route optimisation) in a thread and hand the result back on the Tk main thread.

The function must not touch Tk or SQLite; the callback runs on the main thread (polled with after()).
"""

from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from typing import Any, Callable

POLL_MS = 60


class Worker:
    def __init__(self, widget: tk.Misc):
        self.widget = widget
        self.queue: queue.Queue = queue.Queue()
        self.pending = 0
        self._polling = False

    def submit(self, fn: Callable[..., Any], done: Callable[[Any, BaseException | None], None], *args) -> None:
        """Run fn(*args) in a thread; then done(result, error) on the main thread."""
        self.pending += 1

        def run() -> None:
            try:
                result, error = fn(*args), None
            except BaseException as exc:  # noqa: BLE001 - handed to the main thread
                logging.getLogger(__name__).exception("Bakgrunnsjobb feilet")
                result, error = None, exc
            self.queue.put((done, result, error))

        threading.Thread(target=run, daemon=True, name="kundedb-jobb").start()
        if not self._polling:
            self._polling = True
            self.widget.after(POLL_MS, self._poll)

    def _poll(self) -> None:
        try:
            while True:
                done, result, error = self.queue.get_nowait()
                self.pending -= 1
                done(result, error)
        except queue.Empty:
            pass
        if self.pending and self.widget.winfo_exists():
            self.widget.after(POLL_MS, self._poll)
        else:
            self._polling = False
