// Multi-job registry for the new two-phase EPVL lifecycle.
//
// Replaces the single-job `useValidationJob` hook. Owns up to N (server cap
// is 3, but the client allows queueing) concurrent jobs, each with its own
// SSE EventSource. Persists active job ids in localStorage so a refresh
// re-attaches all in-flight jobs. Notifies subscribers on lifecycle
// transitions so the NotificationCenter can show toasts.
//
// Job lifecycle (mirrors backend):
//   queued → transforming → validating → validated
//                                     ↘ error (any phase may fail)
//
// Notification events emitted (subscribe via `addEventListener`):
//   { type: 'session-started',      jobId, moduleType, kind }
//   { type: 'transformation-done',  jobId, moduleType, kind }
//   { type: 'validation-done',      jobId, moduleType, kind }
//   { type: 'error',                jobId, moduleType, kind, error }

import { useCallback, useEffect, useRef, useState } from 'react';

const API = 'http://localhost:5000';
const ACTIVE_JOBS_KEY = 'epvl:active-jobs';

const KIND_BY_MODULE = {
  simplification: 'text-simplification',
  reinvention: 'lexical-reinvention',
  multilingual: 'multilingual-integration',
  visual: 'visual-re-narration',
  visualRegenerate: 'regenerate-visual-scene',
};

export const MODULE_LABELS = {
  simplification: 'Text Simplification',
  reinvention: 'Lexical Reinvention',
  multilingual: 'Multilingual Integration',
  visual: 'Visual Re-Narration',
  visualRegenerate: 'Visual Scene Regeneration',
};

export const STATUS_LABELS = {
  queued: 'Queued',
  transforming: 'Transforming',
  validating: 'Validating',
  awaiting_review: 'Awaiting review',
  reviewed: 'Reviewed',
  // Legacy: pre-rename docs may still surface a `validated` status; treat
  // it as awaiting_review for label purposes.
  validated: 'Awaiting review',
  cancelled: 'Cancelled',
  error: 'Error',
};

export const PHASE_LABELS = {
  queued: 'Queued',
  starting: 'Starting',
  simplifying: 'Simplifying text for target age',
  stripping: 'Removing adjectives',
  integrating: 'Integrating target language',
  generating_visual: 'Generating visual scene',
  regenerating_visual: 'Regenerating scene',
  detecting_language: 'Detecting language',
  segmenting: 'Segmenting text',
  validating: 'Validating across 4 dimensions',
  aggregating: 'Aggregating validation passes',
  analyzing_conflicts: 'Analyzing flag clusters',
  synthesis: 'Synthesizing cross-dimensional report',
  transformation_done: 'Transformation complete',
  validation_done: 'Validation complete',
  cancelling: 'Cancelling — waiting for current call to finish…',
  cancelled: 'Cancelled',
  error: 'Error',
};

// SSE-terminal statuses — the registry stops listening for further events
// after one of these arrives. `reviewed` is set by the educator's Complete
// click via an explicit POST; we never expect it from SSE.
const TERMINAL = new Set(['awaiting_review', 'validated', 'error', 'cancelled']);

// Toast dedupe — persists "we've already fired event X for job Y" across
// page reloads so SSE event replay on reconnect doesn't re-toast. Trimmed
// to the most recent N entries to keep localStorage tidy.
const FIRED_TOASTS_KEY = 'epvl:fired-toasts';
const FIRED_TOASTS_MAX = 200;

// Local set of job_ids the user has marked reviewed in this browser.
// Survives across reloads so a session whose backend doc is gone (Mongo
// down, in-memory TTL expired) still opens to its report.
const LOCAL_REVIEWED_KEY = 'epvl:reviewed-locally';
function readLocallyReviewed() {
  try {
    const raw = localStorage.getItem(LOCAL_REVIEWED_KEY);
    return new Set(raw ? JSON.parse(raw) : []);
  } catch { return new Set(); }
}

function readFiredToasts() {
  try {
    const raw = localStorage.getItem(FIRED_TOASTS_KEY);
    if (!raw) return new Set();
    const arr = JSON.parse(raw);
    return new Set(Array.isArray(arr) ? arr : []);
  } catch {
    return new Set();
  }
}

function writeFiredToasts(set) {
  try {
    let arr = Array.from(set);
    if (arr.length > FIRED_TOASTS_MAX) arr = arr.slice(-FIRED_TOASTS_MAX);
    localStorage.setItem(FIRED_TOASTS_KEY, JSON.stringify(arr));
  } catch { /* ignore quota errors */ }
}

function readPersistedJobs() {
  try {
    const raw = localStorage.getItem(ACTIVE_JOBS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writePersistedJobs(jobs) {
  try {
    // Persist only the metadata needed to reconnect — not full results.
    const minimal = jobs.map((j) => ({
      jobId: j.jobId,
      kind: j.kind,
      moduleType: j.moduleType,
      payload: j.payload,
      startedAt: j.startedAt,
    }));
    localStorage.setItem(ACTIVE_JOBS_KEY, JSON.stringify(minimal));
  } catch { /* ignore quota errors */ }
}

export function useJobsRegistry() {
  // jobs is a {[jobId]: jobState} object so React diffing works on add/remove.
  const [jobs, setJobs] = useState({});
  const esByJobId = useRef(new Map()); // jobId -> EventSource
  const listeners = useRef(new Set());
  const finishedRef = useRef(new Set()); // jobIds we've already fired final events for
  // (jobId::eventType) pairs we've already emitted, dedupes SSE replay
  // events on reconnect. Persisted in localStorage so a refresh preserves
  // the fired set.
  const firedToasts = useRef(readFiredToasts());

  const persistFired = useCallback(() => {
    writeFiredToasts(firedToasts.current);
  }, []);

  const emit = useCallback((event) => {
    const dedupeKey = `${event.jobId}::${event.type}`;
    if (firedToasts.current.has(dedupeKey)) return;
    firedToasts.current.add(dedupeKey);
    persistFired();
    for (const fn of listeners.current) {
      try { fn(event); } catch (e) { console.error('toast listener failed', e); }
    }
  }, [persistFired]);

  const addEventListener = useCallback((fn) => {
    listeners.current.add(fn);
    return () => listeners.current.delete(fn);
  }, []);

  // Persist non-terminal jobs to localStorage whenever the registry changes.
  useEffect(() => {
    const active = Object.values(jobs).filter((j) => !TERMINAL.has(j.status));
    writePersistedJobs(active);
  }, [jobs]);

  const updateJob = useCallback((jobId, patch) => {
    setJobs((prev) => {
      const cur = prev[jobId];
      if (!cur) return prev;
      return { ...prev, [jobId]: { ...cur, ...patch } };
    });
  }, []);

  const closeStream = useCallback((jobId) => {
    const es = esByJobId.current.get(jobId);
    if (es) {
      es.close();
      esByJobId.current.delete(jobId);
    }
  }, []);

  const subscribe = useCallback((jobId, meta) => {
    // Don't double-subscribe.
    if (esByJobId.current.has(jobId)) return;

    const es = new EventSource(`${API}/api/jobs/${jobId}/stream`);
    esByJobId.current.set(jobId, es);

    let lastStatus = null;

    es.onmessage = (ev) => {
      if (!ev.data) return;
      let data;
      try { data = JSON.parse(ev.data); } catch { return; }

      const status = data.status;
      const phase = data.phase;

      // Fold incoming event into our job state.
      setJobs((prev) => {
        const cur = prev[jobId] || { jobId, ...meta };
        const next = { ...cur };
        if (status) next.status = status;
        if (phase) next.phase = phase;
        if (data.progress !== undefined) next.progress = data.progress;
        if (data.error) next.error = data.error;
        // M3 all-stages emits a `stage_status` snapshot (per-stage state:
        // queued / transforming / validating / ready) with every event so
        // the panel can render one progress badge per stage. Persist it on
        // the job so the in-flight UI can read it without scanning events.
        if (data.stage_status && typeof data.stage_status === 'object') {
          next.stageStatus = data.stage_status;
        }
        if (data.result) {
          if (phase === 'transformation_done') {
            next.partialResult = data.result;
            next.transformationDoneAt = Date.now();
          }
          // M4 emits per-scene partials so the preview can render incremental
          // progress (each image appears as it's generated, then flips from
          // "validating" to "ready" as EPVL finishes). These events ride on
          // partialResult — they don't graduate the job out of `transforming`.
          if (phase === 'scene_started'
              || phase === 'scene_image_ready'
              || phase === 'scene_ready') {
            next.partialResult = data.result;
          }
          if (phase === 'validation_done'
              || status === 'awaiting_review'
              || status === 'validated') {
            next.result = data.result;
            next.validationDoneAt = Date.now();
          }
          if (status === 'error') {
            next.result = data.result;
          }
        }
        return { ...prev, [jobId]: next };
      });

      // Emit toast events on lifecycle transitions; emit() dedupes by
      // (jobId, type) across reconnect/replay.
      if (phase === 'transformation_done') {
        emit({ type: 'transformation-done', jobId, moduleType: meta.moduleType, kind: meta.kind });
      }

      const isTerminal = status && TERMINAL.has(status);
      if (isTerminal) {
        finishedRef.current.add(jobId);
        if (status === 'awaiting_review' || status === 'validated') {
          emit({ type: 'validation-done', jobId, moduleType: meta.moduleType, kind: meta.kind });
        } else if (status === 'cancelled') {
          emit({ type: 'cancelled', jobId, moduleType: meta.moduleType, kind: meta.kind });
        } else {
          emit({ type: 'error', jobId, moduleType: meta.moduleType, kind: meta.kind, error: data.error });
        }
        closeStream(jobId);
      }

      lastStatus = status || lastStatus;
    };

    es.onerror = () => {
      // EventSource auto-reconnects on transient errors. Once the server has
      // already closed the stream because the job is terminal, lastStatus
      // will be in TERMINAL and we've already closed above. Otherwise let
      // EventSource retry.
    };
  }, [closeStream, emit]);

  const startJob = useCallback(async (moduleType, payload) => {
    const kind = KIND_BY_MODULE[moduleType];
    if (!kind) throw new Error(`Unknown module: ${moduleType}`);

    const res = await fetch(`${API}/api/jobs/${kind}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.error || `Server returned ${res.status}`);
    }
    const { job_id: jobId } = await res.json();

    const meta = { kind, moduleType, payload, startedAt: Date.now() };
    setJobs((prev) => ({
      ...prev,
      [jobId]: {
        jobId,
        ...meta,
        status: 'queued',
        phase: 'created',
        progress: null,
        partialResult: null,
        result: null,
        error: null,
      },
    }));
    emit({ type: 'session-started', jobId, moduleType, kind });
    subscribe(jobId, meta);
    return jobId;
  }, [emit, subscribe]);

  // On mount: re-attach to any in-flight jobs from localStorage.
  useEffect(() => {
    const persisted = readPersistedJobs();
    if (!persisted.length) return;

    let cancelled = false;
    (async () => {
      for (const saved of persisted) {
        if (cancelled) return;
        if (!saved?.jobId) continue;
        try {
          const res = await fetch(`${API}/api/jobs/${saved.jobId}`);
          if (!res.ok) continue;
          const snap = await res.json();
          if (cancelled) return;

          const meta = {
            kind: saved.kind,
            moduleType: saved.moduleType,
            payload: saved.payload,
            startedAt: saved.startedAt,
          };

          setJobs((prev) => ({
            ...prev,
            [saved.jobId]: {
              jobId: saved.jobId,
              ...meta,
              status: snap.status,
              phase: snap.phase,
              progress: snap.progress,
              partialResult: snap.partial_result,
              result: snap.result,
              error: snap.error,
            },
          }));

          if (TERMINAL.has(snap.status)) {
            // Already finished while we were away — don't reopen the SSE,
            // but mark as finished so we don't re-emit events later.
            finishedRef.current.add(saved.jobId);
          } else {
            subscribe(saved.jobId, meta);
          }
        } catch {
          // Skip bad rows; localStorage may have a stale entry.
        }
      }
    })();

    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Cleanup all EventSources on unmount.
  useEffect(() => {
    return () => {
      for (const es of esByJobId.current.values()) es.close();
      esByJobId.current.clear();
    };
  }, []);

  // Forget a finished job from the in-memory registry (server still has it,
  // and Mongo persistence is independent).
  const dismissJob = useCallback((jobId) => {
    closeStream(jobId);
    setJobs((prev) => {
      const next = { ...prev };
      delete next[jobId];
      return next;
    });
  }, [closeStream]);

  // Cooperative cancel — POST /api/sessions/<id>/cancel. The server flips
  // the cancel flag and the runner bails at the next phase boundary. The
  // SSE stream eventually delivers status=cancelled which closes locally.
  // We optimistically flip the UI to show 'cancelling…' immediately so
  // the click feels responsive even while the in-flight LLM call wraps up.
  // Returns the server's outcome string (flagged | queued | terminal).
  const cancelJob = useCallback(async (jobId) => {
    updateJob(jobId, { phase: 'cancelling' });
    const res = await fetch(`${API}/api/sessions/${jobId}/cancel`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
    });
    if (!res.ok) {
      // Roll back the optimistic flip on failure.
      updateJob(jobId, { phase: undefined });
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || `HTTP ${res.status}`);
    }
    return await res.json();
  }, [updateJob]);

  // Mark a session as reviewed: POST /api/sessions/<id>/complete and
  // update the local registry entry. Returns the server response.
  //
  // Stamps a localStorage marker too so the "reviewed" bit survives even
  // when Mongo is unreachable and the in-memory job has aged out — without
  // it, reopening the session would land on the validation panel again.
  const markReviewed = useCallback(async (jobId, body = {}) => {
    // Optimistic local stamp + registry update so the UI flips immediately
    // regardless of network latency.
    try {
      const raw = localStorage.getItem(LOCAL_REVIEWED_KEY);
      const set = new Set(raw ? JSON.parse(raw) : []);
      set.add(jobId);
      const arr = Array.from(set);
      localStorage.setItem(LOCAL_REVIEWED_KEY, JSON.stringify(arr.slice(-200)));
    } catch { /* ignore */ }
    updateJob(jobId, { status: 'reviewed', phase: 'reviewed' });
    const meta = jobs[jobId] || {};
    emit({ type: 'session-reviewed', jobId, moduleType: meta.moduleType, kind: meta.kind });

    const res = await fetch(`${API}/api/sessions/${jobId}/complete`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || `HTTP ${res.status}`);
    }
    return await res.json();
  }, [emit, jobs, updateJob]);

  // Re-launch an errored job from its original payload. Looks up the
  // payload first via the live registry, then via /api/sessions/<id>.
  const retryJob = useCallback(async (jobId) => {
    let moduleType = jobs[jobId]?.moduleType;
    let payload = jobs[jobId]?.payload;
    if (!payload) {
      try {
        const res = await fetch(`${API}/api/sessions/${jobId}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        payload = { ...(data.params || {}), text: data.input_text || (data.params || {}).text };
        if (!moduleType) moduleType = moduleTypeFromModuleName(data.module || data.kind || '');
      } catch (e) {
        throw new Error(`Could not load original payload: ${e.message}`);
      }
    }
    if (!moduleType) throw new Error('Unknown moduleType for retry');
    return startJob(moduleType, payload);
  }, [jobs, startJob]);

  // Forget a session: server-side DELETE if available, then drop from
  // the in-memory registry.
  const deleteSession = useCallback(async (jobId) => {
    try {
      await fetch(`${API}/api/sessions/${jobId}`, { method: 'DELETE' });
    } catch { /* server may be down — still drop locally */ }
    closeStream(jobId);
    setJobs((prev) => {
      const next = { ...prev };
      delete next[jobId];
      return next;
    });
  }, [closeStream]);

  // Refresh a single job by hitting GET /api/jobs/<id>.
  const refreshJob = useCallback(async (jobId) => {
    try {
      const res = await fetch(`${API}/api/jobs/${jobId}`);
      if (!res.ok) return null;
      const snap = await res.json();
      updateJob(jobId, {
        status: snap.status,
        phase: snap.phase,
        progress: snap.progress,
        partialResult: snap.partial_result,
        result: snap.result,
        error: snap.error,
      });
      return snap;
    } catch {
      return null;
    }
  }, [updateJob]);

  const isLocallyReviewed = useCallback(
    (jobId) => readLocallyReviewed().has(jobId),
    [],
  );

  return {
    jobs,
    startJob,
    addEventListener,
    dismissJob,
    refreshJob,
    retryJob,
    deleteSession,
    markReviewed,
    isLocallyReviewed,
    cancelJob,
  };
}

// Helper: map persisted Mongo module name back to a UI moduleType.
function moduleTypeFromModuleName(name) {
  const m = (name || '').toLowerCase();
  if (m.includes('simplification') || m === 'text-simplification') return 'simplification';
  if (m.includes('reinvention')    || m === 'lexical-reinvention') return 'reinvention';
  if (m.includes('multilingual')   || m === 'multilingual-integration') return 'multilingual';
  if (m.includes('visual')         || m === 'visual-re-narration') return 'visual';
  if (m === 'regenerate-visual-scene') return 'visualRegenerate';
  return null;
}
