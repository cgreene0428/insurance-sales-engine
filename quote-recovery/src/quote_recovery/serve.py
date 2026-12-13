"""Run everything in one process: the webhook, the job worker and the scheduled sweeps.

One process keeps the SQLite database on a single disk, which is what a single
hosted service (for example Render with a persistent disk) gives you.

    python -m quote_recovery.serve

Intervals (minutes) can be changed with QR_RESEARCH_SWEEP_MINUTES (30),
QR_STAGE_WATCH_MINUTES (10) and QR_QUOTE_SENT_SWEEP_MINUTES (15).
"""
from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from typing import Any

from .logging_utils import get_logger
from .wiring import App, build

log = get_logger(__name__)


def schedule(app: App) -> list[tuple[str, float, Callable[[], Any]]]:
    from .cli import research_sweep
    from .stage_watch import check_stage_changes

    def minutes(name: str, default: float) -> float:
        return float(os.environ.get(name, default)) * 60

    return [
        ("stage-watch", minutes("QR_STAGE_WATCH_MINUTES", 10),
         lambda: check_stage_changes(app.hs, app.store, app.mapping, app.settings)),
        ("quote-sent-sweep", minutes("QR_QUOTE_SENT_SWEEP_MINUTES", 15), app.notice.sweep),
        ("research-sweep", minutes("QR_RESEARCH_SWEEP_MINUTES", 30), lambda: research_sweep(app)),
    ]


def tick(jobs: list[tuple[str, float, Callable[[], Any]]], last: dict[str, float], now: float) -> list[str]:
    """Run every job that is due. A failing job is logged and tried again next interval."""
    ran = []
    for name, every, fn in jobs:
        if now - last.get(name, float("-inf")) < every:
            continue
        last[name] = now
        try:
            fn()
            ran.append(name)
        except Exception as e:  # keep the scheduler alive
            log.warning("scheduled %s failed: %s", name, type(e).__name__)
    return ran


def _scheduler(app: App, stop: threading.Event) -> None:
    jobs, last = schedule(app), {}
    while not stop.is_set():
        tick(jobs, last, time.monotonic())
        stop.wait(30)


def _worker(app: App, stop: threading.Event) -> None:
    from .worker import work_once
    while not stop.is_set():
        try:
            if work_once(app) is None:
                stop.wait(1.0)
        except Exception as e:  # work_once already records job failures
            log.warning("worker loop error: %s", type(e).__name__)
            stop.wait(5.0)


def main() -> None:  # pragma: no cover
    import uvicorn

    from .app import create_app

    app = build()  # refuses live mode while any production blocker remains
    stop = threading.Event()
    for target in (_worker, _scheduler):
        threading.Thread(target=target, args=(app, stop), daemon=True, name=target.__name__).start()
    log.info("serving in %s mode", app.settings.mode)
    try:
        uvicorn.run(create_app(app), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), log_level="info")
    finally:
        stop.set()


if __name__ == "__main__":  # pragma: no cover
    main()
