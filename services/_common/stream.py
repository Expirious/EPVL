"""Shared NDJSON streaming helper for transformation microservices.

Every transformation service (M1-M4) exposes one or more POST endpoints that:
  1. Receive a request payload (age, text, module-specific knobs)
  2. Run the wrapped module class inside an asyncio task
  3. Forward `emit_phase` events + the final result dict over an NDJSON stream

`run_streaming(handler, req_dict, *, job_id, module)` captures all of that in
one place so each service's `app.py` stays focused on endpoint wiring and
payload shape.

ContextVar lifecycle note: Starlette runs the body iterator in a Context
separate from the handler's, so `set`/`reset` MUST happen inside the
generator (same bug we hit in services/epvl/app.py).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Awaitable, Callable, Dict, Optional

from fastapi.responses import StreamingResponse

from jobs import current_job_id, current_module, current_on_phase


Handler = Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]


def run_streaming(
    handler: Handler,
    payload: Dict[str, Any],
    *,
    job_id: Optional[str] = None,
    module: Optional[str] = None,
) -> StreamingResponse:
    """Execute `handler(payload)` and stream phases + result as NDJSON."""

    queue: asyncio.Queue = asyncio.Queue()

    def on_phase(event: Dict[str, Any]) -> None:
        queue.put_nowait({"kind": "phase", "event": event})

    async def stream():
        phase_token = current_on_phase.set(on_phase)
        jobid_token = current_job_id.set(job_id)
        module_token = current_module.set(module)

        async def runner():
            try:
                result = await handler(payload)
                await queue.put({"kind": "result", "result": result})
            except BaseException as e:
                await queue.put({"kind": "error", "error": f"{type(e).__name__}: {e}"})
            finally:
                await queue.put(None)

        task = asyncio.create_task(runner())
        try:
            while True:
                msg = await queue.get()
                if msg is None:
                    break
                yield json.dumps(msg, ensure_ascii=False) + "\n"
        finally:
            try:
                current_on_phase.reset(phase_token)
                current_job_id.reset(jobid_token)
                current_module.reset(module_token)
            except ValueError:
                current_on_phase.set(None)
                current_job_id.set(None)
                current_module.set(None)
            if not task.done():
                task.cancel()

    return StreamingResponse(stream(), media_type="application/x-ndjson")
