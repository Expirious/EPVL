// Session list — every transformation/validation the user has launched.
//
// Reads from the App-level useSessionsCache (eagerly fetched on app mount
// and kept warm via background polling), then overlays live state from the
// local jobs registry so status updates stream live. Click a row → open
// SessionDetailView. The cache makes opening the list feel instant.

import React, { useEffect, useMemo, useState } from 'react';
import { MODULE_LABELS, STATUS_LABELS } from '../hooks/useJobsRegistry';
import './SessionListView.css';

const STATUS_BUCKETS = [
  { key: 'queued',          label: 'Queued',          statuses: ['queued'] },
  { key: 'transforming',    label: 'Transforming',    statuses: ['transforming'] },
  { key: 'validating',      label: 'Validating',      statuses: ['validating'] },
  // `validated` is the legacy name pre-rename; merged into awaiting_review.
  { key: 'awaiting_review', label: 'Awaiting review', statuses: ['awaiting_review', 'validated'] },
  { key: 'reviewed',        label: 'Reviewed',        statuses: ['reviewed'] },
  { key: 'cancelled',       label: 'Cancelled',       statuses: ['cancelled'] },
  { key: 'error',           label: 'Errored',         statuses: ['error'] },
];

function moduleLabelFromKindOrModule(s) {
  // Sessions persisted in Mongo store the module as 'module_1_simplification' etc.
  // In-memory jobs use the kind ('text-simplification'). Map both to a UI label.
  if (!s) return 'Session';
  const m = (s.module || '').toLowerCase();
  if (m.includes('simplification')) return MODULE_LABELS.simplification;
  if (m.includes('reinvention')) return MODULE_LABELS.reinvention;
  if (m.includes('multilingual')) return MODULE_LABELS.multilingual;
  if (m.includes('visual')) return MODULE_LABELS.visual;
  const k = (s.kind || '').toLowerCase();
  if (k === 'text-simplification') return MODULE_LABELS.simplification;
  if (k === 'lexical-reinvention') return MODULE_LABELS.reinvention;
  if (k === 'multilingual-integration') return MODULE_LABELS.multilingual;
  if (k === 'visual-re-narration') return MODULE_LABELS.visual;
  if (k === 'regenerate-visual-scene') return MODULE_LABELS.visualRegenerate;
  return s.module || s.kind || 'Session';
}

// Pick the timestamp that best represents the session's CURRENT state.
//   queued / transforming → started_at  ("Started 14:32")
//   validating            → transformed_at  ("Transformed 14:33")
//   awaiting_review       → validated_at  ("Validated 14:35")
//   reviewed              → reviewed_at  ("Reviewed 14:42")
//   error                 → error_at  ("Failed 14:33")
//
// Returns { label, time } so the row can render two pieces with different
// styling. No relative "X seconds ago" since the user asked for a static
// stamp instead of live-updating clocks.
function relevantTime(s) {
  const status = s.status || 'awaiting_review';
  let iso = null;
  let label = 'Started';
  if (status === 'reviewed') {
    iso = s.reviewed_at; label = 'Reviewed';
  } else if (status === 'awaiting_review' || status === 'validated') {
    iso = s.validated_at || s.transformed_at; label = 'Validated';
  } else if (status === 'validating') {
    iso = s.transformed_at; label = 'Transformed';
  } else if (status === 'error') {
    iso = s.error_at || s.transformed_at || s.started_at; label = 'Failed';
  } else if (status === 'cancelled') {
    iso = s.updated_at || s.transformed_at || s.started_at; label = 'Cancelled';
  } else {
    iso = s.started_at; label = 'Started';
  }
  if (!iso) iso = s.started_at || s.created_at || s.updated_at;
  const ms = iso ? Date.parse(iso) : null;
  if (!ms || Number.isNaN(ms)) return { label, time: '—' };
  const d = new Date(ms);
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  const time = sameDay
    ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleString([], { month: 'short', day: 'numeric',
                              hour: '2-digit', minute: '2-digit' });
  return { label, time };
}

function statusBadgeFor(status, queuePosition) {
  if (status === 'queued' && queuePosition) {
    return `${STATUS_LABELS.queued} #${queuePosition}`;
  }
  return STATUS_LABELS[status] || status || '—';
}

const FILTER_STORAGE_KEY = 'epvl:session-filters';

function loadInitialFilters() {
  try {
    const raw = localStorage.getItem(FILTER_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? new Set(parsed) : null;
  } catch {
    return null;
  }
}

export default function SessionListView({
  registry,
  sessionsCache,
  theme,
  onClose,
  onOpenSession,
}) {
  // Cache is owned by App and pre-fetched on mount; we just read from it.
  const serverSessions = sessionsCache?.sessions || [];
  const loading = sessionsCache?.loading ?? false;
  const error = sessionsCache?.error;
  // null = "show all". A Set of bucket keys = filter to those buckets only.
  // Persisted across reloads so muting `reviewed` rows sticks.
  const [activeFilter, setActiveFilter] = useState(loadInitialFilters);
  const [search, setSearch] = useState('');

  useEffect(() => {
    try {
      if (activeFilter == null) {
        localStorage.removeItem(FILTER_STORAGE_KEY);
      } else {
        localStorage.setItem(FILTER_STORAGE_KEY, JSON.stringify(Array.from(activeFilter)));
      }
    } catch { /* ignore */ }
  }, [activeFilter]);

  const toggleFilter = (key) => {
    setActiveFilter((prev) => {
      const next = new Set(prev || STATUS_BUCKETS.map((b) => b.key));
      if (next.has(key)) next.delete(key);
      else next.add(key);
      // If every bucket is selected, fall back to null (= show all).
      if (next.size === STATUS_BUCKETS.length) return null;
      // If empty, also fall back to null so the user always sees something.
      if (next.size === 0) return null;
      return next;
    });
  };

  const clearFilter = () => setActiveFilter(null);

  // Manual refresh delegates to the App-owned cache so all consumers share
  // the same data source.
  const fetchSessions = sessionsCache?.refresh || (() => {});

  // Merge: registry (live) overlays serverSessions (snapshot). Registry wins
  // for jobs in either set since it has the freshest status from SSE.
  const merged = useMemo(() => {
    const byId = new Map();
    for (const s of serverSessions) byId.set(s.job_id, { ...s });
    const liveJobs = registry?.jobs ? Object.values(registry.jobs) : [];
    for (const j of liveJobs) {
      const existing = byId.get(j.jobId) || {};
      byId.set(j.jobId, {
        ...existing,
        job_id: j.jobId,
        kind: j.kind,
        module: existing.module || j.kind,
        status: j.status,
        phase: j.phase,
        queue_position: j.progress?.queue_position ?? existing.queue_position,
        age: j.payload?.age ?? existing.age,
        file_name: j.payload?.fileName ?? existing.file_name,
        // Don't touch updated_at_ts — the live registry only has the
        // freshest status, not a fresh "this row was rendered now" tick.
        // The timestamps shown on the row come from started_at /
        // transformed_at / validated_at / reviewed_at, which are
        // immutable once stamped.
        error: j.error || existing.error,
      });
    }
    return Array.from(byId.values()).sort((a, b) => {
      const aT = (a.updated_at_ts || 0) * 1000 || Date.parse(a.updated_at || a.created_at || 0);
      const bT = (b.updated_at_ts || 0) * 1000 || Date.parse(b.updated_at || b.created_at || 0);
      return (bT || 0) - (aT || 0);
    });
  }, [serverSessions, registry?.jobs]);

  // Counts BEFORE filtering, used for chip badges.
  const bucketCounts = useMemo(() => {
    const out = {};
    for (const b of STATUS_BUCKETS) out[b.key] = 0;
    for (const s of merged) {
      const status = s.status || 'awaiting_review';
      const bucket = STATUS_BUCKETS.find((b) => b.statuses.includes(status));
      out[bucket?.key || 'awaiting_review']++;
    }
    return out;
  }, [merged]);

  const buckets = useMemo(() => {
    const out = {};
    for (const b of STATUS_BUCKETS) out[b.key] = [];
    const needle = search.trim().toLowerCase();
    for (const s of merged) {
      const status = s.status || 'awaiting_review';
      const bucket = STATUS_BUCKETS.find((b) => b.statuses.includes(status));
      const key = bucket?.key || 'awaiting_review';

      if (activeFilter && !activeFilter.has(key)) continue;

      if (needle) {
        const haystack = `${moduleLabelFromKindOrModule(s)} ${s.file_name || ''} ${s.job_id || ''}`
          .toLowerCase();
        if (!haystack.includes(needle)) continue;
      }

      (out[key] = out[key] || []).push(s);
    }
    return out;
  }, [merged, activeFilter, search]);

  const visibleCount = Object.values(buckets).reduce((acc, rows) => acc + rows.length, 0);

  return (
    <div className={`session-list-overlay ${theme}`}>
      <div className="session-list-container">
        <div className="session-list-header">
          <h2>Sessions</h2>
          <div className="session-list-header-actions">
            <button type="button" className="session-refresh-btn" onClick={fetchSessions}>
              Refresh
            </button>
            <button type="button" className="session-close-btn" onClick={onClose}>
              ×
            </button>
          </div>
        </div>

        {error && (
          <div className="session-list-error">
            Could not load sessions: {error}
          </div>
        )}

        {merged.length > 0 && (
          <div className="session-list-toolbar">
            <div className="session-filter-chips" role="toolbar" aria-label="Filter sessions">
              {STATUS_BUCKETS.map((b) => {
                const count = bucketCounts[b.key] || 0;
                const selected = activeFilter == null || activeFilter.has(b.key);
                return (
                  <button
                    key={b.key}
                    type="button"
                    className={`session-chip chip-${b.key} ${selected ? 'selected' : ''}`}
                    onClick={() => toggleFilter(b.key)}
                    disabled={count === 0 && activeFilter == null}
                    title={selected ? `Hide ${b.label}` : `Show ${b.label}`}
                  >
                    <span className="session-chip-label">{b.label}</span>
                    <span className="session-chip-count">{count}</span>
                  </button>
                );
              })}
              {activeFilter != null && (
                <button type="button" className="session-chip-reset" onClick={clearFilter}>
                  Reset
                </button>
              )}
            </div>
            <input
              type="search"
              className="session-search"
              placeholder="Search by module, file, or job id…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        )}

        {loading && merged.length === 0 ? (
          <div className="session-list-loading">Loading…</div>
        ) : merged.length === 0 ? (
          <div className="session-list-empty">
            No sessions yet. Start a transformation from the form.
          </div>
        ) : visibleCount === 0 ? (
          <div className="session-list-empty">
            No sessions match the current filters.
          </div>
        ) : (
          <div className="session-list-buckets">
            {STATUS_BUCKETS.map((b) => {
              const rows = buckets[b.key] || [];
              if (rows.length === 0) return null;
              return (
                <section key={b.key} className={`session-bucket bucket-${b.key}`}>
                  <header className="session-bucket-header">
                    <span className="session-bucket-label">{b.label}</span>
                    <span className="session-bucket-count">{rows.length}</span>
                  </header>
                  <ul className="session-rows">
                    {rows.map((s) => (
                      <li
                        key={s.job_id}
                        className={`session-row status-${s.status || 'unknown'}`}
                        onClick={() => onOpenSession?.(s.job_id)}
                      >
                        <div className="session-row-main">
                          <div className="session-row-title">
                            {moduleLabelFromKindOrModule(s)}
                            {s.age != null && (
                              <span className="session-row-age">age {s.age}</span>
                            )}
                            {s.file_name && (
                              <span className="session-row-file">{s.file_name}</span>
                            )}
                          </div>
                          <div className="session-row-meta">
                            <span className={`session-row-status status-${s.status}`}>
                              {statusBadgeFor(s.status, s.queue_position)}
                            </span>
                            {typeof s.flag_count === 'number' && s.flag_count > 0 && (
                              <span className="session-row-flags">
                                {s.actioned_count != null
                                  ? `${s.actioned_count}/${s.flag_count} flags actioned`
                                  : `${s.flag_count} flag${s.flag_count === 1 ? '' : 's'}`}
                              </span>
                            )}
                            <span className="session-row-id" title={s.job_id}>
                              {s.job_id?.slice(0, 8)}
                            </span>
                            {(() => {
                              const t = relevantTime(s);
                              return (
                                <span className="session-row-time">
                                  <span className="session-row-time-label">{t.label}</span>
                                  <span className="session-row-time-value">{t.time}</span>
                                </span>
                              );
                            })()}
                          </div>
                          {s.error && (
                            <div className="session-row-error">{s.error}</div>
                          )}
                        </div>
                        <div className="session-row-actions">
                          {s.status === 'error' && registry?.retryJob && (
                            <button
                              type="button"
                              className="session-row-retry"
                              onClick={async (e) => {
                                e.stopPropagation();
                                try { await registry.retryJob(s.job_id); }
                                catch (err) { alert(`Retry failed: ${err.message}`); }
                              }}
                              title="Re-run with the same input"
                            >
                              Retry
                            </button>
                          )}
                          {(s.status === 'awaiting_review' || s.status === 'validated'
                            || s.status === 'reviewed' || s.status === 'error'
                            || s.status === 'cancelled') && registry?.deleteSession && (
                            <button
                              type="button"
                              className="session-row-dismiss"
                              onClick={async (e) => {
                                e.stopPropagation();
                                if (!confirm('Delete this session permanently?')) return;
                                try { await registry.deleteSession(s.job_id); fetchSessions(); }
                                catch (err) { alert(`Delete failed: ${err.message}`); }
                              }}
                              title="Delete this session"
                            >
                              ×
                            </button>
                          )}
                          <div className="session-row-cta">›</div>
                        </div>
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
