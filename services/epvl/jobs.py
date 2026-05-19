"""In-service shim for the EPVL validator's `jobs` import surface.

The validator code (copied from the monolith under `dimensions/`) imports
`emit_phase`, `current_job_id`, and `current_module` from a top-level `jobs`
module. In the monolith those are backed by a daemon-thread job registry; here
they are plain ContextVars set per HTTP request by `app.py`.

The rest of the monolith `jobs.py` (daemon threads, SSE subscribers, Mongo
write on terminal done) stays on the gateway side — none of that belongs in
the validation service.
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
    """Forward a phase event to the per-request callback, if one is bound.

    Safe to call with no active context — becomes a no-op, same as the
    monolith's behaviour when called from the legacy sync endpoints.
    """
    cb = current_on_phase.get()
    if cb is not None:
        try:
            cb(event)
        except Exception:
            # A broken callback must never block the validator.
            pass
