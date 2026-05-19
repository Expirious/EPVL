// Top-right toast queue + notification dropdown.
//
// Subscribes to the jobs registry via `addEventListener` and renders:
//   1. Live toasts (auto-dismiss after AUTO_DISMISS_MS) for events fired
//      while the user is NOT on the session-list view.
//   2. A bell icon with an unread count; clicking opens a dropdown with
//      the full notification history.
//
// Clicking any toast or notification routes to the session list and (if
// the notification has a jobId) navigates straight to that session's
// detail view.

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { MODULE_LABELS } from '../hooks/useJobsRegistry';
import './NotificationCenter.css';

// Auto-dismiss timing — split by variant. Material Design's 4-10s window;
// WCAG recommends ≥5s for reading. Errors get longer because they require
// the user to think about a remediation.
const AUTO_DISMISS_INFO_MS  = 5000;
const AUTO_DISMISS_ERROR_MS = 8000;
// Cap simultaneously-visible toasts. Slack/Discord both use 3. Above this
// the screen gets cluttered and the user can't read fast enough; older
// ones FIFO-evict (still preserved in the bell history).
const MAX_VISIBLE_TOASTS = 3;
const MAX_HISTORY = 50;

function dismissDelayFor(variant) {
  return variant === 'error' ? AUTO_DISMISS_ERROR_MS : AUTO_DISMISS_INFO_MS;
}

function messageFor(event) {
  const moduleLabel = MODULE_LABELS[event.moduleType] || 'Session';
  switch (event.type) {
    case 'session-started':
      return { title: 'Session started', body: `${moduleLabel} is now in the queue.` };
    case 'transformation-done':
      return { title: 'Transformation ready', body: `${moduleLabel} output is ready to view.` };
    case 'validation-done':
      return { title: 'Validation complete', body: `${moduleLabel} is awaiting your review.` };
    case 'session-reviewed':
      return { title: 'Session reviewed', body: `${moduleLabel} report is ready.` };
    case 'cancelled':
      return { title: 'Session cancelled', body: `${moduleLabel} was cancelled.` };
    case 'error':
      return { title: 'Session failed', body: `${moduleLabel}: ${event.error || 'unknown error'}` };
    default:
      return { title: 'Update', body: moduleLabel };
  }
}

function variantFor(event) {
  if (event.type === 'error') return 'error';
  if (event.type === 'cancelled') return 'neutral';
  if (event.type === 'session-started') return 'info';
  if (event.type === 'transformation-done') return 'success';
  if (event.type === 'validation-done') return 'success';
  if (event.type === 'session-reviewed') return 'success';
  return 'info';
}

export default function NotificationCenter({
  registry,
  currentView,
  onOpenSession,
}) {
  const [history, setHistory] = useState([]);   // full notification history
  const [toasts, setToasts] = useState([]);     // currently-visible toasts
  const [open, setOpen] = useState(false);      // dropdown open state
  const [unread, setUnread] = useState(0);
  // Per-toast dismiss state. Map<toastId, { timeoutId, remainingMs, startedAt }>.
  // remainingMs lets hover-pause resume from where it left off instead of
  // restarting the timer.
  const dismissTimers = useRef(new Map());
  const idSeq = useRef(0);

  // Common toast removal — clears any scheduled timeout too.
  const removeToast = useCallback((id) => {
    setToasts((prev) => prev.filter((x) => x.id !== id));
    const entry = dismissTimers.current.get(id);
    if (entry?.timeoutId) clearTimeout(entry.timeoutId);
    dismissTimers.current.delete(id);
  }, []);

  // Schedule (or re-schedule) auto-dismiss for a toast. `delay` defaults
  // to the toast's full lifetime; pass a smaller value to resume after
  // hover ended partway through.
  const scheduleDismiss = useCallback((id, delay) => {
    const existing = dismissTimers.current.get(id);
    if (existing?.timeoutId) clearTimeout(existing.timeoutId);
    const timeoutId = setTimeout(() => removeToast(id), delay);
    dismissTimers.current.set(id, {
      timeoutId,
      remainingMs: delay,
      startedAt: Date.now(),
    });
  }, [removeToast]);

  // Subscribe to jobs registry events.
  useEffect(() => {
    if (!registry?.addEventListener) return undefined;
    const off = registry.addEventListener((event) => {
      const id = ++idSeq.current;
      const { title, body } = messageFor(event);
      const variant = variantFor(event);
      const entry = {
        id,
        timestamp: Date.now(),
        type: event.type,
        jobId: event.jobId,
        moduleType: event.moduleType,
        title,
        body,
        variant,
        read: false,
      };

      setHistory((prev) => [entry, ...prev].slice(0, MAX_HISTORY));

      // Skip the live toast when the user is already on the session list —
      // they can see the change there without an extra popup.
      if (currentView !== 'sessions') {
        // FIFO cap: when at MAX_VISIBLE, evict the oldest before adding.
        // The bell history still has it.
        setToasts((prev) => {
          const next = [...prev, entry];
          if (next.length > MAX_VISIBLE_TOASTS) {
            const evict = next.shift();
            const evictTimer = dismissTimers.current.get(evict.id);
            if (evictTimer?.timeoutId) clearTimeout(evictTimer.timeoutId);
            dismissTimers.current.delete(evict.id);
          }
          return next;
        });
        setUnread((u) => u + 1);
        scheduleDismiss(id, dismissDelayFor(variant));
      } else {
        // On the list, just bump the bell count silently.
        setUnread((u) => u + 1);
      }
    });

    // Cleanup: just unsubscribe the listener. Do NOT clear dismiss timers
    // here — this effect re-runs whenever `registry` changes identity (and
    // `useJobsRegistry()` returns a fresh object every App render). If we
    // cleared timers on every re-run, every parent re-render would kill
    // the auto-dismiss without removing the toast, leaving zombies on
    // screen with their progress bar finished at 0. Timer disposal lives
    // in the unmount-only effect below.
    return () => { off?.(); };
  }, [registry, currentView, scheduleDismiss]);

  // Dispose any outstanding dismiss timers when the component unmounts.
  // Runs ONCE — separate from the subscribe effect so re-runs of that
  // effect don't accidentally wipe the timers.
  useEffect(() => () => {
    for (const entry of dismissTimers.current.values()) {
      if (entry?.timeoutId) clearTimeout(entry.timeoutId);
    }
    dismissTimers.current.clear();
  }, []);

  const handleToastClick = (entry) => {
    removeToast(entry.id);
    markRead(entry.id);
    onOpenSession?.(entry.jobId);
  };

  const handleToastDismiss = (entry, e) => {
    e?.stopPropagation();
    removeToast(entry.id);
  };

  // Hover pauses the dismiss countdown; mouse-leave resumes it with
  // whatever time was left when the user started hovering. Stops the
  // "I tried to read it but it vanished" failure mode.
  const handleToastHoverEnter = (entry) => {
    const t = dismissTimers.current.get(entry.id);
    if (!t?.timeoutId) return;
    clearTimeout(t.timeoutId);
    const elapsed = Date.now() - (t.startedAt || Date.now());
    const remaining = Math.max(800, t.remainingMs - elapsed);
    dismissTimers.current.set(entry.id, {
      timeoutId: null,
      remainingMs: remaining,
      startedAt: null,
    });
  };

  const handleToastHoverLeave = (entry) => {
    const t = dismissTimers.current.get(entry.id);
    if (!t || t.timeoutId) return;
    scheduleDismiss(entry.id, t.remainingMs);
  };

  const markRead = (id) => {
    setHistory((prev) => prev.map((e) => (e.id === id ? { ...e, read: true } : e)));
    setUnread((u) => Math.max(0, u - 1));
  };

  const markAllRead = () => {
    setHistory((prev) => prev.map((e) => ({ ...e, read: true })));
    setUnread(0);
  };

  const handleHistoryClick = (entry) => {
    markRead(entry.id);
    setOpen(false);
    onOpenSession?.(entry.jobId);
  };

  return (
    <>
      {/* Bell button + dropdown */}
      <div className="notif-bell-wrapper">
        <button
          type="button"
          className={`notif-bell-button ${unread > 0 ? 'has-unread' : ''}`}
          onClick={() => {
            setOpen((o) => !o);
            if (!open) markAllRead();
          }}
          aria-label="Notifications"
        >
          <svg className="notif-bell-icon" viewBox="0 0 24 24" fill="none"
               stroke="currentColor" strokeWidth="2"
               strokeLinecap="round" strokeLinejoin="round">
            <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
            <path d="M13.73 21a2 2 0 0 1-3.46 0" />
          </svg>
          {unread > 0 && <span className="notif-bell-badge">{unread > 9 ? '9+' : unread}</span>}
        </button>

        {open && (
          <div className="notif-dropdown" role="menu">
            <div className="notif-dropdown-header">
              <span>Notifications</span>
              {history.length > 0 && (
                <button type="button" className="notif-clear-btn" onClick={() => setHistory([])}>
                  Clear all
                </button>
              )}
            </div>
            {history.length === 0 ? (
              <div className="notif-empty">No notifications yet.</div>
            ) : (
              <ul className="notif-list">
                {history.map((entry) => (
                  <li key={entry.id}
                      className={`notif-item variant-${entry.variant} ${entry.read ? 'read' : 'unread'}`}
                      onClick={() => handleHistoryClick(entry)}>
                    <div className="notif-item-title">{entry.title}</div>
                    <div className="notif-item-body">{entry.body}</div>
                    <div className="notif-item-time">
                      {new Date(entry.timestamp).toLocaleTimeString()}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>

      {/* Toast stack — fixed top-right */}
      <div className="notif-toast-stack" aria-live="polite" aria-atomic="false">
        {toasts.map((entry) => {
          const lifetime = dismissDelayFor(entry.variant);
          return (
            <button
              key={entry.id}
              type="button"
              className={`notif-toast variant-${entry.variant}`}
              onClick={() => handleToastClick(entry)}
              onMouseEnter={() => handleToastHoverEnter(entry)}
              onMouseLeave={() => handleToastHoverLeave(entry)}
            >
              <div className="notif-toast-content">
                <div className="notif-toast-title">{entry.title}</div>
                <div className="notif-toast-body">{entry.body}</div>
              </div>
              <span
                className="notif-toast-close"
                role="button"
                tabIndex={0}
                onClick={(e) => handleToastDismiss(entry, e)}
                aria-label="Dismiss"
              >
                ×
              </span>
              {/* Visible countdown bar — gives a sense of time remaining
                  before auto-dismiss. CSS-driven; on hover it pauses via
                  `animation-play-state: paused`. */}
              <span
                className="notif-toast-progress"
                style={{ animationDuration: `${lifetime}ms` }}
              />
            </button>
          );
        })}
      </div>
    </>
  );
}
