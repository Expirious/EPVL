// Per-session report — every EPVL flag plus the educator's recorded action.
//
// Pulls /api/sessions/<jobId>/report and renders:
//   - Header: module, age, status, timestamp, recommendation, percent
//     actioned.
//   - Summary cards: total flags, by-dimension counts, by-action breakdown.
//   - Flag cards grouped by SEGMENT (not dimension): each segment shows its
//     text with flagged spans highlighted, then the flags raised against it
//     sorted by severity then dimension. M4 sessions slot scene 1..n into
//     the same segment-card shape.
//   - Markdown download button (deterministic, client-side rendered).
//
// No second LLM pass — the action records and EPVL suggestions are joined
// directly so the user always sees their actual decisions.

import React, { useEffect, useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import { MODULE_LABELS } from '../hooks/useJobsRegistry';
import BiasCategoryChip from './ValidationPanels/shared/BiasCategoryChip';
import './ReportView.css';

const API = 'http://localhost:5000';

const DIMENSION_LABELS = {
  semantic_fidelity: 'Semantic Fidelity',
  developmental_appropriateness: 'Developmental Appropriateness',
  cultural_sensitivity: 'Cultural Sensitivity',
  ethical_alignment: 'Ethical Alignment',
  ethical_transparency: 'Ethical Transparency',
};

const DIMENSION_SHORT = {
  semantic_fidelity: 'Semantic',
  developmental_appropriateness: 'Developmental',
  cultural_sensitivity: 'Cultural',
  ethical_alignment: 'Ethical',
  ethical_transparency: 'Ethical',
};

const ACTION_LABELS = {
  apply: 'Applied',
  skip: 'Skipped',
  custom: 'Custom edit',
  keep_original: 'Kept original',
  complete: 'Marked complete',
  none: 'No action',
};

const ACTION_VARIANTS = {
  apply: 'success',
  skip: 'neutral',
  custom: 'info',
  keep_original: 'warning',
  complete: 'success',
  none: 'pending',
};

const SEVERITY_RANK = { critical: 0, major: 1, moderate: 2, minor: 3, info: 4 };

function fmtAbsolute(iso) {
  if (!iso) return '—';
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return '—';
  const d = new Date(ms);
  return d.toLocaleString([], {
    month: 'short', day: 'numeric',
    hour: '2-digit', minute: '2-digit', second: '2-digit',
  });
}

function fmtDuration(fromIso, toIso) {
  if (!fromIso || !toIso) return null;
  const a = Date.parse(fromIso);
  const b = Date.parse(toIso);
  if (Number.isNaN(a) || Number.isNaN(b) || b <= a) return null;
  return fmtDurationMs(b - a);
}

function fmtDurationMs(ms) {
  if (!Number.isFinite(ms) || ms <= 0) return null;
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  const rem = seconds % 60;
  if (minutes < 60) return rem ? `${minutes}m ${rem}s` : `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const remM = minutes % 60;
  return remM ? `${hours}h ${remM}m` : `${hours}h`;
}

function moduleTypeFromKindOrModule(s) {
  const m = (s?.module || '').toLowerCase();
  if (m.includes('simplification')) return 'simplification';
  if (m.includes('reinvention')) return 'reinvention';
  if (m.includes('multilingual')) return 'multilingual';
  if (m.includes('visual')) return 'visual';
  return null;
}

// ────────────────────────────────────────────────────────────────────────────
// Grouping: bucket flags + conflicts by (scene_number, segment_id). Falls
// back to a per-flag bucket if no segment info is available so old reports
// still render.
// ────────────────────────────────────────────────────────────────────────────
function groupBySegment(flags, conflicts = []) {
  if (!Array.isArray(flags) || (!flags.length && !conflicts.length)) return [];
  const buckets = new Map();
  const keyFor = (sceneNo, segId, fallbackSpan) =>
    `${sceneNo ?? 'main'}::${segId ?? `span-${fallbackSpan}`}`;
  const ensure = (key, seed) => {
    if (!buckets.has(key)) {
      buckets.set(key, {
        key,
        scene_number: seed.scene_number ?? null,
        segment_id: seed.segment_id ?? null,
        segment_text: seed.segment_text ?? null,
        segment_span_start: seed.segment_span_start ?? 0,
        segment_span_end: seed.segment_span_end ?? 0,
        flags: [],
        conflicts: [],
      });
    }
    return buckets.get(key);
  };

  for (const f of flags) {
    const key = keyFor(f.scene_number, f.segment_id, `${f.span_start}-${f.span_end}`);
    const b = ensure(key, {
      scene_number: f.scene_number,
      segment_id: f.segment_id,
      segment_text: f.segment_text,
      segment_span_start: f.segment_span_start ?? f.span_start ?? 0,
      segment_span_end: f.segment_span_end ?? f.span_end ?? 0,
    });
    b.flags.push(f);
  }

  for (const c of conflicts) {
    const key = keyFor(c.scene_number, c.segment_id, `${c.overlap_start}-${c.overlap_end}`);
    const b = ensure(key, {
      scene_number: c.scene_number,
      segment_id: c.segment_id,
      segment_text: c.segment_text,
      segment_span_start: c.segment_span_start ?? c.overlap_start ?? 0,
      segment_span_end: c.segment_span_end ?? c.overlap_end ?? 0,
    });
    b.conflicts.push(c);
  }

  const groups = Array.from(buckets.values());
  groups.sort((a, b) => {
    const sa = a.scene_number ?? 0;
    const sb = b.scene_number ?? 0;
    if (sa !== sb) return sa - sb;
    return (a.segment_span_start ?? 0) - (b.segment_span_start ?? 0);
  });
  for (const g of groups) {
    g.flags.sort((a, b) => {
      const sa = SEVERITY_RANK[a.severity] ?? 99;
      const sb = SEVERITY_RANK[b.severity] ?? 99;
      if (sa !== sb) return sa - sb;
      return (a.dimension || '').localeCompare(b.dimension || '');
    });
    g.conflicts.sort((a, b) => {
      const sa = SEVERITY_RANK[a.max_severity] ?? 99;
      const sb = SEVERITY_RANK[b.max_severity] ?? 99;
      return sa - sb;
    });
  }
  return groups;
}

// Render segment text with flagged spans highlighted. Spans are absolute
// document offsets — convert to segment-relative by subtracting segment_span_start.
function renderSegmentText(text, segStart, flags) {
  if (!text) return null;
  if (!flags?.length) return <span>{text}</span>;

  // Collect unique highlight intervals from flag spans, then merge overlaps.
  const intervals = [];
  for (const f of flags) {
    const start = (f.span_start ?? 0) - (segStart ?? 0);
    const end = (f.span_end ?? 0) - (segStart ?? 0);
    if (Number.isFinite(start) && Number.isFinite(end) && end > start) {
      intervals.push([Math.max(0, start), Math.min(text.length, end)]);
    }
  }
  if (!intervals.length) return <span>{text}</span>;

  intervals.sort((a, b) => a[0] - b[0]);
  const merged = [intervals[0]];
  for (let i = 1; i < intervals.length; i++) {
    const last = merged[merged.length - 1];
    const cur = intervals[i];
    if (cur[0] <= last[1]) {
      last[1] = Math.max(last[1], cur[1]);
    } else {
      merged.push(cur);
    }
  }

  const parts = [];
  let cursor = 0;
  for (let i = 0; i < merged.length; i++) {
    const [s, e] = merged[i];
    if (s > cursor) parts.push(<span key={`t-${i}`}>{text.slice(cursor, s)}</span>);
    parts.push(<mark key={`m-${i}`} className="report-segment-mark">{text.slice(s, e)}</mark>);
    cursor = e;
  }
  if (cursor < text.length) parts.push(<span key="tail">{text.slice(cursor)}</span>);
  return parts;
}

function buildMarkdown(report) {
  const lines = [];
  const moduleType = moduleTypeFromKindOrModule(report);
  const moduleLabel = MODULE_LABELS[moduleType] || report.module || 'Session';
  lines.push(`# EPVL Session Report`);
  lines.push('');
  lines.push(`**Module:** ${moduleLabel}`);
  lines.push(`**Age:** ${report.age ?? '—'}`);
  lines.push(`**Status:** ${report.status}`);
  lines.push(`**Job ID:** \`${report.job_id}\``);
  if (report.created_at) lines.push(`**Created:** ${report.created_at}`);
  lines.push('');

  const s = report.summary || {};
  lines.push(`## Summary`);
  lines.push('');
  lines.push(`- Total flags: **${s.total_flags ?? 0}**`);
  lines.push(`- Actions taken: **${s.actioned ?? 0}**`);
  if (s.by_dimension) {
    lines.push('');
    lines.push(`### By dimension`);
    for (const [dim, count] of Object.entries(s.by_dimension)) {
      lines.push(`- ${DIMENSION_LABELS[dim] || dim}: ${count}`);
    }
  }
  if (s.by_action) {
    lines.push('');
    lines.push(`### By action`);
    for (const [action, count] of Object.entries(s.by_action)) {
      lines.push(`- ${ACTION_LABELS[action] || action}: ${count}`);
    }
  }
  if (s.bias_flag_count > 0) {
    lines.push('');
    lines.push(`### By bias category (paper §2.1)`);
    lines.push(`*${s.bias_flag_count} bias-flagged ${s.bias_flag_count === 1 ? 'flag' : 'flags'}; multi-class flags count toward each category.*`);
    for (const c of ['data', 'representational', 'ideological']) {
      const n = (s.by_bias_category || {})[c] || 0;
      if (n > 0) lines.push(`- ${c} bias: ${n}`);
    }
  }

  if (report.recommendation) {
    lines.push('');
    lines.push(`## Recommendation`);
    lines.push('');
    lines.push(report.recommendation);
  }

  // Paper §2.1: deliver the validated content. Mirror the on-screen section
  // so the downloaded .md is a self-contained artifact the educator can hand
  // off without going back to the app.
  const fc = report.final_content;
  if (fc) {
    lines.push('');
    lines.push(`## Final Transformed Content`);
    if (fc.kind === 'visual' && Array.isArray(fc.scenes)) {
      fc.scenes.forEach((s, i) => {
        lines.push('');
        const num = s.scene_number ?? i + 1;
        const moment = s.narrative_moment ? ` — ${s.narrative_moment}` : '';
        lines.push(`### Scene ${num}${moment}`);
        if (s.image_url) {
          lines.push('');
          lines.push(`![Scene ${num}](${s.image_url})`);
        } else if (s.image_url_stripped) {
          lines.push('');
          lines.push(`*Image not retained in long-term storage.*`);
        }
        if (s.emotional_tone) { lines.push(''); lines.push(`*Tone:* ${s.emotional_tone}`); }
        if (s.pedagogical_rationale) { lines.push(''); lines.push(`*Pedagogical rationale:* ${s.pedagogical_rationale}`); }
        if (Array.isArray(s.symbolic_elements) && s.symbolic_elements.length > 0) {
          lines.push(''); lines.push(`*Symbolic elements:*`);
          for (const el of s.symbolic_elements) lines.push(`- ${el}`);
        }
        if (Array.isArray(s.interpretation_questions) && s.interpretation_questions.length > 0) {
          lines.push(''); lines.push(`*Reconstructive prompts:*`);
          s.interpretation_questions.forEach((q, j) => lines.push(`${j + 1}. ${q}`));
        }
      });
    } else if (fc.kind === 'text') {
      if (fc.original_text) {
        lines.push('');
        lines.push(`### Original`);
        lines.push('');
        lines.push('```');
        lines.push(fc.original_text);
        lines.push('```');
      }
      const finalText = fc.educator_final_text || fc.transformed_text;
      if (finalText) {
        lines.push('');
        lines.push(`### After validation`);
        lines.push('');
        lines.push('```');
        lines.push(finalText);
        lines.push('```');
      }
    } else if (fc.kind === 'multilingual' && Array.isArray(fc.stages)) {
      if (fc.original_text) {
        lines.push('');
        lines.push(`### Original`);
        lines.push('');
        lines.push('```');
        lines.push(fc.original_text);
        lines.push('```');
      }
      fc.stages.forEach((s) => {
        const label = s.stage_name || `Stage ${s.stage_number}`;
        const sub = [s.density_target && `density ${s.density_target}`, s.target_language]
          .filter(Boolean).join(' · ');
        lines.push('');
        lines.push(`### ${label}${sub ? ` (${sub})` : ''}`);
        if (s.integrated_text) {
          lines.push('');
          lines.push('```');
          lines.push(s.integrated_text);
          lines.push('```');
        }
      });
    }
  }

  const groups = groupBySegment(report.flags || [], report.conflicts || []);
  if (groups.length > 0) {
    lines.push('');
    lines.push(`## Flagged Segments`);
    groups.forEach((g, idx) => {
      lines.push('');
      const sceneTag = g.scene_number != null ? `Scene ${g.scene_number} — ` : '';
      const tally = `${g.flags.length} flag${g.flags.length === 1 ? '' : 's'}`
        + (g.conflicts.length ? ` · ${g.conflicts.length} trade-off${g.conflicts.length === 1 ? '' : 's'}` : '');
      lines.push(`### ${sceneTag}Segment ${idx + 1} (${tally})`);
      if (g.segment_text) {
        lines.push('');
        lines.push(`> ${g.segment_text.replace(/\n+/g, ' ').trim()}`);
      }
      // Conflict matrix per segment — paper §2.2
      for (const c of g.conflicts) {
        lines.push('');
        lines.push(`#### ⇄ ${c.dimensions_count || (c.dimensions_involved || []).length}-way trade-off`
          + (c.conflict_category ? ` — ${humanizeLabel(c.conflict_category)}` : ''));
        lines.push('');
        lines.push('| Dimension | Severity | Role |');
        lines.push('|---|---|---|');
        for (const d of c.dimensions_involved || []) {
          const sev = (c.severity_by_dimension || {})[d] || '—';
          const role = c.precedence === d ? '**Takes precedence**' : 'Competing';
          lines.push(`| ${DIMENSION_LABELS[d] || d} | ${sev} | ${role} |`);
        }
        if (c.description) { lines.push(''); lines.push(`*Tension:* ${c.description}`); }
        if (c.precedence_reasoning) { lines.push(''); lines.push(`*Precedence:* ${c.precedence_reasoning}`); }
        if (c.suggested_resolution) { lines.push(''); lines.push(`*Resolution:* ${c.suggested_resolution}`); }
        if (c.resolution_rationale) { lines.push(''); lines.push(`*Rationale:* ${c.resolution_rationale}`); }
      }
      for (const f of g.flags) {
        lines.push('');
        const dim = DIMENSION_LABELS[f.dimension] || f.dimension;
        lines.push(`#### ${dim} — ${f.severity || 'flag'} (${f.span_start}–${f.span_end})`);
        const labels = (f.flag_labels || []).filter(Boolean).map(humanizeLabel);
        if (labels.length) lines.push(`- **Labels:** ${labels.join(', ')}`);
        if (f.confidence != null && Number.isFinite(f.confidence)) {
          const pct = f.confidence <= 1 ? Math.round(f.confidence * 100) : Math.round(f.confidence);
          lines.push(`- **Confidence:** ${pct}%`);
        }
        if (f.conflict_id && (f.conflict_dimensions || []).length > 1) {
          lines.push(`- **Trade-off:** ${f.conflict_dimensions.length}-way across ${f.conflict_dimensions.map((d) => DIMENSION_LABELS[d] || d).join(', ')}`);
        }
        if (f.flagged_text) lines.push(`- **Flagged text:** ${JSON.stringify(f.flagged_text)}`);
        if (f.description) lines.push(`- **EPVL description:** ${f.description}`);
        if (f.suggestion) lines.push(`- **EPVL suggestion:** ${f.suggestion}`);
        for (const iss of (f.additional_issues || [])) {
          if (!iss?.description && !iss?.suggestion) continue;
          const issSev = iss.severity ? ` (${iss.severity})` : '';
          lines.push(`  - **Additional concern${issSev}:** ${iss.description || ''}`);
          if (iss.suggestion) lines.push(`    - Suggestion: ${iss.suggestion}`);
        }
        lines.push(`- **Educator action:** ${ACTION_LABELS[f.educator_action] || f.educator_action}`);
        if (f.educator_applied_text) lines.push(`- **Applied text:** ${JSON.stringify(f.educator_applied_text)}`);
        if (f.educator_rationale) lines.push(`- **Rationale:** ${f.educator_rationale}`);
      }
    });
  }

  if (report.synthesis) {
    lines.push('');
    lines.push(`## Synthesis`);
    lines.push('');
    lines.push(report.synthesis);
  }

  return lines.join('\n');
}

function downloadMarkdown(report) {
  const md = buildMarkdown(report);
  const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const stem = (report.job_id || 'session').slice(0, 8);
  a.href = url;
  a.download = `epvl-report-${stem}.md`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Paper §2.1 Table 1 prescribes labels like "Cultural Bias", "Lexical
// Overload", etc. The model emits them in lowercase_snake_case; humanize
// for display.
function humanizeLabel(label) {
  if (!label) return '';
  return String(label)
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

// Word-level diff between original and final text. Tokenizes on word
// boundaries so whitespace and punctuation stay as their own tokens —
// keeps the rendered text readable, not jammed together. LCS-based; O(m·n)
// memory which is fine for paragraph-sized educational excerpts.
function diffWords(a, b) {
  const tokenize = (s) => s.match(/\s+|[\wÀ-ɏͰ-ϿЀ-ӿ'’-]+|[^\w\s'’]/g) || [];
  const A = tokenize(a || '');
  const B = tokenize(b || '');
  const m = A.length, n = B.length;
  // Single-row LCS table to keep memory small for long inputs.
  const dp = Array.from({ length: m + 1 }, () => new Int32Array(n + 1));
  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      dp[i][j] = A[i - 1] === B[j - 1]
        ? dp[i - 1][j - 1] + 1
        : Math.max(dp[i - 1][j], dp[i][j - 1]);
    }
  }
  const ops = [];
  let i = m, j = n;
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && A[i - 1] === B[j - 1]) {
      ops.unshift({ type: 'equal', text: A[i - 1] });
      i--; j--;
    } else if (j > 0 && (i === 0 || dp[i][j - 1] >= dp[i - 1][j])) {
      ops.unshift({ type: 'insert', text: B[j - 1] });
      j--;
    } else {
      ops.unshift({ type: 'delete', text: A[i - 1] });
      i--;
    }
  }
  return ops;
}

function renderDiffSide(ops, side) {
  // side === 'original' → render equal + delete tokens (skip inserts).
  // side === 'final'    → render equal + insert tokens (skip deletes).
  //
  // To keep highlights visually continuous: (1) any `equal` token that is
  // pure whitespace AND sits between two `keep`-type tokens (after skipping
  // the opposite side) is reclassified as `keep` so the wash bridges word
  // boundaries; (2) adjacent ops with the same effective class are merged
  // into a single span so the browser draws one unbroken background.
  const keep = side === 'original' ? 'delete' : 'insert';
  const skip = keep === 'delete' ? 'insert' : 'delete';
  const cls = side === 'original' ? 'report-diff-del' : 'report-diff-ins';

  // Step 1 — bridge whitespace runs between same-class non-skipped ops.
  const isWS = (t) => /^\s+$/.test(t);
  const bridged = ops.map((o) => ({ ...o }));
  for (let i = 0; i < bridged.length; i++) {
    const o = bridged[i];
    if (o.type !== 'equal' || !isWS(o.text)) continue;
    let prev = null;
    for (let j = i - 1; j >= 0; j--) {
      if (bridged[j].type === skip) continue;
      prev = bridged[j];
      break;
    }
    let next = null;
    for (let j = i + 1; j < bridged.length; j++) {
      if (bridged[j].type === skip) continue;
      next = bridged[j];
      break;
    }
    if (prev?.type === keep && next?.type === keep) o.type = keep;
  }

  // Step 2 — merge consecutive runs of the same effective class.
  const out = [];
  let buf = '';
  let bufHighlighted = null;
  const flush = (k) => {
    if (!buf) return;
    out.push(
      bufHighlighted
        ? <span key={k} className={cls}>{buf}</span>
        : <span key={k}>{buf}</span>
    );
    buf = '';
    bufHighlighted = null;
  };
  bridged.forEach((op, i) => {
    if (op.type === skip) return;
    const highlighted = op.type === keep;
    if (bufHighlighted === null || bufHighlighted === highlighted) {
      buf += op.text;
      bufHighlighted = highlighted;
    } else {
      flush(`r-${i}`);
      buf = op.text;
      bufHighlighted = highlighted;
    }
  });
  flush('r-end');
  return out;
}

// Paper §2.1: "delivering the validated content to the educator interface".
// This block renders the artifact the educator is taking out of the
// session — either the post-review text (M1-M3) or the AI-generated
// visual scenes (M4) — so the report doesn't just review flags in a
// vacuum.
function FinalContent({ content }) {
  if (!content) return null;

  if (content.kind === 'multilingual') {
    const stages = Array.isArray(content.stages) ? content.stages : [];
    if (stages.length === 0) return null;
    const original = content.original_text || '';
    return (
      <section className="report-final">
        <h2 className="report-section-title">
          Final transformed content
          <span className="report-section-count">{stages.length} stage{stages.length === 1 ? '' : 's'}</span>
        </h2>
        <div className="report-final-multilingual">
          {stages.map((s) => {
            const integrated = s.integrated_text || '';
            const ops = diffWords(original, integrated);
            const stageLabel = s.stage_name || `Stage ${s.stage_number}`;
            const subLabel = [s.density_target && `density ${s.density_target}`, s.target_language]
              .filter(Boolean).join(' · ');
            return (
              <div key={s.stage_number} className="report-final-multilingual-block">
                <div className="report-final-stage-header">
                  <span className="report-final-stage-name">{stageLabel}</span>
                  {subLabel && <span className="report-final-stage-sub">{subLabel}</span>}
                </div>
                <div className="report-final-columns">
                  <div className="report-final-col">
                    <div className="report-final-col-label">Original</div>
                    <div className="report-final-text">{renderDiffSide(ops, 'original')}</div>
                  </div>
                  <div className="report-final-col after">
                    <div className="report-final-col-label after">After validation</div>
                    <div className="report-final-text">{renderDiffSide(ops, 'final')}</div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </section>
    );
  }

  if (content.kind === 'visual') {
    const scenes = Array.isArray(content.scenes) ? content.scenes : [];
    if (scenes.length === 0) return null;
    const original = content.original_text || '';
    return (
      <section className="report-final">
        <h2 className="report-section-title">
          Final transformed content
          <span className="report-section-count">{scenes.length} scene{scenes.length === 1 ? '' : 's'}</span>
        </h2>
        <div className="visual-scene-list">
          {scenes.map((s, i) => {
            const meta = [];
            if (s.emotional_tone) {
              meta.push({ label: 'Emotional tone', value: s.emotional_tone });
            }
            if (s.pedagogical_rationale) {
              meta.push({ label: 'Pedagogical rationale', value: s.pedagogical_rationale });
            }
            if (Array.isArray(s.symbolic_elements) && s.symbolic_elements.length > 0) {
              meta.push({
                label: 'Symbolic elements',
                value: <span className="visual-scene-tags">
                  {s.symbolic_elements.map((el, j) => (
                    <span key={j} className="visual-scene-tag">{el}</span>
                  ))}
                </span>,
              });
            }
            if (Array.isArray(s.interpretation_questions) && s.interpretation_questions.length > 0) {
              meta.push({
                label: 'Reconstructive prompts',
                value: <ol className="visual-scene-prompts">
                  {s.interpretation_questions.map((q, j) => (<li key={j}>{q}</li>))}
                </ol>,
              });
            }
            return (
              <article key={s.scene_number ?? i} className="visual-scene">
                <header className="visual-scene-header">
                  <span className="visual-scene-eyebrow">Scene {s.scene_number ?? i + 1}</span>
                  {s.narrative_moment && (
                    <h3 className="visual-scene-title">{s.narrative_moment}</h3>
                  )}
                </header>
                <div className="visual-scene-body">
                  {original && (
                    <blockquote className="visual-scene-passage">
                      <p>{original}</p>
                      <cite>Original passage</cite>
                    </blockquote>
                  )}
                  <figure className="visual-scene-figure">
                    {s.image_url ? (
                      <a
                        href={s.image_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        title="Open full-size in a new tab"
                        className="visual-scene-figure-link"
                      >
                        <img
                          src={s.image_url}
                          alt={s.narrative_moment || `Scene ${s.scene_number ?? i + 1}`}
                          loading="lazy"
                        />
                      </a>
                    ) : (
                      <div className="visual-scene-figure-missing">
                        {s.image_url_stripped
                          ? 'Image not retained in long-term storage.'
                          : 'No image generated.'}
                      </div>
                    )}
                  </figure>
                </div>
                {meta.length > 0 && (
                  <dl className="visual-scene-meta">
                    {meta.map((m, j) => (
                      <div key={j} className="visual-scene-meta-row">
                        <dt>{m.label}</dt>
                        <dd>{m.value}</dd>
                      </div>
                    ))}
                  </dl>
                )}
              </article>
            );
          })}
        </div>
      </section>
    );
  }

  // Text modules. Two columns — Original (left) and After validation
  // (right) — with inline word-diff highlighting. "After validation" is
  // the educator-approved final when present, falling back to the AI
  // transformation when the panel didn't ship a finalText (e.g., a
  // session reviewed before this wiring landed).
  const original = content.original_text || '';
  const final = content.educator_final_text || content.transformed_text || '';
  if (!original && !final) return null;

  const ops = diffWords(original, final);

  return (
    <section className="report-final">
      <h2 className="report-section-title">Final transformed content</h2>
      <div className="report-final-columns">
        <div className="report-final-col">
          <div className="report-final-col-label">Original</div>
          <div className="report-final-text">{renderDiffSide(ops, 'original')}</div>
        </div>
        <div className="report-final-col after">
          <div className="report-final-col-label after">After validation</div>
          <div className="report-final-text">{renderDiffSide(ops, 'final')}</div>
        </div>
      </div>
    </section>
  );
}

// Compact stats card. Replaces the prior 4-card summary + 3-card breakdown
// trio. Intentionally does NOT show "X of Y" / progress / untouched counts:
// flag totals are misleading as an action denominator because overlapping
// flags (a multi-dimension conflict) collapse into a single educator
// action, so applying one resolution covers several flags. We surface raw
// counts (flag total + action total) as independent facts, not a ratio.
function StatsStrip({ summary }) {
  if (!summary) return null;
  const total = summary.total_flags ?? 0;
  const actioned = summary.actioned ?? 0;

  const byDim = summary.by_dimension && Object.entries(summary.by_dimension);
  const byAction = summary.by_action && Object.entries(summary.by_action);
  const bias = summary.bias_flag_count > 0
    ? ['data', 'representational', 'ideological']
        .filter((c) => (summary.by_bias_category || {})[c] > 0)
    : [];

  return (
    <section className="report-stats">
      <div className="report-stats-headline">
        <div className="report-stats-headline-num">
          <span className="report-stats-num">{total}</span>
          <span className="report-stats-num-label">flag{total === 1 ? '' : 's'}</span>
        </div>
        <div className="report-stats-headline-actions">
          <span className="report-stats-num">{actioned}</span>
          <span className="report-stats-num-label">action{actioned === 1 ? '' : 's'} taken</span>
        </div>
      </div>

      {(byDim?.length || byAction?.length || bias.length) ? (
        <div className="report-stats-breakdown">
          {byDim?.length > 0 && (
            <div className="report-stats-row">
              <span className="report-stats-row-label">By dimension</span>
              <div className="report-stats-chips">
                {byDim.map(([dim, count]) => (
                  <span key={dim} className="report-stats-chip">
                    {DIMENSION_SHORT[dim] || DIMENSION_LABELS[dim] || dim}
                    <strong>{count}</strong>
                  </span>
                ))}
              </div>
            </div>
          )}
          {byAction?.length > 0 && (
            <div className="report-stats-row">
              <span className="report-stats-row-label">By action</span>
              <div className="report-stats-chips">
                {byAction.map(([action, count]) => (
                  <span key={action} className={`report-stats-chip action-${ACTION_VARIANTS[action] || 'neutral'}`}>
                    {ACTION_LABELS[action] || action}
                    <strong>{count}</strong>
                  </span>
                ))}
              </div>
            </div>
          )}
          {bias.length > 0 && (
            <div className="report-stats-row">
              <span
                className="report-stats-row-label"
                title="Paper §2.1 bias taxonomy. A flag with multiple bias mechanisms counts toward each — per-class counts can sum to more than the bias-flagged total."
              >
                By bias
              </span>
              <div className="report-stats-chips">
                {bias.map((c) => (
                  <span key={c} className={`report-stats-chip bias-${c}`}>
                    <span className="report-stats-chip-dot" aria-hidden="true">•</span>
                    {c}
                    <strong>{summary.by_bias_category[c]}</strong>
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : null}
    </section>
  );
}

function ConfidenceBar({ value }) {
  if (value == null || !Number.isFinite(value)) return null;
  // Accept either 0–1 or 0–100; clamp to 0–100 for the bar.
  const pct = Math.max(0, Math.min(100, value <= 1 ? value * 100 : value));
  const rounded = Math.round(pct);
  let tier = 'low';
  if (pct >= 75) tier = 'high';
  else if (pct >= 50) tier = 'mid';
  return (
    <span className={`report-flag-confidence tier-${tier}`} title={`Confidence ${rounded}%`}>
      <span className="report-flag-confidence-track">
        <span className="report-flag-confidence-fill" style={{ width: `${pct}%` }} />
      </span>
      <span className="report-flag-confidence-num">{rounded}%</span>
    </span>
  );
}

function FlagCard({ flag, segmentHasText, theme }) {
  const actionVariant = ACTION_VARIANTS[flag.educator_action] || 'pending';
  const labels = (flag.flag_labels || []).filter(Boolean);
  const additionalIssues = (flag.additional_issues || []).filter(
    (i) => i && (i.description || i.suggestion)
  );
  const isConflict = !!flag.conflict_id && (flag.conflict_dimensions || []).length > 1;

  return (
    <article className={`report-flag report-action-${actionVariant} sev-${flag.severity || 'unknown'} ${isConflict ? 'is-conflict' : ''}`}>
      <header className="report-flag-header">
        <span className="report-flag-dim-chip">
          {DIMENSION_SHORT[flag.dimension] || flag.dimension}
        </span>
        {flag.severity && (
          <span className={`report-flag-severity sev-${flag.severity}`}>{flag.severity}</span>
        )}
        {isConflict && (
          <span
            className="report-flag-conflict-badge"
            title={`Trade-off across ${flag.conflict_dimensions.length} dimensions`}
          >
            ⇄ Trade-off · {flag.conflict_dimensions.length}-way
          </span>
        )}
        <ConfidenceBar value={flag.confidence} />
        <span className="report-flag-span">[{flag.span_start}–{flag.span_end}]</span>
        <span className="report-flag-spacer" />
        <span className={`report-flag-action action-${actionVariant}`}>
          {ACTION_LABELS[flag.educator_action] || flag.educator_action}
        </span>
      </header>

      {labels.length > 0 && (
        <div className="report-flag-labels">
          {labels.map((l) => (
            <span key={l} className="report-flag-label-chip">{humanizeLabel(l)}</span>
          ))}
        </div>
      )}

      <div className="report-flag-body">
        {/* `flagged_text` is hidden when the parent segment shows the full
            quote with highlights — no need to print the same string twice.
            Falls back to showing it when there's no segment text (legacy
            cached reports). */}
        {!segmentHasText && flag.flagged_text && (
          <div className="report-flag-block">
            <span className="report-flag-block-label">Flagged text</span>
            <div className="report-flag-text quoted">"{flag.flagged_text}"</div>
          </div>
        )}

        {flag.description && (
          <div className="report-flag-block">
            <span className="report-flag-block-label">Why EPVL flagged it</span>
            <div className="report-flag-text">
              {flag.description}
              <BiasCategoryChip categories={flag.bias_categories} theme={theme} />
            </div>
          </div>
        )}

        {flag.suggestion && (
          <div className="report-flag-block">
            <span className="report-flag-block-label">EPVL suggestion</span>
            <div className="report-flag-text suggestion">{flag.suggestion}</div>
          </div>
        )}

        {additionalIssues.length > 0 && (
          <div className="report-flag-additional">
            <span className="report-flag-block-label">
              Additional concerns ({additionalIssues.length})
            </span>
            <ul className="report-flag-additional-list">
              {additionalIssues.map((iss, i) => (
                <li key={i} className="report-flag-additional-item">
                  {iss.severity && (
                    <span className={`report-flag-severity sev-${iss.severity}`}>{iss.severity}</span>
                  )}
                  {(iss.flag_labels || []).filter(Boolean).map((l) => (
                    <span key={l} className="report-flag-label-chip subtle">{humanizeLabel(l)}</span>
                  ))}
                  {iss.description && (
                    <div className="report-flag-text">{iss.description}</div>
                  )}
                  {iss.suggestion && (
                    <div className="report-flag-text suggestion">{iss.suggestion}</div>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}

        {flag.educator_applied_text && (
          <div className="report-flag-block">
            <span className="report-flag-block-label">Educator's applied text</span>
            <div className="report-flag-text applied">{flag.educator_applied_text}</div>
          </div>
        )}

        {flag.educator_rationale && (
          <div className="report-flag-block">
            <span className="report-flag-block-label">Rationale</span>
            <div className="report-flag-text">{flag.educator_rationale}</div>
          </div>
        )}

        {(flag.policy_ids || []).length > 0 && (
          <div className="report-flag-policies">
            {flag.policy_ids.map((p) => (
              <span key={p} className="report-flag-policy-pill">{p}</span>
            ))}
          </div>
        )}
      </div>
    </article>
  );
}

// Paper §2.2: "the EPVL surfaces a structured trade-off report. This report
// includes a matrix identifying the conflicting dimensions, severity ratings
// per dimension, a concise textual summary of the tension, and, where
// applicable, alternative reformulations." This is that matrix.
function ConflictMatrix({ conflict }) {
  const dims = conflict.dimensions_involved || [];
  const sevByDim = conflict.severity_by_dimension || {};
  const wayLabel = `${conflict.dimensions_count || dims.length}-way`;
  const categoryLabel = conflict.conflict_category
    ? humanizeLabel(conflict.conflict_category)
    : null;

  return (
    <article
      className={`report-conflict resolvable-${conflict.resolvable ? 'yes' : 'no'} sev-${conflict.max_severity || 'unknown'}`}
    >
      <header className="report-conflict-header">
        <span className="report-conflict-icon" aria-hidden="true">⇄</span>
        <span className="report-conflict-title">
          {wayLabel} trade-off
          {categoryLabel ? <span className="report-conflict-category"> · {categoryLabel}</span> : null}
        </span>
        {conflict.max_severity && (
          <span className={`report-flag-severity sev-${conflict.max_severity}`}>{conflict.max_severity}</span>
        )}
        <span className="report-flag-spacer" />
        <span className={`report-conflict-resolvable ${conflict.resolvable ? 'yes' : 'no'}`}>
          {conflict.resolvable ? 'Resolvable' : 'Needs review'}
        </span>
      </header>

      <table className="report-conflict-table">
        <thead>
          <tr>
            <th>Dimension</th>
            <th>Severity</th>
            <th>Role</th>
          </tr>
        </thead>
        <tbody>
          {dims.map((d) => {
            const sev = sevByDim[d];
            const isPrecedence = conflict.precedence === d;
            return (
              <tr key={d} className={isPrecedence ? 'precedence' : ''}>
                <td>{DIMENSION_LABELS[d] || d}</td>
                <td>
                  {sev ? (
                    <span className={`report-flag-severity sev-${sev}`}>{sev}</span>
                  ) : <span className="report-conflict-na">—</span>}
                </td>
                <td>
                  {isPrecedence
                    ? <span className="report-conflict-role-precedence">Takes precedence</span>
                    : <span className="report-conflict-role-other">Competing</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {conflict.description && (
        <div className="report-conflict-block">
          <span className="report-flag-block-label">Nature of the tension</span>
          <div className="report-flag-text">{conflict.description}</div>
        </div>
      )}

      {conflict.precedence_reasoning && (
        <div className="report-conflict-block">
          <span className="report-flag-block-label">
            Why {DIMENSION_LABELS[conflict.precedence] || conflict.precedence} takes precedence
          </span>
          <div className="report-flag-text">{conflict.precedence_reasoning}</div>
        </div>
      )}

      {conflict.suggested_resolution && (
        <div className="report-conflict-block">
          <span className="report-flag-block-label">Suggested resolution</span>
          <div className="report-flag-text suggestion">{conflict.suggested_resolution}</div>
        </div>
      )}

      {conflict.resolution_rationale && (
        <div className="report-conflict-block">
          <span className="report-flag-block-label">Rationale</span>
          <div className="report-flag-text">{conflict.resolution_rationale}</div>
        </div>
      )}
    </article>
  );
}

function SegmentCard({ group, index, theme }) {
  const actionedCount = group.flags.filter(
    (f) => f.educator_action && f.educator_action !== 'none'
  ).length;
  const total = group.flags.length;
  const allActioned = total > 0 && actionedCount === total;
  // Max severity for the spine color
  const maxSeverity = group.flags.reduce((acc, f) => {
    const r = SEVERITY_RANK[f.severity] ?? 99;
    return r < acc.rank ? { rank: r, sev: f.severity } : acc;
  }, { rank: 99, sev: null }).sev;

  return (
    <section className={`report-segment ${allActioned ? 'all-actioned' : ''} sev-${maxSeverity || 'none'}`}>
      <header className="report-segment-header">
        <div className="report-segment-title-row">
          <span className="report-segment-index">
            {group.scene_number != null ? `Scene ${group.scene_number}` : `Segment ${index + 1}`}
          </span>
          <span className="report-segment-range">
            chars {group.segment_span_start ?? '?'}–{group.segment_span_end ?? '?'}
          </span>
          <span className="report-segment-spacer" />
          <span className={`report-segment-progress ${allActioned ? 'done' : ''}`}>
            {actionedCount} action{actionedCount === 1 ? '' : 's'}
          </span>
        </div>
        {group.segment_text ? (
          <blockquote className="report-segment-text">
            {renderSegmentText(group.segment_text, group.segment_span_start, group.flags)}
          </blockquote>
        ) : null}
      </header>

      {group.conflicts.length > 0 && (
        <div className="report-segment-conflicts">
          <h4 className="report-segment-conflicts-title">
            Cross-dimensional trade-offs
            <span className="report-segment-conflicts-count">{group.conflicts.length}</span>
          </h4>
          {group.conflicts.map((c) => (
            <ConflictMatrix key={c.conflict_id || `${c.overlap_start}-${c.overlap_end}`} conflict={c} />
          ))}
        </div>
      )}

      <div className="report-segment-flags">
        {group.flags.map((f) => (
          <FlagCard key={f.flag_id} flag={f} segmentHasText={!!group.segment_text} theme={theme} />
        ))}
      </div>
    </section>
  );
}

// `onClose` was previously a "back to validation panel" escape hatch but
// reviewed sessions are now terminal — once the report is generated, the
// validation panel is no longer reachable. Only `onBackToList` remains.
export default function ReportView({ jobId, reportsCache, theme, onBackToList }) {
  // Cache hit → render instantly, skip the fetch and the progress animation.
  const cached = reportsCache?.get(jobId) || null;
  const [report, setReport] = useState(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState(null);
  // Asymptotic fake progress — the report endpoint is fast, but the
  // fire-and-forget markReviewed() can take a beat. Give the user a
  // visual sense of motion. Approaches FAKE_TARGET, never reaches it
  // until the real fetch resolves; then snaps to 100.
  const [progress, setProgress] = useState(0);

  useEffect(() => {
    // Cache hit: nothing to do — initial state is already populated.
    if (reportsCache?.get(jobId)) return;

    let cancelled = false;
    let dataReady = null;       // {report,error} once fetch resolves
    let progressDone = false;
    setProgress(0);

    // Minimum visible animation duration so the user actually perceives
    // progress. The report fetch usually returns in <100 ms; without a
    // floor the ring goes 0→100 in a single frame and looks broken.
    const MIN_DURATION_MS = 1400;
    const TICK_MS = 60;
    const start = performance.now();

    const tryFinish = () => {
      if (!progressDone || dataReady === null) return;
      if (cancelled) return;
      if (dataReady.error) setError(dataReady.error);
      else setReport(dataReady.report);
      // Tiny hold on 100% so the ring animation reads as "done" before
      // content swaps in.
      setTimeout(() => { if (!cancelled) setLoading(false); }, 220);
    };

    const tick = setInterval(() => {
      if (cancelled) return;
      const elapsed = performance.now() - start;
      // While data isn't ready, asymptote toward 90%; once ready, race to 100.
      let target;
      if (dataReady === null) {
        // Eased toward 90% over MIN_DURATION_MS
        const t = Math.min(1, elapsed / MIN_DURATION_MS);
        target = Math.round(90 * (1 - Math.pow(1 - t, 2.2)));
      } else {
        // Cover the remaining gap to 100% over the rest of MIN_DURATION_MS
        const t = Math.min(1, elapsed / MIN_DURATION_MS);
        target = Math.round(100 * (1 - Math.pow(1 - t, 2.0)));
      }
      setProgress((p) => Math.max(p, target));
      if (target >= 100) {
        progressDone = true;
        clearInterval(tick);
        tryFinish();
      }
    }, TICK_MS);

    (async () => {
      try {
        // Use the shared cache's fetcher so we dedupe with any in-flight
        // prefetch for this same jobId (e.g. session-list opened, started
        // prefetching, user clicked into the same session before it
        // finished — both calls await the same Promise).
        const data = reportsCache?.fetchOne
          ? await reportsCache.fetchOne(jobId)
          : await (await fetch(`${API}/api/sessions/${jobId}/report`)).json();
        if (!data) throw new Error('Report unavailable');
        dataReady = { report: data, error: null };
      } catch (e) {
        dataReady = { report: null, error: e.message };
      }
      tryFinish();
    })();

    return () => {
      cancelled = true;
      clearInterval(tick);
    };
  }, [jobId]);

  const segments = useMemo(
    () => (report?.flags || report?.conflicts
      ? groupBySegment(report.flags || [], report.conflicts || [])
      : []),
    [report]
  );

  // Synthesis is a long markdown block that restates the per-segment view
  // from a cross-dimensional angle — useful for deep review but redundant
  // at first glance. Default collapsed; users can expand on demand.
  const [synthesisOpen, setSynthesisOpen] = useState(false);

  // Filter mode — 3-way segmented control:
  //   'all'        → every segment
  //   'actioned'   → only segments where ALL flags have been actioned
  //                  (i.e. the segment is fully reviewed)
  //   'unactioned' → only segments with at least one un-actioned flag
  //                  (i.e. the segment still needs work)
  // The two non-'all' modes are nearly complementary, useful late in a
  // review to either zero in on what's left or audit what's been done.
  const [filterMode, setFilterMode] = useState('all');
  const visibleSegments = useMemo(() => {
    const isUn = (f) => !f.educator_action || f.educator_action === 'none';
    if (filterMode === 'unactioned') {
      return segments.filter((g) => (g.flags || []).some(isUn));
    }
    if (filterMode === 'actioned') {
      return segments.filter((g) => {
        const flags = g.flags || [];
        return flags.length > 0 && flags.every((f) => !isUn(f));
      });
    }
    return segments;
  }, [segments, filterMode]);
  const hiddenCount = segments.length - visibleSegments.length;

  const moduleType = report ? moduleTypeFromKindOrModule(report) : null;
  const moduleLabel = MODULE_LABELS[moduleType] || report?.module || 'Session';
  const isM4 = moduleType === 'visual';

  return (
    <div className={`report-overlay ${theme}`}>
      <div className="report-header">
        <button type="button" className="report-back-btn" onClick={onBackToList}>
          ← Back to sessions
        </button>
        <div className="report-title">Session Report</div>
        <div className="report-actions">
          {report && (
            <button type="button" className="report-download-btn"
                    onClick={() => downloadMarkdown(report)}>
              Download .md
            </button>
          )}
        </div>
      </div>

      <div className="report-body">
        {loading && (
          <div className="report-loading">
            <div className="report-loading-ring">
              <svg viewBox="0 0 64 64" className="report-loading-svg" aria-hidden="true">
                <circle className="ring-track" cx="32" cy="32" r="28" />
                <circle
                  className="ring-fill"
                  cx="32" cy="32" r="28"
                  style={{ strokeDashoffset: 175.93 - (175.93 * progress) / 100 }}
                />
              </svg>
              <span className="report-loading-pct">{progress}%</span>
            </div>
            <div className="report-loading-label">Generating report…</div>
            <div className="report-loading-hint">
              Joining EPVL flags with your recorded actions.
            </div>
          </div>
        )}
        {error && <div className="report-error">Could not load report: {error}</div>}
        {report && (
          <>
            <section className="report-meta-card">
              <div className="report-meta-row">
                <div>
                  <div className="report-meta-label">Module</div>
                  <div className="report-meta-value">{moduleLabel}</div>
                </div>
                <div>
                  <div className="report-meta-label">Age</div>
                  <div className="report-meta-value">{report.age ?? '—'}</div>
                </div>
                <div>
                  <div className="report-meta-label">Status</div>
                  <div className="report-meta-value">{report.status}</div>
                </div>
                <div>
                  <div className="report-meta-label">Job ID</div>
                  <div className="report-meta-value mono">{report.job_id?.slice(0, 12)}…</div>
                </div>
              </div>

              {report.timestamps && (
                <ol className="report-timeline">
                  {[
                    { key: 'started_at',     label: 'Started' },
                    { key: 'transformed_at', label: 'Transformed' },
                    { key: 'validated_at',   label: 'Validated' },
                    { key: 'reviewed_at',    label: 'Reviewed' },
                  ].map((step, i, arr) => {
                    const iso = report.timestamps[step.key];
                    const prev = i > 0 ? report.timestamps[arr[i - 1].key] : null;
                    // For the Reviewed row, prefer the educator's active-panel
                    // time over wall-clock validated → reviewed (which would
                    // include every coffee break, lunch, and tab switch).
                    let dur;
                    if (step.key === 'reviewed_at' && report.educator_active_review_ms != null) {
                      dur = fmtDurationMs(report.educator_active_review_ms);
                    } else {
                      dur = fmtDuration(prev, iso);
                    }
                    return (
                      <li key={step.key} className={`report-timeline-step ${iso ? 'reached' : 'pending'}`}>
                        <span className="report-timeline-dot" />
                        <span className="report-timeline-label">{step.label}</span>
                        <span className="report-timeline-time">{fmtAbsolute(iso)}</span>
                        {dur && (
                          <span
                            className="report-timeline-dur"
                            title={step.key === 'reviewed_at' && report.educator_active_review_ms != null
                              ? 'Active time with the validation panel open'
                              : undefined}
                          >+{dur}</span>
                        )}
                      </li>
                    );
                  })}
                </ol>
              )}

              {report.recommendation && (
                <div className="report-recommendation">
                  <strong>Recommendation:</strong> {report.recommendation}
                </div>
              )}
            </section>

            <FinalContent content={report.final_content} />

            <StatsStrip summary={report.summary} />

            {segments.length > 0 ? (
              <section className="report-segments">
                <div className="report-segments-header">
                  <h2 className="report-section-title">
                    {isM4 ? 'Flagged Scenes' : 'Flagged Segments'}
                    <span className="report-section-count">{visibleSegments.length}</span>
                  </h2>
                  {(() => {
                    const filterModes = [
                      { value: 'all',        label: 'All' },
                      { value: 'actioned',   label: 'Actioned' },
                      { value: 'unactioned', label: 'Un-actioned' },
                    ];
                    const activeIndex = Math.max(0, filterModes.findIndex((m) => m.value === filterMode));
                    return (
                      <div
                        className="report-segments-filter"
                        role="radiogroup"
                        aria-label="Filter segments by review state"
                        style={{ '--filter-count': filterModes.length }}
                      >
                        {/* Animated thumb that slides between buttons. Position derived
                            from active index — each step is one button's width, so
                            translateX(activeIndex * 100%) lands the thumb over the
                            active option. CSS handles the easing. */}
                        <span
                          className="report-segments-filter-thumb"
                          style={{ transform: `translateX(${activeIndex * 100}%)` }}
                          aria-hidden="true"
                        />
                        {filterModes.map((opt) => (
                          <button
                            key={opt.value}
                            type="button"
                            role="radio"
                            aria-checked={filterMode === opt.value}
                            className={`report-segments-filter-btn ${filterMode === opt.value ? 'active' : ''}`}
                            onClick={() => setFilterMode(opt.value)}
                          >
                            {opt.label}
                          </button>
                        ))}
                      </div>
                    );
                  })()}
                </div>
                {visibleSegments.length > 0 ? (
                  visibleSegments.map((group, idx) => (
                    <SegmentCard key={group.key} group={group} index={idx} theme={theme} />
                  ))
                ) : (
                  <div className="report-no-flags subtle">
                    <div className="report-no-flags-icon">✓</div>
                    <div className="report-no-flags-title">
                      {filterMode === 'unactioned' ? 'All flags actioned.' : 'No fully-actioned segments yet.'}
                    </div>
                    <div className="report-no-flags-hint">
                      {filterMode === 'unactioned'
                        ? 'Nothing left to review — switch to “All” to see the full list.'
                        : 'Switch to “All” or “Un-actioned” to see the rest.'}
                    </div>
                  </div>
                )}
              </section>
            ) : (
              <div className="report-no-flags">
                <div className="report-no-flags-icon">✓</div>
                <div className="report-no-flags-title">No flags were raised for this session.</div>
                <div className="report-no-flags-hint">Every transformation passed all four EPVL dimensions.</div>
              </div>
            )}

            {report.synthesis && (
              <section className={`report-synthesis ${synthesisOpen ? 'open' : 'collapsed'}`}>
                <button
                  type="button"
                  className="report-synthesis-toggle"
                  onClick={() => setSynthesisOpen((v) => !v)}
                  aria-expanded={synthesisOpen}
                >
                  <span className="report-synthesis-toggle-icon" aria-hidden="true">
                    {synthesisOpen ? '▾' : '▸'}
                  </span>
                  <span className="report-synthesis-toggle-label">
                    Cross-dimensional synthesis
                  </span>
                  <span className="report-synthesis-toggle-hint">
                    {synthesisOpen ? 'Hide deep analysis' : 'Show deep analysis'}
                  </span>
                </button>
                {synthesisOpen && (
                  <div className="report-synthesis-md">
                    <ReactMarkdown>{report.synthesis}</ReactMarkdown>
                  </div>
                )}
              </section>
            )}
          </>
        )}
      </div>
    </div>
  );
}
