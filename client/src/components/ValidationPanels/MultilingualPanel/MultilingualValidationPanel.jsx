import React, { useState, useEffect, useRef } from 'react';
import '../styles/ValidationPanel.css';
import '../styles/ValidationPanelTextComparison.css';
import '../styles/ValidationPanelDimensions.css';
import '../styles/ValidationPanelTradeoffs.css';
import '../styles/ValidationPanelLight.css';
import './MultilingualPanel.css';
import PolicyDisclosure from '../shared/PolicyDisclosure';
import { usePersistedState } from '../../../hooks/usePersistedState';
import { logEducatorAction } from '../../../lib/educatorActions';

export default function MultilingualValidationPanel({
  originalText,
  transformedText,
  validationResults,
  fullResult,
  jobId,
  theme,
  onClose,
  onSaveChanges
}) {
  // Per-session localStorage key namespace — keeps two concurrent sessions
  // from clobbering each other's editedText / allFlags / flagIndex etc.
  const sessionKey = jobId || 'default';
  const K = (suffix) => `epvl:panel:multilingual:${sessionKey}:${suffix}`;

  // ===== STAGE DETECTION =====
  const hasAllStages = fullResult?.generate_all_stages === true;
  const [currentStage, setCurrentStage] = usePersistedState(K('stage'), 1);

  // ===== FLAG-BASED STATE (M1 pattern) =====
  const [allFlags, setAllFlags] = usePersistedState(K('allFlags'), []);
  const didHydrateFlagsRef = useRef(undefined);
  const [currentFlagIndex, setCurrentFlagIndex] = usePersistedState(K('flagIndex'), 0);
  const [flagReviewStatus, setFlagReviewStatus] = usePersistedState(K('reviewStatus'), {});
  const [editedText, setEditedText] = usePersistedState(K('editedText'), '');
  const [viewMode, setViewMode] = usePersistedState(K('viewMode'), 'validation'); // 'validation' | 'overview'
  const [selectedDimension, setSelectedDimension] = useState(null);
  const [selectedTradeoffDimension, setSelectedTradeoffDimension] = useState(null);
  const [isTradeoffCustomMode, setIsTradeoffCustomMode] = useState(false);
  const [tradeoffCustomText, setTradeoffCustomText] = useState('');
  const [isEpvlWiping, setIsEpvlWiping] = useState(false);
  const [isEpvlRationaleExpanded, setIsEpvlRationaleExpanded] = useState(false);
  const [resolutionMessage, setResolutionMessage] = useState(null);
  const [actionsLog, setActionsLog] = usePersistedState(K('actionsLog'), []);
  const [editHistory, setEditHistory] = usePersistedState(K('editHistory'), []);
  const [redoStack, setRedoStack] = usePersistedState(K('redoStack'), []);
  const [hasReachedLastFlag, setHasReachedLastFlag] = useState(false);
  const [renderKey, setRenderKey] = useState(0);
  // Persisted set of flag IDs the educator has navigated to; visited dots
  // retain the ring + half-fill so the strip records "where I've been".
  const [visitedFlagIdsArr, setVisitedFlagIdsArr] = usePersistedState(K('visitedFlagIds'), []);
  const visitedFlagIdSet = React.useMemo(() => new Set(visitedFlagIdsArr || []), [visitedFlagIdsArr]);

  // Per-stage cached flag states (M3-specific)
  const [stageFlagStates, setStageFlagStates] = useState({});

  // Conflict/overview stats
  const [conflictStats, setConflictStats] = useState(null);
  const [overallAssessment, setOverallAssessment] = useState(null);

  // Draggable divider
  const [topPanelHeight, setTopPanelHeight] = usePersistedState(K('dividerPct'), 50);
  const [isDragging, setIsDragging] = useState(false);
  const textComparisonPanelRef = useRef(null);

  // Visibility toggles
  const [isTransformedVisible, setIsTransformedVisible] = useState(true);
  const [isOriginalVisible, setIsOriginalVisible] = useState(true);
  const [savedTopPanelHeight, setSavedTopPanelHeight] = useState(50);

  // Scroll preservation
  const [viewModeScrollPositions, setViewModeScrollPositions] = useState({});
  const validationContentRef = useRef(null);

  // Synchronized scroll
  const transformedScrollRef = useRef(null);
  const originalScrollRef = useRef(null);
  const isScrollSyncing = useRef(false);

  // Keyboard shortcut refs
  const currentFlagIndexRef = useRef(0);
  const totalFlagsRef = useRef(0);
  const handleUndoRef = useRef(null);
  const handleRedoRef = useRef(null);
  const handleApplyRef = useRef(null);
  const navigateToFlagRef = useRef(null);

  // Custom mode
  const customTextareaRef = useRef(null);
  const conflictCustomTextsRef = useRef({});
  const tradeoffHandlersRef = useRef({ apply: null });

  // ===== CURRENT STAGE DATA =====
  const currentStageData = React.useMemo(() => {
    if (hasAllStages) {
      const stageKey = `stage_${currentStage}`;
      return fullResult[stageKey] || {};
    }
    return {
      integration: fullResult?.integration || {},
      validation: validationResults || {},
      synthesis: fullResult?.synthesis || '',
      conflicts: fullResult?.conflicts || [],
      standalone_flags: fullResult?.standalone_flags || []
    };
  }, [hasAllStages, currentStage, fullResult, validationResults]);

  // ===== DERIVED METADATA =====
  const currentIntegration = currentStageData.integration || {};
  const metadata = currentIntegration.metadata || {};
  const sourceLanguage = metadata.source_language || 'English';
  const targetLanguage = metadata.target_language || 'German';
  const stageDisplay = `Stage ${currentStage}: ${sourceLanguage} → ${targetLanguage}`;
  const integratedText = currentIntegration.integrated_text || transformedText || '';

  // ===== CONFLICT STATS =====
  useEffect(() => {
    setConflictStats(fullResult?.multi_dimensional_stats || null);
    setOverallAssessment(fullResult?.overall_assessment || null);
  }, [fullResult]);

  // ===== HELPER: isFlagInConflict =====
  const isFlagInConflict = (flag, conflictsList) => {
    if (!conflictsList || conflictsList.length === 0) return false;
    return conflictsList.some(c =>
      flag.spanStart < c.overlap_end && flag.spanEnd > c.overlap_start
    );
  };

  // ===== FLAG EXTRACTION (runs on stage change) =====
  useEffect(() => {
    const stageValidation = currentStageData.validation || {};
    const stageConflicts = Array.isArray(currentStageData.conflicts) ? currentStageData.conflicts : [];
    const stageKey = hasAllStages ? `stage_${currentStage}` : 'single';

    // Restore from cache if available
    const cached = stageFlagStates[stageKey];

    // First mount after refresh: if persisted allFlags is non-empty and no in-memory
    // stage cache exists yet, keep the persisted list (spans reflect prior edits — rebuilding would break undo)
    if (didHydrateFlagsRef.current === undefined) {
      didHydrateFlagsRef.current = allFlags.length > 0;
    }
    if (didHydrateFlagsRef.current && !cached) {
      didHydrateFlagsRef.current = false;
      return;
    }

    if (cached) {
      setAllFlags(cached.allFlags);
      setCurrentFlagIndex(cached.currentFlagIndex);
      setEditedText(cached.editedText);
      setEditHistory(cached.editHistory);
      setRedoStack(cached.redoStack);
      setFlagReviewStatus(cached.flagReviewStatus);
      setSelectedTradeoffDimension(cached.selectedTradeoffDimension || null);
      setSelectedDimension(cached.selectedDimension || null);
      setViewMode(cached.viewMode || 'validation');
      setHasReachedLastFlag(cached.hasReachedLastFlag || false);
      setIsTradeoffCustomMode(false);
      setTradeoffCustomText('');
      setIsEpvlRationaleExpanded(false);
      return;
    }

    // No cache — build fresh
    if (!stageValidation || !stageValidation.dimensions) {
      setAllFlags([]);
      setFlagReviewStatus({});
      setEditedText(integratedText);
      return;
    }

    // Extract flags from validation.dimensions
    const flagsList = [];
    Object.keys(stageValidation.dimensions).forEach(dimensionName => {
      const dimension = stageValidation.dimensions[dimensionName];
      if (dimension && dimension.json && dimension.json.segments) {
        dimension.json.segments.forEach(segment => {
          if (segment.flags && segment.flags.length > 0) {
            segment.flags.forEach(flag => {
              const existingFlag = flagsList.find(f =>
                f.spanStart === flag.span_start && f.spanEnd === flag.span_end
              );
              if (existingFlag) {
                if (!existingFlag.dimensions.some(d => d.name === dimensionName)) {
                  existingFlag.dimensions.push({
                    name: dimensionName, severity: flag.severity,
                    flag_labels: flag.flag_labels || [], description: flag.description || '',
                    suggestion: flag.suggestion || '', additional_issues: flag.additional_issues || [],
                    policy_ids: flag.policy_ids || [],
                    policies_resolved: flag.policies_resolved || []
                  });
                }
              } else {
                flagsList.push({
                  id: `flag_${flag.span_start}_${flag.span_end}`,
                  segmentId: segment.segment_id,
                  spanStart: flag.span_start, spanEnd: flag.span_end,
                  flaggedText: flag.flagged_text || flag.text || '',
                  dimensions: [{
                    name: dimensionName, severity: flag.severity,
                    flag_labels: flag.flag_labels || [], description: flag.description || '',
                    suggestion: flag.suggestion || '', additional_issues: flag.additional_issues || [],
                    policy_ids: flag.policy_ids || [],
                    policies_resolved: flag.policies_resolved || []
                  }]
                });
              }
            });
          }
        });
      }
    });

    // Deduplicate by span
    const dedupedFlags = [];
    const seenSpans = new Set();
    flagsList.forEach(flag => {
      const key = `${flag.spanStart}-${flag.spanEnd}`;
      if (!seenSpans.has(key)) { seenSpans.add(key); dedupedFlags.push(flag); }
    });

    // Only treat conflicts involving >1 dimension as true conflicts; 1-way "conflicts" fall through as standalone flags
    const trueConflicts = stageConflicts.filter(c =>
      c.flags_by_dimension ? Object.keys(c.flags_by_dimension).length > 1 : (c.dimensions_count || 0) > 1
    );

    // Partition into standalone + conflict flags
    const standaloneFlags = dedupedFlags.filter(f => !isFlagInConflict(f, trueConflicts));
    const conflictFlags = trueConflicts.map((conflict, idx) => {
      const conflictDimensions = [];
      if (conflict.flags_by_dimension) {
        Object.entries(conflict.flags_by_dimension).forEach(([dimName, flagData]) => {
          conflictDimensions.push({
            name: dimName, severity: flagData.severity,
            flag_labels: flagData.flag_labels || [], description: flagData.description || '',
            suggestion: flagData.suggestion || '', policy_ids: flagData.policy_ids || [],
            policies_resolved: flagData.policies_resolved || []
          });
        });
      } else if (conflict.dimensions_involved) {
        conflict.dimensions_involved.forEach(dimName => {
          conflictDimensions.push({
            name: dimName, severity: conflict.max_severity || 'moderate',
            flag_labels: [], description: `Part of ${conflict.dimensions_count}-way conflict`,
            suggestion: conflict.suggested_resolution || '', policy_ids: [],
            policies_resolved: []
          });
        });
      }
      return {
        id: `conflict_${conflict.overlap_start}_${conflict.overlap_end}_${idx}`,
        segmentId: conflict.segment_id || '',
        spanStart: conflict.overlap_start, spanEnd: conflict.overlap_end,
        flaggedText: conflict.flagged_text || '',
        dimensions: conflictDimensions, isConflict: true, conflictData: conflict
      };
    });

    const combinedFlags = [...standaloneFlags, ...conflictFlags].sort((a, b) => {
      if (a.spanStart !== b.spanStart) return a.spanStart - b.spanStart;
      return a.spanEnd - b.spanEnd;
    });

    setAllFlags(combinedFlags);
    setCurrentFlagIndex(0);
    setHasReachedLastFlag(false);
    setEditedText(integratedText);

    const initialStatus = {};
    combinedFlags.forEach(flag => {
      initialStatus[flag.id] = { status: 'unreviewed', appliedText: null, rationale: '', dimension: flag.dimensions[0]?.name || 'unknown' };
    });
    setFlagReviewStatus(initialStatus);
    setSelectedDimension(combinedFlags[0]?.dimensions[0]?.name || null);
    setViewMode('validation');
  }, [currentStageData]); // eslint-disable-line react-hooks/exhaustive-deps

  // ===== DERIVED =====
  const currentFlag = allFlags[currentFlagIndex];
  const totalFlags = allFlags.length;
  const stageConflicts = Array.isArray(currentStageData.conflicts) ? currentStageData.conflicts : [];

  // ===== UPDATE REFS =====
  useEffect(() => {
    currentFlagIndexRef.current = currentFlagIndex;
    totalFlagsRef.current = totalFlags;
  }, [currentFlagIndex, totalFlags]);

  // Mark the current flag as visited so its dot retains the ring + half-fill
  // after the educator navigates away. Stage cache reloads can change the
  // currentFlag id without going through `navigateToFlag`, so we listen on
  // the id directly rather than hooking into the navigation handler.
  useEffect(() => {
    if (!currentFlag) return;
    setVisitedFlagIdsArr(prev => prev.includes(currentFlag.id) ? prev : [...prev, currentFlag.id]);
  }, [currentFlag?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // ===== KEYBOARD SHORTCUTS =====
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); handleApplyRef.current?.(); }
      if (e.key === 'ArrowLeft' && e.ctrlKey) { e.preventDefault(); if (currentFlagIndexRef.current > 0) navigateToFlagRef.current?.(currentFlagIndexRef.current - 1); }
      if (e.key === 'ArrowRight' && e.ctrlKey) { e.preventDefault(); if (currentFlagIndexRef.current < totalFlagsRef.current - 1) navigateToFlagRef.current?.(currentFlagIndexRef.current + 1); }
      if (e.key === 'z' && e.ctrlKey && !e.shiftKey) { e.preventDefault(); handleUndoRef.current?.(); }
      if (e.key === 'y' && e.ctrlKey) { e.preventDefault(); handleRedoRef.current?.(); }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  // ===== DIVIDER DRAGGING =====
  useEffect(() => {
    const handleMouseMove = (e) => {
      if (!isDragging || !textComparisonPanelRef.current) return;
      const rect = textComparisonPanelRef.current.getBoundingClientRect();
      const pct = ((e.clientY - rect.top) / rect.height) * 100;
      setTopPanelHeight(Math.min(Math.max(pct, 10), 90));
    };
    const handleMouseUp = () => setIsDragging(false);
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

  // ===== VISIBILITY TOGGLES =====
  const toggleTransformedVisibility = () => {
    if (isTransformedVisible && !isOriginalVisible) return;
    if (isTransformedVisible) { setSavedTopPanelHeight(topPanelHeight); setTopPanelHeight(0); setIsTransformedVisible(false); }
    else { setTopPanelHeight(savedTopPanelHeight); setIsTransformedVisible(true); }
  };
  const toggleOriginalVisibility = () => {
    if (isOriginalVisible && !isTransformedVisible) return;
    if (isOriginalVisible) { setSavedTopPanelHeight(topPanelHeight); setTopPanelHeight(100); setIsOriginalVisible(false); }
    else { setTopPanelHeight(savedTopPanelHeight); setIsOriginalVisible(true); }
  };

  // ===== SYNCHRONIZED SCROLLING =====
  const handleTransformedScroll = () => {
    if (isScrollSyncing.current) return;
    isScrollSyncing.current = true;
    const el = transformedScrollRef.current; const target = originalScrollRef.current;
    if (el && target) { const max = el.scrollHeight - el.clientHeight; if (max > 0) target.scrollTop = (el.scrollTop / max) * (target.scrollHeight - target.clientHeight); }
    requestAnimationFrame(() => { isScrollSyncing.current = false; });
  };
  const handleOriginalScroll = () => {
    if (isScrollSyncing.current) return;
    isScrollSyncing.current = true;
    const el = originalScrollRef.current; const target = transformedScrollRef.current;
    if (el && target) { const max = el.scrollHeight - el.clientHeight; if (max > 0) target.scrollTop = (el.scrollTop / max) * (target.scrollHeight - target.clientHeight); }
    requestAnimationFrame(() => { isScrollSyncing.current = false; });
  };

  // ===== SCROLL PRESERVATION =====
  const switchViewMode = (newMode) => {
    const scrollableEl = validationContentRef.current?.querySelector('.simplification-validation-view, .simplification-tradeoffs-view');
    if (scrollableEl) setViewModeScrollPositions(prev => ({ ...prev, [viewMode]: scrollableEl.scrollTop }));
    setViewMode(newMode);
  };
  useEffect(() => {
    const savedPos = viewModeScrollPositions[viewMode];
    if (savedPos != null) requestAnimationFrame(() => {
      const el = validationContentRef.current?.querySelector('.simplification-validation-view, .simplification-tradeoffs-view');
      if (el) el.scrollTop = savedPos;
    });
  }, [viewMode]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setViewModeScrollPositions({}); }, [currentFlagIndex]);

  // ===== AUTO-SIZE CUSTOM TEXTAREA =====
  useEffect(() => {
    if (!isTradeoffCustomMode) return;
    const el = customTextareaRef.current;
    if (!el) return;
    el.style.height = '0px';
    if (!tradeoffCustomText) { const prev = el.value; el.value = el.placeholder || ' '; el.style.height = el.scrollHeight + 'px'; el.value = prev; }
    else { el.style.height = el.scrollHeight + 'px'; }
  }, [isTradeoffCustomMode, tradeoffCustomText]);

  // ===== UPDATE SPANS AFTER EDIT (M1 pattern) =====
  const updateSpansAfterEdit = (flagsArray, editedFlagSpanEnd, lengthDifference, excludeFlagId = null) => {
    if (lengthDifference === 0) return flagsArray;
    return flagsArray.map(flag => {
      if (excludeFlagId && flag.id === excludeFlagId) return flag;
      let updated = flag;
      if (flag.spanStart >= editedFlagSpanEnd) {
        updated = { ...flag, spanStart: flag.spanStart + lengthDifference, spanEnd: flag.spanEnd + lengthDifference };
      } else if (flag.spanEnd > editedFlagSpanEnd) {
        updated = { ...flag, spanEnd: flag.spanEnd + lengthDifference };
      } else {
        return flag;
      }
      if (updated.conflictData) {
        const startShift = updated.spanStart - flag.spanStart;
        const endShift = updated.spanEnd - flag.spanEnd;
        const cd = updated.conflictData;
        const updatedCd = { ...cd, overlap_start: cd.overlap_start + startShift, overlap_end: cd.overlap_end + endShift };
        if (cd.flags_by_dimension && startShift !== 0) {
          const updatedFbd = {};
          for (const [dimName, dimFlag] of Object.entries(cd.flags_by_dimension)) {
            updatedFbd[dimName] = { ...dimFlag, span_start: dimFlag.span_start + startShift, span_end: dimFlag.span_end + startShift };
          }
          updatedCd.flags_by_dimension = updatedFbd;
        }
        updated = { ...updated, conflictData: updatedCd };
      }
      return updated;
    });
  };

  // ===== HELPERS =====
  const getCurrentSuggestion = () => {
    if (!currentFlag) return '';
    const dim = currentFlag.dimensions.find(d => d.name === selectedDimension) || currentFlag.dimensions[0];
    return dim?.suggestion || '';
  };

  const advanceToNextFlag = () => {
    if (currentFlagIndex < totalFlags - 1) {
      const newIndex = currentFlagIndex + 1;
      setCurrentFlagIndex(newIndex);
      if (newIndex === totalFlags - 1) setHasReachedLastFlag(true);
      const leavingFlag = allFlags[currentFlagIndex];
      if (leavingFlag && tradeoffCustomText) conflictCustomTextsRef.current[leavingFlag.id] = tradeoffCustomText;
      setSelectedTradeoffDimension(null);
      setIsTradeoffCustomMode(false);
      setTradeoffCustomText('');
      setIsEpvlRationaleExpanded(false);
      const nextFlag = allFlags[newIndex];
      if (nextFlag) { setSelectedDimension(nextFlag.dimensions[0]?.name || null); setViewMode('validation'); }
    } else {
      setHasReachedLastFlag(true);
    }
  };

  const navigateToFlag = (index) => {
    if (index < 0 || index >= totalFlags) return;
    const leavingFlag = allFlags[currentFlagIndex];
    if (leavingFlag && tradeoffCustomText) conflictCustomTextsRef.current[leavingFlag.id] = tradeoffCustomText;
    setCurrentFlagIndex(index);
    if (index === totalFlags - 1) setHasReachedLastFlag(true);
    setIsTradeoffCustomMode(false);
    setTradeoffCustomText('');
    setIsEpvlRationaleExpanded(false);
    const flag = allFlags[index];
    if (flag) {
      setSelectedTradeoffDimension(null);
      setSelectedDimension(flag.dimensions[0]?.name || null);
      setViewMode('validation');
      const preserved = conflictCustomTextsRef.current[flag.id];
      if (preserved) setTradeoffCustomText(preserved);
    }
  };

  // ===== HANDLE APPLY (standalone flag) =====
  const handleApply = () => {
    if (!currentFlag || !editedText || typeof editedText !== 'string') return;
    if (currentFlag.spanStart < 0 || currentFlag.spanEnd > editedText.length || currentFlag.spanStart > currentFlag.spanEnd) return;

    const textToApply = isTradeoffCustomMode
      ? (tradeoffCustomText.trim() || getCurrentSuggestion())
      : getCurrentSuggestion();
    if (!textToApply && textToApply !== '') return;

    const currentTextAtPosition = editedText.substring(currentFlag.spanStart, currentFlag.spanEnd);
    const newText = editedText.substring(0, currentFlag.spanStart) + textToApply + editedText.substring(currentFlag.spanEnd);
    setEditedText(newText);
    setRenderKey(prev => prev + 1);

    const lengthDiff = textToApply.length - currentTextAtPosition.length;
    const updatedCurrentFlag = { ...currentFlag, flaggedText: textToApply, spanEnd: currentFlag.spanStart + textToApply.length };
    let updatedFlags = allFlags.map(f => f.id === currentFlag.id ? updatedCurrentFlag : f);
    updatedFlags = updateSpansAfterEdit(updatedFlags, currentFlag.spanEnd, lengthDiff, currentFlag.id);
    setAllFlags(updatedFlags);

    setFlagReviewStatus(prev => ({
      ...prev,
      [currentFlag.id]: {
        status: isTradeoffCustomMode ? 'custom' : 'accepted',
        appliedText: textToApply, rationale: '',
        dimension: selectedDimension || currentFlag.dimensions[0]?.name,
        savedViewMode: 'dimensions', savedDimension: selectedDimension || currentFlag.dimensions[0]?.name,
        savedTradeoffWasCustom: isTradeoffCustomMode,
        savedTradeoffCustomText: isTradeoffCustomMode ? tradeoffCustomText : ''
      }
    }));

    setActionsLog(prev => [...prev, {
      timestamp: Date.now(),
      actionType: isTradeoffCustomMode ? 'custom_edit' : 'suggestion_applied',
      flagId: currentFlag.id, dimension: selectedDimension || currentFlag.dimensions[0]?.name,
      originalText: currentTextAtPosition, appliedText: textToApply
    }]);
    logEducatorAction({
      jobId,
      dimensions: (currentFlag.dimensions || []).map(d => d.name),
      spanStart: currentFlag.spanStart,
      spanEnd: currentFlag.spanEnd,
      action: isTradeoffCustomMode ? 'custom' : 'apply',
      appliedText: textToApply,
    });
    setEditHistory(prev => [...prev, {
      timestamp: Date.now(), flagId: currentFlag.id,
      oldText: currentTextAtPosition, newText: textToApply,
      type: isTradeoffCustomMode ? 'custom' : 'suggestion',
      dimension: selectedDimension || currentFlag.dimensions[0]?.name,
      savedViewMode: 'dimensions', savedDimension: selectedDimension || currentFlag.dimensions[0]?.name,
      savedIsCustomMode: isTradeoffCustomMode, savedCustomText: isTradeoffCustomMode ? textToApply : ''
    }]);
    setRedoStack([]);
    setIsTradeoffCustomMode(false);
    setTradeoffCustomText('');
    advanceToNextFlag();
  };

  // ===== HANDLE KEEP ORIGINAL =====
  const handleKeepOriginal = () => {
    if (!currentFlag) return;
    setFlagReviewStatus(prev => ({
      ...prev,
      [currentFlag.id]: { status: 'kept', appliedText: currentFlag.flaggedText, rationale: '', dimension: selectedDimension || currentFlag.dimensions[0]?.name }
    }));
    setActionsLog(prev => [...prev, { timestamp: Date.now(), actionType: 'kept_original', flagId: currentFlag.id, originalText: currentFlag.flaggedText }]);
    logEducatorAction({
      jobId,
      dimensions: (currentFlag.dimensions || []).map(d => d.name),
      spanStart: currentFlag.spanStart,
      spanEnd: currentFlag.spanEnd,
      action: 'keep_original',
    });
    setIsTradeoffCustomMode(false);
    setTradeoffCustomText('');
    advanceToNextFlag();
  };

  // ===== HANDLE UNDO =====
  const handleUndo = () => {
    if (editHistory.length === 0) return;
    const lastEdit = editHistory[editHistory.length - 1];
    const newHistory = editHistory.slice(0, -1);
    const flag = allFlags.find(f => f.id === lastEdit.flagId);
    if (flag) {
      if (!editedText || typeof editedText !== 'string') return;
      if (flag.spanStart < 0 || flag.spanEnd > editedText.length) return;
      const currentTextAtPosition = editedText.substring(flag.spanStart, flag.spanEnd);
      const newText = editedText.substring(0, flag.spanStart) + lastEdit.oldText + editedText.substring(flag.spanEnd);
      setEditedText(newText);
      setRenderKey(prev => prev + 1);
      const lengthDiff = lastEdit.oldText.length - currentTextAtPosition.length;
      const newSpanEnd = flag.spanStart + lastEdit.oldText.length;
      let undoConflictData = flag.conflictData ? { ...flag.conflictData, overlap_start: flag.spanStart, overlap_end: newSpanEnd, flagged_text: lastEdit.oldText } : null;
      if (undoConflictData && lastEdit.type === 'conflict_resolution' && lastEdit.old_flags_by_dimension) {
        const shift = flag.spanStart - lastEdit.applyStart;
        const restoredFbd = {};
        for (const [dimName, dimFlag] of Object.entries(lastEdit.old_flags_by_dimension)) {
          restoredFbd[dimName] = { ...dimFlag, span_start: dimFlag.span_start + shift, span_end: dimFlag.span_end + shift };
        }
        undoConflictData.flags_by_dimension = restoredFbd;
      }
      const updatedFlag = { ...flag, flaggedText: lastEdit.oldText, spanEnd: newSpanEnd, ...(undoConflictData ? { conflictData: undoConflictData } : {}) };
      let updatedFlags = allFlags.map(f => f.id === flag.id ? updatedFlag : f);
      updatedFlags = updateSpansAfterEdit(updatedFlags, flag.spanEnd, lengthDiff, flag.id);
      setAllFlags(updatedFlags);
      const existing = flagReviewStatus[flag.id] || {};
      setFlagReviewStatus(prev => ({
        ...prev,
        [flag.id]: {
          status: 'unreviewed', appliedText: null, rationale: '', dimension: flag.dimensions[0]?.name,
          savedViewMode: existing.savedViewMode, savedTradeoffDimension: existing.savedTradeoffDimension,
          savedTradeoffWasCustom: existing.savedTradeoffWasCustom, savedTradeoffCustomText: existing.savedTradeoffCustomText,
          savedDimension: existing.savedDimension, savedIsCustomMode: existing.savedIsCustomMode, savedCustomText: existing.savedCustomText
        }
      }));
    }
    setEditHistory(newHistory);
    setRedoStack(prev => [...prev, lastEdit]);
    if (flag) { const idx = allFlags.findIndex(f => f.id === lastEdit.flagId); if (idx !== -1) navigateToFlagRef.current?.(idx); }
  };

  // ===== HANDLE REDO =====
  const handleRedo = () => {
    if (redoStack.length === 0) return;
    const editToRedo = redoStack[redoStack.length - 1];
    const newRedoStack = redoStack.slice(0, -1);
    const flag = allFlags.find(f => f.id === editToRedo.flagId);
    if (flag) {
      if (!editedText || typeof editedText !== 'string') return;
      if (flag.spanStart < 0 || flag.spanEnd > editedText.length) return;
      const currentTextAtPosition = editedText.substring(flag.spanStart, flag.spanEnd);
      const newText = editedText.substring(0, flag.spanStart) + editToRedo.newText + editedText.substring(flag.spanEnd);
      setEditedText(newText);
      setRenderKey(prev => prev + 1);
      const lengthDiff = editToRedo.newText.length - currentTextAtPosition.length;
      const redoSpanEnd = flag.spanStart + editToRedo.newText.length;
      const redoApplyStart = flag.spanStart; const redoApplyEnd = flag.spanEnd;
      const redoLengthDiff = editToRedo.newText.length - (redoApplyEnd - redoApplyStart);
      let redoConflictData = flag.conflictData ? { ...flag.conflictData, overlap_start: flag.spanStart, overlap_end: redoSpanEnd, flagged_text: editToRedo.newText } : null;
      if (redoConflictData && editToRedo.type === 'conflict_resolution' && flag.conflictData.flags_by_dimension) {
        const redoFbd = {};
        for (const [dimName, dimFlag] of Object.entries(flag.conflictData.flags_by_dimension)) {
          let ns = dimFlag.span_start; let ne = dimFlag.span_end;
          if (ns >= redoApplyStart && ns < redoApplyEnd) ns = redoApplyStart;
          else if (ns >= redoApplyEnd) ns = ns + redoLengthDiff;
          if (ne > redoApplyStart) { if (ne <= redoApplyEnd) ne = redoApplyStart + editToRedo.newText.length; else ne = ne + redoLengthDiff; }
          redoFbd[dimName] = { ...dimFlag, span_start: ns, span_end: ne };
        }
        redoConflictData.flags_by_dimension = redoFbd;
      }
      const updatedFlag = { ...flag, flaggedText: editToRedo.newText, spanEnd: redoSpanEnd, ...(redoConflictData ? { conflictData: redoConflictData } : {}) };
      let updatedFlags = allFlags.map(f => f.id === flag.id ? updatedFlag : f);
      updatedFlags = updateSpansAfterEdit(updatedFlags, flag.spanEnd, lengthDiff, flag.id);
      setAllFlags(updatedFlags);
      setFlagReviewStatus(prev => ({
        ...prev,
        [flag.id]: {
          status: editToRedo.type === 'custom' || editToRedo.type === 'conflict_resolution' ? 'custom' : 'accepted',
          appliedText: editToRedo.newText, rationale: editToRedo.rationale || '',
          dimension: editToRedo.dimension || flag.dimensions[0]?.name,
          ...(editToRedo.savedViewMode ? {
            savedViewMode: editToRedo.savedViewMode, savedDimension: editToRedo.savedDimension,
            savedIsCustomMode: editToRedo.savedIsCustomMode, savedCustomText: editToRedo.savedCustomText,
            savedTradeoffDimension: editToRedo.savedTradeoffDimension,
            savedTradeoffWasCustom: editToRedo.savedTradeoffWasCustom, savedTradeoffCustomText: editToRedo.savedTradeoffCustomText
          } : {})
        }
      }));
    }
    setEditHistory(prev => [...prev, editToRedo]);
    setRedoStack(newRedoStack);
    if (flag) { const idx = allFlags.findIndex(f => f.id === editToRedo.flagId); if (idx !== -1) navigateToFlagRef.current?.(idx); }
  };

  // ===== KEEP REFS UPDATED =====
  useEffect(() => {
    handleUndoRef.current = handleUndo;
    handleRedoRef.current = handleRedo;
    handleApplyRef.current = handleApply;
    navigateToFlagRef.current = navigateToFlag;
  });

  // ===== SAVE & CLOSE =====
  const handleSave = () => {
    const stageKey = hasAllStages ? `stage_${currentStage}` : 'single';
    onSaveChanges({
      editedText, stage: currentStage, actionsLog, flagReviewStatus,
      stageFlagStates: {
        ...stageFlagStates,
        [stageKey]: { allFlags, currentFlagIndex, editedText, editHistory, redoStack, flagReviewStatus, selectedTradeoffDimension, selectedDimension, viewMode, hasReachedLastFlag }
      }
    });
  };

  // ===== STAGE SWITCHING WITH CACHING =====
  const handleStageChange = (stage) => {
    if (!hasAllStages || stage === currentStage) return;
    const currentStageKey = `stage_${currentStage}`;
    setStageFlagStates(prev => ({
      ...prev,
      [currentStageKey]: { allFlags, currentFlagIndex, editedText, editHistory, redoStack, flagReviewStatus, selectedTradeoffDimension, selectedDimension, viewMode, hasReachedLastFlag }
    }));
    setIsTradeoffCustomMode(false);
    setTradeoffCustomText('');
    setIsEpvlRationaleExpanded(false);
    setResolutionMessage(null);
    setCurrentStage(stage);
  };

  // ===== DISPLAY HELPERS =====
  const getDimensionDisplayName = (dimension) =>
    dimension?.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());

  const getSeverityColor = (severity) => {
    const map = { 'critical': '#dc2626', 'major': '#ea580c', 'moderate': '#f59e0b', 'minor': '#facc15', 'none': '#10b981' };
    return map[severity?.toLowerCase()] || '#6b7280';
  };

  const getDimensionColor = (dimensionName) => {
    const map = { 'semantic_fidelity': '#3b82f6', 'developmental_appropriateness': '#a855f7', 'cultural_sensitivity': '#14b8a6', 'ethical_transparency': '#f97316' };
    return map[dimensionName] || '#6b7280';
  };

  // Short slug for `.panel-flag-dot.dim-<slug>` — same palette as the
  // text-highlight `getDimensionColor` above.
  const dimensionSlug = (flag) => {
    if (flag?.isConflict || (flag?.dimensions?.length || 0) > 1) return 'conflict';
    const name = flag?.dimensions?.[0]?.name;
    if (name === 'semantic_fidelity') return 'semantic';
    if (name === 'developmental_appropriateness') return 'developmental';
    if (name === 'cultural_sensitivity') return 'cultural';
    if (name === 'ethical_transparency') return 'ethical';
    return 'semantic';
  };

  const getCategoryDisplay = (category) => {
    const map = {
      'balancing_fidelity_and_accessibility': 'Meaning vs. Accessibility',
      'balancing_authenticity_and_readiness': 'Authenticity vs. Readiness',
      'balancing_accuracy_and_sensitivity': 'Accuracy vs. Sensitivity',
      'balancing_openness_and_scaffolding': 'Openness vs. Guidance',
      'balancing_complexity_and_capacity': 'Complexity vs. Capacity',
      'balancing_representation_and_ethics': 'Representation vs. Ethics'
    };
    return map[category] || category;
  };

  // ===== FLAG COLOR =====
  const getFlagColor = (flag, status, previewDimension = null) => {
    const isMulti = flag.dimensions.length > 1;
    let baseColor;
    if (isMulti && previewDimension) baseColor = getDimensionColor(previewDimension);
    else if (isMulti) baseColor = '#ec4899';
    else baseColor = getDimensionColor(flag.dimensions[0]?.name);
    const cfg = ({ unreviewed: { opacity: isMulti ? 0.5 : 0.4, brightness: 1.0 }, accepted: { opacity: isMulti ? 0.4 : 0.3, brightness: 1.3 }, kept: { opacity: isMulti ? 0.6 : 0.5, brightness: 0.7 }, custom: { opacity: isMulti ? 0.5 : 0.45, brightness: 1.1 } })[status] || { opacity: 0.4, brightness: 1.0 };
    return { base: baseColor, opacity: cfg.opacity, brightness: cfg.brightness, isMultiDimensional: isMulti, isConflict: isMulti };
  };

  // ===== RENDER HIGHLIGHTED TEXT (M1 boundary-based) =====
  const renderNestedSegment = (text, segStart, segEnd, coveringFlags) => {
    const segmentText = text.substring(segStart, segEnd);
    if (coveringFlags.length === 0) return segmentText;
    const outerFlag = coveringFlags[0];
    const status = flagReviewStatus[outerFlag.id]?.status || 'unreviewed';
    const isCurrent = outerFlag.id === currentFlag?.id;
    const previewDim = (isCurrent && outerFlag.isConflict && selectedTradeoffDimension) ? selectedTradeoffDimension : null;
    const colorInfo = getFlagColor(outerFlag, status, previewDim);
    const flagIdx = allFlags.findIndex(f => f.id === outerFlag.id);
    const spanLength = outerFlag.spanEnd - outerFlag.spanStart;
    const zIndex = Math.max(1, Math.min(10000, 10000 - spanLength));
    const filter = colorInfo.brightness !== 1.0 ? `brightness(${colorInfo.brightness})` : 'none';
    const isConflict = colorInfo.isConflict && !previewDim;
    const borderWidth = isCurrent ? '3px' : '2px';
    const boxShadow = isCurrent ? `0 0 12px ${colorInfo.base}80` : isConflict ? `0 0 6px ${colorInfo.base}60, inset 0 0 8px ${colorInfo.base}20` : 'none';
    const leadingWs = segmentText.match(/^\s*/)[0];
    const trailingWs = segmentText.match(/\s*$/)[0];
    const trimmed = segmentText.trim();
    if (trimmed.length === 0) return segmentText;
    const nestedFlags = coveringFlags.slice(1);
    const content = (isConflict || nestedFlags.length === 0) ? trimmed : renderNestedSegment(text, segStart, segEnd, nestedFlags);
    return (
      <React.Fragment>
        {leadingWs}
        <span
          onClick={(e) => { e.stopPropagation(); e.preventDefault(); navigateToFlag(flagIdx); }}
          className={`simplification-flag-highlight ${isConflict ? 'conflict-flag' : ''}`}
          data-multi-dimensional={colorInfo.isMultiDimensional}
          data-conflict={isConflict}
          style={{
            position: 'relative',
            backgroundColor: `${colorInfo.base}${Math.round(colorInfo.opacity * 255).toString(16).padStart(2, '0')}`,
            borderBottom: `${borderWidth} solid ${colorInfo.base}`,
            filter, zIndex, cursor: 'pointer', transition: 'all 0.2s ease', boxShadow,
            fontWeight: isCurrent ? '600' : (isConflict ? '500' : 'normal'), pointerEvents: 'auto'
          }}
        >
          {content}
        </span>
        {trailingWs}
      </React.Fragment>
    );
  };

  const renderHighlightedText = (text, isTransformed = true) => {
    if (!isTransformed) return text;
    if (!currentFlag || allFlags.length === 0) return text;
    const sortedFlags = [...allFlags].sort((a, b) => {
      const la = a.spanEnd - a.spanStart; const lb = b.spanEnd - b.spanStart;
      return la !== lb ? lb - la : a.spanStart - b.spanStart;
    });
    const boundaries = new Set();
    sortedFlags.forEach(f => { boundaries.add(f.spanStart); boundaries.add(f.spanEnd); });
    const sortedBoundaries = Array.from(boundaries).sort((a, b) => a - b);
    const elements = [];
    let pos = 0;
    if (sortedBoundaries.length > 0 && sortedBoundaries[0] > 0) {
      elements.push(<span key={`plain-start-${sortedBoundaries[0]}`}>{text.substring(0, sortedBoundaries[0])}</span>);
      pos = sortedBoundaries[0];
    }
    for (let i = 0; i < sortedBoundaries.length - 1; i++) {
      const ss = sortedBoundaries[i]; const se = sortedBoundaries[i + 1];
      const covering = sortedFlags.filter(f => f.spanStart <= ss && f.spanEnd >= se);
      if (covering.length > 0) {
        elements.push(<React.Fragment key={`seg-${ss}-${se}`}>{renderNestedSegment(text, ss, se, covering)}</React.Fragment>);
      } else {
        elements.push(<span key={`plain-${ss}-${se}`}>{text.substring(ss, se)}</span>);
      }
      pos = se;
    }
    if (pos < text.length) elements.push(<span key={`plain-end-${text.length}`}>{text.substring(pos, text.length)}</span>);
    return <>{elements}</>;
  };

  // ===== NO FLAGS STATE =====
  if (totalFlags === 0) {
    return (
      <div className={`validation-panel-overlay ${theme}`}>
        <div className={`validation-panel-container multilingual-panel ${theme}`}>
          <div className={`validation-panel-header-container border-bottom ${theme}`}>
            <div className="validation-panel-header-left">
              <h2 className="simplification-header-title">No Flags Found</h2>
            </div>
            <div className="simplification-header-right">
              <button onClick={onClose} className="simplification-close-button">✕ Close</button>
            </div>
          </div>
          <div className="simplification-no-flags-container">
            <p>No validation flags were found. The integration appears acceptable across all dimensions.</p>
            <button onClick={handleSave} className="complete-button mt-1">Complete</button>
          </div>
        </div>
      </div>
    );
  }

  // ===== MAIN RENDER =====
  return (
    <div className={`validation-panel-overlay ${theme}`}>
      <div className={`validation-panel-container multilingual-panel ${theme}`}>

        {/* Header */}
        <div className={`validation-panel-header-container border-bottom ${theme}`}>
          <div className="validation-panel-header-left">
            <h2 className="simplification-header-title">Multilingual Integration – Validation</h2>
          </div>
          <div className="simplification-header-right">
            <div className="simplification-undo-redo-group">
              <button onClick={handleUndo} disabled={editHistory.length === 0} className={`simplification-undo-button ${theme}`} title="Undo (Ctrl+Z)">↶ Undo</button>
              <button onClick={handleRedo} disabled={redoStack.length === 0} className={`simplification-redo-button ${theme}`} title="Redo (Ctrl+Y)">↷ Redo</button>
            </div>
            <button onClick={onClose} className="simplification-close-button">✕ Close</button>
          </div>
        </div>

        {/* Body */}
        <div className="simplification-panel-body">

          {/* Left panel — Text Comparison */}
          <div className="simplification-text-comparison" ref={textComparisonPanelRef}
            style={{ borderRight: `1px solid ${theme === 'light' ? '#e5e7eb' : '#374151'}` }}>

            {/* Stage navigation. Each button surfaces its readiness state:
                a green check when the stage has been transformed AND
                validated (so the educator can review it), or a spinner +
                "processing" label when the gateway hasn't delivered that
                stage's data yet. Clicking a stage that isn't ready is
                blocked so the educator doesn't land on an empty panel. */}
            {hasAllStages && (
              <div className="multilingual-stage-selector-left">
                <div className="stage-navigation-compact">
                  {[1, 2, 3].map(stage => {
                    const stageKey = `stage_${stage}`;
                    const stageData = fullResult?.[stageKey];
                    const isReady = !!(stageData && stageData.integration && stageData.validation);
                    return (
                      <button
                        key={stage}
                        onClick={() => isReady && handleStageChange(stage)}
                        disabled={!isReady}
                        className={`stage-button-compact ${currentStage === stage ? 'active' : ''} ${isReady ? 'ready' : 'pending'}`}
                        title={
                          `Stage ${stage}: ${stage === 1 ? '5-10% density' : stage === 2 ? '15-25% density' : '30-40% density'}`
                          + (isReady ? '' : ' — still processing')
                        }
                      >
                        <span className="stage-button-label">Stage {stage}</span>
                        {isReady
                          ? <span className="stage-button-check" aria-label="ready">✓</span>
                          : <span className="stage-button-spinner" aria-label="processing" />}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Integrated Text (Top) */}
            <div className="simplification-text-top" style={isTransformedVisible ? { flex: topPanelHeight } : {}}>
              <div className={`simplification-text-label ${theme}`} onClick={toggleTransformedVisibility}
                style={{ borderBottom: `1px solid ${theme === 'light' ? '#e5e7eb' : '#374151'}` }}>
                Integrated Text ({stageDisplay})
                {!isTransformedVisible && <span className="simplification-label-collapse-hint">click to show</span>}
              </div>
              {isTransformedVisible && (
                <div className={`simplification-text-content ${theme}`} ref={transformedScrollRef}
                  onScroll={handleTransformedScroll} key={`text-display-${renderKey}`}>
                  {renderHighlightedText(editedText, true)}
                </div>
              )}
              {isTransformedVisible && (
                <div className={`dimension-legend ${theme}`}>
                  <span className="legend-label">Legend:</span>
                  <span className="legend-item"><span className="legend-color-box semantic"></span><span className={`legend-text ${theme}`}>Semantic</span></span>
                  <span className="legend-item"><span className="legend-color-box developmental"></span><span className={`legend-text ${theme}`}>Developmental</span></span>
                  <span className="legend-item"><span className="legend-color-box cultural"></span><span className={`legend-text ${theme}`}>Cultural</span></span>
                  <span className="legend-item"><span className="legend-color-box ethical"></span><span className={`legend-text ${theme}`}>Ethical</span></span>
                  <span className="legend-item"><span className="legend-color-box conflict"></span><span className={`legend-text conflict ${theme}`}>Conflict</span></span>
                </div>
              )}
            </div>

            {/* Divider */}
            {isTransformedVisible && isOriginalVisible && (
              <div className={`simplification-divider ${theme}`} onMouseDown={() => setIsDragging(true)}>
                <div className={`simplification-divider-handle ${theme}`} />
              </div>
            )}

            {/* Original Text (Bottom) */}
            <div className="simplification-text-bottom" style={isOriginalVisible ? { flex: 100 - topPanelHeight } : {}}>
              <div className={`simplification-text-label ${theme}`} onClick={toggleOriginalVisibility}
                style={{ borderBottom: `1px solid ${theme === 'light' ? '#e5e7eb' : '#374151'}` }}>
                Original Text
                {!isOriginalVisible && <span className="simplification-label-collapse-hint">click to show</span>}
              </div>
              {isOriginalVisible && (
                <div className={`simplification-text-content ${theme}`} ref={originalScrollRef} onScroll={handleOriginalScroll}>
                  {renderHighlightedText(originalText, false)}
                </div>
              )}
            </div>
          </div>

          {/* Right panel — Validation Content */}
          <div className="simplification-validation-content" ref={validationContentRef}>

            {/* Tab bar */}
            <div className={`simplification-view-mode-selector border-bottom ${theme}`}>
              <button className={`simplification-view-button ${theme} ${viewMode === 'validation' ? 'active' : ''}`}
                onClick={() => switchViewMode('validation')}>Validation</button>
              {stageConflicts.length > 0 && (
                <button className={`simplification-view-button ${theme} ${viewMode === 'overview' ? 'active' : ''}`}
                  onClick={() => switchViewMode('overview')}>Overview</button>
              )}
            </div>

            {/* Flag progress strip — shared `.panel-flag-progress` so every
                module panel renders the same affordance. Each dot is tinted
                by its DIMENSION (blue=semantic, purple=developmental,
                teal=cultural, orange=ethical, pink-dashed=conflict) so the
                color matches the in-text highlight. Hollow → filled is the
                "reviewed" signal; ring + scale is "current". */}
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
                    const reviewed = allFlags.filter(f => (flagReviewStatus[f.id]?.status || 'unreviewed') !== 'unreviewed').length;
                    return `${reviewed} / ${totalFlags} reviewed`;
                  })()}
                </span>
              </div>
            )}

            {/* Validation tab — empty state */}
            {viewMode === 'validation' && !currentFlag && (
              <div className={`simplification-validation-view ${theme}`}>
                <div style={{ textAlign: 'center', padding: '2rem', color: theme === 'dark' ? '#9ca3af' : '#6b7280' }}>
                  {totalFlags === 0 ? '✓ No flags found' : 'Loading…'}
                </div>
              </div>
            )}

            {/* Validation tab — standalone flag */}
            {viewMode === 'validation' && currentFlag && !currentFlag.isConflict && (() => {
              const dim = currentFlag.dimensions.find(d => d.name === selectedDimension) || currentFlag.dimensions[0];
              return (
                <div className={`simplification-validation-view ${theme}`}>

                  {currentFlag.dimensions.length > 1 && (
                    <div className="mb-1">
                      <h4 className={`conflict-section-heading large-margin ${theme}`}>Dimensions ({currentFlag.dimensions.length})</h4>
                      <div className="simplification-dimension-tabs">
                        {currentFlag.dimensions.map(d => (
                          <button key={d.name}
                            className={`simplification-dimension-tab ${theme} ${selectedDimension === d.name ? 'active' : ''}`}
                            onClick={() => setSelectedDimension(d.name)}>
                            {getDimensionDisplayName(d.name)}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className={`dimension-perspective-card epvl-card ${isTradeoffCustomMode ? 'priority' : ''} ${isEpvlWiping ? 'wiping' : ''} ${theme}`}>
                    <div className={`epvl-card-body${isEpvlWiping ? ' dimming' : ''}`}>
                      <div className="dimension-perspective-header">
                        <div className={`dimension-perspective-name epvl-label ${theme}`}>
                          {getDimensionDisplayName(dim?.name)}
                          {!isTradeoffCustomMode && <span className="dimension-priority-badge">EPVL</span>}
                        </div>
                        <span className="conflict-severity-badge" style={{ backgroundColor: getSeverityColor(dim?.severity) }}>
                          {dim?.severity || 'N/A'}
                        </span>
                      </div>
                      <div className={`conflict-flagged-text ${theme}`} style={{ marginBottom: '0.5rem' }}>
                        <strong>Flagged text:</strong> "{currentFlag.flaggedText}"
                      </div>
                      {dim?.description && (
                        <div className={`dimension-perspective-issue ${theme}`}>
                          <strong className={`dimension-perspective-name ${theme}`}>Issue:</strong> {dim.description}
                        </div>
                      )}
                      {dim?.additional_issues?.map((ai, idx) => (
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
                            onChange={e => { setTradeoffCustomText(e.target.value); e.target.style.height = '0px'; e.target.style.height = e.target.scrollHeight + 'px'; }}
                            placeholder={dim?.suggestion || 'Enter your revision…'}
                            onClick={e => e.stopPropagation()}
                          />
                        </div>
                      ) : (
                        <>
                          <div className={`dimension-perspective-suggestion ${theme}`}>
                            <strong className={`dimension-perspective-name ${theme}`}>Suggestion:</strong> "{dim?.suggestion || '(No suggestion provided)'}"
                          </div>
                          {dim?.additional_issues?.map((ai, idx) => ai.suggestion && (
                            <div key={idx} className={`dimension-perspective-suggestion ${theme}`}
                              style={{ marginTop: '0.25rem', paddingTop: '0.25rem', borderTop: `1px dashed ${theme === 'dark' ? '#374151' : '#d1d5db'}` }}>
                              <strong className={`dimension-perspective-name ${theme}`}>Alt. suggestion:</strong> "{ai.suggestion}"
                            </div>
                          ))}
                        </>
                      )}
                      <PolicyDisclosure policies={dim?.policies_resolved} theme={theme} />
                    </div>
                  </div>
                </div>
              );
            })()}

            {/* Validation tab — conflict flag */}
            {viewMode === 'validation' && currentFlag && currentFlag.isConflict && (
              <div className={`simplification-tradeoffs-view ${theme}`}>
                <h3 className={`simplification-tradeoffs-title ${theme}`}>Cross-Dimensional Conflict Analysis</h3>
                {resolutionMessage && <div className="resolution-applied-status">{resolutionMessage}</div>}

                {(() => {
                  const conflict = currentFlag.conflictData || null;
                  if (!conflict) {
                    return <div className={`no-conflict-message ${theme}`}><p>No conflict analysis available for this flag.</p></div>;
                  }

                  const activeDim = selectedTradeoffDimension;
                  const isEpvlSelected = !selectedTradeoffDimension;
                  const selectedSuggestion = isEpvlSelected
                    ? (conflict.suggested_resolution || '')
                    : (conflict.flags_by_dimension?.[activeDim]?.suggestion || '');
                  const selectedDimFlag = !isEpvlSelected ? conflict.flags_by_dimension?.[activeDim] : null;

                  const applyResolutionText = (resolutionText, source, customTextEntry = '', useEpvlSpan = false) => {
                    const effectiveDimFlag = useEpvlSpan ? null : selectedDimFlag;
                    const applyStart = effectiveDimFlag ? effectiveDimFlag.span_start : currentFlag.spanStart;
                    const applyEnd = effectiveDimFlag ? effectiveDimFlag.span_end : currentFlag.spanEnd;
                    if (applyStart === undefined || applyEnd === undefined) return;
                    if (!editedText || typeof editedText !== 'string') return;
                    if (applyStart < 0 || applyEnd > editedText.length || applyStart > applyEnd) return;

                    const currentTextAtPosition = editedText.substring(applyStart, applyEnd);
                    const newText = editedText.substring(0, applyStart) + resolutionText + editedText.substring(applyEnd);
                    setEditedText(newText);
                    setRenderKey(prev => prev + 1);
                    const lengthDiff = resolutionText.length - currentTextAtPosition.length;

                    let updatedFlags = allFlags.map(flag => {
                      const overlaps = (flag.spanStart <= applyEnd && flag.spanEnd >= applyStart);
                      let result;
                      if (overlaps) {
                        let ns = flag.spanStart; let ne = flag.spanEnd;
                        if (ns >= applyStart && ns < applyEnd) ns = applyStart;
                        if (ne > applyStart) { if (ne <= applyEnd) ne = applyStart + resolutionText.length; else ne = ne + lengthDiff; }
                        const cs = Math.max(0, Math.min(ns, newText.length));
                        const ce = Math.max(cs, Math.min(ne, newText.length));
                        result = { ...flag, spanStart: cs, spanEnd: ce, flaggedText: newText.substring(cs, ce) };
                      } else if (flag.spanStart >= applyEnd) {
                        result = { ...flag, spanStart: flag.spanStart + lengthDiff, spanEnd: flag.spanEnd + lengthDiff };
                      } else {
                        return flag;
                      }
                      if (!result.conflictData) return result;
                      if (result.id === currentFlag.id) {
                        const ucd = { ...result.conflictData, overlap_start: result.spanStart, overlap_end: result.spanEnd, flagged_text: result.flaggedText };
                        if (ucd.flags_by_dimension) {
                          const ufbd = {};
                          for (const [dn, df] of Object.entries(ucd.flags_by_dimension)) {
                            let dns = df.span_start; let dne = df.span_end;
                            if (dns >= applyStart && dns < applyEnd) dns = applyStart;
                            else if (dns >= applyEnd) dns = dns + lengthDiff;
                            if (dne > applyStart) { if (dne <= applyEnd) dne = applyStart + resolutionText.length; else dne = dne + lengthDiff; }
                            ufbd[dn] = { ...df, span_start: dns, span_end: dne };
                          }
                          ucd.flags_by_dimension = ufbd;
                        }
                        return { ...result, conflictData: ucd };
                      } else {
                        const ss = result.spanStart - flag.spanStart; const es = result.spanEnd - flag.spanEnd;
                        const cd = result.conflictData;
                        const ucd = { ...cd, overlap_start: cd.overlap_start + ss, overlap_end: cd.overlap_end + es };
                        if (cd.flags_by_dimension && ss !== 0) {
                          const ufbd = {};
                          for (const [dn, df] of Object.entries(cd.flags_by_dimension)) {
                            ufbd[dn] = { ...df, span_start: df.span_start + ss, span_end: df.span_end + ss };
                          }
                          ucd.flags_by_dimension = ufbd;
                        }
                        return { ...result, conflictData: ucd };
                      }
                    });
                    setAllFlags(updatedFlags);

                    const newStatus = { ...flagReviewStatus };
                    updatedFlags.forEach(flag => {
                      if (flag.spanStart <= applyStart + resolutionText.length && flag.spanEnd >= applyStart && newStatus[flag.id]) {
                        const isMain = flag.id === currentFlag.id;
                        newStatus[flag.id] = {
                          ...newStatus[flag.id], status: 'custom', appliedText: flag.flaggedText,
                          rationale: `Applied ${source}: ${resolutionText}`,
                          ...(isMain ? { savedViewMode: 'tradeoffs', savedTradeoffDimension: activeDim ?? null, savedTradeoffWasCustom: !!customTextEntry, savedTradeoffCustomText: customTextEntry } : {})
                        };
                      }
                    });
                    setFlagReviewStatus(newStatus);

                    setActionsLog(prev => [...prev, {
                      timestamp: Date.now(), actionType: 'conflict_resolution_applied',
                      flagId: currentFlag.id, dimensions: conflict.dimensions_involved,
                      original: currentTextAtPosition, replacement: resolutionText, rationale: source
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
                      oldText: currentTextAtPosition, newText: resolutionText,
                      type: 'conflict_resolution', rationale: source,
                      dimension: activeDim || conflict.dimensions_involved?.[0], applyStart,
                      old_flags_by_dimension: conflict.flags_by_dimension ? JSON.parse(JSON.stringify(conflict.flags_by_dimension)) : null,
                      savedViewMode: 'tradeoffs', savedTradeoffDimension: activeDim ?? null,
                      savedTradeoffWasCustom: !!customTextEntry, savedTradeoffCustomText: customTextEntry
                    }]);
                    setRedoStack([]);
                    setResolutionMessage('Resolution applied! Affected flags have been updated.');
                    setTimeout(() => setResolutionMessage(null), 3000);
                    advanceToNextFlag();
                  };

                  // Expose apply handler for global footer
                  tradeoffHandlersRef.current = {
                    apply: () => {
                      if (isTradeoffCustomMode) {
                        const entered = tradeoffCustomText.trim();
                        const toApply = entered || conflict.suggested_resolution || editedText.substring(conflict.overlap_start, conflict.overlap_end);
                        const source = entered ? 'custom resolution' : 'EPVL resolution';
                        if (tradeoffCustomText) conflictCustomTextsRef.current[currentFlag.id] = tradeoffCustomText;
                        applyResolutionText(toApply, source, entered || toApply, true);
                        setIsTradeoffCustomMode(false);
                        setTradeoffCustomText('');
                      } else {
                        const source = isEpvlSelected ? 'EPVL resolution' : `${getDimensionDisplayName(activeDim)} suggestion`;
                        applyResolutionText(selectedSuggestion || editedText.substring(conflict.overlap_start, conflict.overlap_end), source);
                      }
                    }
                  };

                  // Build per-dimension validation cards
                  const dimensionValidations = [];
                  conflict.dimensions_involved?.forEach(dimName => {
                    if (conflict.flags_by_dimension?.[dimName] && !dimensionValidations.find(d => d.name === dimName)) {
                      const fd = conflict.flags_by_dimension[dimName];
                      dimensionValidations.push({ name: dimName, severity: fd.severity, description: fd.description || '', suggestion: fd.suggestion || '', policies_resolved: fd.policies_resolved || [] });
                    }
                  });

                  return (
                    <>
                      <div className={`conflict-header-container ${theme}`}>
                        <div className="conflict-badge-row">
                          <span className="conflict-severity-badge" style={{ backgroundColor: getSeverityColor(conflict.max_severity) }}>
                            {conflict.max_severity || 'N/A'}
                          </span>
                          <span className={`conflict-dimensions-badge ${theme}`}>{conflict.dimensions_count}-way conflict</span>
                          {conflict.conflict_category && (
                            <span className={`conflict-category-badge ${theme}`}>{getCategoryDisplay(conflict.conflict_category)}</span>
                          )}
                        </div>
                        <div className={`conflict-flagged-text ${theme}`}>
                          <strong>Flagged text:</strong> "{conflict.flagged_text}"
                        </div>
                      </div>

                      <div className={`conflict-summary-compact ${theme}`}>
                        <span className={`conflict-summary-text ${theme}`}>
                          {conflict.description}
                          {conflict.precedence && conflict.precedence_reasoning && (
                            <> <strong>Priority: {getDimensionDisplayName(conflict.precedence)}</strong> — {conflict.precedence_reasoning}</>
                          )}
                        </span>
                      </div>

                      {/* EPVL Synthesized Resolution card */}
                      <div
                        className={`dimension-perspective-card clickable ${isEpvlSelected ? 'priority' : ''} epvl-card ${isEpvlWiping ? 'wiping' : ''} ${theme}`}
                        onClick={() => {
                          if (isTradeoffCustomMode) {
                            if (tradeoffCustomText) conflictCustomTextsRef.current[currentFlag.id] = tradeoffCustomText;
                            setIsTradeoffCustomMode(false);
                          }
                          setSelectedTradeoffDimension(null);
                        }}>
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
                                onChange={e => { setTradeoffCustomText(e.target.value); e.target.style.height = '0px'; e.target.style.height = e.target.scrollHeight + 'px'; }}
                                placeholder={conflict.suggested_resolution || editedText.substring(conflict.overlap_start, conflict.overlap_end)}
                                className={`custom-revision-textarea ${theme}`}
                                style={{ fontFamily: 'inherit', fontSize: 'inherit', lineHeight: 'inherit' }}
                                onClick={e => e.stopPropagation()}
                                autoFocus
                              />
                            </div>
                          ) : (
                            <>
                              <div className="dimension-perspective-header">
                                <div className={`dimension-perspective-name epvl-label ${theme}`}>
                                  EPVL Synthesized Resolution
                                  {isEpvlSelected && <span className="dimension-priority-badge">✓ SELECTED</span>}
                                </div>
                              </div>
                              <div className={`dimension-perspective-suggestion ${theme}`}>
                                <strong className={`dimension-perspective-name ${theme}`}>Suggestion:</strong> "{conflict.suggested_resolution || 'No automated suggestion available'}"
                              </div>
                              {conflict.resolution_rationale && (
                                <div className={`dimension-perspective-issue ${theme}`}
                                  style={{ marginTop: '0.5rem', cursor: 'pointer' }}
                                  onClick={e => { e.stopPropagation(); setIsEpvlRationaleExpanded(prev => !prev); }}>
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
                        <div key={idx}
                          className={`dimension-perspective-card clickable ${dim.name === activeDim ? 'priority' : ''} ${theme}`}
                          onClick={() => setSelectedTradeoffDimension(dim.name)}>
                          <div className="dimension-perspective-header">
                            <div className={`dimension-perspective-name ${theme}`}>
                              {getDimensionDisplayName(dim.name)}
                              {dim.name === activeDim && (
                                <span className="dimension-priority-badge">{dim.name === conflict.precedence ? '✓ PRIORITY' : '✓ SELECTED'}</span>
                              )}
                            </div>
                            <span className="conflict-severity-badge" style={{ backgroundColor: getSeverityColor(dim.severity) }}>
                              {dim.severity || 'N/A'}
                            </span>
                          </div>
                          <div className={`dimension-perspective-issue ${theme}`}>
                            <strong className={`dimension-perspective-name ${theme}`}>Issue:</strong> {dim.description}
                          </div>
                          <div className={`dimension-perspective-suggestion ${theme}`}>
                            <strong className={`dimension-perspective-name ${theme}`}>Suggestion:</strong> "{dim.suggestion}"
                          </div>
                          <PolicyDisclosure policies={dim.policies_resolved} theme={theme} />
                        </div>
                      ))}

                      <div className={`resolvability-status ${conflict.resolvable ? 'resolvable' : 'not-resolvable'} ${theme}`}
                        style={{ color: theme === 'dark' ? '#d1d5db' : '#374151' }}>
                        <strong>{conflict.resolvable ? '✅ Resolvable' : '⚠️ Requires Significant Revision'}</strong>
                        {conflict.resolvable ? ' - This conflict can be addressed with minor edits.' : ' - This conflict may require substantial reworking of the text.'}
                      </div>
                    </>
                  );
                })()}
              </div>
            )}

            {/* Overview tab */}
            {viewMode === 'overview' && overallAssessment && (
              <div className={`simplification-tradeoffs-view ${theme}`}>
                <h3 className={`simplification-tradeoffs-title ${theme}`}>Validation Overview</h3>
                <div className={`overview-assessment-section ${theme}`}>
                  <h4 className={`overview-section-title ${theme}`}>Overall Assessment</h4>
                  <div className="overview-stats-grid">
                    <div className={`overview-stat-card ${theme}`}>
                      <div className="overview-stat-value">{overallAssessment.total_conflicts}</div>
                      <div className={`overview-stat-label ${theme}`}>Total Conflicts</div>
                    </div>
                    <div className={`overview-stat-card ${theme}`}>
                      <div className="overview-stat-value green">{overallAssessment.resolvable_with_minor_edits}</div>
                      <div className={`overview-stat-label ${theme}`}>Easily Resolvable</div>
                    </div>
                    <div className={`overview-stat-card ${theme}`}>
                      <div className="overview-stat-value red">{overallAssessment.requires_significant_revision}</div>
                      <div className={`overview-stat-label ${theme}`}>Major Revision Needed</div>
                    </div>
                  </div>
                  <div className={`recommendation-panel ${overallAssessment.recommendation || 'major_revision'} ${theme}`}>
                    <div className={`recommendation-text ${overallAssessment.recommendation || 'major_revision'}`}>
                      Recommendation: {overallAssessment.recommendation === 'ready' ? '✅ Ready' : overallAssessment.recommendation === 'minor_revision' ? '⚠️ Minor Revision' : '❌ Major Revision'}
                    </div>
                  </div>
                </div>
                {conflictStats && (
                  <div className={`overview-assessment-section ${theme}`}>
                    <h4 className={`overview-section-title ${theme}`}>Multi-Dimensional Conflict Statistics</h4>
                    <div className="overview-stats-grid">
                      <div className={`overview-stat-card stat-2way ${theme}`}>
                        <div className="overview-stat-value small blue">{conflictStats['2_way_conflicts']}</div>
                        <div className={`overview-stat-label ${theme}`}>2-Way Conflicts</div>
                      </div>
                      <div className={`overview-stat-card stat-3way ${theme}`}>
                        <div className="overview-stat-value small amber">{conflictStats['3_way_conflicts']}</div>
                        <div className={`overview-stat-label ${theme}`}>3-Way Conflicts</div>
                      </div>
                      <div className={`overview-stat-card stat-4way ${theme}`}>
                        <div className="overview-stat-value small red">{conflictStats['4_way_conflicts']}</div>
                        <div className={`overview-stat-label ${theme}`}>4-Way Conflicts</div>
                      </div>
                    </div>
                  </div>
                )}
                <button onClick={() => switchViewMode('validation')} className="primary-action-button purple">
                  Start Reviewing →
                </button>
              </div>
            )}

            {/* Footer */}
            <div className={`validation-panel-footer border-top ${theme}`}>
              <div className="footer-action-buttons">
                {currentFlag?.isConflict ? (
                  <>
                    <button onClick={() => tradeoffHandlersRef.current.apply?.()} className="action-button apply-button" title="Ctrl+Enter">Apply</button>
                    <button
                      onClick={() => {
                        setIsEpvlWiping(true);
                        if (isTradeoffCustomMode) {
                          if (tradeoffCustomText) conflictCustomTextsRef.current[currentFlag.id] = tradeoffCustomText;
                          setTimeout(() => setIsTradeoffCustomMode(false), 200);
                        } else {
                          setSelectedTradeoffDimension(null);
                          const saved = conflictCustomTextsRef.current[currentFlag?.id] || '';
                          if (saved) setTradeoffCustomText(saved);
                          setTimeout(() => setIsTradeoffCustomMode(true), 200);
                        }
                        setTimeout(() => setIsEpvlWiping(false), 460);
                      }}
                      className={`action-button ${isTradeoffCustomMode ? 'epvl-button' : 'custom-button'}`}>
                      {isTradeoffCustomMode ? 'Cancel' : 'Custom'}
                    </button>
                    <button onClick={handleKeepOriginal} className="action-button keep-original-button">Keep Original</button>
                  </>
                ) : (
                  <>
                    <button onClick={handleApply} className="action-button apply-button" title="Ctrl+Enter">Apply</button>
                    <button
                      onClick={() => {
                        setIsEpvlWiping(true);
                        if (isTradeoffCustomMode) {
                          setTimeout(() => setIsTradeoffCustomMode(false), 200);
                        } else {
                          setSelectedTradeoffDimension(null);
                          setTimeout(() => { setIsTradeoffCustomMode(true); requestAnimationFrame(() => customTextareaRef.current?.focus()); }, 200);
                        }
                        setTimeout(() => setIsEpvlWiping(false), 460);
                      }}
                      className={`action-button ${isTradeoffCustomMode ? 'epvl-button' : 'custom-button'}`}>
                      {isTradeoffCustomMode ? 'Cancel' : 'Custom'}
                    </button>
                    <button onClick={handleKeepOriginal} className="action-button keep-original-button">Keep Original</button>
                  </>
                )}
                {hasReachedLastFlag && (
                  <button onClick={handleSave} className="action-button complete-button">Complete</button>
                )}
              </div>
            </div>

          </div>
        </div>
      </div>
    </div>
  );
}
