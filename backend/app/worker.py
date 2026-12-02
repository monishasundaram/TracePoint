"""Run the evidence-processing worker as its own process:

    $env:WORKER_MODE = "off"      # for the API process, so only this process works the queue
    python -m app.worker
"""
import threading

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.services.worker import run_worker_loop


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    stop = threading.Event()
    try:
        run_worker_loop(stop, settings.worker_poll_seconds)
    except KeyboardInterrupt:
        stop.set()


if __name__ == "__main__":
    main()