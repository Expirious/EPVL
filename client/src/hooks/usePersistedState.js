// useState with a localStorage bridge. Reads once on mount; writes on every
// change. Falls back silently on quota or JSON errors. Safe for simple JSON-
// serializable values (strings, numbers, objects). Do not use for Refs,
// Promises, DOM nodes, or circular structures.
//
// For a full-document validation session we rely on sessionStorage.js. This
// hook is for small UI knobs — current flag index, divider widths, active
// tab, scroll offsets — where each piece of state is independent.

import { useEffect, useRef, useState } from 'react';

export function usePersistedState(key, initial) {
  const [value, setValue] = useState(() => {
    try {
      const raw = localStorage.getItem(key);
      if (raw == null) return initial;
      return JSON.parse(raw);
    } catch {
      return initial;
    }
  });

  // Skip the very first write — we just read from localStorage, no need to
  // echo it back. Prevents needless work on every mount.
  const firstWrite = useRef(true);
  useEffect(() => {
    if (firstWrite.current) {
      firstWrite.current = false;
      return;
    }
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      // Quota or serialization error — drop silently; caller can observe
      // via a subsequent read if it matters.
    }
  }, [key, value]);

  return [value, setValue];
}

// Useful for cleanup flows (e.g., closing the ValidationPanel clears all
// panel-scoped UI state keys so the next validation starts fresh).
export function clearKeysWithPrefix(prefix) {
  try {
    const toRemove = [];
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.startsWith(prefix)) toRemove.push(k);
    }
    for (const k of toRemove) localStorage.removeItem(k);
  } catch {}
}
