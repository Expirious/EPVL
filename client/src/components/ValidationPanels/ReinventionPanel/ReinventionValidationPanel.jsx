import React from 'react';
import SimplificationValidationPanel from '../SimplificationPanel/SimplificationValidationPanel';

/**
 * M2 — Lexical Reinvention validation panel.
 *
 * After the backend refactor (single-phase strip + EPVL), M2 and M1 share
 * the exact same educator workflow: review flagged issues on a single
 * transformed text, edit via span-based Apply/Custom/Keep-Original, and
 * approve. The only differences (transform name and persistence namespace)
 * are cosmetic, so this panel delegates to the Simplification panel with
 * a distinct `storagePrefix` that isolates its localStorage keys.
 */
export default function ReinventionValidationPanel(props) {
  const strippedText = props.fullResult?.stripped_text;
  return (
    <SimplificationValidationPanel
      {...props}
      transformedText={strippedText ?? props.transformedText}
      storagePrefix="reinvention"
    />
  );
}
