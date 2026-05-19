"""
Storage adapters: MongoDB for validated artifacts, ElasticSearch for flag-level
metadata logs, Redis for future pub/sub (not yet wired into the monolith).

All clients are lazy-initialized on first use and fail soft — if the infra
isn't up, the app still runs, it just doesn't persist.

Env vars (see .env.example):
  MONGO_URI          default: mongodb://localhost:27017
  MONGO_DB           default: epvl
  ES_URL             default: http://localhost:9200
  ES_INDEX_FLAGS     default: epvl-flags
  REDIS_URL          default: redis://localhost:6379
  STORAGE_ENABLED    default: true  (set to 'false' to disable all writes)
"""

import os
import time
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Dict, List, Optional

_mongo_client = None
_mongo_db = None
_es_client = None
_redis_client = None
_init_lock = Lock()
_mongo_warned = False
_es_warned = False
_redis_warned = False

STORAGE_ENABLED = os.getenv("STORAGE_ENABLED", "true").lower() != "false"
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "epvl")
ES_URL = os.getenv("ES_URL", "http://localhost:9200")
ES_INDEX_FLAGS = os.getenv("ES_INDEX_FLAGS", "epvl-flags")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_mongo():
    """Return the `epvl` database handle, or None if Mongo is unreachable."""
    global _mongo_client, _mongo_db, _mongo_warned
    if not STORAGE_ENABLED:
        return None
    if _mongo_db is not None:
        return _mongo_db
    with _init_lock:
        if _mongo_db is not None:
            return _mongo_db
        try:
            from pymongo import MongoClient
            _mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=1500)
            _mongo_client.admin.command("ping")
            _mongo_db = _mongo_client[MONGO_DB]
            _ensure_mongo_indexes(_mongo_db)
            print(f"[storage] MongoDB connected: {MONGO_URI} db={MONGO_DB}")
            return _mongo_db
        except Exception as e:
            if not _mongo_warned:
                print(f"[storage] MongoDB unavailable ({e}); artifact writes disabled")
                _mongo_warned = True
            return None


def _ensure_mongo_indexes(db) -> None:
    runs = db["validation_runs"]
    runs.create_index("job_id", unique=True)
    runs.create_index("module")
    runs.create_index("status")
    runs.create_index([("created_at", -1)])
    actions = db["educator_actions"]
    actions.create_index("flag_id")
    actions.create_index("job_id")


def _get_es():
    """Return the ES client, or None if unreachable."""
    global _es_client, _es_warned
    if not STORAGE_ENABLED:
        return None
    if _es_client is not None:
        return _es_client
    with _init_lock:
        if _es_client is not None:
            return _es_client
        try:
            from elasticsearch import Elasticsearch
            client = Elasticsearch(ES_URL, request_timeout=2)
            if not client.ping():
                raise RuntimeError("ping returned False")
            _ensure_es_indexes(client)
            _es_client = client
            print(f"[storage] ElasticSearch connected: {ES_URL} index={ES_INDEX_FLAGS}")
            return _es_client
        except Exception as e:
            if not _es_warned:
                print(f"[storage] ElasticSearch unavailable ({e}); flag metadata logs disabled")
                _es_warned = True
            return None


def _ensure_es_indexes(client) -> None:
    if client.indices.exists(index=ES_INDEX_FLAGS):
        return
    # Mapping tracks the thesis schema: dimension, prompt, LLM_response,
    # flag_type, confidence_estimate, suggested_revision, educator_action.
    client.indices.create(
        index=ES_INDEX_FLAGS,
        body={
            "mappings": {
                "properties": {
                    "job_id": {"type": "keyword"},
                    "module": {"type": "keyword"},
                    "age": {"type": "integer"},
                    "flag_id": {"type": "keyword"},
                    "dimension": {"type": "keyword"},
                    "flag_type": {"type": "keyword"},
                    "severity": {"type": "keyword"},
                    "confidence_estimate": {"type": "float"},
                    "span_start": {"type": "integer"},
                    "span_end": {"type": "integer"},
                    "flagged_text": {"type": "text"},
                    "description": {"type": "text"},
                    "suggested_revision": {"type": "text"},
                    "prompt": {"type": "text"},
                    "LLM_response": {"type": "text"},
                    "policy_ids": {"type": "keyword"},
                    "bias_categories": {"type": "keyword"},
                    "educator_action": {"type": "keyword"},
                    "educator_rationale": {"type": "text"},
                    "educator_applied_text": {"type": "text"},
                    "created_at": {"type": "date"},
                    "updated_at": {"type": "date"},
                }
            }
        },
    )


def _get_redis():
    global _redis_client, _redis_warned
    if not STORAGE_ENABLED:
        return None
    if _redis_client is not None:
        return _redis_client
    with _init_lock:
        if _redis_client is not None:
            return _redis_client
        try:
            import redis
            client = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=1.5, decode_responses=True)
            client.ping()
            _redis_client = client
            print(f"[storage] Redis connected: {REDIS_URL}")
            return _redis_client
        except Exception as e:
            if not _redis_warned:
                print(f"[storage] Redis unavailable ({e}); pub/sub disabled")
                _redis_warned = True
            return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def save_validation_run(job_id: str, module: str, payload: Dict[str, Any],
                        result: Dict[str, Any], *,
                        status: str = "awaiting_review",
                        error: Optional[str] = None,
                        timestamps: Optional[Dict[str, str]] = None) -> bool:
    """Persist (or upsert) a validation run to MongoDB.

    `status` is one of: transforming | validating | validated | error. The
    runner calls this twice per job — once after transformation_done with
    status='validating' and a partial result, and once after
    validation_done with status='validated' and the full result. The unique
    `job_id` index makes the second call an in-place update.

    Returns True on write, False if Mongo is unavailable.

    M4 base64 image data URLs are large; they're stripped before writing to
    keep documents under the 16MB BSON limit. The image path saved to disk
    (if any) is preserved via `image.saved_path`.
    """
    db = _get_mongo()
    if db is None:
        return False
    try:
        slimmed = _slim_result_for_mongo(result)
        now = _now_iso()
        # Build the update doc; on insert, also stamp `created_at`.
        update_set: Dict[str, Any] = {
            "module": module,
            "age": payload.get("age"),
            "input_text": payload.get("text"),
            "params": {k: v for k, v in payload.items() if k not in ("text",)},
            "result": slimmed,
            "status": status,
            "error": error,
            "updated_at": now,
        }
        # Phase-transition timestamps. Only set fields that have a value;
        # we never overwrite an existing transformed_at with None.
        for field in ("transformed_at", "validated_at", "reviewed_at", "error_at"):
            if timestamps and timestamps.get(field):
                update_set[field] = timestamps[field]
        db["validation_runs"].update_one(
            {"job_id": job_id},
            {
                "$set": update_set,
                "$setOnInsert": {"job_id": job_id, "created_at": now},
            },
            upsert=True,
        )
        return True
    except Exception as e:
        print(f"[storage] save_validation_run failed: {e}")
        return False


_AUDIT_FIELDS = ("_prompt", "_raw_response", "_pass_prompts", "_pass_responses")


def _slim_result_for_mongo(result: Dict[str, Any]) -> Dict[str, Any]:
    """Strip base64 data URLs from M4 scenes so docs stay under 16MB, and drop
    the per-dimension audit blobs (`_prompt`, `_raw_response`, ...) — those are
    already persisted per-flag in ElasticSearch, so duplicating them in Mongo
    only bloats the document."""
    if not isinstance(result, dict):
        return result
    out = result

    # Strip audit metadata from validation.dimensions[name].json
    validation = out.get("validation")
    if isinstance(validation, dict):
        dims = validation.get("dimensions")
        if isinstance(dims, dict):
            cleaned_dims: Dict[str, Any] = {}
            mutated = False
            for name, dim in dims.items():
                if isinstance(dim, dict) and isinstance(dim.get("json"), dict):
                    dim_json = dim["json"]
                    if any(k in dim_json for k in _AUDIT_FIELDS):
                        cleaned_json = {k: v for k, v in dim_json.items() if k not in _AUDIT_FIELDS}
                        cleaned_dims[name] = {**dim, "json": cleaned_json}
                        mutated = True
                        continue
                cleaned_dims[name] = dim
            if mutated:
                out = {**out, "validation": {**validation, "dimensions": cleaned_dims}}

    scenes = out.get("scenes")
    if not isinstance(scenes, list):
        return out
    slimmed_scenes = []
    for scene in scenes:
        if not isinstance(scene, dict):
            slimmed_scenes.append(scene)
            continue
        img = scene.get("image")
        if isinstance(img, dict) and isinstance(img.get("url"), str) and img["url"].startswith("data:"):
            img = dict(img)
            img["url_stripped"] = True
            img.pop("url", None)
            scene = {**scene, "image": img}
        slimmed_scenes.append(scene)
    return {**out, "scenes": slimmed_scenes}


def log_flag_metadata(job_id: str, module: str, age: Optional[int],
                      flags: List[Dict[str, Any]]) -> int:
    """Index one ES document per flag. Returns count written.

    Expected flag shape (from aggregation): dimension, severity, flag_labels,
    span_start, span_end, flagged_text, description, suggestion, confidence,
    policy_ids.
    """
    es = _get_es()
    if es is None or not flags:
        return 0
    try:
        from elasticsearch.helpers import bulk
        now = _now_iso()
        actions = []
        for f in flags:
            flag_id = _flag_id(job_id, f)
            actions.append({
                "_op_type": "index",
                "_index": ES_INDEX_FLAGS,
                "_id": flag_id,
                "_source": {
                    "job_id": job_id,
                    "module": module,
                    "age": age,
                    "flag_id": flag_id,
                    "dimension": f.get("dimension"),
                    "flag_type": (f.get("flag_labels") or [None])[0],
                    "severity": f.get("severity"),
                    "confidence_estimate": _safe_float(f.get("confidence")),
                    "span_start": f.get("span_start"),
                    "span_end": f.get("span_end"),
                    "flagged_text": f.get("flagged_text"),
                    "description": f.get("description"),
                    "suggested_revision": f.get("suggestion"),
                    "prompt": f.get("prompt"),
                    "LLM_response": f.get("LLM_response"),
                    "policy_ids": f.get("policy_ids") or [],
                    "bias_categories": f.get("bias_categories") or [],
                    "educator_action": None,
                    "created_at": now,
                    "updated_at": now,
                },
            })
        success, _ = bulk(es, actions, stats_only=True, raise_on_error=False)
        return int(success)
    except Exception as e:
        print(f"[storage] log_flag_metadata failed: {e}")
        return 0


def _flag_id(job_id: str, flag: Dict[str, Any]) -> str:
    return f"{job_id}::{flag.get('dimension','unknown')}::{flag.get('span_start',0)}-{flag.get('span_end',0)}"


def _safe_float(v: Any) -> Optional[float]:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def record_educator_action(job_id: str, flag_id: str, action: str,
                           applied_text: Optional[str] = None,
                           rationale: Optional[str] = None) -> bool:
    """Append educator decision to the ES flag doc AND write to Mongo for audit.

    `action` is one of: apply | skip | custom | keep_original | complete.
    """
    es = _get_es()
    wrote_es = False
    if es is not None:
        try:
            es.update(
                index=ES_INDEX_FLAGS,
                id=flag_id,
                body={
                    "doc": {
                        "educator_action": action,
                        "educator_applied_text": applied_text,
                        "educator_rationale": rationale,
                        "updated_at": _now_iso(),
                    },
                    "doc_as_upsert": True,
                },
            )
            wrote_es = True
        except Exception as e:
            print(f"[storage] record_educator_action (ES) failed: {e}")

    db = _get_mongo()
    if db is not None:
        try:
            db["educator_actions"].insert_one({
                "job_id": job_id,
                "flag_id": flag_id,
                "action": action,
                "applied_text": applied_text,
                "rationale": rationale,
                "created_at": _now_iso(),
            })
        except Exception as e:
            print(f"[storage] record_educator_action (Mongo) failed: {e}")

    return wrote_es


def list_validation_runs(limit: int = 50, module: Optional[str] = None) -> List[Dict[str, Any]]:
    db = _get_mongo()
    if db is None:
        return []
    try:
        q: Dict[str, Any] = {}
        if module:
            q["module"] = module
        cur = db["validation_runs"].find(
            q,
            {"result": 0},  # omit heavy fields from the listing
        ).sort("created_at", -1).limit(limit)
        return [_mongo_doc_to_dict(d) for d in cur]
    except Exception as e:
        print(f"[storage] list_validation_runs failed: {e}")
        return []


def get_validation_run(job_id: str) -> Optional[Dict[str, Any]]:
    db = _get_mongo()
    if db is None:
        return None
    try:
        doc = db["validation_runs"].find_one({"job_id": job_id})
        return _mongo_doc_to_dict(doc) if doc else None
    except Exception as e:
        print(f"[storage] get_validation_run failed: {e}")
        return None


def delete_validation_run(job_id: str) -> bool:
    """Hard-delete a run + its educator actions. Returns True if anything was removed."""
    db = _get_mongo()
    if db is None:
        return False
    removed = False
    try:
        r1 = db["validation_runs"].delete_one({"job_id": job_id})
        r2 = db["educator_actions"].delete_many({"job_id": job_id})
        removed = (r1.deleted_count or 0) + (r2.deleted_count or 0) > 0
    except Exception as e:
        print(f"[storage] delete_validation_run failed: {e}")
    return removed


def aggregate_action_counts(job_ids: List[str]) -> Dict[str, int]:
    """Return {job_id: distinct_actioned_flag_count} for the given jobs.

    A flag is "actioned" if it has at least one educator_actions row whose
    action != 'complete' (the session-level audit row). Counts distinct
    flag_ids so multi-dimension batch updates aren't double-counted.

    Returns an empty dict if Mongo is unreachable.
    """
    if not job_ids:
        return {}
    db = _get_mongo()
    if db is None:
        return {}
    try:
        pipeline = [
            {"$match": {
                "job_id": {"$in": list(job_ids)},
                "action": {"$ne": "complete"},
            }},
            {"$group": {
                "_id": {"job_id": "$job_id", "flag_id": "$flag_id"},
            }},
            {"$group": {
                "_id": "$_id.job_id",
                "count": {"$sum": 1},
            }},
        ]
        out: Dict[str, int] = {}
        for row in db["educator_actions"].aggregate(pipeline):
            out[row["_id"]] = int(row.get("count", 0))
        return out
    except Exception as e:
        print(f"[storage] aggregate_action_counts failed: {e}")
        return {}


def list_educator_actions(job_id: str) -> List[Dict[str, Any]]:
    """Return every recorded educator decision for a job, oldest first.

    Used by the report endpoint to overlay user actions on top of the EPVL
    flags for that run.
    """
    db = _get_mongo()
    if db is None:
        return []
    try:
        cur = db["educator_actions"].find(
            {"job_id": job_id}
        ).sort("created_at", 1)
        return [_mongo_doc_to_dict(d) for d in cur]
    except Exception as e:
        print(f"[storage] list_educator_actions failed: {e}")
        return []


def _mongo_doc_to_dict(doc: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if doc is None:
        return None
    doc = dict(doc)
    if "_id" in doc:
        doc["_id"] = str(doc["_id"])
    # Backward-compat: pre-rename docs used `status='validated'`. Normalize
    # so callers only ever see the current vocabulary.
    if doc.get("status") == "validated":
        doc["status"] = "awaiting_review"
    return doc


def cache_session_report(job_id: str, report: Dict[str, Any]) -> bool:
    """Persist a rendered report payload under validation_runs.report.

    Called after the educator marks the session reviewed — the per-flag join
    + summary is immutable from then on, so subsequent /report calls can
    return it from cache without recomputing.
    """
    db = _get_mongo()
    if db is None:
        return False
    try:
        result = db["validation_runs"].update_one(
            {"job_id": job_id},
            {"$set": {"report": report, "report_cached_at": _now_iso()}},
            upsert=False,
        )
        return (result.matched_count or 0) > 0
    except Exception as e:
        print(f"[storage] cache_session_report failed: {e}")
        return False


def get_cached_report(job_id: str) -> Optional[Dict[str, Any]]:
    """Return the cached rendered report dict, or None if not cached."""
    db = _get_mongo()
    if db is None:
        return None
    try:
        doc = db["validation_runs"].find_one(
            {"job_id": job_id, "report": {"$exists": True}},
            {"report": 1, "_id": 0},
        )
        if doc and doc.get("report"):
            return doc["report"]
        return None
    except Exception as e:
        print(f"[storage] get_cached_report failed: {e}")
        return None


def mark_session_reviewed(job_id: str, final_text: Optional[str] = None,
                          original_text: Optional[str] = None,
                          active_review_ms: Optional[int] = None) -> bool:
    """Flip a Mongo run from `awaiting_review` (or legacy `validated`) to
    `reviewed`. Returns True on write.

    `final_text` is the educator-edited transformed text persisted alongside
    the run so the report can show the post-review content (paper §2.1
    "validated, developmentally appropriate responses"). `original_text` is
    only set when the in-memory run shape doesn't already carry it (defensive
    backfill so old sessions don't lose source-text context).
    `active_review_ms` is the cumulative time the educator actually spent
    with the validation panel open (not wall-clock between validation
    completion and Complete) — surfaced as the "Reviewed" duration in the
    report timeline."""
    db = _get_mongo()
    if db is None:
        return False
    try:
        update = {"status": "reviewed", "reviewed_at": _now_iso(),
                   "updated_at": _now_iso()}
        if isinstance(final_text, str):
            update["educator_final_text"] = final_text
        if isinstance(original_text, str):
            update["original_text"] = original_text
        if isinstance(active_review_ms, (int, float)) and active_review_ms >= 0:
            update["educator_active_review_ms"] = int(active_review_ms)
        result = db["validation_runs"].update_one(
            {"job_id": job_id},
            {"$set": update},
        )
        return (result.matched_count or 0) > 0
    except Exception as e:
        print(f"[storage] mark_session_reviewed failed: {e}")
        return False


def health() -> Dict[str, bool]:
    return {
        "mongo": _get_mongo() is not None,
        "elasticsearch": _get_es() is not None,
        "redis": _get_redis() is not None,
    }
