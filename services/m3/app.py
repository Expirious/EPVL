"""M3 — Multilingual Integration service.

Endpoints:
  POST /integrate  — legacy: transform + validate in one call (kept).
  POST /transform  — integrate target language only (no EPVL).
  POST /validate   — EPVL-validate the integrated text.

`generate_all_stages` mode is treated as transform-only because each stage
is independently meaningful; the gateway runs the combined `/integrate`
endpoint for that path so the per-stage validations remain bundled.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, Optional

from fastapi import FastAPI
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from module3 import MultilingualIntegrator  # noqa: E402
from epvl_client import get_epvl_client  # noqa: E402
from stream import run_streaming  # noqa: E402
from jobs import emit_phase  # noqa: E402


API_KEY = os.getenv("OPENAI_API_KEY")
_integrator: Optional[MultilingualIntegrator] = None


def _get_integrator() -> MultilingualIntegrator:
    global _integrator
    if _integrator is None:
        if not API_KEY:
            raise RuntimeError("OPENAI_API_KEY not set in the M3 service env")
        _integrator = MultilingualIntegrator(api_key=API_KEY)
    return _integrator


app = FastAPI(title="M3 — Multilingual Integration", version="0.2.0")


class IntegrateRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    text: str
    stage: int = 1
    source_language: str = "English"
    target_language: str = "German"
    generate_all_stages: bool = False
    validation_passes: int = 3
    job_id: Optional[str] = None
    module: Optional[str] = "module_3_multilingual"


class TransformRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    text: str
    stage: int = 1
    source_language: str = "English"
    target_language: str = "German"
    generate_all_stages: bool = False
    # Used only when generate_all_stages=True — each stage gets its own
    # full EPVL validation pass so the educator can review it.
    validation_passes: int = 3
    job_id: Optional[str] = None
    module: Optional[str] = "module_3_multilingual"


class ValidateRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    original_text: str
    transformed_text: str
    validation_passes: int = 3
    job_id: Optional[str] = None
    module: Optional[str] = "module_3_multilingual"


@app.get("/health")
def health():
    return {"status": "ok", "service": "m3", "has_api_key": bool(API_KEY)}


@app.post("/transform")
async def transform(req: TransformRequest):
    """Run integration only — no EPVL. Single stage or all stages."""
    if not req.generate_all_stages and (req.stage < 1 or req.stage > 3):
        async def bad_handler(_p: Dict[str, Any]) -> Dict[str, Any]:
            raise ValueError("Stage must be between 1 and 3")
        return run_streaming(bad_handler, {}, job_id=req.job_id, module=req.module)

    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        label = (
            f"Integrating {req.target_language} across 3 stages"
            if req.generate_all_stages
            else f"Integrating {req.target_language} (stage {req.stage})"
        )
        emit_phase({"phase": "integrating", "label": label})
        integrator = _get_integrator()
        if req.generate_all_stages:
            # All-stages needs per-stage validation so the educator can
            # review each stage independently from the M3 panel. The EPVL
            # client is fetched here (lazy, shared) and threaded into
            # integrate_all_stages, which emits per-stage progress events
            # so the in-flight UI can show concurrent stage state.
            client = get_epvl_client(API_KEY)
            result = await integrator.integrate_all_stages(
                text=req.text,
                age=req.age,
                source_language=req.source_language,
                target_language=req.target_language,
                epvl_validator=client,
                validation_passes=req.validation_passes,
            )
            return {"success": True, "generate_all_stages": True, **result}

        integration = await integrator.integrate_stage(
            text=req.text,
            stage=req.stage,
            age=req.age,
            source_language=req.source_language,
            target_language=req.target_language,
        )
        return {
            "success": True,
            "generate_all_stages": False,
            "integration": integration,
            "original_text": req.text,
            "integrated_text": integration.get("integrated_text", ""),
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
            module_name=req.module or "module_3_multilingual",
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


@app.post("/integrate")
async def integrate(req: IntegrateRequest):
    """Legacy: combined transform + validate in one call."""
    if not req.generate_all_stages and (req.stage < 1 or req.stage > 3):
        async def bad_handler(_p: Dict[str, Any]) -> Dict[str, Any]:
            raise ValueError("Stage must be between 1 and 3")
        return run_streaming(bad_handler, {}, job_id=req.job_id, module=req.module)

    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        label = (
            f"Integrating {req.target_language} across 3 stages"
            if req.generate_all_stages
            else f"Integrating {req.target_language} (stage {req.stage})"
        )
        emit_phase({"phase": "integrating", "label": label})
        integrator = _get_integrator()
        client = get_epvl_client(API_KEY)
        if req.generate_all_stages:
            return await integrator.integrate_all_stages_with_validation(
                text=req.text,
                age=req.age,
                epvl_validator=client,
                source_language=req.source_language,
                target_language=req.target_language,
                validation_passes=req.validation_passes,
            )
        return await integrator.integrate_with_validation(
            text=req.text,
            stage=req.stage,
            age=req.age,
            epvl_validator=client,
            source_language=req.source_language,
            target_language=req.target_language,
            validation_passes=req.validation_passes,
        )

    return run_streaming(handler, {}, job_id=req.job_id, module=req.module)


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "7013"))
    uvicorn.run(app, host="0.0.0.0", port=port)
