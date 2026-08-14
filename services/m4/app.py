"""M4 — Visual Re-Narration service.

Two endpoints:
  POST /generate     — full text → scene pipeline (prompt → gpt-image-1 → vision analysis → EPVL validate).
  POST /regenerate   — regenerate a single scene from an edited visual_prompt.

Images are saved under /app/outputs (mount a volume if you want durability).
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import FastAPI
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from module4 import VisualRenarrator, save_visual_narrative_results  # noqa: E402
from epvl_client import get_epvl_client  # noqa: E402
from stream import run_streaming  # noqa: E402
from jobs import emit_phase  # noqa: E402


API_KEY = os.getenv("OPENAI_API_KEY")
_renarrator: Optional[VisualRenarrator] = None


def _get_renarrator() -> VisualRenarrator:
    global _renarrator
    if _renarrator is None:
        if not API_KEY:
            raise RuntimeError("OPENAI_API_KEY not set in the M4 service env")
        _renarrator = VisualRenarrator(api_key=API_KEY)
    return _renarrator


app = FastAPI(title="M4 — Visual Re-Narration", version="0.1.0")


class GenerateRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    text: str
    style: str = "storybook"
    save_images: bool = False
    validation_passes: int = 3
    image_quality: str = "high"
    job_id: Optional[str] = None
    module: Optional[str] = "module_4_visual_renarration"


class RegenerateRequest(BaseModel):
    age: int = Field(..., ge=6, le=12)
    visual_prompt: str
    style: str = "storybook"
    original_text: str = ""
    validation_passes: int = 3
    image_quality: str = "high"
    job_id: Optional[str] = None
    module: Optional[str] = "module_4_visual_renarration"


@app.get("/health")
def health():
    return {"status": "ok", "service": "m4", "has_api_key": bool(API_KEY)}


@app.post("/generate")
async def generate(req: GenerateRequest):
    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        emit_phase({"phase": "generating_visual", "label": f"Generating {req.style} scene"})
        renarrator = _get_renarrator()
        client = get_epvl_client(API_KEY)
        result = await renarrator.generate_visual_narrative(
            text=req.text,
            age=req.age,
            style=req.style,
            epvl_validator=client,
            validate_before_generation=True,
            validation_passes=req.validation_passes,
            save_images=req.save_images,
            image_quality=req.image_quality,
        )
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename_prefix = f"visual_age{req.age}_{req.style}_{timestamp}"
        try:
            save_visual_narrative_results(result, filename_prefix)
        except Exception as e:
            print(f"[m4] could not save narrative results: {e}")
        return {
            "success": True,
            "original_text": req.text,
            "scenes": result["scenes"],
            "metadata": result.get("metadata", {}),
            "validation_summary": result.get("validation_summary", {}),
        }

    return run_streaming(handler, {}, job_id=req.job_id, module=req.module)


@app.post("/regenerate")
async def regenerate(req: RegenerateRequest):
    async def handler(_payload: Dict[str, Any]) -> Dict[str, Any]:
        emit_phase({"phase": "regenerating_visual", "label": "Regenerating scene from edited prompt"})
        renarrator = _get_renarrator()
        client = get_epvl_client(API_KEY)
        result = await renarrator.regenerate_scene(
            visual_prompt=req.visual_prompt,
            age=req.age,
            style=req.style,
            original_text=req.original_text,
            epvl_validator=client,
            validation_passes=req.validation_passes,
            image_quality=req.image_quality,
        )
        return {
            "success": True,
            "image": result["image"],
            "validation": result["validation"],
            "image_description": result["image_description"],
        }

    return run_streaming(handler, {}, job_id=req.job_id, module=req.module)


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "7014"))
    uvicorn.run(app, host="0.0.0.0", port=port)
