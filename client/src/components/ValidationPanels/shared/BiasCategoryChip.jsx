import React from 'react';
import './BiasCategoryChip.css';

// Paper §2.1 bias taxonomy: data / representational / ideological. Populated by
// Cultural Sensitivity and Ethical Transparency validators when the flag is
// bias-related; an empty array on every other flag.
//
// `categories` is the canonical prop (array). Multi-bias flags (e.g.,
// "the savage natives" → ["data", "representational"]) render multiple
// inline tags side by side, each colored by its class.
//
// `category` is accepted as a fallback for any caller that hasn't migrated
// from the singular field yet.
//
// Two presentation modes:
//   - default ("inline") — small, muted trailing label per class. The colored
//     dot encodes the class; label text stays subordinate to the description.
//   - "chip"             — pill-style badge for places that want strong
//     visual weight.
const INLINE_LABELS = {
  data: 'data bias',
  representational: 'representational bias',
  ideological: 'ideological bias',
};
const CHIP_LABELS = {
  data: 'Data bias',
  representational: 'Representational bias',
  ideological: 'Ideological bias',
};
const TITLES = {
  data: 'Data bias — flagged framing reflects an unmarked default of culturally dominant corpora (paper §2.1).',
  representational: 'Representational bias — flagged text flattens, exoticizes, others, or essentializes a group (paper §2.1).',
  ideological: 'Ideological bias — flagged text imposes a moral or political framing beyond the source (paper §2.1).',
};

function normalizeCategories(categories, category) {
  if (Array.isArray(categories) && categories.length > 0) return categories;
  if (typeof category === 'string' && category) return [category];
  return [];
}

export default function BiasCategoryChip({ categories, category, theme, variant = 'inline' }) {
  const list = normalizeCategories(categories, category)
    .filter((c) => INLINE_LABELS[c]); // drop unknown values
  if (list.length === 0) return null;
  const isChip = variant === 'chip';
  const labels = isChip ? CHIP_LABELS : INLINE_LABELS;
  const baseClass = isChip ? 'bias-category-chip' : 'bias-category-inline';
  return (
    <>
      {list.map((c) => (
        <span
          key={c}
          className={`${baseClass} bias-${c} ${theme || ''}`.trim()}
          title={TITLES[c]}
        >
          {labels[c]}
        </span>
      ))}
    </>
  );
}
