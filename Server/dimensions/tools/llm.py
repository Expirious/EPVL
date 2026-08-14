"""Provider seam for the EPVL validation pipeline's LLM calls.

Routes each call SITE (validator / aggregator / conflict / synthesis) to a
provider:model chosen by environment variables, so a migration — or a rollback
— is a one-variable flip per call site, matching the repo's per-lever rollback
discipline:

    EPVL_MODEL_DEFAULT      fallback for all sites   (default "openai:gpt-5.4")
    EPVL_MODEL_VALIDATOR    the 12 per-dimension validation passes
    EPVL_MODEL_AGGREGATOR   the per-dimension 3-pass merges
    EPVL_MODEL_CONFLICT     conflict-cluster analyses
    EPVL_MODEL_SYNTHESIS    the teacher-facing markdown report

Values are "openai:<model>" or "anthropic:<model>", e.g.
"anthropic:claude-sonnet-5". With nothing set, behavior is byte-identical to
the pre-seam OpenAI path (same params, same client, same metrics capture).

Provider notes:
- OpenAI: uses the CALLER-SUPPLIED AsyncOpenAI client (keeps the metrics
  monkey-patch and client lifecycle), reasoning_effort, max_completion_tokens,
  response_format json_object, seed=42 — exactly the pre-seam call shape.
- Anthropic: lazily-created shared AsyncAnthropic client (needs
  ANTHROPIC_API_KEY; the `anthropic` package is imported only when a site is
  actually routed there). Streaming (large max_tokens), adaptive thinking with
  output_config.effort, NO seed/temperature (rejected on Sonnet 5 — the
  3-pass ensemble's sampling variance is the paper's consensus mechanism).
  * Prompt caching: the validator system prompt is split at the
    <validation_context> marker into a static prefix block carrying
    cache_control (byte-identical per module+dimension+age-band; ~3-4k tokens,
    above the 1024-token Sonnet 5 minimum) and a small variable tail. With the
    existing pass stagger, passes 2-3 read the prefix at ~0.1x input price.
  * Structured outputs: when a JSON schema is supplied, it is enforced via
    output_config.format json_schema — shape guaranteed at the API layer
    (hardens invariant 1). Without a schema, JSON mode falls back to
    fence-stripping the text response.
- Metrics: OpenAI calls are captured by the existing AsyncCompletions patch;
  Anthropic calls are recorded here through the same metrics.record() sink
  (prompt_tokens = uncached + cache_read + cache_write for comparability;
  cached_tokens = cache_read).
"""

import asyncio
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from . import metrics

DEFAULT_ROUTE = "openai:gpt-5.4"
SITES = ("validator", "aggregator", "conflict", "synthesis")

# The validator system prompt's per-request variables live after this marker
# (see base_validator.create_validation_prompt) — everything before it is the
# cacheable static prefix.
CACHE_SPLIT_MARKER = "<validation_context>"

_anthropic_client = None


def route_for(site: str) -> Tuple[str, str]:
    """Resolve (provider, model) for a call site from the environment."""
    raw = (
        os.getenv(f"EPVL_MODEL_{site.upper()}")
        or os.getenv("EPVL_MODEL_DEFAULT")
        or DEFAULT_ROUTE
    )
    provider, _, model = raw.partition(":")
    provider = provider.strip().lower()
    model = model.strip()
    if provider not in ("openai", "anthropic") or not model:
        raise ValueError(
            f"Bad EPVL model route {raw!r} for site {site!r} — "
            f"expected 'openai:<model>' or 'anthropic:<model>'"
        )
    return provider, model


def _get_anthropic():
    global _anthropic_client
    if _anthropic_client is None:
        from anthropic import AsyncAnthropic  # imported only when routed here
        _anthropic_client = AsyncAnthropic(max_retries=3)
    return _anthropic_client


async def aclose() -> None:
    """Close the shared Anthropic client (no-op if never created)."""
    global _anthropic_client
    if _anthropic_client is not None:
        client, _anthropic_client = _anthropic_client, None
        await client.close()


def _system_blocks_for_cache(system: str) -> List[Dict[str, Any]]:
    """Split a validator system prompt into [cacheable static prefix, tail]."""
    idx = system.find(CACHE_SPLIT_MARKER)
    if idx <= 0:
        return [{"type": "text", "text": system,
                 "cache_control": {"type": "ephemeral"}}]
    return [
        {"type": "text", "text": system[:idx],
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": system[idx:]},
    ]


def _extract_json(text: str) -> str:
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    start = t.find("{")
    if start > 0:
        t = t[start:]
    return t


def _label_for(system: Optional[str], user: str) -> str:
    src = (system or "").strip() or f"[user] {user.strip()}"
    for line in src.split("\n"):
        line = line.strip()
        if line:
            return line[:80]
    return "unknown"


async def chat(
    site: str,
    *,
    openai_client: Any,
    user: str,
    system: Optional[str] = None,
    effort: Optional[str] = None,
    max_completion_tokens: Optional[int] = None,
    json_mode: bool = False,
    json_schema: Optional[Dict[str, Any]] = None,
    seed: int = 42,
    timeout: float = 600.0,
    first_activity: Optional["asyncio.Event"] = None,
) -> str:
    """Run one chat call for `site`, returning the response text.

    Raises asyncio.TimeoutError / ValueError on timeout or empty responses so
    the call sites' existing retry logic keeps working unchanged.

    `first_activity` (Anthropic only): an event set as soon as the response
    STARTS streaming — the moment its prompt-cache entry becomes readable.
    multipass_validation waits on it before launching the sibling passes so
    they read the cached prefix instead of racing the write.
    """
    provider, model = route_for(site)
    if provider == "openai":
        return await asyncio.wait_for(
            _chat_openai(openai_client, model, system, user, effort,
                         max_completion_tokens, json_mode, seed),
            timeout=timeout,
        )
    try:
        return await asyncio.wait_for(
            _chat_anthropic(model, site, system, user, effort,
                            max_completion_tokens, json_mode, json_schema,
                            first_activity),
            timeout=timeout,
        )
    finally:
        # Never leave a waiter hanging if the call failed before streaming.
        if first_activity is not None and not first_activity.is_set():
            first_activity.set()


async def _chat_openai(client, model, system, user, effort,
                       max_completion_tokens, json_mode, seed) -> str:
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})
    kwargs: Dict[str, Any] = {"model": model, "messages": messages, "seed": seed}
    if effort:
        kwargs["reasoning_effort"] = effort
    if max_completion_tokens:
        kwargs["max_completion_tokens"] = max_completion_tokens
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    response = await client.chat.completions.create(**kwargs)
    if not (response and getattr(response, "choices", None)):
        raise ValueError("Unexpected API response structure")
    content = response.choices[0].message.content
    if not content:
        raise ValueError("Empty completion content")
    return content.strip()


async def _chat_anthropic(model, site, system, user, effort,
                          max_completion_tokens, json_mode, json_schema,
                          first_activity: Optional["asyncio.Event"] = None) -> str:
    client = _get_anthropic()
    req: Dict[str, Any] = {
        "model": model,
        "max_tokens": max_completion_tokens or 16000,
        "messages": [{"role": "user", "content": user}],
    }
    output_config: Dict[str, Any] = {}
    if effort in ("low", "medium", "high"):
        output_config["effort"] = effort
    if json_mode and json_schema:
        output_config["format"] = {"type": "json_schema", "schema": json_schema}
    if output_config:
        req["output_config"] = output_config
    if system:
        # Only the validator system prompt carries the cache-split marker;
        # other sites' prompts pass through as a single cacheable block.
        req["system"] = _system_blocks_for_cache(system)

    t0 = time.perf_counter()
    async with client.messages.stream(**req) as stream:
        if first_activity is not None:
            async for _event in stream:
                if not first_activity.is_set():
                    first_activity.set()
        response = await stream.get_final_message()
    elapsed = time.perf_counter() - t0

    usage = response.usage
    cache_read = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    cache_write = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
    metrics.record(
        _label_for(system, user),
        usage.input_tokens + cache_read + cache_write,
        usage.output_tokens,
        elapsed,
        str(response.model),
        cached_tokens=cache_read,
    )

    if response.stop_reason == "refusal":
        raise ValueError(f"Anthropic refusal on {site} call")
    text = "".join(
        block.text for block in response.content
        if getattr(block, "type", "") == "text"
    )
    if not text.strip():
        raise ValueError("Empty completion content")
    if json_mode and not json_schema:
        text = _extract_json(text)
    return text.strip()


# ========================================
# Structured-output schemas (Anthropic strict JSON) — mirror the output
# contracts stated in the call sites' prompts. additionalProperties=false
# throughout; optional fields are simply omitted from `required`.
# ========================================

def _flag_schema(include_bias: bool, with_additional_issues: bool) -> Dict[str, Any]:
    props: Dict[str, Any] = {
        "flag_labels": {"type": "array", "items": {"type": "string"}},
        "severity": {"type": "string",
                     "enum": ["none", "minor", "moderate", "major", "critical"]},
        "span_start": {"type": "integer"},
        "span_end": {"type": "integer"},
        "flagged_text": {"type": "string"},
        "description": {"type": "string"},
        "suggestion": {"type": "string"},
        "confidence": {"type": "number"},
        "policy_ids": {"type": "array", "items": {"type": "string"}},
    }
    required = list(props.keys())
    if include_bias:
        props["bias_categories"] = {
            "type": "array",
            "items": {"type": "string",
                      "enum": ["data", "representational", "ideological"]},
        }
        # bias_categories stays optional at the schema layer; the prompt and
        # the Python union safety-net enforce presence where it matters.
    if with_additional_issues:
        props["additional_issues"] = {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["description", "suggestion"],
                "properties": {
                    "description": {"type": "string"},
                    "suggestion": {"type": "string"},
                    "flag_labels": {"type": "array", "items": {"type": "string"}},
                    "severity": {"type": "string"},
                },
            },
        }
    return {"type": "object", "additionalProperties": False,
            "required": required, "properties": props}


def _segments_schema(flag: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["segments"],
        "properties": {
            "segments": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["segment_id", "segment_text",
                                 "span_start", "span_end", "flags"],
                    "properties": {
                        "segment_id": {"type": "string"},
                        "segment_text": {"type": "string"},
                        "span_start": {"type": "integer"},
                        "span_end": {"type": "integer"},
                        "flags": {"type": "array", "items": flag},
                    },
                },
            },
        },
    }


def validator_output_schema(include_bias: bool) -> Dict[str, Any]:
    """Per-pass validator output (base_validator.create_validation_prompt)."""
    return _segments_schema(_flag_schema(include_bias, with_additional_issues=False))


def aggregator_output_schema() -> Dict[str, Any]:
    """Aggregated per-dimension output (base_validator.aggregate_validations)."""
    return _segments_schema(_flag_schema(include_bias=True, with_additional_issues=True))


def cluster_output_schema() -> Dict[str, Any]:
    """Conflict-cluster analysis output (analyze_conflict_cluster)."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["conflict_category", "description", "precedence",
                     "precedence_reasoning", "suggested_resolution",
                     "resolution_rationale", "max_severity", "resolvable",
                     "dimensions_count"],
        "properties": {
            "conflict_category": {"type": "string"},
            "description": {"type": "string"},
            "precedence": {"type": "string"},
            "precedence_reasoning": {"type": "string"},
            "suggested_resolution": {"type": "string"},
            "alternative_resolutions": {"type": "array", "items": {"type": "string"}},
            "resolution_rationale": {"type": "string"},
            "max_severity": {"type": "string"},
            "resolvable": {"type": "boolean"},
            "dimensions_count": {"type": "integer"},
        },
    }
