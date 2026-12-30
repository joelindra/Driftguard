"""Run the scheduler inside FastAPI for local use or as an independent process."""

import logging
import os
import signal
import threading
import time
from pathlib import Path

from backend.engine import Engine
from backend.operations import Operations
from backend.store import Store

LOG = logging.getLogger(__name__)


class Worker:
    def __init__(self, ops, simulator):
        self.ops = ops
        self.simulator = simulator
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.loop, name="feed-worker", daemon=True)

    def loop(self):
        watch_at = 0
        while not self.stop_event.is_set():
            if time.monotonic() >= watch_at:
                watch_at = time.monotonic() + 5
                try:
                    self.ops.watch()
                except Exception:
                    LOG.exception("Inbox or heartbeat failed")
            try:
                self.ops.tick()
            except Exception:
                LOG.exception("Feed stage failed, pending work will be reclaimed")
            self.stop_event.wait(min(0.25, max(0.02, self.simulator.interval)))

    def start(self):
        self.simulator.start()
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.simulator.stop()
        self.thread.join(25)


if __name__ == "__main__":
    store = Store(
        os.getenv("DRIFTGUARD_DB", str(Path(__file__).resolve().parents[1] / "data" / "driftguard.sqlite3"))
    )
    service = Worker(Operations(store), Engine(store, float(os.getenv("DRIFTGUARD_STEP_SECONDS", ".65"))))
    signal.signal(signal.SIGTERM, lambda *_: service.stop_event.set())
    service.start()
    try:
        service.stop_event.wait()
    except KeyboardInterrupt:
        pass
    finally:
        service.stop()
