// Form-draft persistence — keeps unsubmitted input state alive across refreshes.
//
// Completed sessions are no longer mirrored to localStorage; the gateway
// persists every session to Mongo on transformation_done + validation_done,
// and the SessionListView pulls from /api/sessions. Active-job tracking
// lives in useJobsRegistry under epvl:active-jobs.

const DRAFT_KEY = 'epvl:form-draft';

export function saveFormDraft(draft) {
  if (!draft || typeof draft !== 'object') return;
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
  } catch {
    // Draft is small; a quota error here is unusual. Silently drop.
  }
}

export function loadFormDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    return parsed;
  } catch {
    try { localStorage.removeItem(DRAFT_KEY); } catch { /* ignore */ }
    return null;
  }
}

export function clearFormDraft() {
  try { localStorage.removeItem(DRAFT_KEY); } catch { /* ignore */ }
}
