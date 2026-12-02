from __future__ import annotations

import logging
import os
import socket
import threading
import time

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.services.processing_service import process_next_job, recover_stale_jobs
from app.services.storage import get_storage

logger = logging.getLogger("tracepoint.worker")

_HOUSEKEEPING_SECONDS = 60
_TEMP_MAX_AGE_SECONDS = 24 * 3600


class WorkerHandle:
    def __init__(self, thread: threading.Thread, stop_event: threading.Event) -> None:
        self._thread = thread
        self._stop = stop_event

    def stop(self, timeout: float = 15.0) -> None:
        self._stop.set()
        self._thread.join(timeout)


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def run_worker_loop(stop_event: threading.Event, poll_seconds: float) -> None:
    wid = worker_id()
    storage = get_storage()
    next_housekeeping = 0.0
    logger.info("worker started")
    while not stop_event.is_set():
        did_work = False
        try:
            if time.monotonic() >= next_housekeeping:
                with SessionLocal() as db:
                    recovered = recover_stale_jobs(db)
                removed = storage.sweep_temp(_TEMP_MAX_AGE_SECONDS)
                if recovered or removed:
                    logger.info(f"housekeeping: requeued/failed {recovered} stale job(s), removed {removed} temp file(s)")
                next_housekeeping = time.monotonic() + _HOUSEKEEPING_SECONDS
            with SessionLocal() as db:
                did_work = process_next_job(db, wid)
        except Exception:
            logger.exception("worker iteration failed")
        if not did_work:
            stop_event.wait(poll_seconds)
    logger.info("worker stopped")


def start_worker_thread(poll_seconds: float | None = None) -> WorkerHandle:
    interval = poll_seconds if poll_seconds is not None else get_settings().worker_poll_seconds
    stop_event = threading.Event()
    thread = threading.Thread(
        target=run_worker_loop, args=(stop_event, interval), name="tracepoint-worker", daemon=True
    )
    thread.start()
    return WorkerHandle(thread, stop_event)