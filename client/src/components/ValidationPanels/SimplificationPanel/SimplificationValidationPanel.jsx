import React, { useState, useEffect, useRef } from 'react';
import '../styles/ValidationPanel.css';
import '../styles/ValidationPanelTextComparison.css';
import '../styles/ValidationPanelDimensions.css';
import '../styles/ValidationPanelTradeoffs.css';
import '../styles/ValidationPanelLight.css';
import PolicyDisclosure from '../shared/PolicyDisclosure';
import BiasCategoryChip from '../shared/BiasCategoryChip';
import { usePersistedState } from '../../../hooks/usePersistedState';
import { logEducatorAction } from '../../../lib/educatorActions';

export default function SimplificationValidationPanel({
  originalText,
  transformedText,
  validationResults,
  fullResult,
  jobId,
  theme,
  onClose,
  onSaveChanges,
  restoredState,
  storagePrefix = 'simplification'
}) {
  // localStorage key namespace — pass a different `storagePrefix` (e.g.
  // 'reinvention') to reuse this panel for another module without sharing
  // state across modules. Per-session edits are isolated by jobId so two
  // concurrent sessions don't overwrite each other's editedText/allFlags.
  const sessionKey = jobId || 'default';
  const K = (suffix) => `epvl:panel:${storagePrefix}:${sessionKey}:${suffix}`;

  // ===== FLAG-BASED STATE MANAGEMENT =====
  const [allFlags, setAllFlags] = usePersistedState(K('allFlags'), []);  // Flat list of all flags ordered by position
  const [currentFlagIndex, setCurrentFlagIndex] = usePersistedState(K('flagIndex'), 0);
  const [flagReviewStatus, setFlagReviewStatus] = usePersistedState(K('reviewStatus'), {});  // Track status per flag
  const [editedText, setEditedText] = usePersistedState(K('editedText'), transformedText);

  // UI State
  const [isCustomMode, setIsCustomMode] = useState(false);  // Toggle between suggestion/custom
  const [customText, setCustomText] = useState('');
  const [educatorRationale, setEducatorRationale] = useState('');
  const [viewMode, setViewMode] = usePersistedState(K('viewMode'), 'validation');  // 'validation' or 'overview'
  const [selectedDimension, setSelectedDimension] = useState(null);  // For multi-dim flags

  // Enhanced Conflicts State (from backend LLM analysis)
  const [conflicts, setConflicts] = useState([]);
  const [conflictStats, setConflictStats] = useState(null);
  const [overallAssessment, setOverallAssessment] = useState(null);

  // Draggable divider state
  const [topPanelHeight, setTopPanelHeight] = usePersistedState(K('dividerPct'), 50);
  const [isDragging, setIsDragging] = useState(false);
  const textComparisonPanelRef = useRef(null);

  // Visibility toggles
  const [isTransformedVisible, setIsTransformedVisible] = useState(true);
  const [isOriginalVisible, setIsOriginalVisible] = useState(true);
  const [savedTopPanelHeight, setSavedTopPanelHeight] = useState(50);

  // History for undo/redo
  const [editHistory, setEditHistory] = usePersistedState(K('editHistory'), []);
  const [redoStack, setRedoStack] = usePersistedState(K('redoStack'), []);

  // Action tracking for reports
  const [actionsLog, setActionsLog] = usePersistedState(K('actionsLog'), []);
  const [sessionStartTime] = useState(Date.now());

  // Track if user has reached the last flag
  const [hasReachedLastFlag, setHasReachedLastFlag] = useState(false);

  // Track which flag dots the educator has navigated to. Persisted so the
  // wrap-around ring (visual record of "I've been here") survives a
  // refresh. Stored as an array because `usePersistedState` is JSON-only;
  // converted to a Set at the call site for O(1) lookup in the render loop.
  const [visitedFlagIdsArr, setVisitedFlagIdsArr] = usePersistedState(K('visitedFlagIds'), []);
  const visitedFlagIdSet = React.useMemo(() => new Set(visitedFlagIdsArr || []), [visitedFlagIdsArr]);

  // Toast message for conflict resolution feedback
  const [resolutionMessage, setResolutionMessage] = useState(null);

  // Trade-offs custom resolution state
  const [isTradeoffCustomMode, setIsTradeoffCustomMode] = useState(false);
  const [tradeoffCustomText, setTradeoffCustomText] = useState('');

  // Trade-offs selected dimension override (issue #6)
  const [selectedTradeoffDimension, setSelectedTradeoffDimension] = useState(null);

  // EPVL card rationale expand toggle in Trade-offs view
  const [isEpvlRationaleExpanded, setIsEpvlRationaleExpanded] = useState(false);
  // EPVL card wipe animation when toggling custom mode
  const [isEpvlWiping, setIsEpvlWiping] = useState(false);
  // Ref so the global footer can call trade-offs apply without prop-drilling through the IIFE
  const tradeoffHandlersRef = useRef({ apply: null });
  // Ref for the custom-mode textarea — used for auto-sizing
  const customTextareaRef = useRef(null);
  // Per-flag custom text storage — survives card switches, undo, EPVL revert, navigation
  const conflictCustomTextsRef = useRef({});

  // Scroll position preservation across view mode switches
  const [viewModeScrollPositions, setViewModeScrollPositions] = useState({});
  const validationContentRef = useRef(null);

  // Synchronized scroll refs
  const transformedScrollRef = useRef(null);
  const originalScrollRef = useRef(null);
  const isScrollSyncing = useRef(false);

  // Refs for keyboard shortcuts (avoid re-registering listeners on every state change)
  const currentFlagIndexRef = useRef(0);
  const totalFlagsRef = useRef(0);
  const isCustomModeRef = useRef(false);
  const customTextRef = useRef('');
  const restoredFromState = useRef(false);

  // Refs for keyboard handler functions (avoid stale closures)
  const handleUndoRef = useRef(null);
  const handleRedoRef = useRef(null);
  const handleApplyRef = useRef(null);
  const navigateToFlagRef = useRef(null);

  // ===== EXTRACT ENHANCED CONFLICTS DATA =====
  useEffect(() => {
    if (fullResult) {
      setConflicts(fullResult.conflicts || []);
      setConflictStats(fullResult.multi_dimensional_stats || {});
      setOverallAssessment(fullResult.overall_assessment || {});
    }
  }, [fullResult]);

  // ===== RESTORE SESSION STATE =====
  useEffect(() => {
    if (restoredState && !restoredFromState.current) {
      restoredFromState.current = true;
      if (restoredState.currentFlagIndex != null) setCurrentFlagIndex(restoredState.currentFlagIndex);
      if (restoredState.editedText != null) setEditedText(restoredState.editedText);
      if (restoredState.flagReviewStatus) setFlagReviewStatus(restoredState.flagReviewStatus);
      if (restoredState.allFlags) setAllFlags(restoredState.allFlags);
      if (restoredState.viewMode) {
        const vm = restoredState.viewMode;
        setViewMode(vm === 'dimensions' || vm === 'tradeoffs' ? 'validation' : vm);
      }
      if (restoredState.selectedDimension !== undefined) setSelectedDimension(restoredState.selectedDimension);
      if (restoredState.editHistory) setEditHistory(restoredState.editHistory);
      if (restoredState.redoStack) setRedoStack(restoredState.redoStack);
      if (restoredState.actionsLog) setActionsLog(restoredState.actionsLog);
      if (restoredState.hasReachedLastFlag != null) setHasReachedLastFlag(restoredState.hasReachedLastFlag);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // ===== HELPER: Check if a flag is part of any conflict =====
  const isFlagInConflict = (flag, conflictsList) => {
    if (!conflictsList || conflictsList.length === 0) return false;

    return conflictsList.some(conflict => {
      // Check if flag overlaps with conflict
      const flagStart = flag.spanStart;
      const flagEnd = flag.spanEnd;
      const conflictStart = conflict.overlap_start;
      const conflictEnd = conflict.overlap_end;

      // Flag overlaps with conflict if there's any intersection
      return flagStart < conflictEnd && flagEnd > conflictStart;
    });
  };

  // ===== EXTRACT ALL FLAGS AND BUILD FLAT LIST =====
  useEffect(() => {
    // Skip extraction if restoring from saved state (allFlags already set)
    if (restoredFromState.current) {
      restoredFromState.current = false;
      return;
    }
    // Skip if allFlags was rehydrated from localStorage — spans in the persisted
    // list reflect prior edits; rebuilding would revert them and break undo
    if (allFlags && allFlags.length > 0) return;
    if (!validationResults || !validationResults.dimensions) return;

    const flagsList = [];

    // Extract all flags from all dimensions
    Object.keys(validationResults.dimensions).forEach(dimensionName => {
      const dimension = validationResults.dimensions[dimensionName];

      if (dimension && dimension.json && dimension.json.segments) {
        dimension.json.segments.forEach(segment => {
          // Extract flags from this segment
          if (segment.flags && segment.flags.length > 0) {
            segment.flags.forEach((flag, flagIndex) => {
              // Check if this exact flag already exists (same span positions)
              // Use a more robust matching that checks for exact or overlapping spans
              const existingFlag = flagsList.find(f =>
                f.spanStart === flag.span_start &&
                f.spanEnd === flag.span_end
              );

              if (existingFlag) {
                // Add this dimension to existing flag (avoid duplicates in dimensions array)
                const dimensionExists = existingFlag.dimensions.some(d => d.name === dimensionName);
                if (!dimensionExists) {
                  existingFlag.dimensions.push({
                    name: dimensionName,
                    severity: flag.severity,
                    flag_labels: flag.flag_labels || [],
                    description: flag.description || '',
                    suggestion: flag.suggestion || '',
                    additional_issues: flag.additional_issues || [],
                    policy_ids: flag.policy_ids || [],
                    policies_resolved: flag.policies_resolved || [],
                    bias_categories: flag.bias_categories || []
                  });
                }
              } else {
                // Create unique flag ID based on span positions only
                const flagId = `flag_${flag.span_start}_${flag.span_end}`;

                // Create new flag entry
                flagsList.push({
                  id: flagId,
                  segmentId: segment.segment_id,
                  segmentSpanStart: segment.span_start,
                  segmentSpanEnd: segment.span_end,
                  spanStart: flag.span_start,
                  spanEnd: flag.span_end,
                  flaggedText: flag.flagged_text || flag.text || '',
                  dimensions: [{
                    name: dimensionName,
                    severity: flag.severity,
                    flag_labels: flag.flag_labels || [],
                    description: flag.description || '',
                    suggestion: flag.suggestion || '',
                    additional_issues: flag.additional_issues || [],
                    policy_ids: flag.policy_ids || [],
                    policies_resolved: flag.policies_resolved || [],
                    bias_categories: flag.bias_categories || []
                  }]
                });
              }
            });
          }
        });
      }
    });

    // Remove any remaining duplicates (safety check)
    const dedupedFlags = [];
    const seenSpans = new Set();

    flagsList.forEach(flag => {
      const spanKey = `${flag.spanStart}-${flag.spanEnd}`;
      if (!seenSpans.has(spanKey)) {
        seenSpans.add(spanKey);
        dedupedFlags.push(flag);
      }
    });

    // ===== FILTER OUT FLAGS THAT ARE PART OF CONFLICTS AND ADD CONFLICT FLAGS =====
    const conflictsList = fullResult?.conflicts || [];

    // Only treat conflicts involving >1 dimension as true conflicts; 1-way "conflicts" fall through as standalone flags
    const trueConflicts = conflictsList.filter(c =>
      c.flags_by_dimension ? Object.keys(c.flags_by_dimension).length > 1 : (c.dimensions_count || 0) > 1
    );

    // Filter out individual flags that are part of any conflict
    const standaloneFlags = dedupedFlags.filter(flag => !isFlagInConflict(flag, trueConflicts));

    // Create synthetic "conflict flags" to represent each conflict
    const conflictFlags = trueConflicts.map((conflict, idx) => {
      // Build dimensions array from conflict data
      const conflictDimensions = [];

      if (conflict.flags_by_dimension) {
        // Use the enhanced backend data
        Object.entries(conflict.flags_by_dimension).forEach(([dimName, flagData]) => {
          conflictDimensions.push({
            name: dimName,
            severity: flagData.severity,
            flag_labels: flagData.flag_labels || [],
            description: flagData.description || '',
            suggestion: flagData.suggestion || '',
            policy_ids: flagData.policy_ids || [],
            policies_resolved: flagData.policies_resolved || [],
            bias_categories: flagData.bias_categories || []
          });
        });
      } else if (conflict.dimensions_involved) {
        // Fallback: use dimensions_involved list
        conflict.dimensions_involved.forEach(dimName => {
          conflictDimensions.push({
            name: dimName,
            severity: conflict.max_severity || 'moderate',
            flag_labels: [],
            description: `Part of ${conflict.dimensions_count}-way conflict`,
            suggestion: conflict.suggested_resolution || '',
            policy_ids: [],
            policies_resolved: []
          });
        });
      }

      return {
        id: `conflict_${conflict.overlap_start}_${conflict.overlap_end}_${idx}`,
        segmentId: conflict.segment_id || '',
        segmentSpanStart: conflict.overlap_start,
        segmentSpanEnd: conflict.overlap_end,
        spanStart: conflict.overlap_start,
        spanEnd: conflict.overlap_end,
        flaggedText: conflict.flagged_text || '',
        originalFlaggedText: conflict.flagged_text || '', // Immutable display label — never updated after edits
        dimensions: conflictDimensions,
        isConflict: true, // Mark as conflict flag
        conflictData: conflict // Store full conflict data for reference
      };
    });

    // Combine standalone flags and conflict flags
    const combinedFlags = [...standaloneFlags, ...conflictFlags];

    // Sort by document position
    combinedFlags.sort((a, b) => {
      if (a.spanStart !== b.spanStart) {
        return a.spanStart - b.spanStart;
      }
      return a.spanEnd - b.spanEnd;
    });

    setAllFlags(combinedFlags);

    // Initialize review status for all flags (use combinedFlags)
    const initialStatus = {};
    combinedFlags.forEach(flag => {
      initialStatus[flag.id] = {
        status: 'unreviewed',  // 'unreviewed' | 'accepted' | 'kept' | 'custom'
        appliedText: null,
        rationale: '',
        dimension: flag.dimensions[0]?.name || 'unknown'  // Default to first dimension
      };
    });
    setFlagReviewStatus(initialStatus);

    // Auto-select first dimension if multi-dimensional
    if (combinedFlags.length > 0 && combinedFlags[0].dimensions.length > 1) {
      setSelectedDimension(combinedFlags[0].dimensions[0].name);
    }

    setViewMode('validation');
  }, [validationResults, fullResult]);

  // ===== GET CURRENT FLAG =====
  const currentFlag = allFlags[currentFlagIndex];
  const totalFlags = allFlags.length;
  const reviewedCount = Object.values(flagReviewStatus).filter(s => s.status !== 'unreviewed').length;

  // Update refs when state changes (for keyboard shortcuts)
  useEffect(() => {
    currentFlagIndexRef.current = currentFlagIndex;
    totalFlagsRef.current = totalFlags;
    isCustomModeRef.current = isCustomMode;
    customTextRef.current = customText;
  }, [currentFlagIndex, totalFlags, isCustomMode, customText]);

  // hasReachedLastFlag is normally flipped to true inside advanceToNextFlag /
  // navigateToFlag — both of which require the user to navigate. With 0 or 1
  // flags those handlers never fire (you're already on the last/only flag),
  // so the Complete button stays hidden forever. Backfill it here.
  useEffect(() => {
    if (totalFlags <= 1 && !hasReachedLastFlag) {
      setHasReachedLastFlag(true);
    }
  }, [totalFlags, hasReachedLastFlag]);

  // Mark the current flag as visited so its dot retains the ring + half-fill
  // after the educator navigates away. Fires whenever the current flag's id
  // changes (initial mount, navigateToFlag, advanceToNextFlag, undo/redo).
  useEffect(() => {
    if (!currentFlag) return;
    setVisitedFlagIdsArr(prev => prev.includes(currentFlag.id) ? prev : [...prev, currentFlag.id]);
  }, [currentFlag?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // ===== DIVIDER DRAGGING LOGIC =====
  useEffect(() => {
    const handleMouseMove = (e) => {
      if (!isDragging || !textComparisonPanelRef.current) return;

      const panel = textComparisonPanelRef.current;
      const rect = panel.getBoundingClientRect();
      const y = e.clientY - rect.top;
      const percentage = (y / rect.height) * 100;

      const constrainedPercentage = Math.min(Math.max(percentage, 10), 90);
      setTopPanelHeight(constrainedPercentage);
    };

    const handleMouseUp = () => {
      setIsDragging(false);
    };

    if (isDragging) {
      document.addEventListener('mousemove', handleMouseMove);
      document.addEventListener('mouseup', handleMouseUp);
      document.body.style.cursor = 'ns-resize';
      document.body.style.userSelect = 'none';
    }

    return () => {
      document.removeEventListener('mousemove', handleMouseMove);
      document.removeEventListener('mouseup', handleMouseUp);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
    };
  }, [isDragging]);

  // ===== TOGGLE PANEL VISIBILITY =====
  const toggleTransformedVisibility = () => {
    if (isTransformedVisible && !isOriginalVisible) return;

    if (isTransformedVisible) {
      setSavedTopPanelHeight(topPanelHeight);
      setTopPanelHeight(0);
      setIsTransformedVisible(false);
    } else {
      setTopPanelHeight(savedTopPanelHeight);
      setIsTransformedVisible(true);
    }
  };

  const toggleOriginalVisibility = () => {
    if (isOriginalVisible && !isTransformedVisible) return;

    if (isOriginalVisible) {
      setSavedTopPanelHeight(topPanelHeight);
      setTopPanelHeight(100);
      setIsOriginalVisible(false);
    } else {
      setTopPanelHeight(savedTopPanelHeight);
      setIsOriginalVisible(true);
    }
  };

  // ===== SYNCHRONIZED PERCENTAGE-BASED SCROLLING =====
  const handleTransformedScroll = () => {
    if (isScrollSyncing.current) return;
    isScrollSyncing.current = true;
    const el = transformedScrollRef.current;
    const target = originalScrollRef.current;
    if (el && target) {
      const maxScroll = el.scrollHeight - el.clientHeight;
      if (maxScroll > 0) {
        const scrollPercent = el.scrollTop / maxScroll;
        const targetMax = target.scrollHeight - target.clientHeight;
        target.scrollTop = scrollPercent * targetMax;
      }
    }
    requestAnimationFrame(() => { isScrollSyncing.current = false; });
  };

  const handleOriginalScroll = () => {
    if (isScrollSyncing.current) return;
    isScrollSyncing.current = true;
    const el = originalScrollRef.current;
    const target = transformedScrollRef.current;
    if (el && target) {
      const maxScroll = el.scrollHeight - el.clientHeight;
      if (maxScroll > 0) {
        const scrollPercent = el.scrollTop / maxScroll;
        const targetMax = target.scrollHeight - target.clientHeight;
        target.scrollTop = scrollPercent * targetMax;
      }
    }
    requestAnimationFrame(() => { isScrollSyncing.current = false; });
  };

  // ===== UPDATE SPAN POSITIONS AFTER TEXT CHANGE =====
  // This function updates spans in a flags array (works on local array, not state)
  const updateSpansAfterEdit = (flagsArray, editedFlagSpanEnd, lengthDifference, excludeFlagId = null) => {
    if (lengthDifference === 0) return flagsArray;

    // Update all flags that come after or overlap the edited position
    return flagsArray.map(flag => {
      // Skip the flag that was already updated manually
      if (excludeFlagId && flag.id === excludeFlagId) return flag;

      let updated = flag;

      // Case 1: Flag starts after the edit - shift both start and end
      if (flag.spanStart >= editedFlagSpanEnd) {
        updated = {
          ...flag,
          spanStart: flag.spanStart + lengthDifference,
          spanEnd: flag.spanEnd + lengthDifference
        };
      } else if (flag.spanEnd > editedFlagSpanEnd) {
        // Case 2: Flag overlaps the edit (starts before, ends after) - shift only end
        updated = {
          ...flag,
          spanEnd: flag.spanEnd + lengthDifference
        };
      } else {
        // Case 3: Flag is entirely before the edit - no change
        return flag;
      }

      // Keep conflictData.overlap_start/end in sync with spanStart/spanEnd
      if (updated.conflictData) {
        const startShift = updated.spanStart - flag.spanStart;
        const endShift = updated.spanEnd - flag.spanEnd;
        const cd = updated.conflictData;
        const updatedCd = {
          ...cd,
          overlap_start: cd.overlap_start + startShift,
          overlap_end: cd.overlap_end + endShift
        };
        // Shift flags_by_dimension spans only in Case 1 (flag entirely after edit).
        // In Case 2 (flag straddles the edit boundary) the per-dimension spans may span
        // across the edit point — leave them for applyResolutionText to resolve precisely.
        if (cd.flags_by_dimension && startShift !== 0) {
          const updatedFbd = {};
          for (const [dimName, dimFlag] of Object.entries(cd.flags_by_dimension)) {
            updatedFbd[dimName] = {
              ...dimFlag,
              span_start: dimFlag.span_start + startShift,
              span_end: dimFlag.span_end + startShift
            };
          }
          updatedCd.flags_by_dimension = updatedFbd;
        }
        updated = { ...updated, conflictData: updatedCd };
      }

      return updated;
    });
  };

  // ===== FIND NESTED FLAGS (parent-child relationships) =====
  const findChildFlags = (parentFlag, allFlagsArray) => {
    return allFlagsArray.filter(flag =>
      flag.id !== parentFlag.id &&
      flag.spanStart >= parentFlag.spanStart &&
      flag.spanEnd <= parentFlag.spanEnd
    );
  };

  // ===== HANDLE APPLY DECISION =====
  const handleApply = () => {
    if (!currentFlag) return;

    // Validate state before proceeding
    if (!editedText || typeof editedText !== 'string') {
      console.error('Invalid editedText state');
      return;
    }

    if (currentFlag.spanStart < 0 || currentFlag.spanEnd > editedText.length || currentFlag.spanStart > currentFlag.spanEnd) {
      console.error('Invalid flag span positions', { spanStart: currentFlag.spanStart, spanEnd: currentFlag.spanEnd, textLength: editedText.length });
      return;
    }

    const textToApply = isTradeoffCustomMode ? (tradeoffCustomText.trim() || getCurrentSuggestion()) : getCurrentSuggestion();

    if (!textToApply && textToApply !== '') {
      console.error('Invalid textToApply');
      return;
    }

    // Extract CURRENT text from document at this flag's position
    const currentTextAtPosition = editedText.substring(currentFlag.spanStart, currentFlag.spanEnd);

    // Find any child flags (nested within this flag)
    const childFlags = findChildFlags(currentFlag, allFlags);

    // Apply parent suggestion directly (child edits are overwritten)
    const finalTextToApply = textToApply;

    // Apply the change to editedText
    const before = editedText.substring(0, currentFlag.spanStart);
    const after = editedText.substring(currentFlag.spanEnd);
    const newText = before + finalTextToApply + after;
    setEditedText(newText);

    // Calculate length difference using CURRENT document state
    const lengthDiff = finalTextToApply.length - currentTextAtPosition.length;

    // Update the current flag's text content and span
    const updatedCurrentFlag = {
      ...currentFlag,
      flaggedText: finalTextToApply,
      spanEnd: currentFlag.spanStart + finalTextToApply.length
    };

    // Update this flag in the array
    let updatedFlags = allFlags.map(f => f.id === currentFlag.id ? updatedCurrentFlag : f);

    // Update child flag positions and text to match new parent content
    const childStatusUpdates = {};
    if (childFlags.length > 0) {
      childFlags.forEach(child => {
        // Calculate child's relative position in the OLD parent
        const relativeStart = child.spanStart - currentFlag.spanStart;
        const relativeEnd = child.spanEnd - currentFlag.spanStart;

        // Calculate new absolute positions
        const newChildStart = currentFlag.spanStart + relativeStart;
        const newChildEnd = currentFlag.spanStart + relativeEnd;

        // Constrain to parent bounds (in case new parent is shorter)
        const constrainedStart = Math.min(newChildStart, currentFlag.spanStart + finalTextToApply.length);
        const constrainedEnd = Math.min(newChildEnd, currentFlag.spanStart + finalTextToApply.length);

        // Extract actual text at new position from document
        const newChildText = constrainedStart < constrainedEnd
          ? newText.substring(constrainedStart, constrainedEnd)
          : '';

        const updatedChild = {
          ...child,
          spanStart: constrainedStart,
          spanEnd: constrainedEnd,
          flaggedText: newChildText
        };

        updatedFlags = updatedFlags.map(f => f.id === child.id ? updatedChild : f);

        // Track child review status reset (will be applied below)
        childStatusUpdates[child.id] = {
          status: 'unreviewed',
          appliedText: null,
          rationale: '',
          dimension: child.dimensions[0].name
        };
      });
    }

    // Then update ALL flags that come after the original end position
    updatedFlags = updateSpansAfterEdit(updatedFlags, currentFlag.spanEnd, lengthDiff, currentFlag.id);

    // Update state once with all changes
    setAllFlags(updatedFlags);

    // Update review status (parent + any affected children)
    const newStatus = {
      ...flagReviewStatus,
      ...childStatusUpdates,
      [currentFlag.id]: {
        status: isTradeoffCustomMode ? 'custom' : 'accepted',
        appliedText: textToApply,
        rationale: '',
        dimension: selectedDimension || currentFlag.dimensions[0].name,
        savedViewMode: 'dimensions',
        savedDimension: selectedDimension || currentFlag.dimensions[0].name,
        savedTradeoffWasCustom: isTradeoffCustomMode,
        savedTradeoffCustomText: isTradeoffCustomMode ? tradeoffCustomText : ''
      }
    };
    setFlagReviewStatus(newStatus);

    // Track action
    const actionRecord = {
      timestamp: Date.now(),
      actionType: isCustomMode ? 'custom_edit' : 'suggestion_applied',
      flagId: currentFlag.id,
      segmentId: currentFlag.segmentId,
      dimension: selectedDimension || currentFlag.dimensions[0].name,
      originalText: currentTextAtPosition,
      appliedText: textToApply,
      rationale: educatorRationale
    };
    setActionsLog(prev => [...prev, actionRecord]);

    // Log to ES so this decision shows up in longitudinal analysis.
    logEducatorAction({
      jobId,
      dimensions: (currentFlag.dimensions || []).map(d => d.name),
      spanStart: currentFlag.spanStart,
      spanEnd: currentFlag.spanEnd,
      action: isCustomMode ? 'custom' : 'apply',
      appliedText: textToApply,
      rationale: educatorRationale,
    });

    // Add to history (store the CURRENT text, not stale flaggedText)
    const editRecord = {
      timestamp: Date.now(),
      flagId: currentFlag.id,
      oldText: currentTextAtPosition,
      newText: textToApply,
      type: isCustomMode ? 'custom' : 'suggestion',
      rationale: educatorRationale,
      dimension: selectedDimension || currentFlag.dimensions[0].name,
      // Saved UI state — used by redo to restore card/custom selection
      savedViewMode: 'dimensions',
      savedDimension: selectedDimension || currentFlag.dimensions[0].name,
      savedIsCustomMode: isCustomMode,
      savedCustomText: isCustomMode ? textToApply : ''
    };
    setEditHistory(prev => [...prev, editRecord]);
    setRedoStack([]);

    // Reset state and advance to next flag
    setEducatorRationale('');
    setIsCustomMode(false);
    setCustomText('');
    advanceToNextFlag();
  };

  // ===== HANDLE KEEP ORIGINAL =====
  const handleKeepOriginal = () => {
    if (!currentFlag) return;

    // Update review status
    const newStatus = {
      ...flagReviewStatus,
      [currentFlag.id]: {
        status: 'kept',
        appliedText: currentFlag.flaggedText,
        rationale: educatorRationale,
        dimension: selectedDimension || currentFlag.dimensions[0].name
      }
    };
    setFlagReviewStatus(newStatus);

    // Track action
    const actionRecord = {
      timestamp: Date.now(),
      actionType: 'kept_original',
      flagId: currentFlag.id,
      segmentId: currentFlag.segmentId,
      dimension: selectedDimension || currentFlag.dimensions[0].name,
      originalText: currentFlag.flaggedText,
      rationale: educatorRationale
    };
    setActionsLog(prev => [...prev, actionRecord]);

    logEducatorAction({
      jobId,
      dimensions: (currentFlag.dimensions || []).map(d => d.name),
      spanStart: currentFlag.spanStart,
      spanEnd: currentFlag.spanEnd,
      action: 'keep_original',
      rationale: educatorRationale,
    });

    // Reset state and advance to next flag
    setEducatorRationale('');
    setIsCustomMode(false);
    setCustomText('');
    advanceToNextFlag();
  };

  // ===== TOGGLE CUSTOM/EPVL MODE =====
  const toggleCustomMode = () => {
    if (isCustomMode) {
      // Switch back to EPVL (suggestion mode)
      setIsCustomMode(false);
      setCustomText('');
    } else {
      // Switch to custom mode - pre-fill with CURRENT flagged text from document
      setIsCustomMode(true);
      if (currentFlag) {
        setCustomText(editedText.substring(currentFlag.spanStart, currentFlag.spanEnd));
      } else {
        setCustomText('');
      }
    }
  };

  // ===== GET CURRENT SUGGESTION =====
  const getCurrentSuggestion = () => {
    if (!currentFlag) return '';

    // Get suggestion from selected dimension, or first dimension
    const dim = currentFlag.dimensions.find(d => d.name === selectedDimension) || currentFlag.dimensions[0];
    return dim.suggestion || '';
  };

  // ===== ADVANCE TO NEXT FLAG =====
  const advanceToNextFlag = () => {
    if (currentFlagIndex < totalFlags - 1) {
      const newIndex = currentFlagIndex + 1;
      setCurrentFlagIndex(newIndex);

      // Check if we've reached the last flag
      if (newIndex === totalFlags - 1) {
        setHasReachedLastFlag(true);
      }

      // Save custom text for current flag before leaving
      const leavingFlag = allFlags[currentFlagIndex];
      if (leavingFlag && tradeoffCustomText) {
        conflictCustomTextsRef.current[leavingFlag.id] = tradeoffCustomText;
      }

      // Reset trade-off state for new flag
      setSelectedTradeoffDimension(null);
      setIsTradeoffCustomMode(false);
      setTradeoffCustomText('');
      setIsEpvlRationaleExpanded(false);

      // Reset dimension selection for new flag
      const nextFlag = allFlags[newIndex];
      if (nextFlag) {
        setSelectedDimension(nextFlag.dimensions[0]?.name);

        setViewMode('validation');
      }
    }
  };

  // ===== NAVIGATE TO FLAG BY INDEX =====
  // overrideSavedStatus: undefined = read from flagReviewStatus (normal nav + undo),
  //                      object    = use this saved state directly (redo)
  const navigateToFlag = (index, overrideSavedStatus = undefined) => {
    if (index >= 0 && index < totalFlags) {
      // Save custom text for current flag before leaving
      const leavingFlag = allFlags[currentFlagIndex];
      if (leavingFlag && tradeoffCustomText) {
        conflictCustomTextsRef.current[leavingFlag.id] = tradeoffCustomText;
      }

      setCurrentFlagIndex(index);

      // Check if we've reached the last flag
      if (index === totalFlags - 1) {
        setHasReachedLastFlag(true);
      }

      setIsTradeoffCustomMode(false);
      setTradeoffCustomText('');
      setIsEpvlRationaleExpanded(false);

      const flag = allFlags[index];
      if (flag) {
        const saved = overrideSavedStatus !== undefined
          ? overrideSavedStatus
          : flagReviewStatus[flag.id];

        if (saved?.savedViewMode === 'tradeoffs') {
          setViewMode('validation');
          setSelectedTradeoffDimension(saved.savedTradeoffDimension ?? null);
          setSelectedDimension(flag.dimensions[0]?.name);
          setIsCustomMode(false);
          setCustomText('');
          if (saved.savedTradeoffWasCustom) {
            setIsTradeoffCustomMode(true);
            setTradeoffCustomText(saved.savedTradeoffCustomText || conflictCustomTextsRef.current[flag.id] || '');
          } else {
            // Restore any persisted custom text even if custom mode wasn't active
            const preserved = conflictCustomTextsRef.current[flag.id];
            if (preserved) setTradeoffCustomText(preserved);
          }
        } else if (saved?.savedViewMode === 'dimensions') {
          setViewMode('validation');
          setSelectedDimension(saved.savedDimension || flag.dimensions[0]?.name);
          setSelectedTradeoffDimension(null);
          if (saved.savedTradeoffWasCustom) {
            setIsTradeoffCustomMode(true);
            setTradeoffCustomText(saved.savedTradeoffCustomText || conflictCustomTextsRef.current[flag.id] || '');
          } else {
            const preserved = conflictCustomTextsRef.current[flag.id];
            if (preserved) setTradeoffCustomText(preserved);
          }
        } else {
          // Unreviewed flag — default behaviour
          setSelectedTradeoffDimension(null);
          setSelectedDimension(flag.dimensions[0]?.name);
          setIsCustomMode(false);
          setCustomText('');
          setViewMode('validation');
          // Restore any persisted custom text
          const preserved = conflictCustomTextsRef.current[flag.id];
          if (preserved) setTradeoffCustomText(preserved);
        }
      }
    }
  };

  // ===== KEEP HANDLER REFS UPDATED =====
  useEffect(() => {
    handleUndoRef.current = handleUndo;
    handleRedoRef.current = handleRedo;
    handleApplyRef.current = handleApply;
    navigateToFlagRef.current = navigateToFlag;
  });

  // ===== KEYBOARD SHORTCUTS =====
  useEffect(() => {
    const handleKeyDown = (e) => {
      // Tab: Cycle through buttons
      if (e.key === 'Tab' && !e.shiftKey) {
        // Let browser handle default tab behavior
        return;
      }

      // Enter: Apply current action
      if (e.key === 'Enter' && e.ctrlKey) {
        e.preventDefault();
        handleApplyRef.current?.();
      }

      // Arrow Left: Previous flag
      if (e.key === 'ArrowLeft' && e.ctrlKey) {
        e.preventDefault();
        if (currentFlagIndexRef.current > 0) {
          navigateToFlagRef.current?.(currentFlagIndexRef.current - 1);
        }
      }

      // Arrow Right: Next flag
      if (e.key === 'ArrowRight' && e.ctrlKey) {
        e.preventDefault();
        if (currentFlagIndexRef.current < totalFlagsRef.current - 1) {
          navigateToFlagRef.current?.(currentFlagIndexRef.current + 1);
        }
      }

      // Ctrl+Z: Undo
      if (e.key === 'z' && e.ctrlKey && !e.shiftKey) {
        e.preventDefault();
        handleUndoRef.current?.();
      }

      // Ctrl+Y: Redo
      if (e.key === 'y' && e.ctrlKey) {
        e.preventDefault();
        handleRedoRef.current?.();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []); // Empty dependencies - only register once

  // ===== UNDO/REDO =====
  const handleUndo = () => {
    if (editHistory.length === 0) return;

    const lastEdit = editHistory[editHistory.length - 1];
    const newHistory = editHistory.slice(0, -1);

    // Revert the text change
    const flag = allFlags.find(f => f.id === lastEdit.flagId);
    if (flag) {
      // Validate state before proceeding
      if (!editedText || typeof editedText !== 'string') {
        console.error('Invalid editedText state in undo');
        return;
      }

      if (flag.spanStart < 0 || flag.spanEnd > editedText.length || flag.spanStart > flag.spanEnd) {
        console.error('Invalid flag span positions in undo', { spanStart: flag.spanStart, spanEnd: flag.spanEnd, textLength: editedText.length });
        return;
      }

      // For conflict resolutions: use the stored applyStart so subspan edits undo correctly.
      // For other types: the edit was at flag.spanStart (full-flag replacement).
      const isConflictResolution = lastEdit.type === 'conflict_resolution' && lastEdit.applyStart !== undefined && lastEdit.newText !== undefined;
      const editStart = isConflictResolution ? lastEdit.applyStart : flag.spanStart;
      const appliedLen = isConflictResolution ? lastEdit.newText.length : (flag.spanEnd - flag.spanStart);
      const editEnd = editStart + appliedLen;

      // Apply the revert at the precise edit position
      const before = editedText.substring(0, editStart);
      const after = editedText.substring(editEnd);
      const newText = before + lastEdit.oldText + after;
      setEditedText(newText);

      const undoLengthDiff = lastEdit.oldText.length - appliedLen;

      // Update the flag's span: start is unchanged (edit is within the span), end shifts by undoLengthDiff
      const newSpanEnd = flag.spanEnd + undoLengthDiff;
      const newFlaggedText = newText.substring(flag.spanStart, newSpanEnd);

      let undoConflictData = flag.conflictData ? {
        ...flag.conflictData,
        overlap_start: flag.spanStart,
        overlap_end: newSpanEnd
        // flagged_text is intentionally not updated — it's a display label, not a span tracker
      } : null;

      // For conflict resolutions, restore flags_by_dimension from the stored pre-apply snapshot
      if (undoConflictData && isConflictResolution && lastEdit.old_flags_by_dimension) {
        // shift accounts for any drift of the conflict flag since the apply (usually 0 for most-recent undo)
        const conflictFlagStartAtApply = lastEdit.conflictFlagSpanStart ?? lastEdit.applyStart;
        const shift = flag.spanStart - conflictFlagStartAtApply;
        const restoredFbd = {};
        for (const [dimName, dimFlag] of Object.entries(lastEdit.old_flags_by_dimension)) {
          restoredFbd[dimName] = { ...dimFlag, span_start: dimFlag.span_start + shift, span_end: dimFlag.span_end + shift };
        }
        undoConflictData.flags_by_dimension = restoredFbd;
      }

      const updatedFlag = {
        ...flag,
        flaggedText: newFlaggedText,
        spanEnd: newSpanEnd,
        ...(undoConflictData ? { conflictData: undoConflictData } : {})
      };

      // Update this flag in the array
      let updatedFlags = allFlags.map(f => f.id === flag.id ? updatedFlag : f);

      // Shift all flags that start at or after the end of the applied text
      updatedFlags = updateSpansAfterEdit(updatedFlags, editEnd, undoLengthDiff, flag.id);

      // Update state once with all changes
      setAllFlags(updatedFlags);

      // Update status — reset edit result but preserve saved UI state (card selection, custom text)
      const existing = flagReviewStatus[flag.id] || {};
      const newStatus = {
        ...flagReviewStatus,
        [flag.id]: {
          status: 'unreviewed',
          appliedText: null,
          rationale: '',
          dimension: flag.dimensions[0].name,
          savedViewMode: existing.savedViewMode,
          savedTradeoffDimension: existing.savedTradeoffDimension,
          savedTradeoffWasCustom: existing.savedTradeoffWasCustom,
          savedTradeoffCustomText: existing.savedTradeoffCustomText,
          savedDimension: existing.savedDimension,
          savedIsCustomMode: existing.savedIsCustomMode,
          savedCustomText: existing.savedCustomText
        }
      };
      setFlagReviewStatus(newStatus);
    }

    setEditHistory(newHistory);
    setRedoStack([...redoStack, lastEdit]);

    // Navigate to the undone flag — read from flagReviewStatus (now has preserved UI state)
    if (flag) {
      const flagIndex = allFlags.findIndex(f => f.id === lastEdit.flagId);
      if (flagIndex !== -1) navigateToFlagRef.current?.(flagIndex);
    }
  };

  const handleRedo = () => {
    if (redoStack.length === 0) return;

    const editToRedo = redoStack[redoStack.length - 1];
    const newRedoStack = redoStack.slice(0, -1);

    // Re-apply the change
    const flag = allFlags.find(f => f.id === editToRedo.flagId);
    if (flag) {
      // Validate state before proceeding
      if (!editedText || typeof editedText !== 'string') {
        console.error('Invalid editedText state in redo');
        return;
      }

      if (flag.spanStart < 0 || flag.spanEnd > editedText.length || flag.spanStart > flag.spanEnd) {
        console.error('Invalid flag span positions in redo', { spanStart: flag.spanStart, spanEnd: flag.spanEnd, textLength: editedText.length });
        return;
      }

      // Extract CURRENT text from document at this flag's position
      const currentTextAtPosition = editedText.substring(flag.spanStart, flag.spanEnd);

      // Apply the redo
      const before = editedText.substring(0, flag.spanStart);
      const after = editedText.substring(flag.spanEnd);
      const newText = before + editToRedo.newText + after;
      setEditedText(newText);

      // Calculate length difference using CURRENT document state
      const lengthDiff = editToRedo.newText.length - currentTextAtPosition.length;

      // Update the flag's text content and span
      const redoSpanEnd = flag.spanStart + editToRedo.newText.length;
      const redoApplyStart = flag.spanStart;
      const redoApplyEnd = flag.spanEnd;
      const redoLengthDiff = editToRedo.newText.length - (redoApplyEnd - redoApplyStart);

      let redoConflictData = flag.conflictData ? {
        ...flag.conflictData,
        overlap_start: flag.spanStart,
        overlap_end: redoSpanEnd
        // flagged_text is intentionally not updated — it's a display label, not a span tracker
      } : null;

      // For conflict resolutions, re-apply the flags_by_dimension forward transformation
      if (redoConflictData && editToRedo.type === 'conflict_resolution' && flag.conflictData.flags_by_dimension) {
        const redoFbd = {};
        for (const [dimName, dimFlag] of Object.entries(flag.conflictData.flags_by_dimension)) {
          let newStart = dimFlag.span_start;
          let newEnd = dimFlag.span_end;
          if (newStart >= redoApplyStart && newStart < redoApplyEnd) {
            newStart = redoApplyStart;
          } else if (newStart >= redoApplyEnd) {
            newStart = newStart + redoLengthDiff;
          }
          if (newEnd > redoApplyStart) {
            if (newEnd <= redoApplyEnd) {
              newEnd = redoApplyStart + editToRedo.newText.length;
            } else {
              newEnd = newEnd + redoLengthDiff;
            }
          }
          redoFbd[dimName] = { ...dimFlag, span_start: newStart, span_end: newEnd };
        }
        redoConflictData.flags_by_dimension = redoFbd;
      }

      const updatedFlag = {
        ...flag,
        flaggedText: editToRedo.newText,
        spanEnd: redoSpanEnd,
        ...(redoConflictData ? { conflictData: redoConflictData } : {})
      };

      // Update this flag in the array
      let updatedFlags = allFlags.map(f => f.id === flag.id ? updatedFlag : f);

      // Then update ALL flags that come after the original end position
      updatedFlags = updateSpansAfterEdit(updatedFlags, flag.spanEnd, lengthDiff, flag.id);

      // Update state once with all changes
      setAllFlags(updatedFlags);

      // Update status (restore original rationale, dimension, and saved UI state for future navigation)
      const newStatus = {
        ...flagReviewStatus,
        [flag.id]: {
          status: editToRedo.type === 'custom' ? 'custom' : 'accepted',
          appliedText: editToRedo.newText,
          rationale: editToRedo.rationale || '',
          dimension: editToRedo.dimension || flag.dimensions[0].name,
          ...(editToRedo.savedViewMode ? {
            savedViewMode: editToRedo.savedViewMode,
            savedDimension: editToRedo.savedDimension,
            savedIsCustomMode: editToRedo.savedIsCustomMode,
            savedCustomText: editToRedo.savedCustomText,
            savedTradeoffDimension: editToRedo.savedTradeoffDimension,
            savedTradeoffWasCustom: editToRedo.savedTradeoffWasCustom,
            savedTradeoffCustomText: editToRedo.savedTradeoffCustomText
          } : {})
        }
      };
      setFlagReviewStatus(newStatus);
    }

    setEditHistory([...editHistory, editToRedo]);
    setRedoStack(newRedoStack);

    // Navigate to the redone flag — pass saved state from edit record directly
    if (flag) {
      const flagIndex = allFlags.findIndex(f => f.id === editToRedo.flagId);
      if (flagIndex !== -1) {
        const savedStatus = editToRedo.savedViewMode ? {
          savedViewMode: editToRedo.savedViewMode,
          savedDimension: editToRedo.savedDimension,
          savedIsCustomMode: editToRedo.savedIsCustomMode,
          savedCustomText: editToRedo.savedCustomText,
          savedTradeoffDimension: editToRedo.savedTradeoffDimension
        } : null;
        navigateToFlagRef.current?.(flagIndex, savedStatus);
      }
    }
  };

  // ===== SAVE & CLOSE =====
  const handleSave = () => {
    // Derive action counts from actionsLog
    const suggestionApplied = actionsLog.filter(a => a.actionType === 'suggestion_applied').length;
    const customEdits = actionsLog.filter(a => a.actionType === 'custom_edit').length;
    const keptOriginal = actionsLog.filter(a => a.actionType === 'kept_original').length;
    const conflictResolutions = actionsLog.filter(a => a.actionType === 'conflict_resolution_applied').length;
    const segmentReverts = actionsLog.filter(a => a.actionType === 'segment_reverted').length;
    const totalActions = suggestionApplied + customEdits + keptOriginal + conflictResolutions + segmentReverts;

    // Build rejectedSuggestions array from kept_original actions
    const rejectedSuggestions = actionsLog
      .filter(a => a.actionType === 'kept_original')
      .map(a => ({
        flagId: a.flagId,
        dimension: a.dimension,
        rationale: a.rationale || '',
        timestamp: a.timestamp
      }));

    const reportData = {
      originalText,
      finalText: editedText,
      validationResults,
      actionsLog,
      rejectedSuggestions,
      flagReviewStatus,
      actions: {
        totalActions,
        suggestionApplied,
        rejectedSuggestions: keptOriginal,
        customEdits,
        conflictResolutions,
        segmentReverts
      },
      metadata: {
        age: fullResult?.age || fullResult?.metadata?.age || '',
        sessionEndTime: Date.now(),
        totalSegments: totalFlags,
        editedSegments: reviewedCount,
        sessionDuration: Date.now() - sessionStartTime
      }
    };

    const panelState = {
      currentFlagIndex,
      editedText,
      flagReviewStatus,
      allFlags,
      viewMode,
      selectedDimension,
      editHistory,
      redoStack,
      actionsLog,
      hasReachedLastFlag
    };

    onSaveChanges({ reportData, panelState });
  };

  // ===== GET DIMENSION DISPLAY NAME =====
  const getDimensionDisplayName = (dimension) => {
    return dimension?.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
  };

  // ===== SEVERITY COLOR =====
  const getSeverityColor = (severity) => {
    const severityMap = {
      'critical': '#dc2626',
      'major': '#ea580c',
      'moderate': '#f59e0b',
      'minor': '#facc15',
      'none': '#10b981'
    };
    return severityMap[severity?.toLowerCase()] || '#6b7280';
  };

  // ===== DIMENSION COLOR SYSTEM =====
  const getDimensionColor = (dimensionName) => {
    const colorMap = {
      'semantic_fidelity': '#3b82f6',        // Blue
      'developmental_appropriateness': '#a855f7', // Purple
      'cultural_sensitivity': '#14b8a6',     // Teal
      'ethical_transparency': '#f97316'      // Orange
    };
    return colorMap[dimensionName] || '#6b7280'; // Gray fallback
  };

  // Short slug used as a CSS class on `.panel-flag-dot` — keeps the
  // dot palette in lockstep with `getDimensionColor` above and the
  // `.dim-<slug>` rules in `ValidationPanel.css`.
  const dimensionSlug = (flag) => {
    if (flag?.isConflict || (flag?.dimensions?.length || 0) > 1) return 'conflict';
    const name = flag?.dimensions?.[0]?.name;
    if (name === 'semantic_fidelity') return 'semantic';
    if (name === 'developmental_appropriateness') return 'developmental';
    if (name === 'cultural_sensitivity') return 'cultural';
    if (name === 'ethical_transparency') return 'ethical';
    return 'semantic'; // safe default
  };

  // ===== SWITCH VIEW MODE WITH SCROLL PRESERVATION =====
  const switchViewMode = (newMode) => {
    // Save current scroll position
    const scrollableEl = validationContentRef.current?.querySelector('.simplification-validation-view, .simplification-tradeoffs-view');
    if (scrollableEl) {
      setViewModeScrollPositions(prev => ({ ...prev, [viewMode]: scrollableEl.scrollTop }));
    }
    setViewMode(newMode);
  };

  // Restore scroll position after view mode change
  useEffect(() => {
    const savedPos = viewModeScrollPositions[viewMode];
    if (savedPos != null) {
      requestAnimationFrame(() => {
        const scrollableEl = validationContentRef.current?.querySelector('.simplification-validation-view, .simplification-tradeoffs-view');
        if (scrollableEl) scrollableEl.scrollTop = savedPos;
      });
    }
  }, [viewMode]); // eslint-disable-line react-hooks/exhaustive-deps

  // Reset scroll positions when navigating to a new flag
  useEffect(() => {
    setViewModeScrollPositions({});
  }, [currentFlagIndex]);

  // Auto-size the custom-mode textarea to fit its content (or placeholder when empty)
  useEffect(() => {
    if (!isTradeoffCustomMode) return;
    const el = customTextareaRef.current;
    if (!el) return;
    // Use height:0 (not 'auto') so scrollHeight reports true content height,
    // not the browser's rows="2" baseline that 'auto' would inherit.
    el.style.height = '0px';
    if (!tradeoffCustomText) {
      // Measure placeholder height by temporarily setting DOM value (not React state)
      const prev = el.value;
      el.value = el.placeholder || ' ';
      el.style.height = el.scrollHeight + 'px';
      el.value = prev;
    } else {
      el.style.height = el.scrollHeight + 'px';
    }
  }, [isTradeoffCustomMode, tradeoffCustomText]);

  // ===== GET FLAG COLOR WITH STATUS VARIATION =====
  // previewDimension: when set, a conflict flag uses this dimension's color instead of conflict pink
  const getFlagColor = (flag, status, previewDimension = null) => {
    const isMultiDimensional = flag.dimensions.length > 1;

    // Multi-dimensional flags (conflicts/trade-offs) get a special conflict color
    const conflictColor = '#ec4899'; // Bright pink/magenta for conflicts

    // Get the color: conflict color for multi-dim, dimension color for single-dim
    let baseColor;
    if (isMultiDimensional && previewDimension) {
      // Preview mode: show dimension-specific color for the selected dimension
      baseColor = getDimensionColor(previewDimension);
    } else if (isMultiDimensional) {
      baseColor = conflictColor;
    } else {
      const primaryDimension = flag.dimensions[0]?.name;
      baseColor = getDimensionColor(primaryDimension);
    }

    // Status affects opacity and brightness
    const statusConfig = {
      'unreviewed': {
        opacity: isMultiDimensional ? 0.5 : 0.4,    // Higher opacity for conflicts
        brightness: 1.0
      },
      'accepted': {
        opacity: isMultiDimensional ? 0.4 : 0.3,    // Lighter, less opaque
        brightness: 1.3
      },
      'kept': {
        opacity: isMultiDimensional ? 0.6 : 0.5,    // Darker, more opaque
        brightness: 0.7
      },
      'custom': {
        opacity: isMultiDimensional ? 0.5 : 0.45,   // Slightly brighter
        brightness: 1.1
      }
    };

    const config = statusConfig[status] || statusConfig.unreviewed;

    return {
      base: baseColor,
      opacity: config.opacity,
      brightness: config.brightness,
      isMultiDimensional: isMultiDimensional,
      isConflict: isMultiDimensional  // Explicit conflict flag
    };
  };

  // Strip LLM instruction prefixes from dimension suggestions (e.g. "Rewrite it as X" → "X")
  const cleanSuggestion = (text) => {
    if (!text) return text;
    const cleaned = text.trim().replace(
      /^(?:rewrite it as|replace with|change to|use|try|substitute with)[:\s]+["']?/i, ''
    ).replace(/["']$/, '').trim();
    return cleaned;
  };

  // ===== RENDER HIGHLIGHTED TEXT WITH BOUNDARY-BASED NESTED SPANS =====
  const renderHighlightedText = (text, isTransformed = true) => {
    // For original text, just return plain text (no highlighting)
    if (!isTransformed) {
      return text;
    }

    // For transformed text, highlight all flags across the entire document
    if (!currentFlag || allFlags.length === 0) return text;

    // Inject a virtual subspan flag when a dim card is selected and it covers a subspan only
    const extraFlags = [];
    if (currentFlag.isConflict && selectedTradeoffDimension && currentFlag.conflictData) {
      const dimFlagData = currentFlag.conflictData.flags_by_dimension?.[selectedTradeoffDimension];
      if (dimFlagData && (dimFlagData.span_start !== currentFlag.spanStart || dimFlagData.span_end !== currentFlag.spanEnd)) {
        extraFlags.push({
          id: 'virtual-subspan',
          spanStart: dimFlagData.span_start,
          spanEnd: dimFlagData.span_end,
          dimensions: [{ name: selectedTradeoffDimension, severity: dimFlagData.severity }],
          isVirtual: true,
          isConflict: false,
        });
      }
    }

    // Sort flags by span length (longer first) for proper nesting
    const sortedFlags = [...allFlags, ...extraFlags].sort((a, b) => {
      const lengthA = a.spanEnd - a.spanStart;
      const lengthB = b.spanEnd - b.spanStart;
      if (lengthB !== lengthA) {
        return lengthB - lengthA; // Longer spans first (outer layers)
      }
      return a.spanStart - b.spanStart;
    });

    // Collect all boundary points from flags
    const boundaries = new Set();
    sortedFlags.forEach(flag => {
      boundaries.add(flag.spanStart);
      boundaries.add(flag.spanEnd);
    });
    const sortedBoundaries = Array.from(boundaries).sort((a, b) => a - b);

    // Build elements array
    const elements = [];
    let currentPosition = 0;

    // Add text before first flag (if any)
    if (sortedBoundaries.length > 0 && sortedBoundaries[0] > 0) {
      elements.push(
        <span key={`plain-start-${sortedBoundaries[0]}`}>
          {text.substring(0, sortedBoundaries[0])}
        </span>
      );
      currentPosition = sortedBoundaries[0];
    }

    // Process each segment between boundaries
    for (let i = 0; i < sortedBoundaries.length - 1; i++) {
      const segmentStart = sortedBoundaries[i];
      const segmentEnd = sortedBoundaries[i + 1];

      // Find ALL flags that cover this segment (sorted longest to shortest)
      const coveringFlags = sortedFlags.filter(flag =>
        flag.spanStart <= segmentStart && flag.spanEnd >= segmentEnd
      );

      if (coveringFlags.length > 0) {
        // Render nested spans for this segment
        elements.push(
          <React.Fragment key={`segment-${segmentStart}-${segmentEnd}`}>
            {renderNestedSegment(text, segmentStart, segmentEnd, coveringFlags)}
          </React.Fragment>
        );
      } else {
        // Unflagged segment
        elements.push(
          <span key={`plain-${segmentStart}-${segmentEnd}`}>
            {text.substring(segmentStart, segmentEnd)}
          </span>
        );
      }

      currentPosition = segmentEnd;
    }

    // Add text after last flag (if any)
    if (currentPosition < text.length) {
      elements.push(
        <span key={`plain-end-${text.length}`}>
          {text.substring(currentPosition, text.length)}
        </span>
      );
    }

    return <>{elements}</>;
  };

  // Recursively render nested flag spans
  const renderNestedSegment = (text, segmentStart, segmentEnd, coveringFlags) => {
    const segmentText = text.substring(segmentStart, segmentEnd);

    // Base case: no flags, just return text
    if (coveringFlags.length === 0) {
      return segmentText;
    }

    // Get the outermost (longest) flag for this segment
    const outerFlag = coveringFlags[0];
    const status = flagReviewStatus[outerFlag.id]?.status || 'unreviewed';
    const isCurrent = outerFlag.id === currentFlag?.id;

    // Determine if this conflict flag should preview a specific dimension's color.
    // Only apply dim-preview to the full conflict span when the dim's span IS the full span;
    // when the dim has a subspan, a virtual flag handles the subspan highlight instead.
    const previewDimForFull = (() => {
      if (!isCurrent || !outerFlag.isConflict || !selectedTradeoffDimension) return null;
      const dimFlagData = currentFlag?.conflictData?.flags_by_dimension?.[selectedTradeoffDimension];
      if (!dimFlagData) return selectedTradeoffDimension; // no span info, fall back to full preview
      const isSubspan = dimFlagData.span_start !== currentFlag.spanStart || dimFlagData.span_end !== currentFlag.spanEnd;
      return isSubspan ? null : selectedTradeoffDimension;
    })();
    const previewDim = outerFlag.isVirtual ? null : previewDimForFull;
    const colorInfo = getFlagColor(outerFlag, status, previewDim);
    const flagIndex = allFlags.findIndex(f => f.id === outerFlag.id);

    // Calculate z-index based on span length (smaller spans on top)
    // Clamp to ensure positive z-index even for very long spans
    const spanLength = outerFlag.spanEnd - outerFlag.spanStart;
    const zIndex = Math.max(1, Math.min(10000, 10000 - spanLength));

    // Styling
    const brightness = colorInfo.brightness;
    const filter = brightness !== 1.0 ? `brightness(${brightness})` : 'none';
    const isConflict = colorInfo.isConflict && !previewDim; // When previewing a dimension, use solid style
    const borderStyle = 'solid';
    const borderWidth = isCurrent ? '3px' : '2px';

    let boxShadow;
    if (isCurrent) {
      boxShadow = `0 0 12px ${colorInfo.base}80`;
    } else if (isConflict) {
      boxShadow = `0 0 6px ${colorInfo.base}60, inset 0 0 8px ${colorInfo.base}20`;
    } else {
      boxShadow = 'none';
    }

    // Tooltip
    const dimensionList = outerFlag.dimensions.map(d => getDimensionDisplayName(d.name)).join(', ');
    const tooltipText = previewDim
      ? `Previewing: ${getDimensionDisplayName(previewDim)}\nDimensions: ${dimensionList}\nSpan: ${spanLength} chars\nClick to review trade-offs`
      : isConflict
        ? `⚠️ CONFLICT/TRADE-OFF ⚠️\nDimensions: ${dimensionList}\nStatus: ${status}\nSpan: ${spanLength} chars\nClick to review trade-offs`
        : `${getDimensionDisplayName(outerFlag.dimensions[0].name)} - ${status}\nSpan: ${spanLength} chars\nClick to navigate`;

    // Trim whitespace from segment text
    const leadingWhitespace = segmentText.match(/^\s*/)[0];
    const trailingWhitespace = segmentText.match(/\s*$/)[0];
    const trimmedText = segmentText.trim();

    // If all whitespace, don't highlight
    if (trimmedText.length === 0) {
      return segmentText;
    }

    // Check if there are nested flags (smaller flags within this one)
    const nestedFlags = coveringFlags.slice(1); // All flags except the outermost

    // If this is a conflict/trade-off (multi-dimensional), don't render nested flags
    // EXCEPT when a virtual subspan flag is present (dim card selected with narrower span)
    const hasVirtualNested = nestedFlags.some(f => f.isVirtual);
    const content = ((isConflict && !hasVirtualNested) || nestedFlags.length === 0)
      ? trimmedText
      : renderNestedSegment(text, segmentStart, segmentEnd, nestedFlags);

    return (
      <React.Fragment>
        {leadingWhitespace}
        <span
          onClick={(e) => {
            e.stopPropagation();
            e.preventDefault();
            if (!outerFlag.isVirtual) navigateToFlag(flagIndex);
          }}
          className={`simplification-flag-highlight ${isConflict ? 'conflict-flag' : ''}`}
          data-multi-dimensional={colorInfo.isMultiDimensional}
          data-conflict={isConflict}
          data-span-length={spanLength}
          style={{
            position: 'relative',
            backgroundColor: `${colorInfo.base}${Math.round(colorInfo.opacity * 255).toString(16).padStart(2, '0')}`,
            borderBottom: `${borderWidth} ${borderStyle} ${colorInfo.base}`,
            filter: filter,
            zIndex: zIndex,
            cursor: 'pointer',
            transition: 'all 0.2s ease',
            boxShadow: boxShadow,
            fontWeight: isCurrent ? '600' : (isConflict ? '500' : 'normal'),
            textDecoration: 'none',
            textDecorationColor: 'transparent',
            pointerEvents: 'auto',
          }}
          title={tooltipText}
        >
          {content}
        </span>
        {trailingWhitespace}
      </React.Fragment>
    );
  };

  // ===== RENDER =====
  if (totalFlags === 0) {
    return (
      <div className={`validation-panel-overlay ${theme}`}>
        <div className={`validation-panel-container ${theme}`}>
          <div className={`validation-panel-header-container ${theme}`}>
            <div className="validation-panel-header-left">
              <h2 className="simplification-header-title">No Flags Found</h2>
            </div>
            <div className="simplification-header-right">
              <button onClick={onClose} className="simplification-close-button">✕ Close</button>
            </div>
          </div>
          <div className="simplification-no-flags-container">
            <p>No validation flags were found in this text. The transformation appears to be acceptable across all dimensions.</p>
            <button onClick={handleSave} className="complete-button mt-1">
              Complete
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className={`validation-panel-overlay ${theme}`}>
      <div className={`validation-panel-container ${theme}`}>

        {/* Header */}
        <div className={`validation-panel-header-container border-bottom ${theme}`}>
          <div className="validation-panel-header-left">
            <h2 className="simplification-header-title">
              Text Simplification - Validation
            </h2>
          </div>
          <div className="simplification-header-right">
            <div className="simplification-undo-redo-group">
              <button
                onClick={handleUndo}
                disabled={editHistory.length === 0}
                className={`simplification-undo-button ${theme}`}
                title="Undo (Ctrl+Z)"
              >
                ↶ Undo
              </button>
              <button
                onClick={handleRedo}
                disabled={redoStack.length === 0}
                className={`simplification-redo-button ${theme}`}
                title="Redo (Ctrl+Y)"
              >
                ↷ Redo
              </button>
            </div>
            <button
              onClick={onClose}
              className="simplification-close-button"
            >
              ✕ Close
            </button>
          </div>
        </div>


        {/* Main Content Area */}
        <div className="simplification-panel-body">

          {/* Text Comparison Panel - Exactly 50% */}
          <div
            className="simplification-text-comparison"
            ref={textComparisonPanelRef}
            style={{
              borderRight: `1px solid ${theme === 'light' ? '#e5e7eb' : '#374151'}`
            }}
          >
            {/* Transformed Text (Top) - Label always visible */}
            <div
              className="simplification-text-top"
              style={isTransformedVisible ? { flex: topPanelHeight } : {}}
            >
              <div
                className={`simplification-text-label ${theme}`}
                onClick={toggleTransformedVisibility}
                style={{
                  borderBottom: `1px solid ${theme === 'light' ? '#e5e7eb' : '#374151'}`
                }}
              >
                Transformed Text
                {!isTransformedVisible && (
                  <span className="simplification-label-collapse-hint">click to show</span>
                )}
              </div>
              {isTransformedVisible && (
                <div
                  className={`simplification-text-content ${theme}`}
                  ref={transformedScrollRef}
                  onScroll={handleTransformedScroll}
                >
                  {renderHighlightedText(editedText, true)}
                </div>
              )}
              {isTransformedVisible && (
                <div className={`dimension-legend ${theme}`}>
                  <span className="legend-label">Legend:</span>
                  <span className="legend-item">
                    <span className="legend-color-box semantic"></span>
                    <span className={`legend-text ${theme}`}>Semantic</span>
                  </span>
                  <span className="legend-item">
                    <span className="legend-color-box developmental"></span>
                    <span className={`legend-text ${theme}`}>Developmental</span>
                  </span>
                  <span className="legend-item">
                    <span className="legend-color-box cultural"></span>
                    <span className={`legend-text ${theme}`}>Cultural</span>
                  </span>
                  <span className="legend-item">
                    <span className="legend-color-box ethical"></span>
                    <span className={`legend-text ${theme}`}>Ethical</span>
                  </span>
                  <span className="legend-item">
                    <span className="legend-color-box conflict"></span>
                    <span className={`legend-text conflict ${theme}`}>Conflict</span>
                  </span>
                </div>
              )}
            </div>

            {/* Draggable Divider */}
            {isTransformedVisible && isOriginalVisible && (
              <div
                className={`simplification-divider ${theme}`}
                onMouseDown={() => setIsDragging(true)}
              >
                <div className={`simplification-divider-handle ${theme}`}/>
              </div>
            )}

            {/* Original Text (Bottom) - Label always visible */}
            <div
              className="simplification-text-bottom"
              style={isOriginalVisible ? { flex: 100 - topPanelHeight } : {}}
            >
              <div
                className={`simplification-text-label ${theme}`}
                onClick={toggleOriginalVisibility}
                style={{
                  borderBottom: `1px solid ${theme === 'light' ? '#e5e7eb' : '#374151'}`
                }}
              >
                Original Text
                {!isOriginalVisible && (
                  <span className="simplification-label-collapse-hint">click to show</span>
                )}
              </div>
              {isOriginalVisible && (
                <div
                  className={`simplification-text-content ${theme}`}
                  ref={originalScrollRef}
                  onScroll={handleOriginalScroll}
                >
                  {renderHighlightedText(originalText, false)}
                </div>
              )}
            </div>
          </div>

          {/* Validation Content Panel - Exactly 50% */}
          <div className="simplification-validation-content" ref={validationContentRef}>

            {/* View Mode Toggle */}
            <div className={`simplification-view-mode-selector border-bottom ${theme}`}>
              <button
                className={`simplification-view-button ${theme} ${viewMode === 'validation' ? 'active' : ''}`}
                onClick={() => switchViewMode('validation')}
              >
                Validation
              </button>
              {conflicts && conflicts.length > 0 && (
                <button
                  className={`simplification-view-button ${theme} ${viewMode === 'overview' ? 'active' : ''}`}
                  onClick={() => switchViewMode('overview')}
                >
                  Overview
                </button>
              )}
            </div>

            {/* Flag progress strip — shared `.panel-flag-progress`. Each
                dot is tinted by the flag's DIMENSION so it matches the
                in-text highlight's color. Hollow → filled marks reviewed;
                ring + scale marks current. Gives M1/M2 the "where am I
                in the review" affordance that previously only existed on
                M3, with the same color language as the highlights. */}
            {viewMode === 'validation' && totalFlags > 0 && (
              <div className={`panel-flag-progress ${theme}`}>
                <span className="panel-flag-progress-label">Flags</span>
                <div className="panel-flag-progress-dots" role="tablist" aria-label="Flag navigation">
                  {allFlags.map((flag, i) => {
                    const status = flagReviewStatus[flag.id]?.status || 'unreviewed';
                    const isReviewed = status !== 'unreviewed';
                    const isCurrent = i === currentFlagIndex;
                    const isVisited = visitedFlagIdSet.has(flag.id);
                    const dimSlug = dimensionSlug(flag);
                    const sev = (flag.dimensions[0]?.severity || '').toLowerCase();
                    return (
                      <button
                        key={flag.id}
                        type="button"
                        role="tab"
                        aria-selected={isCurrent}
                        className={`panel-flag-dot dim-${dimSlug} ${isCurrent ? 'current' : ''} ${isReviewed ? 'reviewed' : ''} ${isVisited ? 'visited' : ''}`}
                        onClick={() => navigateToFlag(i)}
                        title={`Flag ${i + 1} of ${totalFlags}${flag.isConflict ? ' — conflict' : ` — ${getDimensionDisplayName(flag.dimensions[0]?.name)}`}${sev ? ` (${sev})` : ''}${isReviewed ? ' ✓' : ''}`}
                      />
                    );
                  })}
                </div>
                <span className="panel-flag-progress-counter">
                  {(() => {
                    const r = allFlags.filter(f => (flagReviewStatus[f.id]?.status || 'unreviewed') !== 'unreviewed').length;
                    return `${r} / ${totalFlags} reviewed`;
                  })()}
                </span>
              </div>
            )}

            {/* Dimensions View */}
            {viewMode === 'validation' && currentFlag && !currentFlag.isConflict && (() => {
              const dim = currentFlag.dimensions.find(d => d.name === selectedDimension) || currentFlag.dimensions[0];
              return (
                <div className={`simplification-validation-view ${theme}`}>

                  {/* Multi-dim selector */}
                  {currentFlag.dimensions.length > 1 && (
                    <div className="mb-1">
                      <h4 className={`conflict-section-heading large-margin ${theme}`}>
                        Dimensions ({currentFlag.dimensions.length})
                      </h4>
                      <div className="simplification-dimension-tabs">
                        {currentFlag.dimensions.map(d => (
                          <button
                            key={d.name}
                            className={`simplification-dimension-tab ${theme} ${selectedDimension === d.name ? 'active' : ''}`}
                            onClick={() => setSelectedDimension(d.name)}
                          >
                            {getDimensionDisplayName(d.name)}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Single unified card — same shell as the conflict EPVL card */}
                  <div
                    className={`dimension-perspective-card epvl-card ${isTradeoffCustomMode ? 'priority' : ''} ${isEpvlWiping ? 'wiping' : ''} ${theme}`}
                  >
                    <div className={`epvl-card-body${isEpvlWiping ? ' dimming' : ''}`}>
                      <div className="dimension-perspective-header">
                        <div className={`dimension-perspective-name epvl-label ${theme}`}>
                          {getDimensionDisplayName(dim.name)}
                          {!isTradeoffCustomMode && (
                            <span className="dimension-priority-badge">EPVL</span>
                          )}
                        </div>
                        <span className="conflict-severity-badge" style={{ backgroundColor: getSeverityColor(dim.severity) }}>
                          {dim.severity || 'N/A'}
                        </span>
                      </div>

                      <div className={`conflict-flagged-text ${theme}`} style={{ marginBottom: '0.5rem' }}>
                        <strong>Flagged text:</strong> "{currentFlag.flaggedText}"
                      </div>

                      {dim.description && (
                        <div className={`dimension-perspective-issue ${theme}`}>
                          <strong className={`dimension-perspective-name ${theme}`}>Issue:</strong>{' '}
                          {dim.description}
                          <BiasCategoryChip categories={dim.bias_categories} theme={theme} />
                        </div>
                      )}
                      {dim.additional_issues?.map((ai, idx) => (
                        <div key={idx} className={`dimension-perspective-issue ${theme}`}
                          style={{ marginTop: '0.35rem', paddingTop: '0.35rem', borderTop: `1px dashed ${theme === 'dark' ? '#374151' : '#d1d5db'}` }}>
                          <strong className={`dimension-perspective-name ${theme}`}>Also:</strong> {ai.description}
                        </div>
                      ))}

                      {isTradeoffCustomMode ? (
                        <div className={`dimension-perspective-suggestion ${theme}`}>
                          <strong className={`dimension-perspective-name ${theme}`}>Your Revision:</strong>
                          <textarea
                            ref={customTextareaRef}
                            className={`custom-revision-textarea ${theme}`}
                            style={{ fontFamily: 'inherit', fontSize: 'inherit', lineHeight: 'inherit' }}
                            value={tradeoffCustomText}
                            onChange={e => {
                              setTradeoffCustomText(e.target.value);
                              e.target.style.height = '0px';
                              e.target.style.height = e.target.scrollHeight + 'px';
                            }}
                            placeholder={dim.suggestion || 'Enter your revision…'}
                            onClick={e => e.stopPropagation()}
                          />
                        </div>
                      ) : (
                        <>
                          <div className={`dimension-perspective-suggestion ${theme}`}>
                            <strong className={`dimension-perspective-name ${theme}`}>Suggestion:</strong> "{dim.suggestion || '(No suggestion provided)'}"
                          </div>
                          {dim.additional_issues?.map((ai, idx) => ai.suggestion && (
                            <div key={idx} className={`dimension-perspective-suggestion ${theme}`}
                              style={{ marginTop: '0.25rem', paddingTop: '0.25rem', borderTop: `1px dashed ${theme === 'dark' ? '#374151' : '#d1d5db'}` }}>
                              <strong className={`dimension-perspective-name ${theme}`}>Alt. suggestion:</strong> "{ai.suggestion}"
                            </div>
                          ))}
                        </>
                      )}
                      <PolicyDisclosure policies={dim.policies_resolved} theme={theme} />
                    </div>
                  </div>

                </div>
              );
            })()}

            {/* Conflict flag: show full trade-offs card */}
            {viewMode === 'validation' && currentFlag && currentFlag.isConflict && (
              <div className={`simplification-tradeoffs-view ${theme}`}>
                <h3 className={`simplification-tradeoffs-title ${theme}`}>
                  Cross-Dimensional Conflict Analysis
                </h3>

                {resolutionMessage && (
                  <div className="resolution-applied-status">
                    {resolutionMessage}
                  </div>
                )}

                {(() => {
                  // If current flag IS a conflict flag, use its stored conflict data directly
                  let conflict = null;

                  if (currentFlag.isConflict && currentFlag.conflictData) {
                    // This is a conflict flag - use its embedded conflict data
                    conflict = currentFlag.conflictData;
                  } else {
                    // This is a regular multi-dimensional flag - try to find matching conflict
                    const conflictsList = conflicts || [];

                    // Strategy 1: Exact span match
                    conflict = conflictsList.find(c => {
                      return c.overlap_start === currentFlag.spanStart &&
                             c.overlap_end === currentFlag.spanEnd;
                    });

                    // Strategy 2: Conflict overlaps with flag
                    if (!conflict) {
                      conflict = conflictsList.find(c => {
                        const flagStart = currentFlag.spanStart;
                        const flagEnd = currentFlag.spanEnd;
                        const conflictStart = c.overlap_start;
                        const conflictEnd = c.overlap_end;

                        // Check if they overlap at all
                        return flagStart < conflictEnd && flagEnd > conflictStart;
                      });
                    }

                    // Strategy 3: Text content match (fallback for span mismatches after edits)
                    if (!conflict) {
                      conflict = conflictsList.find(c => {
                        const flagText = (currentFlag.flaggedText || '').trim().toLowerCase();
                        const conflictText = (c.flagged_text || '').trim().toLowerCase();

                        return flagText && conflictText && (
                          flagText === conflictText ||
                          flagText.includes(conflictText) ||
                          conflictText.includes(flagText)
                        );
                      });
                    }

                    // Strategy 4: Match by dimensions involved (if current flag is multi-dimensional)
                    if (!conflict && currentFlag.dimensions.length > 1) {
                      const currentDimensionNames = currentFlag.dimensions.map(d => d.name).sort();
                      conflict = conflictsList.find(c => {
                        const conflictDimensions = (c.dimensions_involved || []).sort();

                        // Check if dimensions match
                        if (currentDimensionNames.length !== conflictDimensions.length) {
                          return false;
                        }

                        // Check if all dimensions are the same
                        return currentDimensionNames.every((dim, idx) => dim === conflictDimensions[idx]);
                      });
                    }
                  }

                  if (!conflict) {
                    return (
                      <div className={`no-conflict-message ${theme}`}>
                        <p>No conflict analysis available for this flag.</p>
                        <p className="no-conflict-subtext">
                          This may be a single-dimension flag or the conflict analysis is not available.
                        </p>
                        <p className={`no-conflict-metadata ${theme}`}>
                          Flag span: {currentFlag.spanStart}-{currentFlag.spanEnd} | Dimensions: {currentFlag.dimensions.length}
                        </p>
                      </div>
                    );
                  }

                  const getCategoryDisplay = (category) => {
                    const categoryMap = {
                      'balancing_fidelity_and_accessibility': 'Meaning vs. Accessibility',
                      'balancing_authenticity_and_readiness': 'Authenticity vs. Readiness',
                      'balancing_accuracy_and_sensitivity': 'Accuracy vs. Sensitivity',
                      'balancing_openness_and_scaffolding': 'Openness vs. Guidance',
                      'balancing_complexity_and_capacity': 'Complexity vs. Capacity',
                      'balancing_representation_and_ethics': 'Representation vs. Ethics'
                    };
                    return categoryMap[category] || category;
                  };

                  return (
                    <>
                      {/* Conflict Header */}
                      <div className={`conflict-header-container ${theme}`}>
                        {/* Row 1: Severity + Conflict Type */}
                        <div className="conflict-badge-row">
                          <span className="conflict-severity-badge" style={{
                            backgroundColor: getSeverityColor(conflict.max_severity)
                          }}>
                            {conflict.max_severity || 'N/A'}
                          </span>
                          <span className={`conflict-dimensions-badge ${theme}`}>
                            {conflict.dimensions_count}-way conflict
                          </span>
                          {conflict.conflict_category && (
                            <span className={`conflict-category-badge ${theme}`}>
                              {getCategoryDisplay(conflict.conflict_category)}
                            </span>
                          )}
                        </div>
                        {/* Row 3: Flagged Text — always shows the original, never mutated */}
                        <div className={`conflict-flagged-text ${theme}`}>
                          <strong>Flagged text:</strong> "{currentFlag.originalFlaggedText || conflict.flagged_text}"
                        </div>
                        {/* Subspan preview: when a dim card is selected and it covers only part of the span */}
                        {(() => {
                          const ft = currentFlag.originalFlaggedText || conflict.flagged_text;
                          const selectedDimFlag = selectedTradeoffDimension
                            ? (currentFlag.conflictData?.flags_by_dimension?.[selectedTradeoffDimension] ?? conflict.flags_by_dimension?.[selectedTradeoffDimension])
                            : null;
                          if (!selectedDimFlag || !ft) return null;
                          // Use currentFlag.spanStart as base — always in sync with the flag's current position
                          const relStart = selectedDimFlag.span_start - currentFlag.spanStart;
                          const relEnd = selectedDimFlag.span_end - currentFlag.spanStart;
                          if (relStart < 0 || relEnd > ft.length || relStart >= relEnd) return null;
                          if (relStart === 0 && relEnd === ft.length) return null; // full span, no preview needed
                          const dimColor = getDimensionColor(selectedTradeoffDimension);
                          return (
                            <div className={`conflict-flagged-text conflict-subspan-preview ${theme}`} style={{ marginTop: '4px' }}>
                              <strong>Affected span:</strong> "
                              {relStart > 0 && <span style={{ opacity: 0.5 }}>{ft.substring(0, relStart)}</span>}
                              <span style={{
                                backgroundColor: `${dimColor}33`,
                                borderBottom: `2px solid ${dimColor}`,
                                padding: '0 1px'
                              }}>{ft.substring(relStart, relEnd)}</span>
                              {relEnd < ft.length && <span style={{ opacity: 0.5 }}>{ft.substring(relEnd)}</span>}
                              "
                            </div>
                          );
                        })()}
                      </div>

                      {/* Compact Conflict Summary — merged analysis + precedence */}
                      <div className={`conflict-summary-compact ${theme}`}>
                        <span className={`conflict-summary-text ${theme}`}>
                          {conflict.description}
                          {conflict.precedence && conflict.precedence_reasoning && (
                            <> <strong>Priority: {getDimensionDisplayName(conflict.precedence)}</strong> — {conflict.precedence_reasoning}</>
                          )}
                        </span>
                      </div>

                      {/* Individual Dimension Validations */}
                      <div className="mb-1">
                        <h4 className={`conflict-section-heading large-margin ${theme}`}>
                          Individual Dimension Perspectives ({conflict.dimensions_involved?.length || 0})
                        </h4>
                        {(() => {
                          // For each dimension involved in the conflict, find its validation
                          const dimensionValidations = [];

                          conflict.dimensions_involved?.forEach(dimName => {
                            // BEST APPROACH: Use the flags_by_dimension data provided by the backend
                            // This is the most reliable since it includes the exact flag data used to generate the conflict
                            if (conflict.flags_by_dimension && conflict.flags_by_dimension[dimName]) {
                              const flagData = conflict.flags_by_dimension[dimName];
                              if (!dimensionValidations.find(d => d.name === dimName)) {
                                dimensionValidations.push({
                                  name: dimName,
                                  severity: flagData.severity,
                                  description: flagData.description || '',
                                  suggestion: flagData.suggestion || '',
                                  flag_labels: flagData.flag_labels || [],
                                  policy_ids: flagData.policy_ids || [],
                                  policies_resolved: flagData.policies_resolved || [],
                                  bias_categories: flagData.bias_categories || []
                                });
                              }
                            } else {
                              // FALLBACK 1: Try to find matching flag in allFlags state
                              const matchingFlag = allFlags.find(flag => {
                                // Check if this flag is from the dimension we're looking for
                                if (!flag.dimensions.some(d => d.name === dimName)) {
                                  return false;
                                }

                                // Check if this flag overlaps with the conflict region
                                const flagStart = flag.spanStart;
                                const flagEnd = flag.spanEnd;
                                const conflictStart = conflict.overlap_start;
                                const conflictEnd = conflict.overlap_end;

                                // Three types of overlap:
                                // 1. Exact match
                                if (flagStart === conflictStart && flagEnd === conflictEnd) {
                                  return true;
                                }

                                // 2. Partial overlap (flag intersects with conflict)
                                if (flagStart < conflictEnd && flagEnd > conflictStart) {
                                  return true;
                                }

                                // 3. Text content match (as fallback)
                                const flagText = (flag.flaggedText || '').trim().toLowerCase();
                                const conflictText = (conflict.flagged_text || '').trim().toLowerCase();
                                if (flagText && conflictText && (
                                  flagText === conflictText ||
                                  flagText.includes(conflictText) ||
                                  conflictText.includes(flagText)
                                )) {
                                  return true;
                                }

                                return false;
                              });

                              if (matchingFlag) {
                                // Found a matching flag - extract the dimension data from it
                                const dimData = matchingFlag.dimensions.find(d => d.name === dimName);
                                if (dimData && !dimensionValidations.find(d => d.name === dimName)) {
                                  dimensionValidations.push({
                                    name: dimName,
                                    severity: dimData.severity,
                                    description: dimData.description || '',
                                    suggestion: dimData.suggestion || '',
                                    flag_labels: dimData.flag_labels || [],
                                    policy_ids: dimData.policy_ids || [],
                                    policies_resolved: dimData.policies_resolved || [],
                                    bias_categories: dimData.bias_categories || []
                                  });
                                }
                              } else {
                                // FALLBACK 2: Search validation results directly
                                const dimensionData = validationResults?.dimensions?.[dimName];
                                if (dimensionData) {
                                  const segments = dimensionData.json?.segments || [];

                                  // Search all segments for ANY flag that overlaps
                                  let foundFlag = null;
                                  for (const segment of segments) {
                                    const flags = segment.flags || [];
                                    for (const flag of flags) {
                                      const flagStart = flag.span_start || 0;
                                      const flagEnd = flag.span_end || 0;

                                      // Check overlap with conflict
                                      if (flagStart < conflict.overlap_end && flagEnd > conflict.overlap_start) {
                                        foundFlag = flag;
                                        break;
                                      }
                                    }
                                    if (foundFlag) break;
                                  }

                                  if (foundFlag && !dimensionValidations.find(d => d.name === dimName)) {
                                    dimensionValidations.push({
                                      name: dimName,
                                      severity: foundFlag.severity,
                                      description: foundFlag.description || '',
                                      suggestion: foundFlag.suggestion || '',
                                      flag_labels: foundFlag.flag_labels || [],
                                      policy_ids: foundFlag.policy_ids || [],
                                      policies_resolved: foundFlag.policies_resolved || [],
                                      bias_categories: foundFlag.bias_categories || []
                                    });
                                  } else {
                                    console.warn(`Could not find flag for dimension ${dimName} at conflict ${conflict.overlap_start}-${conflict.overlap_end}. This may indicate a span mismatch.`);
                                  }
                                } else {
                                  console.warn(`Dimension ${dimName} not found in validationResults`);
                                }
                              }
                            }
                          });

                          // Display each dimension's validation (clickable to select)
                          if (dimensionValidations.length > 0) {
                            const activeDim = selectedTradeoffDimension;
                            const isEpvlSelected = !selectedTradeoffDimension;

                            // Determine what the selected card's suggestion is (for Apply / Custom placeholder)
                            // Use currentFlag.conflictData for spans (kept in sync after edits); raw conflict for suggestion text (unchanging)
                            const selectedSuggestion = isEpvlSelected
                              ? (conflict.suggested_resolution || '')
                              : (conflict.flags_by_dimension?.[activeDim]?.suggestion || '');
                            const selectedDimFlag = !isEpvlSelected
                              ? (currentFlag.conflictData?.flags_by_dimension?.[activeDim] ?? conflict.flags_by_dimension?.[activeDim])
                              : null;

                            // Apply handler
                            const applyResolutionText = (resolutionText, source, customTextEntry = '', useEpvlSpan = false) => {
                              const effectiveDimFlag = useEpvlSpan ? null : selectedDimFlag;
                              // Use currentFlag.spanStart/End for EPVL path — always in sync after external edits.
                              // conflictData.overlap_start/end is only updated by applyResolutionText itself,
                              // not by updateSpansAfterEdit, so it may be stale if a preceding flag was edited.
                              const applyStart = effectiveDimFlag ? effectiveDimFlag.span_start : currentFlag.spanStart;
                              const applyEnd = effectiveDimFlag ? effectiveDimFlag.span_end : currentFlag.spanEnd;

                              if (applyStart === undefined || applyEnd === undefined) return;
                              if (!editedText || typeof editedText !== 'string') return;
                              if (applyStart < 0 || applyEnd > editedText.length || applyStart > applyEnd) return;

                              const currentTextAtPosition = editedText.substring(applyStart, applyEnd);
                              const before = editedText.substring(0, applyStart);
                              const after = editedText.substring(applyEnd);
                              const newText = before + resolutionText + after;
                              setEditedText(newText);

                              const lengthDiff = resolutionText.length - currentTextAtPosition.length;

                              let updatedFlags = allFlags.map(flag => {
                                const flagOverlapsEdit = (flag.spanStart <= applyEnd && flag.spanEnd >= applyStart);
                                let result;

                                if (flagOverlapsEdit) {
                                  let newFlagStart = flag.spanStart;
                                  let newFlagEnd = flag.spanEnd;
                                  if (flag.spanStart >= applyStart && flag.spanStart < applyEnd) {
                                    newFlagStart = applyStart;
                                  }
                                  if (flag.spanEnd > applyStart) {
                                    if (flag.spanEnd <= applyEnd) {
                                      newFlagEnd = applyStart + resolutionText.length;
                                    } else {
                                      newFlagEnd = flag.spanEnd + lengthDiff;
                                    }
                                  }
                                  const constrainedStart = Math.max(0, Math.min(newFlagStart, newText.length));
                                  const constrainedEnd = Math.max(constrainedStart, Math.min(newFlagEnd, newText.length));
                                  result = { ...flag, spanStart: constrainedStart, spanEnd: constrainedEnd, flaggedText: newText.substring(constrainedStart, constrainedEnd) };
                                } else if (flag.spanStart >= applyEnd) {
                                  result = { ...flag, spanStart: flag.spanStart + lengthDiff, spanEnd: flag.spanEnd + lengthDiff };
                                } else {
                                  return flag;
                                }

                                // Keep conflictData in sync for every conflict flag in a single pass
                                if (!result.conflictData) return result;

                                if (result.id === currentFlag.id) {
                                  // Full per-span update for the flag being resolved
                                  const updatedConflictData = {
                                    ...result.conflictData,
                                    overlap_start: result.spanStart,
                                    overlap_end: result.spanEnd
                                  };
                                  if (updatedConflictData.flags_by_dimension) {
                                    const updatedFbd = {};
                                    for (const [dimName, dimFlag] of Object.entries(updatedConflictData.flags_by_dimension)) {
                                      let newStart = dimFlag.span_start;
                                      let newEnd = dimFlag.span_end;
                                      if (newStart >= applyStart && newStart < applyEnd) {
                                        newStart = applyStart;
                                      } else if (newStart >= applyEnd) {
                                        newStart = newStart + lengthDiff;
                                      }
                                      if (newEnd > applyStart) {
                                        if (newEnd <= applyEnd) {
                                          newEnd = applyStart + resolutionText.length;
                                        } else {
                                          newEnd = newEnd + lengthDiff;
                                        }
                                      }
                                      updatedFbd[dimName] = { ...dimFlag, span_start: newStart, span_end: newEnd };
                                    }
                                    updatedConflictData.flags_by_dimension = updatedFbd;
                                  }
                                  return { ...result, conflictData: updatedConflictData };
                                } else {
                                  // For other conflict flags: shift overlap and flags_by_dimension by the
                                  // same amount as spanStart/spanEnd shifted — keeps them in sync
                                  const startShift = result.spanStart - flag.spanStart;
                                  const endShift = result.spanEnd - flag.spanEnd;
                                  const cd = result.conflictData;
                                  const updatedCd = {
                                    ...cd,
                                    overlap_start: cd.overlap_start + startShift,
                                    overlap_end: cd.overlap_end + endShift
                                  };
                                  if (cd.flags_by_dimension && startShift !== 0) {
                                    const updatedFbd = {};
                                    for (const [dimName, dimFlag] of Object.entries(cd.flags_by_dimension)) {
                                      updatedFbd[dimName] = { ...dimFlag, span_start: dimFlag.span_start + startShift, span_end: dimFlag.span_end + startShift };
                                    }
                                    updatedCd.flags_by_dimension = updatedFbd;
                                  }
                                  return { ...result, conflictData: updatedCd };
                                }
                              });
                              setAllFlags(updatedFlags);

                              const newStatus = { ...flagReviewStatus };
                              updatedFlags.forEach(flag => {
                                const overlaps = (flag.spanStart <= applyStart + resolutionText.length && flag.spanEnd >= applyStart);
                                if (overlaps && newStatus[flag.id]) {
                                  const isMainFlag = flag.id === currentFlag.id;
                                  newStatus[flag.id] = {
                                    ...newStatus[flag.id],
                                    status: 'custom',
                                    appliedText: flag.flaggedText,
                                    rationale: `Applied ${source}: ${resolutionText}`,
                                    ...(isMainFlag ? {
                                      savedViewMode: 'tradeoffs',
                                      savedTradeoffDimension: activeDim ?? null,
                                      savedTradeoffWasCustom: !!customTextEntry,
                                      savedTradeoffCustomText: customTextEntry
                                    } : {})
                                  };
                                }
                              });
                              setFlagReviewStatus(newStatus);

                              const conflictId = `conflict_${conflict.overlap_start}_${conflict.overlap_end}_${conflict.dimensions_involved?.join('_')}`;
                              setActionsLog(prev => [...prev, {
                                timestamp: Date.now(), actionType: 'conflict_resolution_applied', conflict_id: conflictId,
                                dimensions: conflict.dimensions_involved, original: currentTextAtPosition,
                                replacement: resolutionText, rationale: source
                              }]);

                              logEducatorAction({
                                jobId,
                                dimensions: conflict.dimensions_involved || [],
                                spanStart: conflict.overlap_start,
                                spanEnd: conflict.overlap_end,
                                action: customTextEntry ? 'custom' : 'apply',
                                appliedText: resolutionText,
                                rationale: source,
                              });

                              setEditHistory(prev => [...prev, {
                                timestamp: Date.now(), flagId: currentFlag.id,
                                oldText: currentTextAtPosition, newText: resolutionText, type: 'conflict_resolution',
                                rationale: source, dimension: activeDim || conflict.dimensions_involved?.[0],
                                applyStart,
                                conflictFlagSpanStart: currentFlag.spanStart,
                                old_flags_by_dimension: conflict.flags_by_dimension ? JSON.parse(JSON.stringify(conflict.flags_by_dimension)) : null,
                                // Saved UI state — used by redo to restore card selection
                                savedViewMode: 'tradeoffs',
                                savedTradeoffDimension: activeDim ?? null,
                                savedTradeoffWasCustom: !!customTextEntry,
                                savedTradeoffCustomText: customTextEntry
                              }]);
                              setRedoStack([]);
                              setResolutionMessage('Resolution applied! Affected flags have been updated.');
                              setTimeout(() => setResolutionMessage(null), 3000);
                              advanceToNextFlag();
                            };

                            // Expose apply handler so the global footer can call it
                            tradeoffHandlersRef.current = {
                              apply: () => {
                                if (isTradeoffCustomMode) {
                                  const enteredText = tradeoffCustomText.trim();
                                  const textToApply = enteredText
                                    || conflict.suggested_resolution
                                    || editedText.substring(conflict.overlap_start, conflict.overlap_end);
                                  const source = enteredText ? 'custom resolution' : 'EPVL resolution';
                                  // Persist custom text so it survives navigation/undo
                                  if (tradeoffCustomText) {
                                    conflictCustomTextsRef.current[currentFlag.id] = tradeoffCustomText;
                                  }
                                  // Always use EPVL conflict span for custom text (not the selected dimension span)
                                  applyResolutionText(textToApply, source, enteredText || textToApply, true);
                                  setIsTradeoffCustomMode(false);
                                  setTradeoffCustomText('');
                                } else {
                                  const source = isEpvlSelected ? 'EPVL resolution' : `${getDimensionDisplayName(activeDim)} suggestion`;
                                  applyResolutionText(
                                    (isEpvlSelected ? selectedSuggestion : cleanSuggestion(selectedSuggestion)) || editedText.substring(conflict.overlap_start, conflict.overlap_end),
                                    source
                                  );
                                }
                              }
                            };

                            return (
                              <>
                                {/* EPVL Synthesized Resolution card — becomes custom input when Custom is active */}
                                <div
                                  className={`dimension-perspective-card clickable ${isEpvlSelected ? 'priority' : ''} epvl-card ${isEpvlWiping ? 'wiping' : ''} ${theme}`}
                                  onClick={() => {
                                    if (isTradeoffCustomMode) {
                                      // Save custom text to ref before exiting custom mode
                                      if (tradeoffCustomText) {
                                        conflictCustomTextsRef.current[currentFlag.id] = tradeoffCustomText;
                                      }
                                      setIsTradeoffCustomMode(false);
                                    }
                                    setSelectedTradeoffDimension(null);
                                  }}
                                >
                                  <div className={`epvl-card-body${isEpvlWiping ? ' dimming' : ''}`}>
                                  {isTradeoffCustomMode ? (
                                    <div className="epvl-card-body-enter">
                                      <div className="dimension-perspective-header">
                                        <div className={`dimension-perspective-name epvl-label ${theme}`}>
                                          Custom Resolution
                                          {isEpvlSelected && <span className="dimension-priority-badge">✓ SELECTED</span>}
                                        </div>
                                      </div>
                                      <textarea
                                        ref={customTextareaRef}
                                        rows={1}
                                        value={tradeoffCustomText}
                                        onChange={(e) => setTradeoffCustomText(e.target.value)}
                                        placeholder={conflict.suggested_resolution || editedText.substring(conflict.overlap_start, conflict.overlap_end)}
                                        className={`tradeoff-custom-textarea ${theme}`}
                                        onClick={(e) => e.stopPropagation()}
                                        autoFocus
                                      />
                                    </div>
                                  ) : (
                                    <>
                                      <div className="dimension-perspective-header">
                                        <div className={`dimension-perspective-name epvl-label ${theme}`}>
                                          EPVL Synthesized Resolution
                                          {isEpvlSelected && (
                                            <span className="dimension-priority-badge">✓ SELECTED</span>
                                          )}
                                        </div>
                                      </div>
                                      <div className={`dimension-perspective-suggestion ${theme}`}>
                                        <strong className={`dimension-perspective-name ${theme}`}>Suggestion:</strong> "{conflict.suggested_resolution || 'No automated suggestion available'}"
                                      </div>
                                      {conflict.resolution_rationale && (
                                        <div
                                          className={`dimension-perspective-issue ${theme}`}
                                          style={{ marginTop: '0.5rem', cursor: 'pointer' }}
                                          onClick={(e) => { e.stopPropagation(); setIsEpvlRationaleExpanded(prev => !prev); }}
                                        >
                                          <span className={isEpvlRationaleExpanded ? '' : 'epvl-rationale-clamped'}>
                                            <strong className={`dimension-perspective-name ${theme}`}>Rationale: </strong>
                                            {conflict.resolution_rationale}
                                          </span>
                                          <button className={`epvl-rationale-toggle ${theme}`}>
                                            {isEpvlRationaleExpanded ? '▴ less' : '▾ more'}
                                          </button>
                                        </div>
                                      )}
                                    </>
                                  )}
                                  </div>
                                </div>

                                {/* Individual dimension cards */}
                                {dimensionValidations.map((dim, idx) => (
                                  <div
                                    key={idx}
                                    className={`dimension-perspective-card clickable ${dim.name === activeDim ? 'priority' : ''} ${theme}`}
                                    onClick={() => {
                                      setSelectedTradeoffDimension(dim.name);
                                      // Don't exit custom mode — EPVL card stays in custom state
                                    }}
                                  >
                                    <div className="dimension-perspective-header">
                                      <div className={`dimension-perspective-name ${theme}`}>
                                        {getDimensionDisplayName(dim.name)}
                                        {dim.name === activeDim && (
                                          <span className="dimension-priority-badge">
                                            {dim.name === conflict.precedence ? '✓ PRIORITY' : '✓ SELECTED'}
                                          </span>
                                        )}
                                      </div>
                                      <span className="conflict-severity-badge" style={{
                                        backgroundColor: (() => {
                                          const severityMap = {
                                            'critical': '#dc2626',
                                            'major': '#ea580c',
                                            'moderate': '#f59e0b',
                                            'minor': '#facc15',
                                            'none': '#10b981'
                                          };
                                          return severityMap[dim.severity?.toLowerCase()] || '#6b7280';
                                        })()
                                      }}>
                                        {dim.severity || 'N/A'}
                                      </span>
                                    </div>
                                    <div className={`dimension-perspective-issue ${theme}`}>
                                      <strong className={`dimension-perspective-name ${theme}`}>Issue:</strong>{' '}
                                      {dim.description}
                                      <BiasCategoryChip categories={dim.bias_categories} theme={theme} />
                                    </div>
                                    <div className={`dimension-perspective-suggestion ${theme}`}>
                                      <strong className={`dimension-perspective-name ${theme}`}>Suggestion:</strong> "{dim.suggestion}"
                                    </div>
                                    <PolicyDisclosure policies={dim.policies_resolved} theme={theme} />
                                  </div>
                                ))}

                              </>
                            );
                          }

                          // Fallback: if no matching flags found, show dimension names
                          return conflict.dimensions_involved?.map((dim, idx) => (
                            <div
                              key={idx}
                              className={`dimension-fallback-card ${dim === conflict.precedence ? 'priority' : 'normal'} ${theme}`}
                            >
                              {getDimensionDisplayName(dim)}
                              {dim === conflict.precedence && ' ✓ PRIORITY'}
                            </div>
                          ));
                        })()}
                      </div>

                      {/* Resolvability Status */}
                      <div className={`resolvability-status ${conflict.resolvable ? 'resolvable' : 'not-resolvable'} ${theme}`} style={{
                        color: theme === 'dark' ? '#d1d5db' : '#374151'
                      }}>
                        <strong>{conflict.resolvable ? '✅ Resolvable' : '⚠️ Requires Significant Revision'}</strong>
                        {conflict.resolvable
                          ? ' - This conflict can be addressed with minor edits.'
                          : ' - This conflict may require substantial reworking of the text.'}
                      </div>
                    </>
                  );
                })()}
              </div>
            )}

            {/* Overview Tab */}
            {viewMode === 'overview' && overallAssessment && (
              <div className={`simplification-tradeoffs-view ${theme}`}>
                <h3 className={`simplification-tradeoffs-title ${theme}`}>
                  Validation Overview
                </h3>

                {/* Overall Assessment */}
                <div className={`overview-assessment-section ${theme}`}>
                  <h4 className={`overview-section-title ${theme}`}>
                    Overall Assessment
                  </h4>
                  <div className="overview-stats-grid">
                    <div className={`overview-stat-card ${theme}`}>
                      <div className="overview-stat-value">
                        {overallAssessment.total_conflicts}
                      </div>
                      <div className={`overview-stat-label ${theme}`}>
                        Total Conflicts
                      </div>
                    </div>
                    <div className={`overview-stat-card ${theme}`}>
                      <div className="overview-stat-value green">
                        {overallAssessment.resolvable_with_minor_edits}
                      </div>
                      <div className={`overview-stat-label ${theme}`}>
                        Easily Resolvable
                      </div>
                    </div>
                    <div className={`overview-stat-card ${theme}`}>
                      <div className="overview-stat-value red">
                        {overallAssessment.requires_significant_revision}
                      </div>
                      <div className={`overview-stat-label ${theme}`}>
                        Major Revision Needed
                      </div>
                    </div>
                  </div>
                  <div className={`recommendation-panel ${overallAssessment.recommendation || 'major_revision'} ${theme}`}>
                    <div className={`recommendation-text ${overallAssessment.recommendation || 'major_revision'}`}>
                      Recommendation: {overallAssessment.recommendation === 'ready' ? '✅ Ready' :
                                       overallAssessment.recommendation === 'minor_revision' ? '⚠️ Minor Revision' :
                                       '❌ Major Revision'}
                    </div>
                  </div>
                </div>

                {/* Multi-Dimensional Statistics */}
                {conflictStats && (
                  <div className={`overview-assessment-section ${theme}`}>
                    <h4 className={`overview-section-title ${theme}`}>
                      Multi-Dimensional Conflict Statistics
                    </h4>
                    <div className="overview-stats-grid">
                      <div className={`overview-stat-card stat-2way ${theme}`}>
                        <div className="overview-stat-value small blue">
                          {conflictStats['2_way_conflicts']}
                        </div>
                        <div className={`overview-stat-label ${theme}`}>
                          2-Way Conflicts
                        </div>
                      </div>
                      <div className={`overview-stat-card stat-3way ${theme}`}>
                        <div className="overview-stat-value small amber">
                          {conflictStats['3_way_conflicts']}
                        </div>
                        <div className={`overview-stat-label ${theme}`}>
                          3-Way Conflicts
                        </div>
                      </div>
                      <div className={`overview-stat-card stat-4way ${theme}`}>
                        <div className="overview-stat-value small red">
                          {conflictStats['4_way_conflicts']}
                        </div>
                        <div className={`overview-stat-label ${theme}`}>
                          4-Way Conflicts
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                <button
                  onClick={() => switchViewMode('validation')}
                  className="primary-action-button purple"
                >
                  Start Reviewing →
                </button>
              </div>
            )}

            {/* Footer - Only for right panel */}
            <div className={`validation-panel-footer border-top ${theme}`}>
              {/* Action buttons */}
              <div className="footer-action-buttons">
                {currentFlag?.isConflict ? (
                  <>
                    <button
                      onClick={() => tradeoffHandlersRef.current.apply?.()}
                      className="action-button apply-button"
                      title="Ctrl+Enter"
                    >
                      Apply
                    </button>

                    <button
                      onClick={() => {
                        setIsEpvlWiping(true);
                        if (isTradeoffCustomMode) {
                          // Save custom text to ref before exiting (preserve it for later)
                          if (tradeoffCustomText) {
                            conflictCustomTextsRef.current[currentFlag.id] = tradeoffCustomText;
                          }
                          setTimeout(() => { setIsTradeoffCustomMode(false); }, 200);
                        } else {
                          setSelectedTradeoffDimension(null);
                          // Restore any previously saved custom text for this flag
                          const savedText = conflictCustomTextsRef.current[currentFlag?.id] || '';
                          if (savedText) setTradeoffCustomText(savedText);
                          setTimeout(() => setIsTradeoffCustomMode(true), 200);
                        }
                        setTimeout(() => setIsEpvlWiping(false), 460);
                      }}
                      className={`action-button ${isTradeoffCustomMode ? 'epvl-button' : 'custom-button'}`}
                    >
                      {isTradeoffCustomMode ? 'Cancel' : 'Custom'}
                    </button>

                    <button
                      onClick={handleKeepOriginal}
                      className="action-button keep-original-button"
                    >
                      Keep Original
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      onClick={handleApply}
                      className="action-button apply-button"
                      title="Ctrl+Enter"
                    >
                      Apply
                    </button>

                    <button
                      onClick={() => {
                        setIsEpvlWiping(true);
                        if (isTradeoffCustomMode) {
                          setTimeout(() => setIsTradeoffCustomMode(false), 200);
                        } else {
                          setSelectedTradeoffDimension(null);
                          setTimeout(() => {
                            setIsTradeoffCustomMode(true);
                            requestAnimationFrame(() => customTextareaRef.current?.focus());
                          }, 200);
                        }
                        setTimeout(() => setIsEpvlWiping(false), 460);
                      }}
                      className={`action-button ${isTradeoffCustomMode ? 'epvl-button' : 'custom-button'}`}
                    >
                      {isTradeoffCustomMode ? 'Cancel' : 'Custom'}
                    </button>

                    <button
                      onClick={handleKeepOriginal}
                      className="action-button keep-original-button"
                    >
                      Keep Original
                    </button>
                  </>
                )}

                {/* Complete button - only shows after reaching last flag */}
                {hasReachedLastFlag && (
                  <button
                    onClick={handleSave}
                    className="action-button complete-button"
                  >
                    Complete
                  </button>
                )}
              </div>
            </div>

          </div>
        </div>

      </div>
    </div>
  );
}
