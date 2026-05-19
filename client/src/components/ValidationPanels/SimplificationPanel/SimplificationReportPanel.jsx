import React, { useState, useRef, useEffect } from 'react';
import '../styles/ValidationPanel.css';
import '../styles/ValidationPanelLight.css';
import './SimplificationReportPanel.css';

export default function SimplificationReportPanel({
  reportData,
  panelState,
  theme,
  onBack,
  onClose
}) {
  const reportRef = useRef(null);

  // Statistics calculations
  const totalViewedSuggestions = reportData.actions.suggestionApplied + reportData.actions.rejectedSuggestions;
  const stats = {
    totalActions: reportData.actions.totalActions,
    suggestionAcceptanceRate: totalViewedSuggestions > 0
      ? ((reportData.actions.suggestionApplied / totalViewedSuggestions) * 100).toFixed(1)
      : '0.0',
    customEditRate: reportData.metadata.totalSegments > 0
      ? ((reportData.actions.customEdits / reportData.metadata.totalSegments) * 100).toFixed(1)
      : '0.0',
    avgTimePerSegment: reportData.metadata.totalSegments > 0
      ? (reportData.metadata.sessionDuration / reportData.metadata.totalSegments / 1000).toFixed(1)
      : '0.0'
  };

  // Group actions by dimension
  const actionsByDimension = {};
  reportData.actionsLog.forEach(action => {
    const dimensionKey = action.dimension || 'other';
    if (!actionsByDimension[dimensionKey]) {
      actionsByDimension[dimensionKey] = [];
    }
    actionsByDimension[dimensionKey].push(action);
  });

  // Get final action for each flag (most recent action per unique location)
  // Use span-based deduplication: later actions that overlap earlier actions remove the earlier ones
  const getFinalActionsPerFlag = (actionsLog) => {
    // Filter out rejection actions
    const validActions = actionsLog.filter(a => a.actionType !== 'suggestion_rejected');

    // Sort by timestamp (oldest first)
    const sorted = [...validActions].sort((a, b) => a.timestamp - b.timestamp);

    // Helper: Extract span information from an action
    const getActionSpan = (action) => {
      // Segment-level actions affect the entire segment
      if (action.details?.scope === 'full_segment' || action.actionType === 'segment_reverted') {
        // We need to find the segment's span from validation results
        // For now, return null to indicate "full segment" - we'll handle this specially
        return { segmentId: action.segmentId, type: 'full_segment' };
      }

      // Conflict resolutions - treat as full segment for now
      if (action.actionType === 'conflict_resolution') {
        return { segmentId: action.segmentId, type: 'full_segment' };
      }

      // Flag-level actions have flagId in format: seg_XXX_start_end
      if (action.details?.flagId) {
        const parts = action.details.flagId.split('_');
        if (parts.length >= 4) {
          const segmentId = parts.slice(0, 2).join('_'); // "seg_000"
          const spanStart = parseInt(parts[parts.length - 2]);
          const spanEnd = parseInt(parts[parts.length - 1]);
          return { segmentId, spanStart, spanEnd, type: 'flag' };
        }
      }

      return null;
    };

    // Helper: Check if span2 overlaps with or contains span1
    const spansOverlap = (span1, span2) => {
      // Different segments don't overlap
      if (span1.segmentId !== span2.segmentId) return false;

      // If span2 is a full segment action, it overlaps everything in that segment
      if (span2.type === 'full_segment') return true;

      // If span1 is full segment and span2 is not, they don't overlap (we already checked above)
      if (span1.type === 'full_segment') return false;

      // Check if the spans overlap (including exact match or containment)
      return !(span1.spanEnd <= span2.spanStart || span1.spanStart >= span2.spanEnd);
    };

    // Build final actions list with span-based deduplication
    const finalActions = [];

    sorted.forEach(action => {
      const actionSpan = getActionSpan(action);

      if (!actionSpan) {
        // Unknown action type, keep it
        finalActions.push(action);
        return;
      }

      // Remove any previous actions that overlap with this action's span
      for (let i = finalActions.length - 1; i >= 0; i--) {
        const prevAction = finalActions[i];
        const prevSpan = getActionSpan(prevAction);

        if (prevSpan && spansOverlap(prevSpan, actionSpan)) {
          finalActions.splice(i, 1);
        }
      }

      // Add the current action
      finalActions.push(action);
    });

    return finalActions;
  };

  // Helper: Sort actions by segment order and span position
  const sortActionsBySegmentOrder = (actions) => {
    return actions.sort((a, b) => {
      // Extract segment numbers for comparison
      const getSegmentNumber = (segmentId) => {
        const match = segmentId?.match(/seg_(\d+)/);
        return match ? parseInt(match[1]) : 0;
      };

      const segNumA = getSegmentNumber(a.segmentId);
      const segNumB = getSegmentNumber(b.segmentId);

      // First, sort by segment number
      if (segNumA !== segNumB) {
        return segNumA - segNumB;
      }

      // Within the same segment, sort by span position
      // Full segment actions should come last within their segment
      const isFullSegmentA = a.details?.scope === 'full_segment' || a.actionType === 'segment_reverted';
      const isFullSegmentB = b.details?.scope === 'full_segment' || b.actionType === 'segment_reverted';

      if (isFullSegmentA && !isFullSegmentB) return 1;
      if (!isFullSegmentA && isFullSegmentB) return -1;

      // For flag-level actions, sort by span start position
      if (a.details?.flagId && b.details?.flagId) {
        const getSpanStart = (flagId) => {
          const parts = flagId.split('_');
          return parts.length >= 4 ? parseInt(parts[parts.length - 2]) : 0;
        };

        const spanStartA = getSpanStart(a.details.flagId);
        const spanStartB = getSpanStart(b.details.flagId);
        return spanStartA - spanStartB;
      }

      // If we can't determine order, keep original timestamp order
      return a.timestamp - b.timestamp;
    });
  };

  // Get final actions for display
  const unsortedActions = getFinalActionsPerFlag(reportData.actionsLog);
  const finalActions = sortActionsBySegmentOrder(unsortedActions);

  // Group actions by segment
  const actionsBySegment = finalActions.reduce((groups, action) => {
    const segmentId = action.segmentId;
    if (!groups[segmentId]) {
      groups[segmentId] = [];
    }
    groups[segmentId].push(action);
    return groups;
  }, {});

  // Helper: Get final segment text from the final edited text
  const getSegmentText = (segmentId, segmentIndex) => {
    // Try to extract segment text from validation results
    if (reportData.validationResults?.dimensions) {
      // Find the segment in any dimension (they should all have the same text)
      for (const dimension of Object.values(reportData.validationResults.dimensions)) {
        if (dimension?.json?.segments) {
          const segment = dimension.json.segments.find(s => s.segment_id === segmentId);
          if (segment) {
            // Get the span positions
            const spanStart = segment.span_start;
            const spanEnd = segment.span_end;
            // Extract from final text
            if (reportData.finalText && spanStart !== undefined && spanEnd !== undefined) {
              return reportData.finalText.substring(spanStart, spanEnd);
            }
            // Fallback to segment text from validation
            return segment.segment_text || segment.segment || 'Segment text not available';
          }
        }
      }
    }
    return 'Segment text not available';
  };

  const handleExportJSON = () => {
    const dataStr = JSON.stringify(reportData, null, 2);
    const dataBlob = new Blob([dataStr], { type: 'application/json' });
    const url = URL.createObjectURL(dataBlob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `module1_report_age${reportData.metadata.age}_${Date.now()}.json`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const handleExportPDF = () => {
    // Use browser print functionality
    window.print();
  };

  const formatTimestamp = (timestamp) => {
    const date = new Date(timestamp);
    return date.toLocaleTimeString();
  };

  const formatDuration = (ms) => {
    const minutes = Math.floor(ms / 60000);
    const seconds = Math.floor((ms % 60000) / 1000);
    return `${minutes}m ${seconds}s`;
  };

  const formatDimensionName = (dimension) => {
    return dimension
      .replace(/_/g, ' ')
      .replace(/\b\w/g, l => l.toUpperCase());
  };

  // Auto-save report to backend
  useEffect(() => {
    const saveToBackend = async () => {
      try {
        const response = await fetch('http://localhost:5000/api/save-report', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            moduleType: 'simplification',
            reportData: reportData
          })
        });
        const result = await response.json();
        console.log('Report saved to backend:', result);
      } catch (error) {
        console.error('Failed to save report to backend:', error);
      }
    };

    saveToBackend();
  }, [reportData]);

  return (
    <div className="validation-panel-overlay">
      <div className={`validation-panel-container ${theme} report-mode`}>

        {/* Print-only title */}
        <div className="print-only-title">
          <h1>Activity Report - Text Simplification</h1>
          <p>Age: {reportData.metadata.age} | Date: {new Date(reportData.metadata.sessionEndTime).toLocaleDateString()}</p>
        </div>

        {/* Header */}
        <div className="validation-panel-header-container">
          <div className="validation-panel-header-left">
            <h2>Activity Report - Text Simplification</h2>
          </div>
          <div className="validation-panel-header-right">
            <button onClick={onBack} className="back-button">
              ← Back to Validation
            </button>
            <button onClick={handleExportJSON} className="export-button">
              Export JSON
            </button>
            <button onClick={handleExportPDF} className="export-button">
              Export PDF
            </button>
            <button onClick={onClose} className="close-button">
              ✕ Close
            </button>
          </div>
        </div>

        {/* Report Content */}
        <div className="report-content" ref={reportRef}>

          {/* Session Summary */}
          <section className="report-section">
            <h3>Session Summary</h3>
            <div className="stats-grid">
              <div className="stat-card">
                <div className="stat-value">{formatDuration(reportData.metadata.sessionDuration)}</div>
                <div className="stat-label">Total Time</div>
              </div>
              <div className="stat-card">
                <div className="stat-value">
                  {reportData.metadata.editedSegments}/{reportData.metadata.totalSegments}
                </div>
                <div className="stat-label">Segments Edited</div>
              </div>
              <div className="stat-card">
                <div className="stat-value">{stats.totalActions}</div>
                <div className="stat-label">Total Actions</div>
              </div>
              <div className="stat-card">
                <div className="stat-value">{stats.avgTimePerSegment}s</div>
                <div className="stat-label">Avg. Time/Segment</div>
              </div>
            </div>
          </section>

          {/* Action Breakdown */}
          <section className="report-section">
            <h3>Action Breakdown</h3>
            <div className="action-breakdown">
              <div className="action-type-row">
                <span className="action-type-label">Suggestions Applied</span>
                <span className="action-type-count">{reportData.actions.suggestionApplied}</span>
                <div
                  className="action-type-bar"
                  style={{
                    width: `${stats.suggestionAcceptanceRate}%`,
                    background: 'rgba(76, 175, 80, 0.2)'
                  }}
                ></div>
              </div>
              <div className="action-type-row">
                <span className="action-type-label">Suggestions Rejected</span>
                <span className="action-type-count">{reportData.actions.rejectedSuggestions}</span>
              </div>
              <div className="action-type-row">
                <span className="action-type-label">Custom Edits</span>
                <span className="action-type-count">{reportData.actions.customEdits}</span>
              </div>
              <div className="action-type-row">
                <span className="action-type-label">Conflict Resolutions</span>
                <span className="action-type-count">{reportData.actions.conflictResolutions}</span>
              </div>
              <div className="action-type-row">
                <span className="action-type-label">Segment Reverts</span>
                <span className="action-type-count">{reportData.actions.segmentReverts}</span>
              </div>
            </div>
          </section>

          {/* Educator Decision Summary */}
          <section className="report-section">
            <h3>Educator Decision Summary</h3>
            <p className="section-description" style={{ marginBottom: '1rem', color: theme === 'light' ? '#666' : '#999' }}>
              Summary of final educator decisions per flag (based on last action taken)
            </p>
            <div className="stats-grid">
              <div className="stat-card">
                <div className="stat-value">
                  {finalActions.filter(a => a.educator_decision?.action === 'accept').length}
                </div>
                <div className="stat-label">AI Suggestions Accepted</div>
              </div>
              <div className="stat-card">
                <div className="stat-value">
                  {finalActions.filter(a => a.educator_decision?.action === 'modify').length}
                </div>
                <div className="stat-label">Modified AI Suggestions</div>
              </div>
              <div className="stat-card">
                <div className="stat-value">
                  {finalActions.filter(a => a.educator_decision?.action === 'override').length}
                </div>
                <div className="stat-label">AI Suggestions Overridden</div>
              </div>
              <div className="stat-card">
                <div className="stat-value">
                  {finalActions.filter(a => a.educator_decision?.rationale && a.educator_decision.rationale.length > 0).length}
                </div>
                <div className="stat-label">Decisions with Rationale</div>
              </div>
            </div>
          </section>

          {/* Final Actions Per Flag */}
          <section className="report-section">
            <h3>Final Actions Taken</h3>
            <p className="section-description" style={{ marginBottom: '1rem', color: theme === 'light' ? '#666' : '#999' }}>
              Changes applied to each segment, grouped by segment order. Shows the final segment text and all modifications made.
            </p>
            {finalActions.length === 0 ? (
              <div className="no-data-message">No actions taken on flags</div>
            ) : (
              <div className="segments-list">
                {Object.keys(actionsBySegment).map((segmentId) => {
                  const actions = actionsBySegment[segmentId];
                  const firstAction = actions[0];
                  const segmentText = getSegmentText(segmentId, firstAction.segmentIndex);

                  return (
                    <div key={segmentId} className="segment-group-card">
                      {/* Segment Header */}
                      <div className="segment-group-header">
                        <h4>Segment {firstAction.segmentIndex + 1}</h4>
                        <div className="segment-final-text">
                          "{segmentText}"
                        </div>
                      </div>

                      {/* Actions for this segment */}
                      <div className="segment-actions-list">
                        {actions.map((action, idx) => (
                          <div key={idx} className="segment-action-item">
                            <div className="intervention-header">
                              <span className={`intervention-type-badge ${action.educator_decision?.action || 'accept'}`}>
                                {action.educator_decision?.action?.toUpperCase() || 'EDITED'}
                              </span>
                              <span className="section-description" style={{ fontSize: '0.875rem', marginBottom: 0 }}>
                                {formatDimensionName(action.dimension)}
                              </span>
                            </div>
                            {action.details?.originalText && (
                              <div className="original-text-block">
                                <div className="block-label">Original Text:</div>
                                <div className="block-content">"{action.details.originalText}"</div>
                              </div>
                            )}
                            {action.educator_decision?.ai_suggestion && (
                              <div className="ai-recommendation">
                                <div className="block-label">AI Suggested:</div>
                                <div className="block-content">"{action.educator_decision.ai_suggestion}"</div>
                              </div>
                            )}
                            {action.details && (
                              <div className="educator-choice">
                                <div className="block-label">Educator Chose:</div>
                                <div className="block-content">"{action.details.newText}"</div>
                              </div>
                            )}
                            {action.educator_decision?.rationale && action.educator_decision.rationale.length > 0 && (
                              <div className="educator-rationale">
                                <div className="block-label">Rationale:</div>
                                <div className="block-content">{action.educator_decision.rationale}</div>
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* Rejected Suggestions */}
          {reportData.rejectedSuggestions.length > 0 && (
            <section className="report-section">
              <h3>Rejected AI Suggestions</h3>
              <div className="rejected-suggestions-list">
                {reportData.rejectedSuggestions.map((rejected, idx) => (
                  <div key={idx} className="rejected-suggestion-card">
                    <div className="rejected-header">
                      <span className="rejected-dimension">
                        {formatDimensionName(rejected.dimension)}
                      </span>
                      <span className="rejected-segment">Segment: {rejected.segmentId}</span>
                    </div>
                    <div className="rejected-details">
                      {rejected.flag && (
                        <>
                          <div className="rejected-flag-labels">
                            {rejected.flag.flag_labels.join(', ')}
                          </div>
                          <div className="rejected-flagged-text">
                            Flagged Text: "{rejected.flag.flagged_text}"
                          </div>
                          <div className="rejected-suggestion">
                            Suggested: "{rejected.flag.suggestion}"
                          </div>
                          <div className="rejected-reason">
                            {rejected.flag.description}
                          </div>
                        </>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Text Comparison */}
          <section className="report-section">
            <h3>Final Text Comparison</h3>
            <div className="text-comparison-grid">
              <div className="comparison-column">
                <h4>Original Text</h4>
                <div className="comparison-text">{reportData.originalText}</div>
              </div>
              <div className="comparison-column">
                <h4>Final Edited Text</h4>
                <div className="comparison-text">{reportData.finalText}</div>
              </div>
            </div>
          </section>

          {/* Standards Alignment */}
          {reportData.validationResults && (() => {
            // Get policy metadata from validation results
            const policyMetadata = reportData.validationResults.metadata?.policy_metadata || {};

            // Extract policy statistics from validation results
            const policyStats = {};

            // Iterate through dimensions to collect policy data
            Object.values(reportData.validationResults.dimensions || {}).forEach(dimension => {
              const segments = dimension.json?.segments || [];
              segments.forEach(segment => {
                (segment.flags || []).forEach(flag => {
                  (flag.policy_ids || []).forEach(policyId => {
                    // Extract policy source (e.g., "unesco" from "unesco.age_appropriate")
                    const policySource = policyId.includes('.') ? policyId.split('.')[0] : policyId;

                    // Find the full policy_id from loaded policies (e.g., "unesco" -> "unesco-ai-ethics")
                    let fullPolicyId = policySource;
                    for (const [pid, name] of Object.entries(policyMetadata)) {
                      if (pid.startsWith(policySource)) {
                        fullPolicyId = pid;
                        break;
                      }
                    }

                    // Get policy name from metadata, or use formatted source as fallback
                    const policyName = policyMetadata[fullPolicyId] ||
                                      policyMetadata[policySource] ||
                                      (policySource === 'default' ? 'Internal Guidelines' :
                                       policySource.toUpperCase() + ' Guidelines');

                    if (!policyStats[fullPolicyId]) {
                      policyStats[fullPolicyId] = {
                        name: policyName,
                        totalFlags: 0,
                        bySeverity: { critical: 0, major: 0, moderate: 0, minor: 0, none: 0 },
                        rules: new Set()
                      };
                    }
                    policyStats[fullPolicyId].totalFlags++;
                    policyStats[fullPolicyId].bySeverity[flag.severity || 'minor']++;
                    if (policyId !== 'default') {
                      policyStats[fullPolicyId].rules.add(policyId);
                    }
                  });
                });
              });
            });

            const hasPolicyData = Object.keys(policyStats).length > 0;

            return hasPolicyData ? (
              <section className="report-section">
                <h3>Alignment with International Standards</h3>
                <p className="section-description" style={{ marginBottom: '1rem', color: theme === 'light' ? '#666' : '#999' }}>
                  This transformation was validated against established educational AI policy frameworks
                </p>
                {Object.entries(policyStats).map(([policyId, stats]) => (
                  <div key={policyId} className="policy-framework-card" style={{
                    marginBottom: '1rem',
                    padding: '1rem',
                    background: theme === 'light' ? 'rgba(99, 102, 241, 0.05)' : 'rgba(99, 102, 241, 0.1)',
                    border: `1px solid ${theme === 'light' ? 'rgba(99, 102, 241, 0.2)' : 'rgba(99, 102, 241, 0.3)'}`,
                    borderRadius: '0.5rem'
                  }}>
                    <h4 style={{ marginTop: 0, marginBottom: '0.75rem', color: theme === 'light' ? '#4f46e5' : '#a5b4fc' }}>
                      {stats.name}
                    </h4>
                    <div style={{ marginBottom: '0.5rem' }}>
                      <strong>Flags raised:</strong> {stats.totalFlags} total (
                      {stats.bySeverity.critical > 0 && `⚫ ${stats.bySeverity.critical} Critical `}
                      {stats.bySeverity.major > 0 && `🔴 ${stats.bySeverity.major} Major `}
                      {stats.bySeverity.moderate > 0 && `🟠 ${stats.bySeverity.moderate} Moderate `}
                      {stats.bySeverity.minor > 0 && `🟡 ${stats.bySeverity.minor} Minor`}
                      )
                    </div>
                    {stats.rules.size > 0 && (
                      <div style={{ marginBottom: '0.5rem' }}>
                        <strong>Rules cited:</strong>
                        <div style={{
                          marginTop: '0.25rem',
                          fontSize: '0.875rem',
                          color: theme === 'light' ? '#666' : '#999',
                          fontFamily: 'monospace'
                        }}>
                          {Array.from(stats.rules).join(', ')}
                        </div>
                      </div>
                    )}
                    <div style={{ fontSize: '0.875rem', color: theme === 'light' ? '#666' : '#999', marginTop: '0.75rem' }}>
                      <strong>Assessment:</strong> {stats.totalFlags === 0 ? 'Full compliance' :
                        stats.bySeverity.critical > 0 ? 'Critical concerns identified - requires immediate attention' :
                        stats.bySeverity.major > 0 ? 'Major concerns identified - revision recommended' :
                        stats.bySeverity.moderate > 0 ? 'Moderate concerns - minor adjustments suggested' :
                        'Minor concerns only - generally aligned with standards'}
                    </div>
                  </div>
                ))}
              </section>
            ) : null;
          })()}

        </div>

      </div>
    </div>
  );
}
