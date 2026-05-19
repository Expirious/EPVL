// POST /api/educator-action — append the educator's decision to each ES
// flag doc covered by a UI flag. Multi-dimension flags spawn one update per
// dimension via the backend's batch form (job_id + dimensions[] + span).
//
// Fails silently — UI flow never blocks on logging.

const API = 'http://localhost:5000';

/**
 * @param {object} opts
 * @param {string} opts.jobId
 * @param {string[]} opts.dimensions  — dimension names present on the UI flag
 * @param {number} opts.spanStart
 * @param {number} opts.spanEnd
 * @param {'apply'|'skip'|'custom'|'keep_original'|'complete'} opts.action
 * @param {string} [opts.appliedText]
 * @param {string} [opts.rationale]
 */
export function logEducatorAction({ jobId, dimensions, spanStart, spanEnd, action, appliedText, rationale }) {
  if (!jobId || !Array.isArray(dimensions) || dimensions.length === 0) return;
  if (spanStart == null || spanEnd == null) return;
  try {
    fetch(`${API}/api/educator-action`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        job_id: jobId,
        dimensions,
        span_start: spanStart,
        span_end: spanEnd,
        action,
        applied_text: appliedText,
        rationale,
      }),
      keepalive: true,
    }).catch(() => {});
  } catch {
    // intentionally silent — logging must never break the UI
  }
}
