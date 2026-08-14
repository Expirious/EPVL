"""Lightweight metrics collector for OpenAI API calls.

Captures per-call (prompt_tokens, completion_tokens, elapsed_seconds, model, label)
plus overall wall clock. Used by Server/run_baseline.py to benchmark Module 1
before/after prompt compression.

How it works:
- `install()` monkey-patches `openai.resources.chat.completions.AsyncCompletions.create`
  once. Subsequent calls flow through a wrapper that times the call and reads
  `response.usage` afterwards. No behavior change.
- The wrapper derives a `label` from the first non-empty line of the system
  message, so calls are auto-grouped by dimension validator / aggregator /
  synthesis / etc. without needing per-call instrumentation at the call sites.
- All state is in-process and thread-safe via a single Lock.
"""

import time
from collections import defaultdict
from threading import Lock
from typing import Any, Dict, List, Optional

_calls: List[Dict[str, Any]] = []
_lock = Lock()
_installed = False
_overall_t0: Optional[float] = None


def reset(start_overall_timer: bool = True) -> None:
    """Clear recorded calls. Optionally start the overall wall-clock timer."""
    global _overall_t0
    with _lock:
        _calls.clear()
    if start_overall_timer:
        _overall_t0 = time.perf_counter()


def record(label: str, prompt_tokens: int, completion_tokens: int,
           elapsed: float, model: str, cached_tokens: int = 0) -> None:
    with _lock:
        _calls.append({
            'label': label,
            'model': model,
            'prompt_tokens': prompt_tokens,
            'completion_tokens': completion_tokens,
            'total_tokens': prompt_tokens + completion_tokens,
            # Portion of prompt_tokens served from the provider prompt cache
            # (usage.prompt_tokens_details.cached_tokens) — the signal that
            # verifies the cache-alignment levers actually land.
            'cached_tokens': cached_tokens,
            'elapsed_seconds': elapsed,
        })


def _label_from_messages(messages: Any) -> str:
    """Best-effort label for a chat.completions call.

    Priority:
    1. First non-empty line of the system message (best when present).
    2. First non-empty line of the user message, prefixed with [user] so
       aggregator / synthesis / conflict / segment / langdet calls — which
       put everything in the user role — are still distinguishable in metrics.
    """
    if not isinstance(messages, list):
        return 'unknown'

    def _first_line(content: Any) -> str:
        if not isinstance(content, str):
            return ''
        for line in content.strip().split('\n'):
            line = line.strip()
            if line:
                return line
        return ''

    sys_msg = next((m for m in messages if isinstance(m, dict) and m.get('role') == 'system'), None)
    if sys_msg is not None:
        line = _first_line(sys_msg.get('content'))
        if line:
            return line[:80]

    user_msg = next((m for m in messages if isinstance(m, dict) and m.get('role') == 'user'), None)
    if user_msg is not None:
        line = _first_line(user_msg.get('content'))
        if line:
            return f"[user] {line}"[:80]

    return 'unknown'


def install() -> bool:
    """Patch `AsyncCompletions.create` once. Idempotent. Returns True on success."""
    global _installed
    if _installed:
        return True
    try:
        from openai.resources.chat.completions import AsyncCompletions
    except ImportError as e:
        print(f"[metrics] could not import AsyncCompletions: {e} — metrics disabled")
        return False

    original = AsyncCompletions.create

    async def wrapped(self, *args, **kwargs):
        messages = kwargs.get('messages')
        if messages is None and args:
            messages = args[0]
        label = _label_from_messages(messages)
        model = kwargs.get('model', 'unknown')
        t0 = time.perf_counter()
        try:
            resp = await original(self, *args, **kwargs)
            elapsed = time.perf_counter() - t0
            usage = getattr(resp, 'usage', None)
            pt = int(getattr(usage, 'prompt_tokens', 0) or 0) if usage else 0
            ct = int(getattr(usage, 'completion_tokens', 0) or 0) if usage else 0
            ptd = getattr(usage, 'prompt_tokens_details', None) if usage else None
            cached = int(getattr(ptd, 'cached_tokens', 0) or 0) if ptd else 0
            record(label, pt, ct, elapsed, str(model), cached_tokens=cached)
            return resp
        except Exception as e:
            elapsed = time.perf_counter() - t0
            record(f"FAILED({type(e).__name__}): {label}", 0, 0, elapsed, str(model))
            raise

    AsyncCompletions.create = wrapped
    _installed = True
    print('[metrics] AsyncCompletions.create patched — capturing token + timing metrics')
    return True


def summary(tag: str = '') -> Dict[str, Any]:
    with _lock:
        snap = list(_calls)
    wall_clock = (time.perf_counter() - _overall_t0) if _overall_t0 is not None else None
    by_label: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
        'count': 0,
        'prompt_tokens': 0,
        'completion_tokens': 0,
        'total_tokens': 0,
        'cached_tokens': 0,
        'sum_elapsed_seconds': 0.0,
    })
    for c in snap:
        b = by_label[c['label']]
        b['count'] += 1
        b['prompt_tokens'] += c['prompt_tokens']
        b['completion_tokens'] += c['completion_tokens']
        b['total_tokens'] += c['total_tokens']
        b['cached_tokens'] += c.get('cached_tokens', 0)
        b['sum_elapsed_seconds'] += c['elapsed_seconds']
    return {
        'tag': tag,
        'wall_clock_seconds': round(wall_clock, 2) if wall_clock is not None else None,
        'totals': {
            'calls': len(snap),
            'prompt_tokens': sum(c['prompt_tokens'] for c in snap),
            'completion_tokens': sum(c['completion_tokens'] for c in snap),
            'total_tokens': sum(c['total_tokens'] for c in snap),
            'cached_tokens': sum(c.get('cached_tokens', 0) for c in snap),
            'sum_per_call_elapsed_seconds': round(sum(c['elapsed_seconds'] for c in snap), 2),
        },
        'by_label': {
            k: {kk: (round(vv, 2) if isinstance(vv, float) else vv) for kk, vv in v.items()}
            for k, v in by_label.items()
        },
        'raw_calls': [
            {k: (round(v, 3) if isinstance(v, float) else v) for k, v in c.items()}
            for c in snap
        ],
    }
