// App-level sessions cache.
//
// Owned by App so the data is hot when the user opens the session list — no
// blank "Loading…" frame on every navigation. The hook fetches eagerly on
// mount, refreshes in the background on a slow interval, and exposes a
// manual `refresh()` for explicit re-fetches (e.g. after a mutation).
//
// Background refresh runs at SLOW_INTERVAL by default. While the list view
// is open, it can pass `polling: true` to bump to FAST_INTERVAL so live
// status changes show up quickly.

import { useCallback, useEffect, useRef, useState } from 'react';

const API = 'http://localhost:5000';
const FAST_INTERVAL_MS = 4000;
const SLOW_INTERVAL_MS = 20000;

export function useSessionsCache() {
  const [sessions, setSessions] = useState(null); // null until first fetch
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [polling, setPolling] = useState(false);
  const inflightRef = useRef(false);
  const lastFetchRef = useRef(0);

  const fetchOnce = useCallback(async () => {
    if (inflightRef.current) return;
    inflightRef.current = true;
    try {
      const res = await fetch(`${API}/api/sessions`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setSessions(data.sessions || []);
      setError(null);
      lastFetchRef.current = Date.now();
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
      inflightRef.current = false;
    }
  }, []);

  // Eager mount fetch + background polling.
  useEffect(() => {
    fetchOnce();
    const interval = polling ? FAST_INTERVAL_MS : SLOW_INTERVAL_MS;
    const id = setInterval(fetchOnce, interval);
    return () => clearInterval(id);
  }, [fetchOnce, polling]);

  return {
    sessions,
    error,
    loading,
    refresh: fetchOnce,
    setPolling,
    lastFetchAt: lastFetchRef.current,
  };
}
