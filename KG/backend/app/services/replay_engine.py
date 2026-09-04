"""One-minute, all-row replay scheduler for the KG service."""

from __future__ import annotations

import threading
from collections.abc import Callable

from backend.app.services.data_catalog import DataCatalog, TelemetryRow


class ReplayEngine:
    """Drives 60 compact frames while accounting for every CSV row.

    The engine calls ``on_frame`` once per simulation second. Each frame may
    contain thousands of telemetry rows; the KG service aggregates them by
    physical charger and publishes a bounded delta to the browser every few
    seconds. Thus all rows participate in the run without sending a massive
    graph payload to the browser.
    """

    def __init__(
        self,
        catalog: DataCatalog,
        on_frame: Callable[[list[TelemetryRow], int, int], None],
        on_state: Callable[[str, int, int], None] | None = None,
    ) -> None:
        self.catalog = catalog
        self.on_frame = on_frame
        self.on_state = on_state
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._running = False
        self._frame_index = 0
        self._elapsed_seconds = 0

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def frame_index(self) -> int:
        with self._lock:
            return self._frame_index

    @property
    def elapsed_seconds(self) -> int:
        with self._lock:
            return self._elapsed_seconds

    def start(self, interval_seconds: float = 1.0) -> bool:
        with self._lock:
            if self._running or not self.catalog.frames:
                return False
            self._stop = threading.Event()
            self._running = True
            self._frame_index = 0
            self._elapsed_seconds = 0
            stop = self._stop
        self._emit_state("started")

        def run() -> None:
            try:
                for index, frame in enumerate(self.catalog.iter_frames()):
                    if stop.is_set():
                        break
                    with self._lock:
                        self._frame_index = index + 1
                        self._elapsed_seconds = index + 1
                    self.on_frame(frame, index + 1, self.catalog.total_frames)
                    self._emit_state("frame")
                    if stop.wait(interval_seconds):
                        break
                else:
                    self._emit_state("completed")
            finally:
                with self._lock:
                    self._running = False
                self._emit_state("stopped")

        thread = threading.Thread(target=run, name="kg-data-replay", daemon=True)
        with self._lock:
            self._thread = thread
        thread.start()
        return True

    def stop(self) -> bool:
        with self._lock:
            was_running = self._running
            self._stop.set()
            self._running = False
        return was_running

    def reset(self) -> None:
        self.stop()
        with self._lock:
            self._frame_index = 0
            self._elapsed_seconds = 0

    def _emit_state(self, state: str) -> None:
        if self.on_state is not None:
            try:
                self.on_state(state, self.frame_index, self.catalog.total_frames)
            except Exception:
                pass
