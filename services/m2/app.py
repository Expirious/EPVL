"""M2 — Lexical Reinvention service.

Endpoints:
  POST /strip      — legacy: strip + EPVL-validate in one call (kept).
  POST /transform  — strip adjectives only. Fast.
  POST /validate   — EPVL-validate the stripped worksheet against the
                     original. The slow path.

The stripped text is what the educator reviews and exports to students.
Candidate replacement adjectives are intentionally NOT generated — students
fill the blanks offline.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, Optional

from fastapi import FastAPI
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from module2 import AdjectiveReinventionModule  # noqa: E402
from epvl_client import get_epvl_client  # noqa: E402
from stream import run_streaming  # noqa: E402
from jobs import emit_phase  # noqa: E402


API_KEY = os.getenv("OPENAI_API_KEY")
_reinventor: Optional[AdjectiveReinventionModule] = None


def _get_reinventor() -> AdjectiveReinventionModule:
    global _reinventor
    if _reinventor is None:
        if not API_KEY:
            raise RuntimeError("OPENAI_API_KEY not set in the M2 service env")
        _reinventor = AdjectiveReinventionModule(api_key=API_KEY)
    return _reinventor


app = FastAPI(title="M2 — Lexical Reinvention", version="0.3.0")


class StripRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    text: str
    validation_passes: int = 3
    job_id: Optional[str] = None
    module: Optional[str] = "module_2_reinvention"


class ValidateRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    original_text: str
    transformed_text: str
    validation_passes: int = 3
    job_id: Optional[str] = None
    module: Optional[str] = "module_2_reinvention"


@app.get("/health")
def health():
    return {"status": "ok", "service": "m2", "has_api_key": bool(API_KEY)}


@app.post("/transform")
async def transform(req: StripRequest):
    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        emit_phase({"phase": "stripping", "label": "Removing adjectives"})
        reinventor = _get_reinventor()
        strip_result = await reinventor.strip_adjectives(text=req.text, age=req.age)
        return {
            "success": True,
            "original_text": req.text,
            "stripped_text": strip_result.get("stripped_text", ""),
            "strip_result": strip_result,
        }

    return run_streaming(handler, {}, job_id=req.job_id, module=req.module)


@app.post("/validate")
async def validate(req: ValidateRequest):
    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        client = get_epvl_client(API_KEY)
        validation_result = await client.validate_all_dimensions(
            age=req.age,
            transformed_content=req.transformed_text,
            original_content=req.original_text,
            max_passes=req.validation_passes,
            module_name=req.module or "module_2_reinvention",
        )
        synthesis = await client.generate_cross_dimensional_synthesis(validation_result)
        return {
            "success": True,
            "validation": validation_result,
            "synthesis": synthesis,
            "conflicts": validation_result.get("conflicts", []),
            "standalone_flags": validation_result.get("standalone_flags", []),
        }

    return run_streaming(handler, {}, job_id=req.job_id, module=req.module)


@app.post("/strip")
async def strip(req: StripRequest):
    """Legacy: combined transform + validate in one call."""
    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        emit_phase({"phase": "stripping", "label": "Removing adjectives"})
        reinventor = _get_reinventor()
        strip_result = await reinventor.strip_adjectives(text=req.text, age=req.age)
        stripped_text = strip_result.get("stripped_text", "")

        client = get_epvl_client(API_KEY)
        validation_result = await client.validate_all_dimensions(
            age=req.age,
            transformed_content=stripped_text,
            original_content=req.text,
            max_passes=req.validation_passes,
            module_name="module_2_reinvention",
        )
        synthesis = await client.generate_cross_dimensional_synthesis(validation_result)

        return {
            "success": True,
            "original_text": req.text,
            "stripped_text": stripped_text,
            "strip_result": strip_result,
            "validation": validation_result,
            "synthesis": synthesis,
            "conflicts": validation_result.get("conflicts", []),
            "standalone_flags": validation_result.get("standalone_flags", []),
        }

    return run_streaming(handler, {}, job_id=req.job_id, module=req.module)


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "7012"))
    uvicorn.run(app, host="0.0.0.0", port=port)
