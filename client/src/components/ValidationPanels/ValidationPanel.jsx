import React from 'react';
import SimplificationValidationPanel from './SimplificationPanel/SimplificationValidationPanel';
import ReinventionValidationPanel from './ReinventionPanel/ReinventionValidationPanel';
import MultilingualValidationPanel from './MultilingualPanel/MultilingualValidationPanel';
import VisualRenarrationValidationPanel from './VisualRenarrationPanel/VisualRenarrationValidationPanel';

/**
 * ValidationPanel Router
 *
 * Routes to the appropriate module-specific validation panel based on moduleType.
 * Each module has unique validation requirements and UI layouts.
 */
export default function ValidationPanel({
  originalText,
  transformedText,
  validationResults,
  fullResult,
  moduleType,
  jobId,
  theme,
  onClose,
  onSaveChanges,
  restoredState
}) {
  const props = {
    originalText,
    transformedText,
    validationResults,
    fullResult,
    jobId,
    theme,
    onClose,
    onSaveChanges,
    restoredState
  };

  switch (moduleType) {
    case 'simplification':
      return <SimplificationValidationPanel {...props} />;

    case 'reinvention':
      return <ReinventionValidationPanel {...props} />;

    case 'multilingual':
      return <MultilingualValidationPanel {...props} />;

    case 'visual':
      // Module 4 has different data structure: scenes array instead of single transformed text
      return <VisualRenarrationValidationPanel
        originalText={originalText}
        scenes={fullResult?.scenes || []}
        metadata={fullResult?.metadata || {}}
        fullResult={fullResult}
        jobId={jobId}
        theme={theme}
        onClose={onClose}
        onSaveChanges={onSaveChanges}
      />;

    default:
      return (
        <div style={{ padding: '20px', color: theme === 'dark' ? '#fff' : '#000' }}>
          <h2>Unknown Module Type: {moduleType}</h2>
          <p>No validation panel available for this module.</p>
          <button onClick={onClose}>Close</button>
        </div>
      );
  }
}
