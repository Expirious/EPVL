"""HTTP client for the out-of-process EPVL validation service (Step 2).

This is the shim that lets the monolith keep its original call sites unchanged
while the validator moves into its own container:

    # app.py — unchanged from the gateway's perspective
    epvl_validator = get_epvl_client(API_KEY)
    result = await epvl_validator.validate_all_dimensions(...)

Environment
-----------
  EPVL_SERVICE_URL    e.g. http://localhost:7001. When unset or unreachable,
                      we transparently fall back to an in-process
                      `CrossDimensionalValidator` instance so the monolith
                      still runs without the `epvl` compose service.

Phase events
------------
The service streams NDJSON. For every `{"kind": "phase", "event": ...}` line
we call the gateway's own `emit_phase(event)` so the SSE bridge to the browser
keeps ticking without any knowledge that the validator now lives elsewhere.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional


DEFAULT_TIMEOUT_SECONDS = float(os.getenv("EPVL_CLIENT_TIMEOUT", "900"))


def _service_url() -> Optional[str]:
    """Read EPVL_SERVICE_URL lazily so tests can patch the env mid-process."""
    url = os.getenv("EPVL_SERVICE_URL", "").strip()
    return url or None


class EPVLClient:
    """Duck-types `CrossDimensionalValidator` for gateway callers.

    Only `validate_all_dimensions` and `generate_cross_dimensional_synthesis`
    are exposed — those are the only two methods the modules and app.py
    actually call. If another method gets added to the validator later, add
    it here before swapping callers.
    """

    def __init__(self, api_key: str):
        self.api_key = api_key
        self._local: Optional[Any] = None  # lazy CrossDimensionalValidator

    # ---- Public surface (matches CrossDimensionalValidator) --------------

    async def validate_all_dimensions(
        self,
        age: int,
        transformed_content: str,
        original_content: str,
        max_passes: int = 3,
        module_name: Optional[str] = None,
        module_context: Optional[str] = None,
    ) -> Dict[str, Any]:
        """`module_context` is an optional free-form brief that gets prepended
        to every per-dimension prompt — module 4 uses it to explain that
        flagged "content" is a description of an image, not text the student
        will read. Forwarded to the service when remote, threaded into the
        in-process validator otherwise."""
        url = _service_url()
        if not url:
            return await self._local_validator().validate_all_dimensions(
                age=age,
                transformed_content=transformed_content,
                original_content=original_content,
                max_passes=max_passes,
                module_name=module_name,
                module_context=module_context,
            )

        # Forward the per-job context so the service can tag ES writes and
        # the gateway can still render progress bars.
        job_id, module = self._current_job_context()

        payload = {
            "age": age,
            "transformed_content": transformed_content,
            "original_content": original_content,
            "max_passes": max_passes,
            "module_name": module_name,
            "module_context": module_context,
            "job_id": job_id,
            "module": module,
        }

        try:
            return await self._call_validate_stream(url, payload)
        except Exception as e:
            print(f"[epvl_client] service unreachable ({e}); falling back in-process")
            return await self._local_validator().validate_all_dimensions(
                age=age,
                transformed_content=transformed_content,
                original_content=original_content,
                max_passes=max_passes,
                module_name=module_name,
                module_context=module_context,
            )

    async def generate_cross_dimensional_synthesis(
        self, validation_results: Dict[str, Any]
    ) -> str:
        # The /synthesize endpoint on the EPVL service is plain JSON (not
        # NDJSON), so the `emit_phase('synthesis')` call inside the validator
        # runs there without a subscriber and is silently dropped. Emit it
        # here instead, from inside the caller's current streaming context —
        # this is what makes the browser's stepper advance to the last step
        # while the 10-20s synthesis call runs, instead of appearing to
        # freeze for that duration after validation completes.
        try:
            from jobs import emit_phase  # type: ignore
            emit_phase({'phase': 'synthesis', 'label': 'Synthesizing cross-dimensional report'})
        except Exception:
            pass
        print("[epvl_client] phase=synthesis — synthesizing cross-dimensional report", flush=True)

        url = _service_url()
        if not url:
            return await self._local_validator().generate_cross_dimensional_synthesis(
                validation_results
            )
        try:
            import httpx

            async with httpx.AsyncClient(timeout=httpx.Timeout(DEFAULT_TIMEOUT_SECONDS)) as client:
                resp = await client.post(
                    f"{url}/synthesize",
                    json={"validation_results": validation_results},
                )
                resp.raise_for_status()
                data = resp.json()
                return data.get("synthesis", "")
        except Exception as e:
            print(f"[epvl_client] /synthesize failed ({e}); falling back in-process")
            return await self._local_validator().generate_cross_dimensional_synthesis(
                validation_results
            )

    # ---- Internals -------------------------------------------------------

    async def _call_validate_stream(self, url: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Consume the service's NDJSON stream, forwarding phases to emit_phase."""
        import httpx

        # Lazy import so pure-python unit tests don't need to spin the jobs
        # module just to see the fallback path.
        try:
            from jobs import emit_phase  # type: ignore
        except Exception:
            def emit_phase(_ev):  # type: ignore
                return

        result: Optional[Dict[str, Any]] = None
        error_message: Optional[str] = None

        async with httpx.AsyncClient(timeout=httpx.Timeout(DEFAULT_TIMEOUT_SECONDS)) as client:
            async with client.stream("POST", f"{url}/validate", json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        # Don't kill the run on a half-formed line; log and
                        # keep reading. The service will still send a
                        # terminal result or error line.
                        print(f"[epvl_client] bad NDJSON line skipped: {line[:200]}")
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
            raise RuntimeError(f"EPVL service returned error: {error_message}")
        if result is None:
            raise RuntimeError("EPVL service closed stream without a result")
        return result

    def _current_job_context(self) -> tuple[Optional[str], Optional[str]]:
        """Read job_id + module from the gateway's ContextVars."""
        try:
            from jobs import current_job_id, current_module  # type: ignore
            return current_job_id.get(), current_module.get()
        except Exception:
            return None, None

    def _local_validator(self):
        """Lazy in-process fallback. Instantiated once per client lifetime."""
        if self._local is None:
            from dimensions.cross_dimensional_validator import CrossDimensionalValidator
            self._local = CrossDimensionalValidator(api_key=self.api_key)
        return self._local


# --- Module-level singleton --------------------------------------------------
# app.py grabs one of these at import time; keeping it cached avoids
# reopening httpx connections and re-instantiating the fallback validator.

_client: Optional[EPVLClient] = None


def get_epvl_client(api_key: Optional[str] = None) -> EPVLClient:
    global _client
    if _client is None:
        key = api_key or os.getenv("OPENAI_API_KEY", "")
        _client = EPVLClient(api_key=key)
    return _client
