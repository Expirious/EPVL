"""M1 — Age-Based Text Simplification service.

Wraps `AgeBasedSimplifier` (from `module1.py`, copied into the image
unchanged) and calls the EPVL service over HTTP via `epvl_client.py` —
same module code that the monolith used, just in its own container now.

Endpoints:
  POST /simplify   — legacy: transform + validate in one call (kept for
                     backward compatibility with older clients).
  POST /transform  — transform only (no EPVL). Returns the simplified text +
                     metadata. Fast — one GPT call.
  POST /validate   — validate-only. Takes the original + transformed text and
                     runs `validate_all_dimensions` + synthesis. The slow path.

Both new endpoints stream NDJSON and emit phase events the same way the
combined endpoint does.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Optional

from fastapi import FastAPI
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from module1 import AgeBasedSimplifier  # noqa: E402
from epvl_client import get_epvl_client  # noqa: E402
from stream import run_streaming  # noqa: E402
from jobs import emit_phase  # noqa: E402


API_KEY = os.getenv("OPENAI_API_KEY")
_simplifier: Optional[AgeBasedSimplifier] = None


def _get_simplifier() -> AgeBasedSimplifier:
    global _simplifier
    if _simplifier is None:
        if not API_KEY:
            raise RuntimeError("OPENAI_API_KEY not set in the M1 service env")
        _simplifier = AgeBasedSimplifier(api_key=API_KEY)
    return _simplifier


app = FastAPI(title="M1 — Text Simplification", version="0.2.0")


class SimplifyRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    text: str
    preserve_elements: Optional[List[str]] = None
    validation_passes: int = 3
    job_id: Optional[str] = None
    module: Optional[str] = "module_1_simplification"


class ValidateRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    original_text: str
    transformed_text: str
    validation_passes: int = 3
    job_id: Optional[str] = None
    module: Optional[str] = "module_1_simplification"


@app.get("/health")
def health():
    return {"status": "ok", "service": "m1", "has_api_key": bool(API_KEY)}


@app.post("/transform")
async def transform(req: SimplifyRequest):
    """Run the simplification step only — no EPVL call."""
    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        emit_phase({"phase": "simplifying", "label": "Simplifying text for target age"})
        preserve = req.preserve_elements or [
            "emotional arc",
            "character motivation",
            "plot causality",
            "atmospheric tension",
        ]
        result = await _get_simplifier().simplify(
            text=req.text,
            age=req.age,
            preserve_elements=preserve,
        )
        # Match the shape consumers already expect under the `simplification`
        # key when a transform-only result is returned.
        return {
            "success": True,
            "simplification": result,
            "original_text": req.text,
            "simplified_text": result.get("simplified_text", ""),
        }

    return run_streaming(handler, {}, job_id=req.job_id, module=req.module)


@app.post("/validate")
async def validate(req: ValidateRequest):
    """Run EPVL validation + synthesis on a previously transformed text."""
    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        client = get_epvl_client(API_KEY)
        validation_results = await client.validate_all_dimensions(
            age=req.age,
            transformed_content=req.transformed_text,
            original_content=req.original_text,
            max_passes=req.validation_passes,
            module_name=req.module or "module_1_simplification",
        )
        synthesis = await client.generate_cross_dimensional_synthesis(validation_results)
        return {
            "success": True,
            "validation": validation_results,
            "synthesis": synthesis,
            "conflicts": validation_results.get("conflicts", []),
            "standalone_flags": validation_results.get("standalone_flags", []),
        }

    return run_streaming(handler, {}, job_id=req.job_id, module=req.module)


@app.post("/simplify")
async def simplify(req: SimplifyRequest):
    """Legacy: combined transform + validate in one call."""
    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        preserve = req.preserve_elements or [
            "emotional arc",
            "character motivation",
            "plot causality",
            "atmospheric tension",
        ]
        return await _get_simplifier().simplify_with_validation(
            text=req.text,
            age=req.age,
            epvl_validator=get_epvl_client(API_KEY),
            preserve_elements=preserve,
            validation_passes=req.validation_passes,
        )

    return run_streaming(handler, {}, job_id=req.job_id, module=req.module)


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "7011"))
    uvicorn.run(app, host="0.0.0.0", port=port)
