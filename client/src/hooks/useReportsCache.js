// App-level rendered-report cache.
//
// Backed by localStorage so reports survive page refreshes — the report
// payload is small (KBs) and immutable once a session is reviewed, perfect
// for client-side persistence. Memory tier is always read first; misses
// fall through to localStorage, which falls through to the server.
//
// `prefetch(jobIds)` warms the cache for an array of session ids in parallel
// — called on session-list visit so opening a reviewed session feels instant.
// `get(jobId)` returns the cached payload (memory or localStorage) if
// present, else null.

import { useCallback, useEffect, useRef, useState } from 'react';

const API = 'http://localhost:5000';
const LS_PREFIX = 'epvl:report:';
const LS_INDEX = 'epvl:report:index';   // ordered list of cached jobIds for LRU eviction
const LS_MAX_ENTRIES = 80;              // ~80 reports * ~5KB/report = comfortably under quota

function lsRead(jobId) {
  try {
    const raw = localStorage.getItem(LS_PREFIX + jobId);
    return raw ? JSON.parse(raw) : null;
  } catch { return null; }
}

function lsWrite(jobId, payload) {
  try {
    localStorage.setItem(LS_PREFIX + jobId, JSON.stringify(payload));
    // Maintain LRU index — append (or move to end if already present).
    let index = [];
    try { index = JSON.parse(localStorage.getItem(LS_INDEX) || '[]'); } catch { index = []; }
    index = index.filter((id) => id !== jobId);
    index.push(jobId);
    while (index.length > LS_MAX_ENTRIES) {
      const evict = index.shift();
      try { localStorage.removeItem(LS_PREFIX + evict); } catch { /* ignore */ }
    }
    localStorage.setItem(LS_INDEX, JSON.stringify(index));
  } catch (e) {
    // Quota: drop the oldest half of entries and retry once.
    try {
      const raw = localStorage.getItem(LS_INDEX);
      const idx = raw ? JSON.parse(raw) : [];
      for (let i = 0; i < Math.floor(idx.length / 2); i++) {
        try { localStorage.removeItem(LS_PREFIX + idx[i]); } catch { /* ignore */ }
      }
      const trimmed = idx.slice(Math.floor(idx.length / 2));
      localStorage.setItem(LS_INDEX, JSON.stringify(trimmed));
      localStorage.setItem(LS_PREFIX + jobId, JSON.stringify(payload));
    } catch (e2) {
      console.warn('[reports] localStorage write failed', e2);
    }
  }
}

function lsDelete(jobId) {
  try { localStorage.removeItem(LS_PREFIX + jobId); } catch { /* ignore */ }
  try {
    const raw = localStorage.getItem(LS_INDEX);
    if (!raw) return;
    const idx = JSON.parse(raw).filter((id) => id !== jobId);
    localStorage.setItem(LS_INDEX, JSON.stringify(idx));
  } catch { /* ignore */ }
}

function hydrateFromLocalStorage() {
  // Read the index and load each entry into a Map. Bounded by LS_MAX_ENTRIES.
  try {
    const raw = localStorage.getItem(LS_INDEX);
    if (!raw) return new Map();
    const ids = JSON.parse(raw);
    const m = new Map();
    for (const id of ids) {
      const v = lsRead(id);
      if (v) m.set(id, v);
    }
    return m;
  } catch {
    return new Map();
  }
}

export function useReportsCache() {
  // Storing in a ref so consumers don't re-render every time we cache a new
  // report. We bump a tick number when the data changes so any explicit
  // subscribers can opt in.
  const cache = useRef(null);
  if (cache.current === null) cache.current = hydrateFromLocalStorage();
  const inflight = useRef(new Map()); // jobId -> Promise (dedupe parallel fetches)
  const [, setTick] = useState(0);
  const bump = () => setTick((t) => (t + 1) | 0);

  const get = useCallback((jobId) => {
    if (!jobId) return null;
    const mem = cache.current.get(jobId);
    if (mem) return mem;
    // Memory miss but localStorage may have something the current ref
    // doesn't (e.g. another tab wrote it). Try once, populate memory.
    const persisted = lsRead(jobId);
    if (persisted) cache.current.set(jobId, persisted);
    return persisted;
  }, []);

  const fetchOne = useCallback(async (jobId) => {
    if (!jobId) return null;
    const cached = get(jobId);
    if (cached) return cached;
    if (inflight.current.has(jobId)) return inflight.current.get(jobId);

    const p = (async () => {
      try {
        const res = await fetch(`${API}/api/sessions/${jobId}/report`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        cache.current.set(jobId, data);
        // Only persist reports for sessions that are reviewed — otherwise
        // we'd cache stale awaiting_review reports across refreshes.
        if (data?.status === 'reviewed') lsWrite(jobId, data);
        bump();
        return data;
      } catch (e) {
        console.warn('[reports] fetch failed', jobId, e);
        return null;
      } finally {
        inflight.current.delete(jobId);
      }
    })();
    inflight.current.set(jobId, p);
    return p;
  }, [get]);

  const prefetch = useCallback(async (jobIds) => {
    if (!Array.isArray(jobIds) || jobIds.length === 0) return;
    const queue = jobIds.filter((id) => id && !cache.current.has(id) && !inflight.current.has(id));
    const concurrency = 4;
    const workers = Array.from({ length: Math.min(concurrency, queue.length) }, async () => {
      while (queue.length) {
        const id = queue.shift();
        await fetchOne(id);
      }
    });
    await Promise.all(workers);
  }, [fetchOne]);

  const invalidate = useCallback((jobId) => {
    cache.current.delete(jobId);
    lsDelete(jobId);
    bump();
  }, []);

  // Cross-tab sync — if another tab caches a report, pick it up.
  useEffect(() => {
    const onStorage = (e) => {
      if (!e.key || !e.key.startsWith(LS_PREFIX) || e.key === LS_INDEX) return;
      const jobId = e.key.slice(LS_PREFIX.length);
      if (e.newValue) {
        try { cache.current.set(jobId, JSON.parse(e.newValue)); bump(); }
        catch { /* ignore */ }
      } else {
        cache.current.delete(jobId);
        bump();
      }
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  return { get, fetchOne, prefetch, invalidate };
}
