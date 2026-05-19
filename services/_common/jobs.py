"""Per-request ContextVar shim shared by every transformation microservice.

Mirrors `Server/jobs.py`'s import surface (`emit_phase`, `current_job_id`,
`current_module`) so modules copied from the monolith work unchanged. Each
service ships its own copy of this file — see `services/m*/Dockerfile`.
"""

import contextvars
from typing import Callable, Optional


current_on_phase: contextvars.ContextVar[Optional[Callable]] = \
    contextvars.ContextVar("current_on_phase", default=None)

current_job_id: contextvars.ContextVar[Optional[str]] = \
    contextvars.ContextVar("current_job_id", default=None)

current_module: contextvars.ContextVar[Optional[str]] = \
    contextvars.ContextVar("current_module", default=None)


def emit_phase(event):
    cb = current_on_phase.get()
    if cb is not None:
        try:
            cb(event)
        except Exception:
            pass
