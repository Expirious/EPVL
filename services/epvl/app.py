"""EPVL validation service (Step 2 of the strangler-fig migration).

Extracts `CrossDimensionalValidator` into an independent HTTP service. The
monolith gateway reaches this service via `Server/epvl_client.py`; legacy
callers that still instantiate `CrossDimensionalValidator` in-process continue
to work unchanged because the gateway client falls back to the local class
when `EPVL_SERVICE_URL` is unset.

Endpoints
---------
GET  /health         — adapter status for Mongo / ES / Redis + OpenAI key presence.
POST /validate       — NDJSON stream. One line per phase event + one terminal
                       line with the full result dict. Mirrors the monolith's
                       SSE phase contract so the gateway can forward phases to
                       the browser without translation.
POST /synthesize     — Plain JSON. Wraps `generate_cross_dimensional_synthesis`.

Phase streaming uses NDJSON (not SSE) because the client lives on the server
side and there is no browser between us — plain chunked JSON lines are lighter
and easier to parse with httpx.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

# The image copies `Server/dimensions/` to /app/dimensions so this import
# resolves without any path gymnastics — but we add the script dir explicitly
# to keep `python app.py` working in local dev too.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dimensions.cross_dimensional_validator import CrossDimensionalValidator  # noqa: E402
from jobs import current_job_id, current_module, current_on_phase  # noqa: E402


API_KEY = os.getenv("OPENAI_API_KEY")

# One validator instance per process: the class is stateless between runs
# (all mutable state lives in kwargs / module-level caches) and holds an
# AsyncOpenAI client we want to reuse.
_validator: Optional[CrossDimensionalValidator] = None


def _get_validator() -> CrossDimensionalValidator:
    global _validator
    if _validator is None:
        if not API_KEY:
            raise RuntimeError("OPENAI_API_KEY not set in the EPVL service env")
        _validator = CrossDimensionalValidator(api_key=API_KEY)
    return _validator


app = FastAPI(title="EPVL Validation Service", version="0.1.0")


class ValidateRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    transformed_content: str
    original_content: str
    max_passes: int = 3
    module_name: Optional[str] = None
    # Optional free-form module context. Module 4 uses it to clarify that the
    # transformed_content is a description of an image (not student-facing text)
    # so each dimension validator scopes its critique to visual content rather
    # than the analytical vocabulary used to describe it.
    module_context: Optional[str] = None
    # Threaded from the gateway so the per-flag ES writes inside the validator
    # can attach job_id + module without ContextVars crossing process boundaries.
    job_id: Optional[str] = None
    module: Optional[str] = None


class SynthesizeRequest(BaseModel):
    validation_results: Dict[str, Any]


@app.get("/health")
def health():
    try:
        from storage import health as storage_health  # type: ignore
        storage = storage_health()
    except Exception as e:
        storage = {"error": str(e)}
    return {
        "status": "ok",
        "service": "epvl",
        "has_api_key": bool(API_KEY),
        "storage": storage,
    }


@app.post("/validate")
async def validate(req: ValidateRequest):
    """Run cross-dimensional validation, streaming phase events as NDJSON.

    ContextVar lifecycle note
    -------------------------
    Starlette runs `StreamingResponse`'s body iterator inside a fresh anyio
    task Context, separate from the request handler's Context. That means
    the `set/reset` pair MUST live inside the stream generator itself — any
    token created in the handler would raise `ValueError: <Token ...> was
    created in a different Context` when reset from within the stream.
    Spawning `asyncio.create_task(runner())` from inside the generator is
    also what lets the runner's context copy pick up our bound values.
    """

    queue: asyncio.Queue = asyncio.Queue()

    def on_phase(event: Dict[str, Any]) -> None:
        # Called (synchronously) from deep inside the validator. We can't
        # await here, so drop onto the queue without blocking. Queue has no
        # bound — phase events are small and bursty, not a memory risk.
        queue.put_nowait({"kind": "phase", "event": event})

    async def stream():
        # Bind per-request context INSIDE the generator so `reset` below
        # runs in the same Context as `set`. See note on method docstring.
        phase_token = current_on_phase.set(on_phase)
        jobid_token = current_job_id.set(req.job_id)
        module_token = current_module.set(req.module)

        async def runner():
            try:
                result = await _get_validator().validate_all_dimensions(
                    age=req.age,
                    transformed_content=req.transformed_content,
                    original_content=req.original_content,
                    max_passes=req.max_passes,
                    module_name=req.module_name,
                    module_context=req.module_context,
                )
                await queue.put({"kind": "result", "result": result})
            except BaseException as e:  # match the gateway's catch breadth
                await queue.put({"kind": "error", "error": f"{type(e).__name__}: {e}"})
            finally:
                await queue.put(None)  # sentinel

        task = asyncio.create_task(runner())
        try:
            while True:
                msg = await queue.get()
                if msg is None:
                    break
                # NDJSON: one compact JSON object per line. ensure_ascii=False
                # so German / other non-ASCII content streams cleanly.
                yield json.dumps(msg, ensure_ascii=False) + "\n"
        finally:
            try:
                current_on_phase.reset(phase_token)
                current_job_id.reset(jobid_token)
                current_module.reset(module_token)
            except ValueError:
                # Defensive: if set/reset ever cross Contexts again (e.g. a
                # future middleware re-wraps the body iterator), fall back
                # to plain .set(None) so we don't crash the response.
                current_on_phase.set(None)
                current_job_id.set(None)
                current_module.set(None)
            if not task.done():
                task.cancel()

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.post("/synthesize")
async def synthesize(req: SynthesizeRequest):
    try:
        synthesis = await _get_validator().generate_cross_dimensional_synthesis(
            req.validation_results
        )
        return JSONResponse({"synthesis": synthesis})
    except BaseException as e:
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


# --- Local dev entry point ---------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "7001"))
    uvicorn.run(app, host="0.0.0.0", port=port)
