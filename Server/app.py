"""
EPVL-UI-EDITION API Server
Connects the React frontend with the transformation modules

DATABASE INTEGRATION GUIDE:
===========================
Each endpoint currently has a TODO comment where database saving should occur:
    # TODO: Save to database here
    # db_id = save_to_database(result, user_id, timestamp)
    # result['database_id'] = db_id

Recommended Database Schema:
----------------------------
Table: transformations
    - id (PRIMARY KEY)
    - user_id (FOREIGN KEY, nullable for now)
    - module_type (TEXT: 'simplification', 'reinvention', 'multilingual', 'visual')
    - original_text (TEXT)
    - transformed_text (TEXT)
    - age (INTEGER)
    - metadata (JSON)
    - validation_results (JSON)
    - synthesis (TEXT)
    - conflicts (JSON)
    - recommendation (TEXT)
    - created_at (TIMESTAMP)

Table: users (for future)
    - id (PRIMARY KEY)
    - username (TEXT)
    - email (TEXT)
    - created_at (TIMESTAMP)

Recommended Libraries:
- SQLAlchemy (ORM for database operations)
- PostgreSQL or SQLite (database engines)
- Alembic (database migrations)

Integration Steps:
1. Install: pip install sqlalchemy psycopg2-binary alembic
2. Create models.py with SQLAlchemy models
3. Create database.py with connection logic
4. Replace TODO comments with actual save_to_database() calls
5. Return database_id in API responses for frontend tracking
"""

import asyncio
import json
import os
import queue
import threading
from datetime import datetime
from flask import Flask, request, jsonify, Response, stream_with_context
from flask_cors import CORS
from dotenv import load_dotenv

# Import transformation modules
from module1 import AgeBasedSimplifier
from module2 import AdjectiveReinventionModule
from module3 import MultilingualIntegrator
from module4 import VisualRenarrator, save_visual_narrative_results

# EPVL validator — Step 2: now an HTTP client to the `epvl` service. Falls
# back to an in-process CrossDimensionalValidator when EPVL_SERVICE_URL is
# unset, so the monolith still runs without the extracted container.
from epvl_client import get_epvl_client

# Module services — Step 3: HTTP clients to m1-m4 transformation services.
# Each call falls back to the in-process module class when the corresponding
# M{N}_SERVICE_URL env var is unset, so the monolith still runs standalone.
import module_client

# Background job registry (SSE progress + refresh-safe validation)
import jobs as job_registry
from jobs import emit_phase

# Load environment variables
load_dotenv()

app = Flask(__name__)
CORS(app)  # Enable CORS for React frontend

# Initialize API key
API_KEY: str = os.getenv("OPENAI_API_KEY")  # type: ignore
if not API_KEY:
    raise ValueError("OPENAI_API_KEY environment variable not set")

# Shared EPVL client (duck-types CrossDimensionalValidator). All modules
# receive this via `epvl_validator=` kwargs — no per-module code changes.
epvl_validator = get_epvl_client(API_KEY)
if os.getenv("EPVL_SERVICE_URL"):
    print(f"[epvl] using remote service at {os.getenv('EPVL_SERVICE_URL')}")
else:
    print("[epvl] EPVL_SERVICE_URL unset — running validator in-process")


@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint — includes storage adapter status."""
    try:
        from storage import health as storage_health
        storage = storage_health()
    except Exception as e:
        storage = {'error': str(e)}
    return jsonify({
        'status': 'healthy',
        'message': 'EPVL API Server is running',
        'storage': storage,
    })


@app.route('/api/history', methods=['GET'])
def list_history():
    """List recent validated artifacts (Mongo-backed). Summary only — no full result."""
    try:
        from storage import list_validation_runs
        module = request.args.get('module')
        limit = int(request.args.get('limit', 50))
        runs = list_validation_runs(limit=limit, module=module)
        return jsonify({'runs': runs, 'count': len(runs)})
    except Exception as e:
        return jsonify({'error': str(e), 'runs': []}), 500


@app.route('/api/history/<job_id>', methods=['GET'])
def get_history_entry(job_id):
    """Fetch a single validated artifact with its full result payload."""
    try:
        from storage import get_validation_run
        run = get_validation_run(job_id)
        if run is None:
            return jsonify({'error': 'not found'}), 404
        return jsonify(run)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================================================
# SESSIONS — unified view of in-flight (in-memory) + persisted (Mongo) jobs
# ============================================================================

def _session_from_inmem(job: dict) -> dict:
    """Project an in-memory job dict to the session-list shape."""
    payload = job.get('payload') or {}
    progress = job.get('progress') or {}
    # Flag count comes from the result (preferred) or partial_result. Action
    # count comes from the in-memory educator_actions tally if available.
    flag_count = _count_flags(job.get('result') or job.get('partial_result'))
    return {
        'job_id': job['id'],
        'kind': job.get('kind'),
        'module': job.get('module'),
        'status': job.get('status'),  # queued | transforming | validating | awaiting_review | reviewed | error
        'phase': job.get('phase'),
        'queue_position': progress.get('queue_position') if job.get('status') == 'queued' else None,
        'age': payload.get('age'),
        'file_name': payload.get('fileName'),
        'flag_count': flag_count,
        'actioned_count': None,  # filled in by caller if Mongo is up
        'created_at_ts': job.get('created_at'),
        'updated_at_ts': job.get('updated_at'),
        # Phase-transition timestamps (ISO strings). The UI uses the most
        # recently-passed milestone for the row's primary clock display.
        'started_at': job.get('started_at'),
        'transformed_at': job.get('transformed_at'),
        'validated_at': job.get('validated_at'),
        'reviewed_at': job.get('reviewed_at'),
        'error_at': job.get('error_at'),
        'error': job.get('error'),
        'source': 'memory',
    }


def _count_flags(result) -> int:
    """Cheap flag counter for session-list rows. Mirrors the report endpoint's
    `_extract_flags_from_result` shape but skips dedupe — list rows don't
    need precision, just an approximate sense of scale."""
    if not isinstance(result, dict):
        return 0
    n = 0
    n += len(result.get('standalone_flags') or [])
    for c in (result.get('conflicts') or []):
        if isinstance(c, dict):
            n += len(c.get('flags_by_dimension') or {})
    for scene in (result.get('scenes') or []):
        if not isinstance(scene, dict):
            continue
        v = scene.get('validation') or {}
        n += len(v.get('standalone_flags') or [])
        for c in (v.get('conflicts') or []):
            if isinstance(c, dict):
                n += len(c.get('flags_by_dimension') or {})
    return n


def _session_from_mongo(run: dict) -> dict:
    """Project a Mongo `validation_runs` doc to the session-list shape."""
    params = run.get('params') or {}
    return {
        'job_id': run.get('job_id'),
        'module': run.get('module'),
        'kind': run.get('module'),  # best-effort — kind isn't stored separately
        'status': run.get('status') or 'awaiting_review',
        'phase': run.get('status') or 'awaiting_review',
        'queue_position': None,
        'age': run.get('age'),
        'file_name': params.get('fileName'),
        'flag_count': _count_flags(run.get('result')),
        'actioned_count': None,
        'created_at': run.get('created_at'),
        'updated_at': run.get('updated_at'),
        # Persisted phase-transition timestamps (ISO).
        'started_at': run.get('created_at'),
        'transformed_at': run.get('transformed_at'),
        'validated_at': run.get('validated_at'),
        'reviewed_at': run.get('reviewed_at'),
        'error_at': run.get('error_at'),
        'error': run.get('error'),
        'source': 'mongo',
    }


@app.route('/api/sessions', methods=['GET'])
def list_sessions():
    """Merged session list: in-memory jobs (queued/in-flight/recent) + Mongo
    history (validated). Deduped by job_id; in-memory wins when both exist
    (it's fresher).
    """
    try:
        sessions: dict = {}

        # In-memory: queued, transforming, validating, plus recently-finished
        # jobs still inside the TTL window.
        try:
            for j in job_registry.list_jobs():
                sessions[j['id']] = _session_from_inmem(j)
        except Exception as e:
            print(f"[/api/sessions] in-memory enumeration failed: {e}")

        # Mongo-persisted: anything with a doc, including in-flight ones we
        # already saw (skip those — in-memory has fresher status).
        try:
            from storage import list_validation_runs
            limit = int(request.args.get('limit', 100))
            for run in list_validation_runs(limit=limit):
                jid = run.get('job_id')
                if not jid or jid in sessions:
                    continue
                sessions[jid] = _session_from_mongo(run)
        except Exception as e:
            print(f"[/api/sessions] mongo enumeration failed: {e}")

        rows = list(sessions.values())

        # Overlay actioned counts from Mongo (single aggregation query).
        # Fail-soft: if Mongo's down the field stays None and the UI hides it.
        try:
            from storage import aggregate_action_counts
            counts = aggregate_action_counts([r['job_id'] for r in rows if r.get('job_id')])
            for r in rows:
                jid = r.get('job_id')
                if jid in counts:
                    r['actioned_count'] = counts[jid]
        except Exception as e:
            print(f"[/api/sessions] action-count aggregation failed: {e}")

        # Sort newest first; in-memory rows use timestamps (float seconds),
        # Mongo rows use ISO strings — fall back to job_id for stable order.
        def _key(r):
            return (r.get('updated_at_ts') or 0, r.get('updated_at') or '', r.get('job_id') or '')
        rows.sort(key=_key, reverse=True)
        return jsonify({'sessions': rows, 'count': len(rows)})
    except Exception as e:
        return jsonify({'error': str(e), 'sessions': []}), 500


@app.route('/api/sessions/<job_id>', methods=['GET'])
def get_session(job_id):
    """Fetch a single session (in-flight snapshot or persisted run) with
    enough detail for the Session Detail view: full result if available,
    current phase, error, etc.
    """
    job = job_registry.get_job(job_id)
    if job is not None:
        return jsonify({
            'job_id': job['id'],
            'kind': job.get('kind'),
            'module': job.get('module'),
            'status': job.get('status'),
            'phase': job.get('phase'),
            'progress': job.get('progress'),
            'result': job.get('result'),
            'partial_result': job.get('partial_result'),
            'error': job.get('error'),
            'created_at_ts': job.get('created_at'),
            'updated_at_ts': job.get('updated_at'),
            'source': 'memory',
        })

    try:
        from storage import get_validation_run
        run = get_validation_run(job_id)
        if run is None:
            return jsonify({'error': 'not found'}), 404
        return jsonify({
            'job_id': run.get('job_id'),
            'module': run.get('module'),
            'kind': run.get('module'),
            'status': run.get('status') or 'awaiting_review',
            'phase': run.get('status') or 'awaiting_review',
            'result': run.get('result'),
            'error': run.get('error'),
            'created_at': run.get('created_at'),
            'updated_at': run.get('updated_at'),
            'source': 'mongo',
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/sessions/<job_id>', methods=['DELETE'])
def delete_session(job_id):
    """Hard-delete a session: remove from in-memory registry and Mongo.

    Refuses to delete jobs that are still active (queued / transforming /
    validating) — the caller should wait for terminal state first.
    """
    job = job_registry.get_job(job_id)
    if job is not None and job.get('status') in ('queued', 'transforming', 'validating'):
        return jsonify({'error': 'cannot delete active session'}), 409

    forgot_mem = job_registry.forget_job(job_id)
    deleted_db = False
    try:
        from storage import delete_validation_run
        deleted_db = delete_validation_run(job_id)
    except Exception as e:
        print(f"[/api/sessions DELETE] storage error: {e}")

    if not (forgot_mem or deleted_db):
        return jsonify({'error': 'not found'}), 404
    return jsonify({'success': True, 'memory': forgot_mem, 'mongo': deleted_db})


@app.route('/api/sessions/<job_id>/cancel', methods=['POST'])
def cancel_session(job_id):
    """Request cooperative cancellation of an in-flight session.

    The runner thread checks the cancel flag at phase boundaries — typically
    bails within seconds of the request, but won't kill an in-progress GPT
    call mid-flight (that'd require async cancellation through the whole
    httpx → openai stack, which isn't worth the complexity).

    Returns the same outcome string the registry uses: flagged | queued |
    terminal | not_found.
    """
    outcome = job_registry.request_cancel(job_id)
    if outcome == 'not_found':
        return jsonify({'error': 'not found'}), 404
    if outcome == 'terminal':
        return jsonify({'error': 'session is already terminal'}), 409
    return jsonify({'success': True, 'outcome': outcome})


@app.route('/api/sessions/<job_id>/complete', methods=['POST'])
def complete_session(job_id):
    """Mark a session as reviewed.

    Triggered by the educator clicking the panel's Complete button. Flips
    the persisted status from `awaiting_review` → `reviewed` and records a
    session-level educator action for audit. Idempotent — calling again
    just refreshes the timestamp.
    """
    try:
        from storage import mark_session_reviewed, record_educator_action
    except Exception as e:
        return jsonify({'error': f'storage unavailable: {e}'}), 500

    data = request.get_json(silent=True) or {}
    rationale = data.get('rationale')
    summary = data.get('summary')
    final_text = data.get('final_text') if isinstance(data.get('final_text'), str) else None
    original_text = data.get('original_text') if isinstance(data.get('original_text'), str) else None
    raw_active_ms = data.get('active_review_ms')
    active_review_ms = int(raw_active_ms) if isinstance(raw_active_ms, (int, float)) and raw_active_ms >= 0 else None

    flipped = mark_session_reviewed(
        job_id,
        final_text=final_text,
        original_text=original_text,
        active_review_ms=active_review_ms,
    )
    # Also flip the in-memory job so a page refresh that re-attaches via
    # /api/jobs/<id> sees the post-review status even when Mongo is down.
    # Stash final_text + active review time on the job dict too so the
    # report-cache prerender below sees them without a Mongo round trip.
    job_registry.mark_reviewed(job_id, final_text=final_text, active_review_ms=active_review_ms)
    try:
        record_educator_action(
            job_id=job_id,
            flag_id=f"{job_id}::session::complete",
            action='complete',
            applied_text=None,
            rationale=rationale or (summary and str(summary)) or None,
        )
    except Exception as e:
        print(f"[/api/sessions/complete] audit log failed: {e}")

    # Pre-render the report and cache it so the user's /report fetch right
    # after this returns instantly — and stays instant for every subsequent
    # visit. Caches in BOTH layers (in-memory + Mongo) — the in-memory layer
    # is what saves us when Mongo is down.
    try:
        rendered = _render_session_report(job_id)
        if rendered and 'error' not in rendered:
            # Force the status to reviewed in the cached payload — the
            # in-memory + Mongo flips above happen out-of-band.
            rendered['status'] = 'reviewed'
            _report_cache_set(job_id, rendered)
            try:
                from storage import cache_session_report
                cache_session_report(job_id, rendered)
            except Exception as e:
                print(f"[/api/sessions/complete] mongo cache write failed: {e}")
    except Exception as e:
        print(f"[/api/sessions/complete] report pre-cache failed: {e}")

    if not flipped:
        # Either the run never persisted (Mongo down or a quick utility job)
        # or no doc matched. Still return 200 so the UI can flow through.
        return jsonify({'success': True, 'status': 'reviewed', 'persisted': False})
    return jsonify({'success': True, 'status': 'reviewed', 'persisted': True})


# Two-tier server report cache.
#
#   In-memory (RAM): hot path, microsecond reads. Capped at _REPORT_CACHE_MAX
#                    entries; LRU-ish eviction by insertion order.
#   Disk (JSON):     durable across gateway restarts. One file per job_id
#                    under REPORT_CACHE_DIR. Mirrored on every cache write
#                    when Mongo is unavailable so caching still survives a
#                    full restart.
#
# Mongo is the canonical store when reachable; the disk cache is a fallback.
_REPORT_CACHE_MAX = 256
REPORT_CACHE_DIR = os.path.join('outputs', 'report_cache')
_report_cache: 'dict[str, dict]' = {}
_report_cache_lock = threading.Lock()


def _report_cache_path(job_id):
    # Defensive — job_id is a UUID but we slugify just in case.
    safe = ''.join(c for c in (job_id or '') if c.isalnum() or c in '-_')
    if not safe:
        return None
    return os.path.join(REPORT_CACHE_DIR, f'{safe}.json')


def _report_cache_get(job_id):
    with _report_cache_lock:
        if job_id in _report_cache:
            return _report_cache[job_id]
    # Miss — try disk before reporting absence. Caches the disk hit into RAM.
    path = _report_cache_path(job_id)
    if path and os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                payload = json.load(f)
            with _report_cache_lock:
                _report_cache[job_id] = payload
            return payload
        except Exception as e:
            print(f"[report_cache] failed to read {path}: {e}")
    return None


def _report_cache_set(job_id, payload):
    with _report_cache_lock:
        _report_cache[job_id] = payload
        # Evict oldest entries when over the soft cap. Python 3.7+ dicts
        # preserve insertion order so popping the head gives us LRU-ish.
        while len(_report_cache) > _REPORT_CACHE_MAX:
            try:
                first = next(iter(_report_cache))
                _report_cache.pop(first, None)
            except StopIteration:
                break

    # Mirror to disk so a gateway restart still finds it. Best-effort —
    # quota / IO errors don't break the caller.
    path = _report_cache_path(job_id)
    if path is None:
        return
    try:
        os.makedirs(REPORT_CACHE_DIR, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False)
    except Exception as e:
        print(f"[report_cache] failed to write {path}: {e}")


def _render_session_report(job_id):
    """Build the per-flag report payload for a session.

    Returns None if the session can't be located (in-memory expired AND
    Mongo unreachable / no doc). Otherwise returns the JSON-serializable
    report dict — same shape that /report's response body uses.
    """
    try:
        from storage import get_validation_run, list_educator_actions
    except Exception as e:
        return {'error': f'storage unavailable: {e}'}

    job = job_registry.get_job(job_id)
    run = None
    if job is not None and job.get('result'):
        result = job.get('result')
        module = job.get('module')
        age = (job.get('payload') or {}).get('age')
        status = job.get('status')
        created_at = job.get('started_at') or job.get('created_at')
        timestamps = {
            'started_at':     job.get('started_at'),
            'transformed_at': job.get('transformed_at'),
            'validated_at':   job.get('validated_at'),
            'reviewed_at':    job.get('reviewed_at'),
            'error_at':       job.get('error_at'),
        }
    else:
        run = get_validation_run(job_id)
        if run is None:
            return None
        result = run.get('result') or {}
        module = run.get('module')
        age = run.get('age')
        status = run.get('status') or 'awaiting_review'
        created_at = run.get('created_at')
        timestamps = {
            'started_at':     run.get('created_at'),
            'transformed_at': run.get('transformed_at'),
            'validated_at':   run.get('validated_at'),
            'reviewed_at':    run.get('reviewed_at'),
            'error_at':       run.get('error_at'),
        }

    actions = list_educator_actions(job_id)
    actions_by_flag = {a.get('flag_id'): a for a in actions if a.get('flag_id')}

    raw_flags = _extract_flags_from_result(result)
    flags_out = []
    by_dim: dict = {}
    by_action: dict = {}
    # Paper §2.1 bias taxonomy summary. A flag with bias_categories =
    # ["data", "representational"] increments BOTH counters — the array
    # model is "every mechanism that applies", so the aggregate counts each.
    # `bias_flag_count` is the deduplicated total (flags with ≥1 class), so
    # it doesn't double-count multi-class flags.
    by_bias: dict = {'data': 0, 'representational': 0, 'ideological': 0}
    bias_flag_count = 0
    actioned = 0
    for flag in raw_flags:
        dim = flag.get('dimension') or 'unknown'
        span_start = flag.get('span_start')
        span_end = flag.get('span_end')
        flag_id = f"{job_id}::{dim}::{span_start}-{span_end}"
        action_doc = actions_by_flag.get(flag_id)
        action_name = (action_doc or {}).get('action') or 'none'
        flags_out.append({
            'flag_id': flag_id,
            'dimension': dim,
            'severity': flag.get('severity'),
            'span_start': span_start,
            'span_end': span_end,
            'flagged_text': flag.get('flagged_text'),
            'description': flag.get('description'),
            'suggestion': flag.get('suggestion'),
            'confidence': flag.get('confidence'),
            # Paper §2.1 Table 1: the specific annotation label
            # (Cultural Bias, Lexical Overload, ...). Distinct from the
            # broader dimension; surface both.
            'flag_labels': flag.get('flag_labels') or [],
            # Paper §2.1 / CLAUDE.md invariant #9: distinct concerns from
            # one dimension on the same span — primary issue lives at the
            # top, the rest in additional_issues.
            'additional_issues': flag.get('additional_issues') or [],
            'policy_ids': flag.get('policy_ids') or [],
            # Paper §2.1 bias taxonomy: array of zero or more of "data",
            # "representational", "ideological". Populated by Cultural
            # Sensitivity / Ethical Transparency validators; empty array on
            # non-bias flags. Multi-class flags carry multiple entries (e.g.,
            # "the savage natives" → ["data", "representational"]). UI hides
            # the chip strip when the array is empty.
            'bias_categories': flag.get('bias_categories') or [],
            # Conflict provenance — for the UI to surface trade-off badges
            # when multiple dimensions flagged this same span (paper §2.2).
            'conflict_id': flag.get('conflict_id'),
            'conflict_dimensions': flag.get('conflict_dimensions') or [],
            'scene_number': flag.get('scene_number'),
            'segment_id': flag.get('segment_id'),
            'segment_text': flag.get('segment_text'),
            'segment_span_start': flag.get('segment_span_start'),
            'segment_span_end': flag.get('segment_span_end'),
            'educator_action': action_name,
            'educator_applied_text': (action_doc or {}).get('applied_text'),
            'educator_rationale': (action_doc or {}).get('rationale'),
            'educator_recorded_at': (action_doc or {}).get('created_at'),
        })
        by_dim[dim] = by_dim.get(dim, 0) + 1
        by_action[action_name] = by_action.get(action_name, 0) + 1
        cats = flag.get('bias_categories') or []
        if cats:
            bias_flag_count += 1
            for c in cats:
                if c in by_bias:
                    by_bias[c] += 1
        if action_name not in ('none', None):
            actioned += 1

    total = len(flags_out)
    summary = {
        'total_flags': total,
        'by_dimension': by_dim,
        'by_action': by_action,
        'actioned': actioned,
        'untouched': total - actioned,
        'percent_actioned': round((actioned / total) * 100, 1) if total else 0.0,
        # Paper §2.1 bias taxonomy summary. Per-class counts add up to >=
        # bias_flag_count when multi-class flags are present (one flag may
        # contribute to two or three classes). UI hides this block entirely
        # when bias_flag_count is 0.
        'by_bias_category': by_bias,
        'bias_flag_count': bias_flag_count,
    }

    conflicts_out = _extract_conflicts_from_result(result)

    # Paper §2.1: "delivering the validated content to the educator interface".
    # The report is that delivery — surface the actual transformed artifact
    # (text or scenes) alongside the flag review. Pulls the educator's edited
    # version too when the panel POSTed it on /complete.
    educator_final_text = None
    if job is not None:
        educator_final_text = job.get('educator_final_text')
    if educator_final_text is None and isinstance(run, dict):
        educator_final_text = run.get('educator_final_text')
    final_content = _extract_final_content(result, educator_final_text)

    # Active panel-open time (ms) — only counts when the educator had the
    # validation panel mounted AND the tab visible. Used as the "Reviewed"
    # duration on the timeline instead of wall-clock validated → reviewed.
    active_review_ms = None
    if job is not None:
        active_review_ms = job.get('educator_active_review_ms')
    if active_review_ms is None and isinstance(run, dict):
        active_review_ms = run.get('educator_active_review_ms')

    return {
        'job_id': job_id,
        'module': module,
        'age': age,
        'status': status,
        'created_at': created_at,
        'timestamps': timestamps,
        'synthesis': result.get('synthesis') if isinstance(result, dict) else None,
        'recommendation': result.get('recommendation') if isinstance(result, dict) else None,
        'flags': flags_out,
        'conflicts': conflicts_out,
        'summary': summary,
        'final_content': final_content,
        'educator_active_review_ms': active_review_ms,
    }


def _extract_final_content(result, educator_final_text=None):
    """Return the module-specific 'final transformed content' for the report.

    Shape:
    - text modules: { kind: 'text', original_text, transformed_text,
                      educator_final_text? }
      transformed_text is the AI's output (simplified / stripped / integrated);
      educator_final_text is the post-review edit when the panel POSTed it.
    - visual: { kind: 'visual', original_text, scenes: [...] } where each
      scene has scene_number, narrative_moment, image_url, pedagogical
      rationale, symbolic elements, emotional tone, interpretation questions.
    - multilingual (M3 all-stages): { kind: 'multilingual', original_text,
      stages: [{stage_number, integrated_text, stage_name, density,
      target_language}, ...] } — surfaces each density level so the
      educator can see all three integrations even when no flags fired.
    Returns None when the result has no recognizable final content.
    """
    if not isinstance(result, dict):
        return None

    original_text = result.get('original_text')

    # M3 all-stages — detect either the explicit flag or the stage_N keys.
    is_all_stages = result.get('generate_all_stages') is True or any(
        isinstance(result.get(f'stage_{n}'), dict) for n in (1, 2, 3)
    )
    if is_all_stages:
        stages_out = []
        for n in (1, 2, 3):
            stage_data = result.get(f'stage_{n}')
            if not isinstance(stage_data, dict):
                continue
            integration = stage_data.get('integration') or {}
            meta = integration.get('metadata') or {}
            stages_out.append({
                'stage_number': n,
                'stage_name': meta.get('stage_name') or f'Stage {n}',
                'integrated_text': integration.get('integrated_text') or '',
                'density_target': meta.get('density_target'),
                'target_language': meta.get('target_language'),
                'pedagogical_goal': meta.get('pedagogical_goal'),
            })
        if stages_out:
            # Original is identical across stages — pull from the first one
            # that has it. Falls back to the top-level original_text.
            if not original_text:
                for n in (1, 2, 3):
                    stage_data = result.get(f'stage_{n}') or {}
                    integration = stage_data.get('integration') or {}
                    candidate = integration.get('original_text')
                    if isinstance(candidate, str) and candidate.strip():
                        original_text = candidate
                        break
            return {
                'kind': 'multilingual',
                'original_text': original_text,
                'stages': stages_out,
            }

    transformed_text = None
    for key in ('simplified_text', 'stripped_text', 'integrated_text'):
        val = result.get(key)
        if isinstance(val, str) and val.strip():
            transformed_text = val
            break

    scenes_in = result.get('scenes')
    if isinstance(scenes_in, list) and scenes_in:
        scenes_out = []
        for s in scenes_in:
            if not isinstance(s, dict):
                continue
            img = s.get('image') or {}
            scenes_out.append({
                'scene_number': s.get('scene_number'),
                'narrative_moment': s.get('narrative_moment'),
                'image_url': img.get('url') if isinstance(img, dict) else None,
                'image_url_stripped': bool(isinstance(img, dict) and img.get('url_stripped')),
                'pedagogical_rationale': s.get('pedagogical_rationale'),
                'symbolic_elements': s.get('symbolic_elements') or [],
                'emotional_tone': s.get('emotional_tone'),
                'interpretation_questions': s.get('interpretation_questions') or [],
                'visual_prompt': s.get('visual_prompt'),
            })
        return {
            'kind': 'visual',
            'original_text': original_text,
            'scenes': scenes_out,
        }

    if transformed_text is not None or educator_final_text is not None or original_text is not None:
        return {
            'kind': 'text',
            'original_text': original_text,
            'transformed_text': transformed_text,
            'educator_final_text': educator_final_text,
        }

    return None


def _extract_conflicts_from_result(result):
    """Yield every conflict cluster — for paper §2.2's "structured trade-off
    report". Each conflict carries the participating dimensions, per-dimension
    severities, a textual tension summary, precedence, and a suggested
    resolution. Tagged with `segment_id` so the UI can slot the matrix into
    the segment it belongs to.
    """
    if not isinstance(result, dict):
        return []

    def _render(conflict, scene_number=None, seg_lookup=None):
        if not isinstance(conflict, dict):
            return None
        flags = conflict.get('flags') or []
        flags_by_dim = conflict.get('flags_by_dimension') or {}
        # Per-dimension severity for the matrix.
        severity_by_dim = {}
        for f in flags:
            dim = f.get('dimension')
            if dim:
                severity_by_dim[dim] = f.get('severity')
        # Locate the segment via any member flag's span.
        seg_id = None
        seg_text = None
        seg_span_start = None
        seg_span_end = None
        if seg_lookup is not None and flags:
            for f in flags:
                key = (scene_number, f.get('span_start'), f.get('span_end'))
                meta = seg_lookup.get(key)
                if meta:
                    seg_id = meta.get('segment_id')
                    seg_text = meta.get('segment_text')
                    seg_span_start = meta.get('segment_span_start')
                    seg_span_end = meta.get('segment_span_end')
                    break
        return {
            'conflict_id': conflict.get('conflict_id'),
            'dimensions_involved': conflict.get('dimensions_involved') or sorted(flags_by_dim.keys()),
            'dimensions_count': conflict.get('dimensions_count') or len(flags_by_dim),
            'max_severity': conflict.get('max_severity'),
            'conflict_category': conflict.get('conflict_category'),
            'description': conflict.get('description'),
            'precedence': conflict.get('precedence'),
            'precedence_reasoning': conflict.get('precedence_reasoning'),
            'suggested_resolution': conflict.get('suggested_resolution'),
            'resolution_rationale': conflict.get('resolution_rationale'),
            'resolvable': conflict.get('resolvable'),
            'overlap_start': conflict.get('overlap_start'),
            'overlap_end': conflict.get('overlap_end'),
            'flagged_text': conflict.get('flagged_text'),
            'severity_by_dimension': severity_by_dim,
            'scene_number': scene_number,
            'segment_id': seg_id,
            'segment_text': seg_text,
            'segment_span_start': seg_span_start,
            'segment_span_end': seg_span_end,
        }

    out = []

    # Top-level conflicts (non-M4 modules).
    global_seg = _build_segment_lookup(result.get('validation') or {})
    for c in result.get('conflicts') or []:
        rendered = _render(c, scene_number=None, seg_lookup=global_seg)
        if rendered:
            out.append(rendered)

    # M4: per-scene conflicts.
    for scene in result.get('scenes') or []:
        if not isinstance(scene, dict):
            continue
        scene_no = scene.get('scene_number')
        scene_seg = _build_segment_lookup(scene.get('validation') or {}, scene_number=scene_no)
        for c in (scene.get('validation') or {}).get('conflicts') or []:
            rendered = _render(c, scene_number=scene_no, seg_lookup=scene_seg)
            if rendered:
                out.append(rendered)

    return out


@app.route('/api/sessions/<job_id>/report', methods=['GET'])
def get_session_report(job_id):
    """Deterministic, no-LLM report joining EPVL flags with educator actions.

    Cache strategy: once a session is `reviewed`, the report is immutable
    and the cached version (validation_runs.report) is returned directly.
    For pre-review sessions or when ?refresh=1 is passed, the report is
    regenerated. Cache lives in Mongo only — fail-soft if Mongo is down.
    """
    refresh = request.args.get('refresh') in ('1', 'true', 'yes')

    if not refresh:
        # Layer 1: in-memory (process-local) cache. Survives Mongo outages
        # and is sub-millisecond.
        cached_mem = _report_cache_get(job_id)
        if cached_mem is not None:
            return jsonify(cached_mem)

        # Layer 2: Mongo-persisted cache. Survives gateway restarts.
        try:
            from storage import get_cached_report
            cached = get_cached_report(job_id)
            if cached is not None:
                _report_cache_set(job_id, cached)
                return jsonify(cached)
        except Exception as e:
            print(f"[/api/sessions/report] mongo cache lookup failed: {e}")

    rendered = _render_session_report(job_id)
    if rendered is None:
        return jsonify({'error': 'not found'}), 404
    if isinstance(rendered, dict) and rendered.get('error') and 'storage unavailable' in (rendered.get('error') or ''):
        return jsonify(rendered), 500

    # Cache reviewed reports in BOTH layers. Skip awaiting_review since the
    # educator may still be adding actions and the report would go stale.
    if rendered.get('status') == 'reviewed':
        _report_cache_set(job_id, rendered)
        try:
            from storage import cache_session_report
            cache_session_report(job_id, rendered)
        except Exception as e:
            print(f"[/api/sessions/report] mongo cache write failed: {e}")

    return jsonify(rendered)


def _build_segment_lookup(validation, scene_number=None):
    """Build a {(scene_number, span_start, span_end): {segment_id, segment_text, segment_span}}
    lookup from a validation dict (one per scene for M4, one global otherwise).

    Walks dimensions[*].json.segments[].flags[] — every flag lives inside
    exactly one segment, so we tag each (scene, span) pair with the segment
    it belongs to. Multiple dimensions can flag the same span; they all
    resolve to the same segment.
    """
    lookup = {}
    if not isinstance(validation, dict):
        return lookup
    dims = validation.get('dimensions') or {}
    for _dim_name, dim_data in dims.items():
        if not isinstance(dim_data, dict):
            continue
        segments = (dim_data.get('json') or {}).get('segments') or []
        for seg in segments:
            if not isinstance(seg, dict):
                continue
            seg_id = seg.get('segment_id')
            seg_text = seg.get('segment_text') or seg.get('segment') or ''
            seg_span = (seg.get('span_start'), seg.get('span_end'))
            for flag in seg.get('flags') or []:
                if not isinstance(flag, dict):
                    continue
                key = (scene_number, flag.get('span_start'), flag.get('span_end'))
                if key not in lookup:
                    lookup[key] = {
                        'segment_id': seg_id,
                        'segment_text': seg_text,
                        'segment_span_start': seg_span[0],
                        'segment_span_end': seg_span[1],
                    }
    return lookup


def _extract_flags_from_result(result):
    """Walk a runner result dict and yield every EPVL flag, deduped by
    (dimension, span_start, span_end). Handles the standard shape
    (conflicts[] + standalone_flags[]) and M4's per-scene shape.

    Each emitted flag is enriched with `segment_id` + `segment_text` by
    cross-referencing the per-dimension segment lists in
    `result['validation']['dimensions'][*]['json']['segments']` (or the
    per-scene equivalent for M4). This lets the client group flags by
    segment rather than by dimension.
    """
    if not isinstance(result, dict):
        return []

    # Build span→segment lookup once per validation scope.
    global_segments = _build_segment_lookup(result.get('validation') or {})
    scene_segments = {}
    for scene in result.get('scenes') or []:
        if isinstance(scene, dict):
            scene_no = scene.get('scene_number')
            scene_segments[scene_no] = _build_segment_lookup(
                scene.get('validation') or {}, scene_number=scene_no
            )

    seen = set()
    out = []

    def _seg_meta_for(flag, scene_number):
        key = (scene_number, flag.get('span_start'), flag.get('span_end'))
        if scene_number is None:
            return global_segments.get(key)
        return (scene_segments.get(scene_number) or {}).get(key)

    def _add(flag, scene_number=None):
        if not isinstance(flag, dict):
            return
        key = (
            flag.get('dimension'),
            flag.get('span_start'),
            flag.get('span_end'),
        )
        if key in seen:
            return
        seen.add(key)
        enriched = dict(flag)
        if scene_number is not None and 'scene_number' not in enriched:
            enriched['scene_number'] = scene_number
        seg_meta = _seg_meta_for(flag, scene_number)
        if seg_meta:
            enriched.setdefault('segment_id', seg_meta.get('segment_id'))
            enriched.setdefault('segment_text', seg_meta.get('segment_text'))
            enriched.setdefault('segment_span_start', seg_meta.get('segment_span_start'))
            enriched.setdefault('segment_span_end', seg_meta.get('segment_span_end'))
        out.append(enriched)

    # Standalone flags + conflict members at the top level
    for f in result.get('standalone_flags') or []:
        _add(f)
    for c_idx, c in enumerate(result.get('conflicts') or []):
        if not isinstance(c, dict):
            continue
        # Tag every member of this conflict cluster with the same
        # conflict_id + the set of dimensions participating, so the UI
        # can surface a "trade-off" badge (paper §2.2).
        conflict_id = c.get('conflict_id') or f"conflict-{c_idx}"
        flags_by_dim = c.get('flags_by_dimension') or {}
        conflict_dims = sorted(flags_by_dim.keys()) if isinstance(flags_by_dim, dict) else []
        for dim, dim_flag in flags_by_dim.items():
            if isinstance(dim_flag, dict):
                _add({
                    **dim_flag,
                    'dimension': dim_flag.get('dimension') or dim,
                    'conflict_id': conflict_id,
                    'conflict_dimensions': conflict_dims,
                })

    # M4: per-scene validation
    for scene in result.get('scenes') or []:
        if not isinstance(scene, dict):
            continue
        scene_no = scene.get('scene_number')
        validation = scene.get('validation') or {}
        for f in validation.get('standalone_flags') or []:
            _add(f, scene_number=scene_no)
        for c_idx, c in enumerate(validation.get('conflicts') or []):
            if isinstance(c, dict):
                conflict_id = c.get('conflict_id') or f"scene{scene_no}-conflict-{c_idx}"
                flags_by_dim = c.get('flags_by_dimension') or {}
                conflict_dims = sorted(flags_by_dim.keys()) if isinstance(flags_by_dim, dict) else []
                for dim, dim_flag in flags_by_dim.items():
                    if isinstance(dim_flag, dict):
                        _add({
                            **dim_flag,
                            'dimension': dim_flag.get('dimension') or dim,
                            'conflict_id': conflict_id,
                            'conflict_dimensions': conflict_dims,
                        }, scene_number=scene_no)

    return out


@app.route('/api/educator-action', methods=['POST'])
def record_educator_action_endpoint():
    """Append an educator decision to previously-logged flag doc(s).

    Accepts either shape:
      • single: { job_id, flag_id, action, applied_text?, rationale? }
      • batch:  { job_id, dimensions: [str], span_start, span_end, action, ... }
                 — updates one ES doc per (dimension, span) combination

    `action` is one of: apply | skip | custom | keep_original | complete.
    """
    data = request.get_json() or {}
    if not data.get('job_id') or not data.get('action'):
        return jsonify({'error': 'missing fields: job_id, action'}), 400

    flag_ids = []
    if data.get('flag_id'):
        flag_ids = [data['flag_id']]
    elif data.get('dimensions') and data.get('span_start') is not None and data.get('span_end') is not None:
        job_id = data['job_id']
        for dim in data['dimensions']:
            flag_ids.append(f"{job_id}::{dim}::{data['span_start']}-{data['span_end']}")
    else:
        return jsonify({'error': 'provide flag_id OR (dimensions + span_start + span_end)'}), 400

    try:
        from storage import record_educator_action
        updates = 0
        for fid in flag_ids:
            if record_educator_action(
                job_id=data['job_id'],
                flag_id=fid,
                action=data['action'],
                applied_text=data.get('applied_text'),
                rationale=data.get('rationale'),
            ):
                updates += 1
        return jsonify({'success': updates > 0, 'updated': updates, 'flag_ids': flag_ids})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/text-simplification', methods=['POST'])
def text_simplification():
    """
    Module 1: Age-Based Text Simplification

    Expected payload:
    {
        "text": "text to simplify",
        "age": 8,
        "fileName": "optional_filename.txt"
    }
    """
    try:
        data = request.get_json()

        # Validate required fields
        if not data or 'text' not in data or 'age' not in data:
            return jsonify({
                'error': 'Missing required fields: text and age are required'
            }), 400

        text = data['text']
        age = int(data['age'])
        file_name = data.get('fileName', None)

        # Validate age range
        if age < 6 or age > 12:
            return jsonify({
                'error': 'Age must be between 6 and 12'
            }), 400

        # Initialize Module 1
        simplifier = AgeBasedSimplifier(api_key=API_KEY)

        # Run complete workflow with validation (same as main())
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        result = loop.run_until_complete(
            simplifier.simplify_with_validation(
                text=text,
                age=age,
                epvl_validator=epvl_validator,
                preserve_elements=[
                    "emotional arc",
                    "character motivation",
                    "plot causality",
                    "atmospheric tension"
                ],
                validation_passes=3
            )
        )
        loop.close()

        # TODO: Save to database here
        # db_id = save_to_database(result, user_id, timestamp)
        # result['database_id'] = db_id

        validation = result.get('validation', {})
        return jsonify({
            'success': True,
            'simplification': result['simplification'],
            'validation': validation,
            'synthesis': result.get('synthesis', ''),
            'conflicts': result.get('conflicts', []),
            'standalone_flags': result.get('standalone_flags', []),
            'multi_dimensional_stats': validation.get('multi_dimensional_stats', {}),
            'overall_assessment': validation.get('overall_assessment', {}),
            'conflict_categories': validation.get('conflict_categories', {}),
            'recommendation': result.get('recommendation', ''),
            'file_name': file_name
        })

    except ValueError as e:
        return jsonify({
            'error': f'Invalid input: {str(e)}'
        }), 400
    except Exception as e:
        return jsonify({
            'error': f'Server error: {str(e)}'
        }), 500


@app.route('/api/save-report', methods=['POST'])
def save_report():
    """
    Save user activity report to file system (database integration later)

    Expected payload:
    {
        "moduleType": "simplification",
        "reportData": { ... complete report object ... }
    }
    """
    try:
        data = request.get_json()

        if not data or 'moduleType' not in data or 'reportData' not in data:
            return jsonify({
                'error': 'Missing required fields: moduleType and reportData'
            }), 400

        module_type = data['moduleType']
        report_data = data['reportData']

        # Generate filename
        age = report_data.get('metadata', {}).get('age', 'unknown')
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{module_type}_report_age{age}_{timestamp}.json"

        # Determine output directory
        output_dir = os.path.join('outputs', 'module_1', 'reports')
        os.makedirs(output_dir, exist_ok=True)

        # Save to file
        output_path = os.path.join(output_dir, filename)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(report_data, f, indent=2, ensure_ascii=False)

        # TODO: Save to database here
        # db_id = save_report_to_database(report_data, module_type, timestamp)
        # response['database_id'] = db_id

        return jsonify({
            'success': True,
            'message': 'Report saved successfully',
            'filename': filename,
            'filepath': output_path
        })

    except Exception as e:
        return jsonify({
            'error': f'Server error: {str(e)}'
        }), 500


@app.route('/api/lexical-reinvention', methods=['POST'])
def lexical_reinvention():
    """
    Module 2: Lexical Reinvention

    Expected payload:
    {
        "text": "text to transform",
        "age": 8,
        "fileName": "optional_filename.txt",
        "numSuggestions": 6  // optional, default 6 (2 appropriate, 2 mismatched, 2 subtle mismatch)
    }
    """
    try:
        data = request.get_json()

        if not data or 'text' not in data or 'age' not in data:
            return jsonify({
                'error': 'Missing required fields: text and age are required'
            }), 400

        text = data['text']
        age = int(data['age'])
        file_name = data.get('fileName', None)
        num_suggestions = data.get('numSuggestions', 6)

        # Validate age range
        if age < 6 or age > 12:
            return jsonify({
                'error': 'Age must be between 6 and 12'
            }), 400

        # Initialize Module 2
        reinventor = AdjectiveReinventionModule(api_key=API_KEY)

        # Run complete workflow with validation (same as main())
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        result = loop.run_until_complete(
            reinventor.generate_complete_activity(
                text=text,
                age=age,
                epvl_validator=epvl_validator,
                num_suggestions=num_suggestions,
                validate_suggestions=False,  # Skip validation initially
                validation_strategy="none",
                generate_activity_report=False  # Turn off for suggestion phase, enable for validation phase
            )
        )

        loop.close()

        # TODO: Save to database here
        # db_id = save_to_database(result, user_id, timestamp)
        # result['database_id'] = db_id

        return jsonify({
            'success': True,
            'strip_result': result['strip_result'],
            'suggestions': result['suggestions'],
            'validation': result.get('validation', {}),
            'synthesis': result.get('synthesis', ''),
            'conflicts': result.get('conflicts', []),
            'standalone_flags': result.get('standalone_flags', []),
            'file_name': file_name
        })

    except ValueError as e:
        return jsonify({
            'error': f'Invalid input: {str(e)}'
        }), 400
    except Exception as e:
        return jsonify({
            'error': f'Server error: {str(e)}'
        }), 500


@app.route('/api/multilingual-integration', methods=['POST'])
def multilingual_integration():
    """
    Module 3: Multilingual Integration

    Expected payload:
    {
        "text": "text to transform",
        "age": 8,
        "fileName": "optional_filename.txt",
        "stage": 1,  // optional, default 1 (1-3)
        "sourceLanguage": "English",  // optional, default "English"
        "targetLanguage": "German"  // optional, default "German"
    }
    """
    try:
        data = request.get_json()

        if not data or 'text' not in data or 'age' not in data:
            return jsonify({
                'error': 'Missing required fields: text and age are required'
            }), 400

        text = data['text']
        age = int(data['age'])
        file_name = data.get('fileName', None)
        stage = data.get('stage', 1)
        source_language = data.get('sourceLanguage', 'English')
        target_language = data.get('targetLanguage', 'German')
        generate_all_stages = data.get('generateAllStages', False)

        # Validate age range
        if age < 6 or age > 12:
            return jsonify({
                'error': 'Age must be between 6 and 12'
            }), 400

        # Validate stage (only if not generating all)
        if not generate_all_stages and (stage < 1 or stage > 3):
            return jsonify({
                'error': 'Stage must be between 1 and 3'
            }), 400

        # Initialize Module 3
        integrator = MultilingualIntegrator(api_key=API_KEY)

        # Run complete workflow with validation
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        if generate_all_stages:
            # Generate all 3 stages at once
            result = loop.run_until_complete(
                integrator.integrate_all_stages_with_validation(
                    text=text,
                    age=age,
                    epvl_validator=epvl_validator,
                    source_language=source_language,
                    target_language=target_language,
                    validation_passes=3
                )
            )
        else:
            # Generate single stage
            result = loop.run_until_complete(
                integrator.integrate_with_validation(
                    text=text,
                    stage=stage,
                    age=age,
                    epvl_validator=epvl_validator,
                    source_language=source_language,
                    target_language=target_language,
                    validation_passes=3
                )
            )

        loop.close()

        # TODO: Save to database here
        # db_id = save_to_database(result, user_id, timestamp)
        # result['database_id'] = db_id

        if generate_all_stages:
            # Return all stages
            return jsonify({
                'success': True,
                'generate_all_stages': True,
                'stage_1': result.get('stage_1', {}),
                'stage_2': result.get('stage_2', {}),
                'stage_3': result.get('stage_3', {}),
                'file_name': file_name
            })
        else:
            # Return single stage
            return jsonify({
                'success': True,
                'generate_all_stages': False,
                'integration': result['integration'],
                'validation': result.get('validation', {}),
                'synthesis': result.get('synthesis', ''),
                'conflicts': result.get('conflicts', []),
                'standalone_flags': result.get('standalone_flags', []),
                'recommendation': result.get('recommendation', ''),
                'file_name': file_name
            })

    except ValueError as e:
        return jsonify({
            'error': f'Invalid input: {str(e)}'
        }), 400
    except Exception as e:
        return jsonify({
            'error': f'Server error: {str(e)}'
        }), 500


@app.route('/api/visual-re-narration', methods=['POST'])
def visual_re_narration():
    """
    Module 4: Visual Re-Narration

    Expected payload:
    {
        "text": "text to transform",
        "age": 8,
        "fileName": "optional_filename.txt",
        "style": "painterly",  // optional: painterly, illustration, photorealistic, storybook, watercolor
        "saveImages": false  // optional, default false (saves to disk if true)
    }

    Note: This always generates 2 visual scenes from the source text.
    """
    try:
        data = request.get_json()

        if not data or 'text' not in data or 'age' not in data:
            return jsonify({
                'error': 'Missing required fields: text and age are required'
            }), 400

        text = data['text']
        age = int(data['age'])
        file_name = data.get('fileName', None)
        style = data.get('style', 'storybook')
        save_images = data.get('saveImages', False)

        # Validate age range
        if age < 6 or age > 12:
            return jsonify({
                'error': 'Age must be between 6 and 12'
            }), 400

        # Initialize Module 4
        renarrator = VisualRenarrator(api_key=API_KEY)

        # Run complete workflow with validation (same as main())
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        result = loop.run_until_complete(
            renarrator.generate_visual_narrative(
                text=text,
                age=age,
                style=style,
                epvl_validator=epvl_validator,
                validate_before_generation=True,  # Enable validation
                validation_passes=3,
                save_images=save_images
            )
        )

        loop.close()

        # Save validation results to outputs directory
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename_prefix = f"visual_age{age}_{style}_{timestamp}"
        save_visual_narrative_results(result, filename_prefix)

        # TODO: Save to database here
        # db_id = save_to_database(result, user_id, timestamp)
        # result['database_id'] = db_id

        return jsonify({
            'success': True,
            'original_text': text,
            'scenes': result['scenes'],
            'metadata': result.get('metadata', {}),
            'validation_summary': result.get('validation_summary', {}),
            'file_name': file_name
        })

    except ValueError as e:
        return jsonify({
            'error': f'Invalid input: {str(e)}'
        }), 400
    except Exception as e:
        return jsonify({
            'error': f'Server error: {str(e)}'
        }), 500


@app.route('/api/regenerate-visual-scene', methods=['POST'])
def regenerate_visual_scene():
    """
    Module 4: Regenerate a single scene from an edited visual prompt.
    Skips the text-to-prompts step — runs image generation + EPVL validation only.

    Expected payload:
    {
        "visual_prompt": "edited DALL-E prompt",
        "age": 8,
        "style": "painterly",         // optional
        "original_text": "..."        // optional, used for semantic fidelity
    }
    """
    try:
        data = request.get_json()

        if not data or 'visual_prompt' not in data or 'age' not in data:
            return jsonify({'error': 'Missing required fields: visual_prompt and age'}), 400

        visual_prompt = data['visual_prompt']
        age = int(data['age'])
        style = data.get('style', 'storybook')
        original_text = data.get('original_text', '')

        if age < 6 or age > 12:
            return jsonify({'error': 'Age must be between 6 and 12'}), 400

        renarrator = VisualRenarrator(api_key=API_KEY)

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            result = loop.run_until_complete(
                renarrator.regenerate_scene(
                    visual_prompt=visual_prompt,
                    age=age,
                    style=style,
                    original_text=original_text,
                    epvl_validator=epvl_validator,
                    validation_passes=3
                )
            )
        finally:
            loop.close()

        return jsonify({
            'success': True,
            'image': result['image'],
            'validation': result['validation'],
            'image_description': result['image_description'],
        })

    except ValueError as e:
        return jsonify({'error': f'Invalid input: {str(e)}'}), 400
    except BaseException as e:
        return jsonify({'error': f'Server error: {str(e)}'}), 500


# ============================================================================
# BACKGROUND JOB ENDPOINTS (SSE progress + refresh-safe validation)
# ============================================================================
# Each /api/jobs/<kind> POST mirrors the synchronous /api/<kind> endpoint but:
#   1. Returns { job_id } immediately
#   2. Runs the work in a daemon thread
#   3. Emits phase events consumable via GET /api/jobs/<id>/stream (SSE)
#   4. Persists the final result in-memory for 1h so a page refresh mid-run
#      re-attaches to the same job and replays full progress history.
# The runners below are self-contained wrappers over the module methods;
# the legacy sync endpoints above are left untouched for backward compat.
# ============================================================================


def _require_age(data, key='age'):
    if not data or 'text' not in data or key not in data:
        raise ValueError('Missing required fields: text and age are required')
    try:
        age = int(data[key])
    except (TypeError, ValueError):
        raise ValueError('age must be an integer between 6 and 12')
    if age < 6 or age > 12:
        raise ValueError('Age must be between 6 and 12')
    return age


def _run_async(coro):
    """Run an async coroutine on a fresh event loop with force-cancel support.

    A watcher coroutine polls `cancel_requested(current_job_id)` every 500ms
    and calls `task.cancel()` the moment the flag flips. asyncio cancellation
    propagates through `asyncio.gather` into in-flight `httpx` requests, so
    the OpenAI client cleanly hangs up — no orphan calls, no half-written
    cache files (the validator's disk writes are atomic post-call).

    Cancellation arrives in the runner thread as `jobs.Cancelled`, which the
    runner's `except _Cancelled:` handler already catches and converts to
    a clean `status='cancelled'` SSE event.
    """
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        # Capture the job id from the current ContextVar so the watcher can
        # check the per-job cancel flag. None means "no job context" (e.g.
        # called from a script) — watcher becomes a no-op.
        job_id = job_registry.current_job_id.get()

        async def _wrapper():
            return await coro

        async def _cancel_watcher(target_task):
            # Poll cadence: 500ms is well under any LLM call's latency,
            # so cancel observability is sub-second once flagged.
            while not target_task.done():
                if job_id and job_registry.cancel_requested(job_id):
                    target_task.cancel()
                    return
                try:
                    await asyncio.sleep(0.5)
                except asyncio.CancelledError:
                    return

        async def _drive():
            task = asyncio.ensure_future(_wrapper())
            watcher = asyncio.ensure_future(_cancel_watcher(task))
            try:
                return await task
            finally:
                if not watcher.done():
                    watcher.cancel()
                    # Suppress the watcher's own CancelledError on shutdown.
                    try:
                        await watcher
                    except (asyncio.CancelledError, BaseException):
                        pass

        try:
            return loop.run_until_complete(_drive())
        except asyncio.CancelledError:
            # Surface as the registry's cancellation sentinel so the runner
            # publishes 'cancelled' (not 'error') and skips a traceback.
            raise job_registry.Cancelled() from None
    finally:
        loop.close()


# ── M1: text simplification ─────────────────────────────────────────────────

def _transform_text_simplification(data):
    text = data['text']
    age = int(data['age'])
    file_name = data.get('fileName', None)
    result = _run_async(module_client.transform_simplify(
        text=text, age=age, api_key=API_KEY,
    ))
    return {
        'success': True,
        'simplification': result.get('simplification', {}),
        'original_text': result.get('original_text', text),
        'simplified_text': result.get('simplified_text', ''),
        'file_name': file_name,
        # Validation fields are populated in the validate phase:
        'validation': {},
        'synthesis': '',
        'conflicts': [],
        'standalone_flags': [],
    }


def _validate_text_simplification(data, partial):
    age = int(data['age'])
    original_text = partial.get('original_text', data['text'])
    transformed_text = partial.get('simplified_text', '')
    val = _run_async(module_client.validate_simplify(
        original_text=original_text, transformed_text=transformed_text,
        age=age, api_key=API_KEY, validation_passes=3,
    ))
    validation = val.get('validation', {})
    return {
        **partial,
        'validation': validation,
        'synthesis': val.get('synthesis', ''),
        'conflicts': val.get('conflicts', []),
        'standalone_flags': val.get('standalone_flags', []),
        'multi_dimensional_stats': validation.get('multi_dimensional_stats', {}),
        'overall_assessment': validation.get('overall_assessment', {}),
        'conflict_categories': validation.get('conflict_categories', {}),
        'recommendation': val.get('recommendation', ''),
    }


# ── M2: lexical reinvention ─────────────────────────────────────────────────

def _transform_lexical_reinvention(data):
    text = data['text']
    age = int(data['age'])
    file_name = data.get('fileName', None)
    result = _run_async(module_client.transform_strip(
        text=text, age=age, api_key=API_KEY,
    ))
    return {
        'success': True,
        'original_text': result.get('original_text', text),
        'stripped_text': result.get('stripped_text', ''),
        'strip_result': result.get('strip_result', {}),
        'file_name': file_name,
        'validation': {},
        'synthesis': '',
        'conflicts': [],
        'standalone_flags': [],
    }


def _validate_lexical_reinvention(data, partial):
    age = int(data['age'])
    val = _run_async(module_client.validate_strip(
        original_text=partial.get('original_text', data['text']),
        transformed_text=partial.get('stripped_text', ''),
        age=age, api_key=API_KEY, validation_passes=3,
    ))
    validation = val.get('validation', {})
    return {
        **partial,
        'validation': validation,
        'synthesis': val.get('synthesis', ''),
        'conflicts': val.get('conflicts', []),
        'standalone_flags': val.get('standalone_flags', []),
        'multi_dimensional_stats': validation.get('multi_dimensional_stats', {}),
        'overall_assessment': validation.get('overall_assessment', {}),
        'conflict_categories': validation.get('conflict_categories', {}),
    }


# ── M3: multilingual integration ────────────────────────────────────────────

def _transform_multilingual(data):
    text = data['text']
    age = int(data['age'])
    file_name = data.get('fileName', None)
    stage = data.get('stage', 1)
    source_language = data.get('sourceLanguage', 'English')
    target_language = data.get('targetLanguage', 'German')
    generate_all_stages = data.get('generateAllStages', False)

    if not generate_all_stages and (stage < 1 or stage > 3):
        raise ValueError('Stage must be between 1 and 3')

    result = _run_async(module_client.transform_integrate(
        text=text, age=age, api_key=API_KEY,
        stage=stage, source_language=source_language,
        target_language=target_language,
        generate_all_stages=generate_all_stages,
    ))

    if generate_all_stages:
        # All-stages mode is treated as transform-only (no separate validate
        # phase). The combined `module_client.integrate` is intentionally not
        # used here; a future iteration can split per-stage validation.
        return {
            'success': True,
            'generate_all_stages': True,
            'stage_1': result.get('stage_1', {}),
            'stage_2': result.get('stage_2', {}),
            'stage_3': result.get('stage_3', {}),
            'file_name': file_name,
        }
    return {
        'success': True,
        'generate_all_stages': False,
        'integration': result.get('integration', {}),
        'original_text': result.get('original_text', text),
        'integrated_text': result.get('integrated_text', ''),
        'file_name': file_name,
        'validation': {},
        'synthesis': '',
        'conflicts': [],
        'standalone_flags': [],
    }


def _validate_multilingual(data, partial):
    if partial.get('generate_all_stages'):
        # No separate validation phase for all-stages — return partial as-is.
        return partial
    age = int(data['age'])
    val = _run_async(module_client.validate_integrate(
        original_text=partial.get('original_text', data['text']),
        transformed_text=partial.get('integrated_text', ''),
        age=age, api_key=API_KEY, validation_passes=3,
    ))
    return {
        **partial,
        'validation': val.get('validation', {}),
        'synthesis': val.get('synthesis', ''),
        'conflicts': val.get('conflicts', []),
        'standalone_flags': val.get('standalone_flags', []),
        'recommendation': val.get('recommendation', ''),
    }


# ── M4: visual re-narration (transform-only — image gen + EPVL bundled) ────

def _transform_visual_renarration(data):
    text = data['text']
    age = int(data['age'])
    file_name = data.get('fileName', None)
    style = data.get('style', 'storybook')
    save_images = data.get('saveImages', False)

    result = _run_async(module_client.visualize(
        text=text, age=age, api_key=API_KEY, style=style,
        save_images=save_images, validation_passes=3,
    ))

    if not os.getenv('M4_SERVICE_URL'):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename_prefix = f"visual_age{age}_{style}_{timestamp}"
        save_visual_narrative_results(result, filename_prefix)

    return {
        'success': True,
        'original_text': text,
        'scenes': result['scenes'],
        'metadata': result.get('metadata', {}),
        'validation_summary': result.get('validation_summary', {}),
        'file_name': file_name,
    }


def _transform_regenerate_visual_scene(data):
    if 'visual_prompt' not in data or 'age' not in data:
        raise ValueError('Missing required fields: visual_prompt and age')
    visual_prompt = data['visual_prompt']
    age = int(data['age'])
    if age < 6 or age > 12:
        raise ValueError('Age must be between 6 and 12')
    style = data.get('style', 'storybook')
    original_text = data.get('original_text', '')

    result = _run_async(module_client.visualize_regenerate(
        visual_prompt=visual_prompt, age=age, api_key=API_KEY,
        style=style, original_text=original_text, validation_passes=3,
    ))

    return {
        'success': True,
        'image': result['image'],
        'validation': result['validation'],
        'image_description': result['image_description'],
    }


# Registry: (transform_fn, validate_fn_or_None, validator_fn, module_name)
# `validate_fn=None` means the job is single-phase (M4 + regenerate); the
# transform result is also the final result.
_JOB_RUNNERS = {
    'text-simplification':        (_transform_text_simplification,   _validate_text_simplification, lambda d: _require_age(d), 'module_1_simplification'),
    'lexical-reinvention':        (_transform_lexical_reinvention,   _validate_lexical_reinvention, lambda d: _require_age(d), 'module_2_reinvention'),
    'multilingual-integration':   (_transform_multilingual,          _validate_multilingual,        lambda d: _require_age(d), 'module_3_multilingual'),
    'visual-re-narration':        (_transform_visual_renarration,    None,                          lambda d: _require_age(d), 'module_4_visual_renarration'),
    'regenerate-visual-scene':    (_transform_regenerate_visual_scene, None,                        lambda d: None,             'module_4_visual_renarration'),
}


def _launch_job(kind):
    transform_fn, validate_fn, validator, module_name = _JOB_RUNNERS[kind]
    data = request.get_json() or {}
    try:
        validator(data)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    job_id = job_registry.create_job(kind, data)
    job_registry.run_job_async(job_id, transform_fn, validate_fn, module=module_name)
    return jsonify({'job_id': job_id, 'kind': kind}), 202


@app.route('/api/jobs/text-simplification', methods=['POST'])
def job_text_simplification():
    return _launch_job('text-simplification')


@app.route('/api/jobs/lexical-reinvention', methods=['POST'])
def job_lexical_reinvention():
    return _launch_job('lexical-reinvention')


@app.route('/api/jobs/multilingual-integration', methods=['POST'])
def job_multilingual_integration():
    return _launch_job('multilingual-integration')


@app.route('/api/jobs/visual-re-narration', methods=['POST'])
def job_visual_re_narration():
    return _launch_job('visual-re-narration')


@app.route('/api/jobs/regenerate-visual-scene', methods=['POST'])
def job_regenerate_visual_scene():
    return _launch_job('regenerate-visual-scene')


@app.route('/api/jobs/<job_id>', methods=['GET'])
def job_status(job_id):
    """Snapshot of a job — use for one-off status checks or result fetches.

    Returns the full result once the job is in a terminal state (validated
    or error). For in-flight jobs returns the partial result if available
    (i.e. transformation_done has fired but validation_done has not).
    """
    job = job_registry.get_job(job_id)
    if not job:
        return jsonify({'error': 'Job not found'}), 404
    return jsonify({
        'id': job['id'],
        'kind': job['kind'],
        'module': job.get('module'),
        'status': job['status'],
        'phase': job['phase'],
        'progress': job['progress'],
        'result': job.get('result') if job['status'] in ('awaiting_review', 'error', 'validating') else None,
        'partial_result': job.get('partial_result'),
        'error': job['error'],
        'created_at': job['created_at'],
        'updated_at': job['updated_at'],
    })


@app.route('/api/jobs/<job_id>/stream', methods=['GET'])
def job_stream(job_id):
    """Server-Sent Events stream for a job. Replays all past events on connect
    (so refresh mid-validation resumes where it was) then streams live events
    until the job reaches a terminal state (validated|error).

    Pass `?since=N` to skip the first N buffered events — used by reconnecting
    clients that already saw the head of the buffer and only want fresh ones.
    """
    try:
        since = int(request.args.get('since', 0))
    except (TypeError, ValueError):
        since = 0
    q = job_registry.subscribe(job_id, since=max(0, since))
    if q is None:
        return jsonify({'error': 'Job not found'}), 404

    @stream_with_context
    def gen():
        try:
            while True:
                try:
                    event = q.get(timeout=15)
                except queue.Empty:
                    # SSE comment line — keeps proxies + browsers from idling out
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(event, default=str)}\n\n"
                if event.get('status') in ('awaiting_review', 'error'):
                    break
        finally:
            job_registry.unsubscribe(job_id, q)

    return Response(gen(), mimetype='text/event-stream', headers={
        'Cache-Control': 'no-cache',
        'X-Accel-Buffering': 'no',
        'Connection': 'keep-alive',
    })


if __name__ == '__main__':
    job_registry.start_cleanup_thread()

    print("\n" + "="*70)
    print("EPVL-UI-EDITION API Server")
    print("="*70)
    print(f"\nAPI Key Status: {'[OK] Loaded' if API_KEY else '[ERROR] Missing'}")
    print("\nAvailable Endpoints:")
    print("  - GET  /api/health")
    print("  - POST /api/text-simplification")
    print("  - POST /api/lexical-reinvention")
    print("  - POST /api/multilingual-integration")
    print("  - POST /api/visual-re-narration")
    print("  - POST /api/jobs/<kind>        (text-simplification, lexical-reinvention,")
    print("                                   multilingual-integration,")
    print("                                   visual-re-narration, regenerate-visual-scene)")
    print("  - GET  /api/jobs/<id>          (status + final result)")
    print("  - GET  /api/jobs/<id>/stream   (SSE progress)")
    print("\nStarting server on http://localhost:5000")
    print("="*70 + "\n")

    # use_reloader=False keeps background job threads alive on file edits in dev
    app.run(debug=True, host='0.0.0.0', port=5000, use_reloader=False)
