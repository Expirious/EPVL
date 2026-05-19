// Session detail — three faces, one component:
//   1. In-flight (queued / transforming / validating): inline live stepper
//      driven by the registry's per-job state.
//   2. Validated: opens the existing ValidationPanel inline (full-screen)
//      with the persisted result.
//   3. Errored: shows the error and a back link.
//
// The user can also jump straight to the Report from validated (or
// validating, once the partial result is in).

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ValidationPanel from './ValidationPanels/ValidationPanel';
import ReportView from './ReportView';
import { PHASE_LABELS, STATUS_LABELS, MODULE_LABELS } from '../hooks/useJobsRegistry';
import './SessionDetailView.css';

const API = 'http://localhost:5000';

const STEP_ORDER = [
  { key: 'queued',              label: 'Queued' },
  { key: 'transforming',        label: 'Transforming' },
  { key: 'transformation_done', label: 'Transformation ready' },
  { key: 'validating',          label: 'Validating' },
  { key: 'awaiting_review',     label: 'Awaiting review' },
  { key: 'reviewed',            label: 'Reviewed' },
];

// Active-review timer. Tracks only the time the validation panel is
// actually mounted AND the tab is visible — so the duration in the report
// reflects the educator's actual review effort, not wall-clock between
// validation completion and clicking Complete (which would inflate every
// time the user steps away). Accumulated ms are persisted to localStorage
// per jobId so closing and re-opening the panel resumes the tally.
function useActivePanelTimer(jobId, isActive) {
  const localKey = jobId ? `epvl:panel:${jobId}:review_ms` : null;
  const accumulatedRef = useRef(0);
  const startTimeRef = useRef(null);

  useEffect(() => {
    if (!localKey) return;
    try {
      const stored = parseInt(localStorage.getItem(localKey) || '0', 10);
      accumulatedRef.current = Number.isFinite(stored) && stored >= 0 ? stored : 0;
    } catch {
      accumulatedRef.current = 0;
    }
    startTimeRef.current = null;
  }, [localKey]);

  const flush = useCallback(() => {
    if (startTimeRef.current != null) {
      const elapsed = Date.now() - startTimeRef.current;
      accumulatedRef.current += Math.max(0, elapsed);
      startTimeRef.current = null;
    }
    if (localKey) {
      try { localStorage.setItem(localKey, String(accumulatedRef.current)); } catch {}
    }
  }, [localKey]);

  useEffect(() => {
    if (!isActive || !localKey) {
      flush();
      return undefined;
    }
    if (document.visibilityState !== 'hidden') {
      startTimeRef.current = Date.now();
    }
    const onVis = () => {
      if (document.visibilityState === 'hidden') flush();
      else if (startTimeRef.current == null) startTimeRef.current = Date.now();
    };
    document.addEventListener('visibilitychange', onVis);
    window.addEventListener('beforeunload', flush);
    return () => {
      document.removeEventListener('visibilitychange', onVis);
      window.removeEventListener('beforeunload', flush);
      flush();
    };
  }, [isActive, localKey, flush]);

  const getTotal = useCallback(() => {
    const live = startTimeRef.current != null
      ? Math.max(0, Date.now() - startTimeRef.current)
      : 0;
    return accumulatedRef.current + live;
  }, []);

  return getTotal;
}

function moduleTypeFromKindOrModule(s) {
  const m = (s?.module || '').toLowerCase();
  if (m.includes('simplification')) return 'simplification';
  if (m.includes('reinvention')) return 'reinvention';
  if (m.includes('multilingual')) return 'multilingual';
  if (m.includes('visual')) return 'visual';
  const k = (s?.kind || '').toLowerCase();
  if (k === 'text-simplification') return 'simplification';
  if (k === 'lexical-reinvention') return 'reinvention';
  if (k === 'multilingual-integration') return 'multilingual';
  if (k === 'visual-re-narration') return 'visual';
  return null;
}

function buildValidationData(result, moduleType, originalText) {
  let transformedText = '';
  let validationResults = {};

  if (moduleType === 'simplification') {
    transformedText = result.simplification?.simplified_text || result.simplified_text || '';
    validationResults = result.validation || {};
  } else if (moduleType === 'reinvention') {
    transformedText = result.stripped_text || result.strip_result?.stripped_text || '';
    validationResults = result.validation || {};
  } else if (moduleType === 'multilingual') {
    if (result.generate_all_stages) {
      transformedText = '';
      validationResults = {};
    } else {
      transformedText = result.integration?.integrated_text || result.integrated_text || '';
      validationResults = result.validation || {};
    }
  } else if (moduleType === 'visual') {
    transformedText = result.scenes
      ?.map((s, i) => `Scene ${i + 1}: ${s.narrative_moment || 'Untitled'}`)
      .join('\n\n') || '';
    validationResults = {};
  }

  return { originalText, transformedText, validationResults, moduleType, fullResult: result };
}

function StepIndicator({ status, phase }) {
  // Compute which step is active and which are complete.
  const activeIdx = useMemo(() => {
    if (status === 'queued') return 0;
    if (status === 'transforming') return 1;
    if (phase === 'transformation_done') return 2;
    if (status === 'validating') return 3;
    if (status === 'awaiting_review' || status === 'validated') return 4;
    if (status === 'reviewed') return 5;
    return 0;
  }, [status, phase]);

  return (
    <ol className="session-stepper">
      {STEP_ORDER.map((step, idx) => {
        const state =
          idx < activeIdx ? 'done' :
          idx === activeIdx ? 'active' :
          'pending';
        return (
          <li key={step.key} className={`session-step state-${state}`}>
            <span className="session-step-dot" />
            <span className="session-step-label">{step.label}</span>
          </li>
        );
      })}
    </ol>
  );
}

export default function SessionDetailView({
  jobId,
  registry,
  reportsCache,
  theme,
  onClose,
  onBackToList,
}) {
  // Hydrate from the registry first (fastest), then fall back to a server fetch.
  const liveJob = registry?.jobs?.[jobId];
  const [serverSnap, setServerSnap] = useState(null);
  // Initial view is decided by the live status if we have it; otherwise we
  // default to 'panel' and let the post-fetch effect promote to 'report'
  // for already-reviewed sessions.
  const [view, setView] = useState(() => {
    if (liveJob?.status === 'reviewed') return 'report';
    if (registry?.isLocallyReviewed?.(jobId)) return 'report';
    return 'panel';
  });
  // Once the user explicitly picks a view (e.g. ReportView's "Back" button)
  // we stop auto-promoting based on status — otherwise the auto-flip would
  // immediately undo their choice on the next render.
  const userPickedViewRef = useRef(false);
  const setViewExplicit = useCallback((v) => {
    userPickedViewRef.current = true;
    setView(v);
  }, []);
  const [loading, setLoading] = useState(!liveJob);
  const [error, setError] = useState(null);

  // Track active panel time — runs only while view === 'panel' AND the
  // tab is visible. Used as the "Reviewed" duration on the report.
  const getActiveReviewMs = useActivePanelTimer(jobId, view === 'panel');

  // Educator clicked Complete inside the validation panel. Persist a
  // session-level "complete" audit log, flip Mongo status to `reviewed`,
  // and route into the ReportView.
  //
  // Hard rule: route to the report no matter what. The educator's intent
  // is clear; backend persistence (Mongo) is fail-soft and shouldn't gate
  // the UI flow.
  const handlePanelComplete = (editData) => {
    console.log('[session] Complete clicked, routing to report', { jobId, editData });
    // Drop any stale awaiting_review report from the client cache so the
    // ReportView refetches the freshly-cached reviewed version.
    reportsCache?.invalidate?.(jobId);
    // Switch view synchronously so the user gets immediate feedback even
    // if the network call hangs or throws.
    setViewExplicit('report');

    // Fire-and-forget the backend flip. Errors are logged, never blocking.
    if (registry?.markReviewed) {
      const summary = editData?.reportData?.actions || null;
      // Paper §2.1: ship the educator-edited final text + original so the
      // report can surface the "validated, developmentally appropriate
      // response" the educator approved, not just the AI's pre-review output.
      // Visual modules have no editable text, so finalText is omitted there.
      const finalText = editData?.reportData?.finalText;
      const originalText = editData?.reportData?.originalText;
      const body = { summary };
      if (typeof finalText === 'string') body.final_text = finalText;
      if (typeof originalText === 'string') body.original_text = originalText;
      // Active review time = only the ms the panel was actually open and
      // visible (not wall-clock from validated_at). Snapshotted BEFORE the
      // view flips to 'report' so the live live-elapsed segment is included.
      body.active_review_ms = getActiveReviewMs();
      Promise.resolve(registry.markReviewed(jobId, body))
        .catch((e) => console.warn('[session] markReviewed failed:', e));
    }
  };

  useEffect(() => {
    if (liveJob && (liveJob.result || liveJob.partialResult)) return;
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch(`${API}/api/sessions/${jobId}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (!cancelled) setServerSnap(data);
      } catch (e) {
        if (!cancelled) setError(e.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [jobId, liveJob]);

  // Effective state — live registry wins, server snapshot fills the gaps.
  const effective = useMemo(() => {
    if (liveJob) {
      return {
        jobId,
        status: liveJob.status,
        phase: liveJob.phase,
        kind: liveJob.kind,
        moduleType: liveJob.moduleType,
        module: liveJob.kind,
        result: liveJob.result,
        partialResult: liveJob.partialResult,
        error: liveJob.error,
        payload: liveJob.payload,
      };
    }
    if (serverSnap) {
      return {
        jobId,
        status: serverSnap.status,
        phase: serverSnap.phase,
        kind: serverSnap.kind || serverSnap.module,
        module: serverSnap.module,
        moduleType: moduleTypeFromKindOrModule(serverSnap),
        result: serverSnap.result,
        partialResult: serverSnap.partial_result,
        error: serverSnap.error,
        payload: serverSnap.params || {},
      };
    }
    return null;
  }, [liveJob, serverSnap, jobId]);

  // Auto-promote to report when the session resolves to reviewed and the
  // user hasn't explicitly picked a view yet. Covers reopening an already-
  // reviewed session — its status only arrives via the server snapshot.
  // Also covers the local-only fallback: Mongo down + in-memory job aged
  // out, so the only "reviewed" signal is the localStorage stamp.
  useEffect(() => {
    if (userPickedViewRef.current) return;
    const remoteReviewed = effective?.status === 'reviewed';
    const locallyReviewed = !!registry?.isLocallyReviewed?.(jobId);
    if ((remoteReviewed || locallyReviewed) && view !== 'report') {
      setView('report');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [effective?.status, jobId]);

  if (loading && !effective) {
    return (
      <div className={`session-detail-overlay ${theme}`}>
        <div className="session-detail-header">
          <button type="button" className="session-detail-back" onClick={onBackToList}>
            ← Back to sessions
          </button>
        </div>
        <div className="session-detail-loading">Loading session…</div>
      </div>
    );
  }

  if (error && !effective) {
    return (
      <div className={`session-detail-overlay ${theme}`}>
        <div className="session-detail-header">
          <button type="button" className="session-detail-back" onClick={onBackToList}>
            ← Back to sessions
          </button>
        </div>
        <div className="session-detail-error">{error}</div>
      </div>
    );
  }

  const status = effective?.status;
  const phase = effective?.phase;
  const isInFlight = status === 'queued' || status === 'transforming' || status === 'validating';
  const moduleType = effective?.moduleType;
  const moduleLabel = MODULE_LABELS[moduleType] || effective?.module || 'Session';

  // The ValidationPanel persists allFlags + editedText on first mount and
  // ignores later prop updates (CLAUDE.md invariant #6). Mounting it with
  // the partial transformation result (validation: {}) would freeze it in
  // the no-flags state forever, so we only feed it the FULL result. The
  // partial result, when available during validating, drives a read-only
  // preview instead.
  const fullResult = effective?.result;
  const partialResult = effective?.partialResult;
  // Different modules carry validation in different shapes.
  //   M1/M2/M3 single-stage → top-level `validation` populated
  //   M4 → per-scene `scenes[*].validation`
  //   M3 all-stages → per-stage `stage_N.validation`
  const hasFullValidation = (() => {
    if (!fullResult) return false;
    if (fullResult.validation && Object.keys(fullResult.validation).length > 0) return true;
    if (Array.isArray(fullResult.scenes) && fullResult.scenes.some(
      (s) => s && s.validation && Object.keys(s.validation).length > 0
    )) return true;
    if (fullResult.generate_all_stages && (
      fullResult.stage_1?.validation || fullResult.stage_2?.validation || fullResult.stage_3?.validation
    )) return true;
    return false;
  })();
  const displayPartial = !hasFullValidation && partialResult;
  const previewText = (displayPartial && moduleType)
    ? buildValidationData(displayPartial, moduleType, '').transformedText
    : '';
  const originalText = effective?.payload?.text
    || fullResult?.original_text
    || partialResult?.original_text
    || '';

  if (view === 'report') {
    return (
      <ReportView
        jobId={jobId}
        reportsCache={reportsCache}
        theme={theme}
        onBackToList={onBackToList}
      />
    );
  }

  return (
    <div className={`session-detail-overlay ${theme}`}>
      <div className="session-detail-header">
        <button type="button" className="session-detail-back" onClick={onBackToList}>
          ← Back to sessions
        </button>
        <div className="session-detail-title">
          <span className="session-detail-module">{moduleLabel}</span>
          <span className={`session-detail-status status-${status}`}>
            {STATUS_LABELS[status] || status}
          </span>
        </div>
        <div className="session-detail-actions">
          {isInFlight && registry?.cancelJob && (
            <button
              type="button"
              className="session-detail-cancel-btn"
              disabled={phase === 'cancelling'}
              onClick={async () => {
                if (phase === 'cancelling') return;
                if (!confirm('Cancel this session? Any in-flight LLM call will still finish — the job stops at the next phase boundary, usually within seconds.')) return;
                try { await registry.cancelJob(jobId); }
                catch (err) { alert(`Cancel failed: ${err.message}`); }
              }}
            >
              {phase === 'cancelling' ? 'Cancelling…' : 'Cancel'}
            </button>
          )}
          {hasFullValidation && (
            <button type="button" className="session-detail-report-btn"
                    onClick={() => setView('report')}>
              View report
            </button>
          )}
          <button type="button" className="session-detail-close" onClick={onClose}>
            ×
          </button>
        </div>
      </div>

      {isInFlight && (
        <div className="session-detail-progress-card">
          <StepIndicator status={status} phase={phase} />
          <div className="session-detail-phase-line">
            <span className="session-detail-spinner" />
            <span className="session-detail-phase-label">
              {PHASE_LABELS[phase] || phase || 'Working…'}
            </span>
          </div>
          {/* M3 all-stages emits a per-stage status map. When present, render
              one badge per stage so the user sees concurrent progress
              instead of a single opaque "integrating" spinner that used to
              freeze for the entire pipeline duration. */}
          {liveJob?.stageStatus && (
            <div className="session-detail-stage-grid">
              {[1, 2, 3].map((stage) => {
                const st = liveJob.stageStatus[stage] || liveJob.stageStatus[String(stage)] || 'queued';
                const labels = {
                  queued: 'Queued',
                  transforming: 'Integrating',
                  validating: 'Validating',
                  ready: 'Ready',
                };
                return (
                  <div key={stage} className={`session-detail-stage-card status-${st}`}>
                    <div className="session-detail-stage-title">Stage {stage}</div>
                    <div className="session-detail-stage-state">
                      {st !== 'ready' && st !== 'queued' && (
                        <span className="session-detail-spinner small" />
                      )}
                      {st === 'ready' && <span className="session-detail-stage-check">✓</span>}
                      <span>{labels[st] || st}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          {effective?.partialResult && (
            <div className="session-detail-partial-hint">
              Transformation ready — validation still running.
            </div>
          )}
        </div>
      )}

      {status === 'error' && (
        <div className="session-detail-error-card">
          <h3>Session failed</h3>
          <p>{effective.error || 'Unknown error'}</p>
          {registry?.retryJob && (
            <button
              type="button"
              className="session-detail-retry-btn"
              onClick={async () => {
                try {
                  const newId = await registry.retryJob(jobId);
                  if (newId) onBackToList?.();
                } catch (err) {
                  alert(`Retry failed: ${err.message}`);
                }
              }}
            >
              Retry with same input
            </button>
          )}
        </div>
      )}

      {displayPartial && previewText && moduleType !== 'visual' && (
        <div className="session-detail-preview">
          <div className="session-detail-preview-header">
            <span className="session-detail-preview-label">Transformation preview</span>
            <span className="session-detail-preview-hint">
              Read-only — flags will appear once EPVL validation finishes.
            </span>
          </div>
          <pre className="session-detail-preview-text">{previewText}</pre>
        </div>
      )}

      {/* M4 in-flight preview — renders scene cards with image thumbnails
          as each one comes off the pipeline. Status badges flip
          "generating image" → "validating" → "ready" so the educator
          sees the visual output well before the whole job lands in
          awaiting_review. */}
      {displayPartial && moduleType === 'visual' && Array.isArray(partialResult?.scenes) && partialResult.scenes.length > 0 && (
        <div className="session-detail-preview">
          <div className="session-detail-preview-header">
            <span className="session-detail-preview-label">Visual preview</span>
            <span className="session-detail-preview-hint">
              {partialResult.scenes.filter((s) => s?.status === 'ready').length} of {partialResult.scenes.length} ready · validation still running
            </span>
          </div>
          <div className="session-detail-scene-preview-grid">
            {partialResult.scenes.map((scene, i) => {
              const url = scene?.image?.url;
              const status = scene?.status || 'generating_image';
              const labels = {
                generating_image: 'Generating image…',
                validating: 'Validating image',
                ready: 'Ready',
                validation_failed: 'Validation failed',
                failed: 'Generation failed',
              };
              return (
                <div key={scene?.scene_number ?? i} className={`session-detail-scene-preview status-${status}`}>
                  <div className="session-detail-scene-preview-thumb">
                    {url
                      ? <img src={url} alt={scene?.narrative_moment || `Scene ${i + 1}`} loading="lazy" />
                      : <div className="session-detail-scene-preview-placeholder">
                          <span className="session-detail-spinner small" />
                        </div>}
                  </div>
                  <div className="session-detail-scene-preview-body">
                    <div className="session-detail-scene-preview-num">Scene {scene?.scene_number ?? i + 1}</div>
                    {scene?.narrative_moment && (
                      <div className="session-detail-scene-preview-moment">{scene.narrative_moment}</div>
                    )}
                    <div className="session-detail-scene-preview-status">
                      {status !== 'ready' && status !== 'failed' && status !== 'validation_failed' && (
                        <span className="session-detail-spinner small" />
                      )}
                      {status === 'ready' && <span className="session-detail-stage-check">✓</span>}
                      <span>{labels[status] || status}</span>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {hasFullValidation && moduleType && (
        <div className="session-detail-panel-frame">
          <ValidationPanel
            key={jobId}
            originalText={originalText}
            transformedText={buildValidationData(fullResult, moduleType, originalText).transformedText}
            validationResults={buildValidationData(fullResult, moduleType, originalText).validationResults}
            fullResult={fullResult}
            moduleType={moduleType}
            jobId={jobId}
            theme={theme}
            onClose={onClose}
            onSaveChanges={handlePanelComplete}
          />
        </div>
      )}
    </div>
  );
}
