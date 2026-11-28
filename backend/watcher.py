"""One stoppable reconciliation loop, rather than lossy filesystem event deltas."""

from __future__ import annotations

import logging
import math
import threading
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .engine import Engine

_LOG = logging.getLogger(__name__)


class Watcher:
    def __init__(self, engine: Engine, interval_seconds: float):
        try:
            interval = float(interval_seconds)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Expected a non-negative polling interval in seconds.") from exc
        if not math.isfinite(interval) or not 0 <= interval <= threading.TIMEOUT_MAX:
            raise ValueError("Polling interval must be finite and non-negative.")
        self.engine = engine
        self.interval_seconds = interval
        self._lifecycle = threading.Lock()
        self._state = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_scan: str | None = None
        self._last_error: str | None = None

    def start(self) -> None:
        with self._lifecycle:
            if not self.interval_seconds or (self._thread is not None and self._thread.is_alive()):
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="fieldgraph-watcher", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lifecycle:
            self._stop.set()
            if self._thread is not None:
                self._thread.join()
                self._thread = None

    def status(self) -> dict:
        with self._lifecycle, self._state:
            return {"enabled": self._thread is not None and self._thread.is_alive(),
                    "interval_seconds": self.interval_seconds, "last_scan_at": self._last_scan,
                    "last_error": self._last_error}

    def _run(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            try:
                reconcile = getattr(self.engine, "scan_for_watcher", None)
                result = reconcile(self._stop) if reconcile else self.engine.scan(".")
                if result.get("cancelled"):
                    break
                error = None
            except Exception as exc:
                # A transient missing mount or I/O failure must not kill polling.
                _LOG.exception("Vault reconciliation failed; will retry after polling interval")
                error = type(exc).__name__
            with self._state:
                self._last_scan = datetime.now(timezone.utc).isoformat(timespec="seconds")
                self._last_error = error
