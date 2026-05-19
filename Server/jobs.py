"""In-process background job registry with SSE-friendly pub/sub.

Lifecycle (two-phase, with concurrency cap):

  queued  →  transforming  →  validating  →  awaiting_review  →  reviewed
                                                            ↘  error  (any phase may fail)

`reviewed` is the post-Complete state — set by POST /api/sessions/<id>/complete
once the educator finishes reviewing. The job runner only emits up to
`awaiting_review`; the transition to `reviewed` is recorded only in Mongo.

A job sits in `queued` while there are already `MAX_CONCURRENT` active
(transforming or validating) jobs. The dispatcher promotes the next queued
job whenever an active job reaches a terminal state. Both the transform
phase and validate phase count toward the concurrency cap because both make
LLM calls; we don't want N teachers all spamming GPT in parallel.

Design:
- Each POST /api/jobs/<kind> endpoint creates a job and registers a
  (transform_fn, validate_fn) pair. The job runner thread executes them in
  order, publishing `transformation_done` (status=validating) between them
  and `validation_done` (status=validated) after.
- `validate_fn` may be None — the job then ends at transformation_done
  (validated). Used by quick utility jobs like M4's scene-regenerate.
- Phase events are forwarded via the `current_on_phase` ContextVar so the
  validator code doesn't need signature changes.
- GET /api/jobs/<id>/stream replays past events on connect, so a refresh
  resumes exactly where it was.

Events published:
  {status: 'queued',        phase: 'queued',              progress: <position>}
  {status: 'transforming',  phase: 'starting'}
  {status: 'transforming',  phase: <m-service phases>}
  {status: 'validating',    phase: 'transformation_done', result: <partial>}
  {status: 'validating',    phase: <validator phases>}
  {status: 'awaiting_review',     phase: 'validation_done',     result: <final>}
  {status: 'error',         phase: 'error',               error: <str>}

Jobs live in memory. Single-process dev is fine; swap to Redis if you ever
run multiple workers.
"""

import contextvars
import os
import queue
import threading
import time
import traceback
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

JOB_TTL_SECONDS = 3600  # finished jobs are kept 1h for post-hoc fetches
MAX_CONCURRENT = max(1, int(os.getenv("MAX_CONCURRENT_VALIDATIONS", "3")))

# Per-phase watchdog. A job that has spent longer than the limit in a given
# active state is presumed stuck (m-service hang, OpenAI timeout, container
# crash) and gets force-failed by the cleanup thread to free its slot.
# Override via env vars; defaults are deliberately generous so legitimate
# slow runs don't trip them.
TRANSFORM_TIMEOUT_SECONDS = int(os.getenv("TRANSFORM_TIMEOUT_SECONDS", "600"))    # 10 min
VALIDATE_TIMEOUT_SECONDS  = int(os.getenv("VALIDATE_TIMEOUT_SECONDS",  "1800"))   # 30 min

# Active status set: counts toward the concurrency cap
ACTIVE_STATUSES = {"transforming", "validating"}
# Terminal status set: detaches subscribers and frees a slot. `cancelled`
# is a soft terminal — set by /api/sessions/<id>/cancel; the runner thread
# observes the flag and bails between phases (we can't kill an in-flight
# httpx request mid-call without async cancellation, so cancellation is
# cooperative — checks happen at phase boundaries).
TERMINAL_STATUSES = {"awaiting_review", "error", "cancelled"}

_jobs: Dict[str, Dict[str, Any]] = {}
_jobs_lock = threading.Lock()
_pending_queue: Deque[str] = deque()  # job_ids waiting for a slot

# Set by the job runner thread; read from deep inside async validator code.
current_on_phase: contextvars.ContextVar[Optional[Callable[[Dict[str, Any]], None]]] = \
    contextvars.ContextVar('epvl_on_phase', default=None)
current_job_id: contextvars.ContextVar[Optional[str]] = \
    contextvars.ContextVar('epvl_job_id', default=None)
current_module: contextvars.ContextVar[Optional[str]] = \
    contextvars.ContextVar('epvl_module', default=None)


# ---------------------------------------------------------------------------
# Phase emission (called from inside running jobs)
# ---------------------------------------------------------------------------

def emit_phase(event: Dict[str, Any]) -> None:
    """Publish a phase/progress event from anywhere inside a running job.

    No-op if called outside a job context (e.g. legacy synchronous endpoints
    or scripts)."""
    cb = current_on_phase.get()
    if cb is None:
        return
    try:
        cb(event)
    except Exception as e:
        print(f"emit_phase callback failed: {e}")


# ---------------------------------------------------------------------------
# Job creation + retrieval
# ---------------------------------------------------------------------------

def create_job(kind: str, payload: Dict[str, Any]) -> str:
    job_id = str(uuid.uuid4())
    now = time.time()
    now_iso = _now_iso()
    with _jobs_lock:
        _jobs[job_id] = {
            'id': job_id,
            'kind': kind,
            'payload': payload,
            'status': 'queued',           # queued | transforming | validating | validated | error
            'phase': 'created',
            'progress': None,
            'result': None,               # full result once validated; partial after transform
            'partial_result': None,       # transformation result, available from transformation_done
            'error': None,
            'subscribers': [],            # List[queue.Queue]
            'events': [],                 # full replay buffer
            'module': None,               # set when run_job_async is called
            'created_at': now,
            'updated_at': now,
            # Phase-transition timestamps as ISO strings. `started_at`
            # mirrors created_at as ISO; the others get stamped by the
            # runner when each phase completes. `reviewed_at` is set by
            # the /complete endpoint, not this thread.
            'started_at': now_iso,
            'transformed_at': None,
            'validated_at': None,
            'reviewed_at': None,
            'error_at': None,
            'cancel_requested': False,
            'status_entered_at': now,
            'transform_fn': None,
            'validate_fn': None,
        }
    return job_id


class _Cancelled(BaseException):
    """Raised inside the runner when a cooperative cancel was requested.
    BaseException (not Exception) so it skips the user's try/except blocks
    inside transform_fn / validate_fn the same way KeyboardInterrupt does."""
    pass


# Public alias so app.py's _run_async can raise this without touching a
# leading-underscore name from outside the module.
Cancelled = _Cancelled


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            return None
        # Strip non-serializable / internal-only fields
        return {k: v for k, v in job.items()
                if k not in ('subscribers', 'transform_fn', 'validate_fn')}


def request_cancel(job_id: str) -> str:
    """Set the cooperative cancellation flag on a job.

    Returns one of:
      'flagged'    — flag was set; the runner will bail at the next phase boundary.
      'queued'     — job hadn't started yet; cancelled immediately.
      'terminal'   — job already finished, no-op.
      'not_found'  — no such job_id.
    """
    queued_cancel = False
    needs_publish_cancelling = False
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            print(f"[jobs] cancel: job {job_id[:8]} not found")
            return 'not_found'
        if job['status'] in TERMINAL_STATUSES:
            print(f"[jobs] cancel: job {job_id[:8]} already {job['status']}")
            return 'terminal'
        job['cancel_requested'] = True
        if job['status'] == 'queued':
            job['status'] = 'cancelled'
            job['phase'] = 'cancelled'
            job['updated_at'] = time.time()
            try:
                _pending_queue.remove(job_id)
            except ValueError:
                pass
            queued_cancel = True
        else:
            # Surface the "cancelling" state immediately so the UI can flip
            # the pill while the runner is still wrapping up its in-flight
            # call. Status itself stays as transforming/validating until the
            # runner observes the flag — but we publish a phase update.
            needs_publish_cancelling = True
            print(f"[jobs] cancel: flagging {job_id[:8]} (status={job['status']})")

    if queued_cancel:
        print(f"[jobs] cancel: dropped queued {job_id[:8]}")
        publish(job_id, {'status': 'cancelled', 'phase': 'cancelled'})
        _drain_queue()
        return 'queued'
    if needs_publish_cancelling:
        publish(job_id, {'phase': 'cancelling'})
    return 'flagged'


def cancel_requested(job_id: str) -> bool:
    """Has the user asked to cancel this job? Read by the runner thread."""
    with _jobs_lock:
        job = _jobs.get(job_id)
        return bool(job and job.get('cancel_requested'))


def mark_reviewed(job_id: str, final_text: Optional[str] = None,
                  active_review_ms: Optional[int] = None) -> bool:
    """Flip an in-memory job to status='reviewed'. Idempotent.

    Called by the /api/sessions/<id>/complete endpoint so a refresh that
    re-attaches via /api/jobs/<id> sees the post-review status without
    needing Mongo to be reachable.

    `final_text` is the educator-edited transformed content; stashed on the
    job dict so the report-cache prerender sees it without a Mongo round trip.
    `active_review_ms` is the cumulative panel-open time used as the
    "Reviewed" duration on the report.
    """
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            return False
        job['status'] = 'reviewed'
        job['phase'] = 'reviewed'
        job['updated_at'] = time.time()
        if not job.get('reviewed_at'):
            job['reviewed_at'] = _now_iso()
        if isinstance(final_text, str):
            job['educator_final_text'] = final_text
        if isinstance(active_review_ms, (int, float)) and active_review_ms >= 0:
            job['educator_active_review_ms'] = int(active_review_ms)
        return True


def forget_job(job_id: str) -> bool:
    """Drop a job from the in-memory registry. Returns True if removed.

    Active jobs are left alone — the caller should wait for terminal state
    or call cancel logic first (not implemented yet — out of scope).
    """
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            return False
        if job['status'] in ACTIVE_STATUSES:
            return False
        del _jobs[job_id]
        try:
            _pending_queue.remove(job_id)
        except ValueError:
            pass
        return True


def list_jobs() -> List[Dict[str, Any]]:
    """Snapshot of every in-memory job, newest first. Used by /api/sessions."""
    with _jobs_lock:
        snapshot = [
            {k: v for k, v in j.items()
             if k not in ('subscribers', 'transform_fn', 'validate_fn', 'events')}
            for j in _jobs.values()
        ]
    snapshot.sort(key=lambda j: j['created_at'], reverse=True)
    return snapshot


def active_count() -> int:
    """Number of jobs currently consuming a concurrency slot."""
    with _jobs_lock:
        return sum(1 for j in _jobs.values() if j['status'] in ACTIVE_STATUSES)


def queue_position(job_id: str) -> Optional[int]:
    """1-based position in the pending queue, or None if not queued."""
    with _jobs_lock:
        try:
            return list(_pending_queue).index(job_id) + 1
        except ValueError:
            return None


# ---------------------------------------------------------------------------
# Pub/sub fan-out
# ---------------------------------------------------------------------------

def publish(job_id: str, event: Dict[str, Any]) -> None:
    """Update job state from an event dict, then fan out to all subscribers."""
    subscribers: List[queue.Queue] = []
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            return
        if 'phase' in event:
            job['phase'] = event['phase']
        if 'progress' in event:
            job['progress'] = event['progress']
        if 'status' in event:
            # Track when we entered the current status for watchdog timeouts.
            if job['status'] != event['status']:
                job['status_entered_at'] = time.time()
            job['status'] = event['status']
        if 'result' in event:
            # Transformation_done sets partial; validation_done sets full result
            if event.get('phase') == 'transformation_done':
                job['partial_result'] = event['result']
            job['result'] = event['result']
        if 'error' in event:
            job['error'] = event['error']
        job['updated_at'] = time.time()
        job['events'].append(event)
        subscribers = list(job['subscribers'])
        # Detach subscribers once the job reaches a terminal state — they'll
        # drain the queue and exit their SSE loop.
        if job['status'] in TERMINAL_STATUSES:
            job['subscribers'] = []
    for q in subscribers:
        try:
            q.put_nowait(event)
        except Exception:
            pass


def subscribe(job_id: str, since: int = 0) -> Optional[queue.Queue]:
    """Attach a new subscriber queue. Returns None if job doesn't exist.

    Pre-loads past events into the queue so a reconnecting client replays
    full history. If `since > 0`, the first `since` events are skipped —
    used by clients that already have the head of the buffer (e.g. after
    a refresh) and only need newer events.
    """
    q: queue.Queue = queue.Queue()
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            return None
        events = job['events']
        if since > 0:
            events = events[since:]
        for e in events:
            q.put_nowait(e)
        if job['status'] not in TERMINAL_STATUSES:
            job['subscribers'].append(q)
    return q


def unsubscribe(job_id: str, q: queue.Queue) -> None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            return
        try:
            job['subscribers'].remove(q)
        except ValueError:
            pass


# ---------------------------------------------------------------------------
# Job runner — two-phase with concurrency cap + queue dispatcher
# ---------------------------------------------------------------------------

TransformFn = Callable[[Dict[str, Any]], Dict[str, Any]]
ValidateFn = Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]


def run_job_async(
    job_id: str,
    transform_fn: TransformFn,
    validate_fn: Optional[ValidateFn] = None,
    module: Optional[str] = None,
) -> None:
    """Register and (slot permitting) start a two-phase job.

    `transform_fn(payload) -> partial_result` runs first. Its return value is
    published as the result of the `transformation_done` event with status
    flipped to `validating`. Then `validate_fn(payload, partial_result) ->
    full_result` runs, and its return value becomes the final `validation_done`
    result with status `validated`.

    If `validate_fn` is None the job ends at transformation_done with status
    `validated` (used for quick utility jobs that don't need a separate
    validate step).

    Concurrency:
      - If fewer than MAX_CONCURRENT active jobs, start immediately.
      - Otherwise queue the job; the dispatcher promotes it when a slot frees.
    """
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            return
        job['module'] = module
        job['transform_fn'] = transform_fn
        job['validate_fn'] = validate_fn

    _try_dispatch(job_id)


def _try_dispatch(job_id: str) -> None:
    """If a slot is free, start `job_id` now; otherwise enqueue it."""
    start = False
    position = None
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None or job['status'] != 'queued':
            return
        active = sum(1 for j in _jobs.values() if j['status'] in ACTIVE_STATUSES)
        if active < MAX_CONCURRENT:
            start = True
            # Don't flip status here — the runner thread will publish
            # 'transforming' as its first event, which propagates correctly
            # to subscribers.
        else:
            if job_id not in _pending_queue:
                _pending_queue.append(job_id)
            position = list(_pending_queue).index(job_id) + 1

    if start:
        _spawn_runner(job_id)
    elif position is not None:
        publish(job_id, {
            'status': 'queued',
            'phase': 'queued',
            'progress': {'queue_position': position},
        })


def _drain_queue() -> None:
    """Promote the head of the pending queue if a slot is free."""
    next_id: Optional[str] = None
    with _jobs_lock:
        active = sum(1 for j in _jobs.values() if j['status'] in ACTIVE_STATUSES)
        while _pending_queue and active < MAX_CONCURRENT:
            candidate = _pending_queue.popleft()
            cand_job = _jobs.get(candidate)
            if cand_job is None or cand_job['status'] != 'queued':
                continue
            next_id = candidate
            break

    if next_id is not None:
        _spawn_runner(next_id)


def _spawn_runner(job_id: str) -> None:
    """Start the runner thread for `job_id`. Called only with an open slot."""
    t = threading.Thread(
        target=_runner_thread, args=(job_id,),
        daemon=True, name=f"epvl-job-{job_id[:8]}",
    )
    t.start()


def _runner_thread(job_id: str) -> None:
    """Two-phase runner. Owns ContextVars and storage upserts for one job."""
    job_snapshot = get_job(job_id)
    if job_snapshot is None:
        return
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            return
        payload = job['payload']
        transform_fn = job['transform_fn']
        validate_fn = job['validate_fn']
        module = job['module'] or job.get('kind', 'unknown')

    def _check_cancel():
        if cancel_requested(job_id):
            raise _Cancelled()

    # Wire the cancel check into every emit_phase call. The validator emits
    # many phase events during its 4×3 passes; checking on each gives us
    # near-instant cancellation during the validate phase, instead of
    # waiting for the whole multi-minute call to return.
    def _on_phase_with_cancel_check(ev):
        publish(job_id, ev)
        if cancel_requested(job_id):
            raise _Cancelled()

    phase_token = current_on_phase.set(_on_phase_with_cancel_check)
    jobid_token = current_job_id.set(job_id)
    module_token = current_module.set(module)

    try:
        # ── Phase 1: transformation ─────────────────────────────────────
        _check_cancel()
        publish(job_id, {'status': 'transforming', 'phase': 'starting'})
        partial_result = transform_fn(payload)
        _check_cancel()
        transformed_iso = _now_iso()
        _stamp(job_id, 'transformed_at', transformed_iso)

        publish(job_id, {
            'status': 'validating' if validate_fn else 'awaiting_review',
            'phase': 'transformation_done',
            'result': partial_result,
        })
        # Persist the partial run so it shows up in session list immediately.
        _safe_persist(job_id, module, payload, partial_result,
                      status='validating' if validate_fn else 'awaiting_review',
                      timestamps={'transformed_at': transformed_iso})

        if validate_fn is None:
            # Single-phase job — validation_done timestamp is the same moment.
            _stamp(job_id, 'validated_at', transformed_iso)
            publish(job_id, {
                'status': 'awaiting_review',
                'phase': 'validation_done',
                'result': partial_result,
            })
            _safe_persist(job_id, module, payload, partial_result,
                          status='awaiting_review',
                          timestamps={'transformed_at': transformed_iso,
                                      'validated_at': transformed_iso})
            return

        # ── Phase 2: validation ─────────────────────────────────────────
        _check_cancel()
        full_result = validate_fn(payload, partial_result)
        _check_cancel()
        validated_iso = _now_iso()
        _stamp(job_id, 'validated_at', validated_iso)
        publish(job_id, {
            'status': 'awaiting_review',
            'phase': 'validation_done',
            'result': full_result,
        })
        _safe_persist(job_id, module, payload, full_result,
                      status='awaiting_review',
                      timestamps={'transformed_at': transformed_iso,
                                  'validated_at': validated_iso})

    except _Cancelled:
        # Cooperative cancellation. No traceback — this is expected.
        publish(job_id, {
            'status': 'cancelled',
            'phase': 'cancelled',
        })
        _safe_persist(job_id, module, payload, None, status='cancelled')

    except BaseException as e:
        traceback.print_exc()
        _stamp(job_id, 'error_at', _now_iso())
        publish(job_id, {
            'status': 'error',
            'phase': 'error',
            'error': f"{type(e).__name__}: {e}",
        })
        # Best-effort persist of the error so the session list shows it.
        try:
            _safe_persist(job_id, module, payload, None, status='error', error=str(e))
        except Exception:
            pass
    finally:
        current_on_phase.reset(phase_token)
        current_job_id.reset(jobid_token)
        current_module.reset(module_token)
        # Free a slot for the next queued job.
        _drain_queue()


def _stamp(job_id: str, field: str, iso: str) -> None:
    """Set a phase-transition timestamp on the in-memory job. Idempotent —
    later calls overwrite earlier ones (so the validate-only job's late
    set on `validated_at` wins, etc.)."""
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is not None:
            job[field] = iso


def _safe_persist(
    job_id: str,
    module: str,
    payload: Dict[str, Any],
    result: Optional[Dict[str, Any]],
    *,
    status: str,
    error: Optional[str] = None,
    timestamps: Optional[Dict[str, str]] = None,
) -> None:
    try:
        from storage import save_validation_run
        save_validation_run(
            job_id=job_id,
            module=module,
            payload=payload,
            result=result or {},
            status=status,
            error=error,
            timestamps=timestamps or {},
        )
    except TypeError:
        # Older storage signature — call without status/error.
        try:
            from storage import save_validation_run
            save_validation_run(job_id, module, payload, result or {})
        except Exception as e:
            print(f"[jobs] storage.save_validation_run dispatch failed: {e}")
    except Exception as e:
        print(f"[jobs] storage.save_validation_run dispatch failed: {e}")


# ---------------------------------------------------------------------------
# TTL cleanup
# ---------------------------------------------------------------------------

def _cleanup_old_jobs() -> None:
    now = time.time()
    with _jobs_lock:
        stale = [
            jid for jid, j in _jobs.items()
            if j['status'] in TERMINAL_STATUSES
            and now - j['updated_at'] > JOB_TTL_SECONDS
        ]
        for jid in stale:
            del _jobs[jid]
    if stale:
        print(f"[jobs] Cleaned up {len(stale)} expired job(s)")


def _watchdog_sweep() -> None:
    """Force-fail jobs that have been stuck in transforming/validating
    longer than the configured timeout. Frees the concurrency slot and
    surfaces the failure to the user instead of letting the row sit
    spinning forever.
    """
    now = time.time()
    timeouts = {
        'transforming': TRANSFORM_TIMEOUT_SECONDS,
        'validating':   VALIDATE_TIMEOUT_SECONDS,
    }
    stuck: List[Dict[str, Any]] = []
    with _jobs_lock:
        for jid, j in _jobs.items():
            limit = timeouts.get(j['status'])
            if limit is None:
                continue
            entered = j.get('status_entered_at') or j.get('updated_at') or now
            if now - entered > limit:
                stuck.append({'id': jid, 'status': j['status'], 'limit': limit})

    for s in stuck:
        msg = (f"Watchdog: job stuck in '{s['status']}' for >{s['limit']}s "
               f"(possible m-service hang or OpenAI timeout)")
        print(f"[jobs] {msg} — failing {s['id'][:8]}")
        _stamp(s['id'], 'error_at', _now_iso())
        publish(s['id'], {
            'status': 'error',
            'phase': 'error',
            'error': msg,
        })
        _drain_queue()


def _cleanup_loop() -> None:
    """Combined sweep — watchdog + TTL. Watchdog runs every minute; TTL
    every 5 minutes (TTL is 1h-scale so finer granularity is wasted)."""
    tick = 0
    while True:
        time.sleep(60)
        tick += 1
        try:
            _watchdog_sweep()
        except Exception as e:
            print(f"[jobs] Watchdog error: {e}")
        if tick % 5 == 0:
            try:
                _cleanup_old_jobs()
            except Exception as e:
                print(f"[jobs] Cleanup error: {e}")


_cleanup_thread: Optional[threading.Thread] = None


def start_cleanup_thread() -> None:
    """Start the background TTL sweeper (idempotent)."""
    global _cleanup_thread
    if _cleanup_thread is not None and _cleanup_thread.is_alive():
        return
    _cleanup_thread = threading.Thread(
        target=_cleanup_loop, daemon=True, name="epvl-job-cleanup"
    )
    _cleanup_thread.start()
