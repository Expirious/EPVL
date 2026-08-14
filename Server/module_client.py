"""HTTP clients for the four transformation microservices (Step 3).

Each function mirrors the public shape of the corresponding `_run_*` body in
`app.py` — the gateway calls these in place of instantiating the module
classes directly. When the corresponding `M{N}_SERVICE_URL` env var is unset
or the service is unreachable, we transparently fall back to running the
module in-process (the same code path the monolith used before Step 3).

Phase events from the service's NDJSON stream are forwarded to the gateway's
`emit_phase`, so the browser SSE progress overlay keeps working unchanged.

The return dicts are whatever the `_run_*` bodies expected from the modules
BEFORE the outer gateway post-processing — i.e. the raw per-module return
shape. The gateway still does its own post-processing on top (file saves,
adding `file_name`, etc). This keeps the blast radius of Step 3 tight:
app.py only flips the "run the module" call, not the shaping around it.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional


def _url(env_name: str) -> Optional[str]:
    val = os.getenv(env_name, "").strip()
    return val or None


DEFAULT_TIMEOUT = float(os.getenv("MODULE_CLIENT_TIMEOUT", "900"))


async def _stream_call(url: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """POST to a service's NDJSON endpoint and collect the terminal result.

    Forwards phase events onto the gateway's `emit_phase` so the browser
    progress overlay keeps rendering the same way it did in the monolith.
    """
    import httpx

    try:
        from jobs import emit_phase  # type: ignore
    except Exception:
        def emit_phase(_ev):  # type: ignore
            return

    result: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None

    async with httpx.AsyncClient(timeout=httpx.Timeout(DEFAULT_TIMEOUT)) as client:
        async with client.stream("POST", url, json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    print(f"[module_client] bad NDJSON line: {line[:200]}")
                    continue
                kind = msg.get("kind")
                if kind == "phase":
                    emit_phase(msg.get("event") or {})
                elif kind == "result":
                    result = msg.get("result") or {}
                elif kind == "error":
                    error_message = msg.get("error") or "unknown error"
                    break

    if error_message is not None:
        raise RuntimeError(f"service error: {error_message}")
    if result is None:
        raise RuntimeError("service closed stream without a result")
    return result


def _current_job_context() -> tuple[Optional[str], Optional[str]]:
    try:
        from jobs import current_job_id, current_module  # type: ignore
        return current_job_id.get(), current_module.get()
    except Exception:
        return None, None


# ============================================================================
# Two-phase helpers (transform-only / validate-only)
# ----------------------------------------------------------------------------
# These power the new lifecycle: gateway runs transform first, publishes
# `transformation_done`, then runs validate. Old combined helpers below stay
# for backward compatibility and the in-process fallback path.
# ============================================================================

async def _validate_via_service(
    service_env: str,
    *,
    age: int,
    original_text: str,
    transformed_text: str,
    validation_passes: int,
    module: str,
    api_key: str,
) -> Dict[str, Any]:
    """Common /validate caller for m1/m2/m3. Falls back in-process if needed."""
    url = _url(service_env)
    if url:
        try:
            job_id, ctx_module = _current_job_context()
            return await _stream_call(
                f"{url}/validate",
                {
                    "age": age,
                    "original_text": original_text,
                    "transformed_text": transformed_text,
                    "validation_passes": validation_passes,
                    "job_id": job_id,
                    "module": ctx_module or module,
                },
            )
        except Exception as e:
            print(f"[module_client/{service_env}] /validate unreachable ({e}); in-process fallback")

    # In-process fallback — uses the EPVL HTTP client which itself falls back.
    from epvl_client import get_epvl_client
    client = get_epvl_client(api_key)
    validation_result = await client.validate_all_dimensions(
        age=age,
        transformed_content=transformed_text,
        original_content=original_text,
        max_passes=validation_passes,
        module_name=module,
    )
    synthesis = await client.generate_cross_dimensional_synthesis(validation_result)
    return {
        "success": True,
        "validation": validation_result,
        "synthesis": synthesis,
        "conflicts": validation_result.get("conflicts", []),
        "standalone_flags": validation_result.get("standalone_flags", []),
    }


# ============================================================================
# M1 — Text Simplification
# ============================================================================

async def transform_simplify(
    *, text: str, age: int, api_key: str,
    preserve_elements: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Transform-only: simplify text, no EPVL."""
    url = _url("M1_SERVICE_URL")
    if url:
        try:
            job_id, module = _current_job_context()
            return await _stream_call(
                f"{url}/transform",
                {
                    "age": age,
                    "text": text,
                    "preserve_elements": preserve_elements,
                    "job_id": job_id,
                    "module": module or "module_1_simplification",
                },
            )
        except Exception as e:
            print(f"[module_client/m1] /transform unreachable ({e}); in-process fallback")

    from module1 import AgeBasedSimplifier
    from jobs import emit_phase
    emit_phase({"phase": "simplifying", "label": "Simplifying text for target age"})
    simplifier = AgeBasedSimplifier(api_key=api_key)
    preserve = preserve_elements or [
        "emotional arc", "character motivation", "plot causality", "atmospheric tension",
    ]
    result = await simplifier.simplify(text=text, age=age, preserve_elements=preserve)
    return {
        "success": True,
        "simplification": result,
        "original_text": text,
        "simplified_text": result.get("simplified_text", ""),
    }


async def validate_simplify(
    *, original_text: str, transformed_text: str, age: int, api_key: str,
    validation_passes: int = 3,
) -> Dict[str, Any]:
    return await _validate_via_service(
        "M1_SERVICE_URL",
        age=age,
        original_text=original_text,
        transformed_text=transformed_text,
        validation_passes=validation_passes,
        module="module_1_simplification",
        api_key=api_key,
    )


async def simplify(
    *, text: str, age: int, api_key: str, validation_passes: int = 3,
    preserve_elements: Optional[List[str]] = None,
) -> Dict[str, Any]:
    url = _url("M1_SERVICE_URL")
    if url:
        try:
            job_id, module = _current_job_context()
            return await _stream_call(
                f"{url}/simplify",
                {
                    "age": age,
                    "text": text,
                    "preserve_elements": preserve_elements,
                    "validation_passes": validation_passes,
                    "job_id": job_id,
                    "module": module or "module_1_simplification",
                },
            )
        except Exception as e:
            print(f"[module_client/m1] service unreachable ({e}); falling back in-process")

    # --- In-process fallback -----------------------------------------------
    from module1 import AgeBasedSimplifier
    from epvl_client import get_epvl_client
    from jobs import emit_phase

    emit_phase({"phase": "simplifying", "label": "Simplifying text for target age"})
    simplifier = AgeBasedSimplifier(api_key=api_key)
    preserve = preserve_elements or [
        "emotional arc",
        "character motivation",
        "plot causality",
        "atmospheric tension",
    ]
    return await simplifier.simplify_with_validation(
        text=text,
        age=age,
        epvl_validator=get_epvl_client(api_key),
        preserve_elements=preserve,
        validation_passes=validation_passes,
    )


# ============================================================================
# M2 — Lexical Reinvention
# ============================================================================

async def transform_strip(
    *, text: str, age: int, api_key: str,
) -> Dict[str, Any]:
    """Transform-only: strip adjectives, no EPVL."""
    url = _url("M2_SERVICE_URL")
    if url:
        try:
            job_id, module = _current_job_context()
            return await _stream_call(
                f"{url}/transform",
                {
                    "age": age,
                    "text": text,
                    "job_id": job_id,
                    "module": module or "module_2_reinvention",
                },
            )
        except Exception as e:
            print(f"[module_client/m2] /transform unreachable ({e}); in-process fallback")

    from module2 import AdjectiveReinventionModule
    from jobs import emit_phase
    emit_phase({"phase": "stripping", "label": "Removing adjectives"})
    reinventor = AdjectiveReinventionModule(api_key=api_key)
    strip_result = await reinventor.strip_adjectives(text=text, age=age)
    return {
        "success": True,
        "original_text": text,
        "stripped_text": strip_result.get("stripped_text", ""),
        "strip_result": strip_result,
    }


async def validate_strip(
    *, original_text: str, transformed_text: str, age: int, api_key: str,
    validation_passes: int = 3,
) -> Dict[str, Any]:
    return await _validate_via_service(
        "M2_SERVICE_URL",
        age=age,
        original_text=original_text,
        transformed_text=transformed_text,
        validation_passes=validation_passes,
        module="module_2_reinvention",
        api_key=api_key,
    )


async def reinvent(
    *, text: str, age: int, api_key: str, validation_passes: int = 3,
) -> Dict[str, Any]:
    """Strip adjectives, then EPVL-validate the stripped worksheet.

    Mirrors M1's shape: one transform call + validate_all_dimensions on
    the transformed text. Candidate replacement adjectives are not
    generated — students fill the blanks offline from the exported
    worksheet.
    """
    url = _url("M2_SERVICE_URL")
    if url:
        try:
            job_id, module = _current_job_context()
            return await _stream_call(
                f"{url}/strip",
                {
                    "age": age,
                    "text": text,
                    "validation_passes": validation_passes,
                    "job_id": job_id,
                    "module": module or "module_2_reinvention",
                },
            )
        except Exception as e:
            print(f"[module_client/m2] service unreachable ({e}); falling back in-process")

    from module2 import AdjectiveReinventionModule
    from epvl_client import get_epvl_client
    from jobs import emit_phase

    emit_phase({"phase": "stripping", "label": "Removing adjectives"})
    reinventor = AdjectiveReinventionModule(api_key=api_key)
    strip_result = await reinventor.strip_adjectives(text=text, age=age)
    stripped_text = strip_result.get("stripped_text", "")

    client = get_epvl_client(api_key)
    validation_result = await client.validate_all_dimensions(
        age=age,
        transformed_content=stripped_text,
        original_content=text,
        max_passes=validation_passes,
        module_name="module_2_reinvention",
    )
    synthesis = await client.generate_cross_dimensional_synthesis(validation_result)

    return {
        "success": True,
        "original_text": text,
        "stripped_text": stripped_text,
        "strip_result": strip_result,
        "validation": validation_result,
        "synthesis": synthesis,
        "conflicts": validation_result.get("conflicts", []),
        "standalone_flags": validation_result.get("standalone_flags", []),
    }


# ============================================================================
# M3 — Multilingual Integration
# ============================================================================

async def transform_integrate(
    *, text: str, age: int, api_key: str, stage: int = 1,
    source_language: str = "English", target_language: str = "German",
    generate_all_stages: bool = False,
) -> Dict[str, Any]:
    """Transform-only: integrate target language, no EPVL."""
    url = _url("M3_SERVICE_URL")
    if url:
        try:
            job_id, module = _current_job_context()
            return await _stream_call(
                f"{url}/transform",
                {
                    "age": age,
                    "text": text,
                    "stage": stage,
                    "source_language": source_language,
                    "target_language": target_language,
                    "generate_all_stages": generate_all_stages,
                    "job_id": job_id,
                    "module": module or "module_3_multilingual",
                },
            )
        except Exception as e:
            print(f"[module_client/m3] /transform unreachable ({e}); in-process fallback")

    from module3 import MultilingualIntegrator
    from jobs import emit_phase
    label = (
        f"Integrating {target_language} across 3 stages"
        if generate_all_stages
        else f"Integrating {target_language} (stage {stage})"
    )
    emit_phase({"phase": "integrating", "label": label})
    integrator = MultilingualIntegrator(api_key=api_key)
    if generate_all_stages:
        # Run validation per stage so the M3 panel has full data to drive
        # the review UI. integrate_all_stages emits per-stage progress
        # events internally.
        from epvl_client import get_epvl_client
        epvl_validator = get_epvl_client(api_key)
        result = await integrator.integrate_all_stages(
            text=text, age=age,
            source_language=source_language, target_language=target_language,
            epvl_validator=epvl_validator,
        )
        return {"success": True, "generate_all_stages": True, **result}
    integration = await integrator.integrate_stage(
        text=text, stage=stage, age=age,
        source_language=source_language, target_language=target_language,
    )
    return {
        "success": True,
        "generate_all_stages": False,
        "integration": integration,
        "original_text": text,
        "integrated_text": integration.get("integrated_text", ""),
    }


async def validate_integrate(
    *, original_text: str, transformed_text: str, age: int, api_key: str,
    validation_passes: int = 3,
) -> Dict[str, Any]:
    return await _validate_via_service(
        "M3_SERVICE_URL",
        age=age,
        original_text=original_text,
        transformed_text=transformed_text,
        validation_passes=validation_passes,
        module="module_3_multilingual",
        api_key=api_key,
    )


async def integrate(
    *, text: str, age: int, api_key: str, stage: int = 1,
    source_language: str = "English", target_language: str = "German",
    generate_all_stages: bool = False, validation_passes: int = 3,
) -> Dict[str, Any]:
    url = _url("M3_SERVICE_URL")
    if url:
        try:
            job_id, module = _current_job_context()
            return await _stream_call(
                f"{url}/integrate",
                {
                    "age": age,
                    "text": text,
                    "stage": stage,
                    "source_language": source_language,
                    "target_language": target_language,
                    "generate_all_stages": generate_all_stages,
                    "validation_passes": validation_passes,
                    "job_id": job_id,
                    "module": module or "module_3_multilingual",
                },
            )
        except Exception as e:
            print(f"[module_client/m3] service unreachable ({e}); falling back in-process")

    from module3 import MultilingualIntegrator
    from epvl_client import get_epvl_client
    from jobs import emit_phase

    label = (
        f"Integrating {target_language} across 3 stages"
        if generate_all_stages
        else f"Integrating {target_language} (stage {stage})"
    )
    emit_phase({"phase": "integrating", "label": label})
    integrator = MultilingualIntegrator(api_key=api_key)
    client = get_epvl_client(api_key)
    if generate_all_stages:
        return await integrator.integrate_all_stages_with_validation(
            text=text,
            age=age,
            epvl_validator=client,
            source_language=source_language,
            target_language=target_language,
            validation_passes=validation_passes,
        )
    return await integrator.integrate_with_validation(
        text=text,
        stage=stage,
        age=age,
        epvl_validator=client,
        source_language=source_language,
        target_language=target_language,
        validation_passes=validation_passes,
    )


# ============================================================================
# M4 — Visual Re-Narration
# ============================================================================

async def visualize(
    *, text: str, age: int, api_key: str, style: str = "storybook",
    save_images: bool = False, validation_passes: int = 3,
    image_quality: str = "high",
) -> Dict[str, Any]:
    url = _url("M4_SERVICE_URL")
    if url:
        try:
            job_id, module = _current_job_context()
            return await _stream_call(
                f"{url}/generate",
                {
                    "age": age,
                    "text": text,
                    "style": style,
                    "save_images": save_images,
                    "validation_passes": validation_passes,
                    "image_quality": image_quality,
                    "job_id": job_id,
                    "module": module or "module_4_visual_renarration",
                },
            )
        except Exception as e:
            print(f"[module_client/m4] service unreachable ({e}); falling back in-process")

    from module4 import VisualRenarrator
    from epvl_client import get_epvl_client
    from jobs import emit_phase

    emit_phase({"phase": "generating_visual", "label": f"Generating {style} scene"})
    renarrator = VisualRenarrator(api_key=api_key)
    return await renarrator.generate_visual_narrative(
        text=text,
        age=age,
        style=style,
        epvl_validator=get_epvl_client(api_key),
        validate_before_generation=True,
        validation_passes=validation_passes,
        save_images=save_images,
        image_quality=image_quality,
    )


async def visualize_regenerate(
    *, visual_prompt: str, age: int, api_key: str, style: str = "storybook",
    original_text: str = "", validation_passes: int = 3,
    image_quality: str = "high",
) -> Dict[str, Any]:
    url = _url("M4_SERVICE_URL")
    if url:
        try:
            job_id, module = _current_job_context()
            return await _stream_call(
                f"{url}/regenerate",
                {
                    "age": age,
                    "visual_prompt": visual_prompt,
                    "style": style,
                    "original_text": original_text,
                    "validation_passes": validation_passes,
                    "image_quality": image_quality,
                    "job_id": job_id,
                    "module": module or "module_4_visual_renarration",
                },
            )
        except Exception as e:
            print(f"[module_client/m4] service unreachable ({e}); falling back in-process")

    from module4 import VisualRenarrator
    from epvl_client import get_epvl_client
    from jobs import emit_phase

    emit_phase({"phase": "regenerating_visual", "label": "Regenerating scene from edited prompt"})
    renarrator = VisualRenarrator(api_key=api_key)
    return await renarrator.regenerate_scene(
        visual_prompt=visual_prompt,
        age=age,
        style=style,
        original_text=original_text,
        epvl_validator=get_epvl_client(api_key),
        validation_passes=validation_passes,
        image_quality=image_quality,
    )
