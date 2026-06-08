import React, { useState, useEffect, useRef } from 'react';
import ReactMarkdown from 'react-markdown';
import '../styles/ValidationPanel.css';
import '../styles/ValidationPanelTextComparison.css';
import '../styles/ValidationPanelDimensions.css';
import '../styles/ValidationPanelTradeoffs.css';
import '../styles/ValidationPanelLight.css';
import './VisualRenarrationPanel.css';
import PolicyDisclosure from '../shared/PolicyDisclosure';
import { usePersistedState } from '../../../hooks/usePersistedState';
import { logEducatorAction } from '../../../lib/educatorActions';

export default function VisualRenarrationValidationPanel({
  originalText,
  scenes,
  metadata,
  fullResult, // eslint-disable-line no-unused-vars
  jobId,
  theme,
  onClose,
  onSaveChanges
}) {
  // Per-session localStorage key namespace — keeps two concurrent visual
  // sessions from clobbering each other's working state.
  const sessionKey = jobId || 'default';
  const K = (suffix) => `epvl:panel:visual:${sessionKey}:${suffix}`;

  // ===== LOCAL SCENES (mutable copy; updated after regeneration) =====
  const [localScenes, setLocalScenes] = useState(() => scenes || []);

  // ===== SCENE NAVIGATION STATE =====
  const [currentSceneIndex, setCurrentSceneIndex] = usePersistedState(K('sceneIndex'), 0);
  const [sceneNotes, setSceneNotes] = usePersistedState(K('sceneNotes'), {});
  const [sceneApprovals, setSceneApprovals] = usePersistedState(K('sceneApprovals'), {});

  // ===== FLAG-BASED CORE STATE (M1 pattern) =====
  const [allFlags, setAllFlags] = usePersistedState(K('allFlags'), []);
  const didHydrateFlagsRef = useRef(undefined);
  const [currentFlagIndex, setCurrentFlagIndex] = usePersistedState(K('flagIndex'), 0);
  const [flagReviewStatus, setFlagReviewStatus] = useState({}); // eslint-disable-line no-unused-vars
  const [hasReachedLastFlag, setHasReachedLastFlag] = useState(false); // eslint-disable-line no-unused-vars
  const [resolutionMessage, setResolutionMessage] = useState(null);

  // ===== UI STATE =====
  const [viewMode, setViewMode] = usePersistedState(K('viewMode'), 'validation'); // 'validation' | 'scene-details'
  const [selectedDimension, setSelectedDimension] = useState(null);
  const [selectedTradeoffDimension, setSelectedTradeoffDimension] = useState(null);
  const [isEpvlRationaleExpanded, setIsEpvlRationaleExpanded] = useState(false);
  const [isEpvlWiping, setIsEpvlWiping] = useState(false);
  const [activeBottomTab, setActiveBottomTab] = usePersistedState(K('bottomTab'), 'scene'); // 'scene' | 'prompt'

  // ===== PROMPT EDITING STATE =====
  const [editedPrompts, setEditedPrompts] = usePersistedState(K('editedPrompts'), {});   // { [sceneIndex]: string }
  const [isCustomMode, setIsCustomMode] = useState(false);
  const [customRevisionText, setCustomRevisionText] = useState(''); // user-written revision for current flag
  const [isRegenerating, setIsRegenerating] = useState(false);
  const [regenCounts, setRegenCounts] = usePersistedState(K('regenCounts'), {});        // { [sceneIndex]: number }
  const [regenError, setRegenError] = useState(null);

  // ===== DESCRIPTION EDITING STATE =====
  // workingDescriptions: { [sceneIndex]: string } — inline edits applied to image_description display
  // appliedFlagIds: Set<string> — flags whose span has been replaced in the working description.
  // Persisted as an array round-trip since Set isn't JSON-serializable; the
  // rehydrated localStorage value (array) is wrapped in new Set() on read.
  const [workingDescriptions, setWorkingDescriptions] = usePersistedState(K('workingDescriptions'), {});
  const [appliedFlagIdsArr, setAppliedFlagIdsArr] = usePersistedState(K('appliedFlagIds'), []);
  const appliedFlagIds = React.useMemo(() => new Set(appliedFlagIdsArr || []), [appliedFlagIdsArr]);
  const setAppliedFlagIds = React.useCallback((updater) => {
    setAppliedFlagIdsArr((prevArr) => {
      const prev = new Set(prevArr || []);
      const next = typeof updater === 'function' ? updater(prev) : updater;
      return Array.from(next instanceof Set ? next : new Set(next || []));
    });
  }, [setAppliedFlagIdsArr]);

  // Visited flag IDs — same pattern as `appliedFlagIds` above. Visited dots
  // retain the box-shadow ring + half-fill after the educator navigates
  // away, so the strip records "where I've been".
  const [visitedFlagIdsArr, setVisitedFlagIdsArr] = usePersistedState(K('visitedFlagIds'), []);
  const visitedFlagIdSet = React.useMemo(() => new Set(visitedFlagIdsArr || []), [visitedFlagIdsArr]);

  // ===== UNDO / REDO =====
  const [editHistory, setEditHistory] = usePersistedState(K('editHistory'), []);
  const [redoStack, setRedoStack] = usePersistedState(K('redoStack'), []);

  // ===== CONFLICT DATA STATE =====
  const [conflicts, setConflicts] = useState([]);

  // ===== LEFT PANEL STATE =====
  const [topPanelHeight, setTopPanelHeight] = usePersistedState(K('dividerPct'), 60);
  const [isDragging, setIsDragging] = useState(false);
  const [isImageVisible, setIsImageVisible] = useState(true);
  const [isSourceTextVisible, setIsSourceTextVisible] = useState(true);
  const [savedTopPanelHeight, setSavedTopPanelHeight] = useState(60);
  const [isFullscreen, setIsFullscreen] = useState(false);

  // ===== SCROLL POSITIONS =====
  const [viewModeScrollPositions, setViewModeScrollPositions] = useState({});
  const validationContentRef = useRef(null);
  const contentPanelRef = useRef(null);
  const customTextareaRef = useRef(null);
  const customSuggestionRef = useRef(''); // stores actual EPVL suggestion for custom mode fallback
  const handleUndoRef = useRef(null);
  const handleRedoRef = useRef(null);

  // Current scene data (from localScenes so regeneration updates are reflected)
  const currentScene = localScenes[currentSceneIndex];
  const totalScenes = localScenes.length;

  // Effective prompt: editedPrompts[idx] if user has made edits, otherwise scene's visual_prompt
  const effectivePrompt = editedPrompts[currentSceneIndex] ?? currentScene?.visual_prompt ?? '';
  const hasPromptEdits = editedPrompts[currentSceneIndex] != null &&
    editedPrompts[currentSceneIndex] !== currentScene?.visual_prompt;
  const currentFlag = allFlags[currentFlagIndex];
  const totalFlags = allFlags.length;

  // Mark current flag as visited so its dot retains the ring + half-fill
  // after the educator navigates away. Scene switches reset currentFlagIndex
  // to 0 (see effect below), so visited state is also implicitly scene-aware
  // — flags from a different scene aren't in the list, so their stale
  // entries here are harmless.
  React.useEffect(() => {
    if (!currentFlag) return;
    setVisitedFlagIdsArr(prev => prev.includes(currentFlag.id) ? prev : [...prev, currentFlag.id]);
  }, [currentFlag?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Working description: inline Apply edits layered on top of the original image_description
  const displayDescription = workingDescriptions[currentSceneIndex] ?? currentScene?.image_description ?? '';

  // ===== HELPER: Check if a flag is part of any conflict =====
  const isFlagInConflict = (flag, conflictsList) => {
    if (!conflictsList || conflictsList.length === 0) return false;
    return conflictsList.some(conflict => {
      const flagStart = flag.spanStart;
      const flagEnd = flag.spanEnd;
      const conflictStart = conflict.overlap_start;
      const conflictEnd = conflict.overlap_end;
      return flagStart < conflictEnd && flagEnd > conflictStart;
    });
  };

  // ===== BUILD ALL FLAGS FROM CURRENT SCENE =====
  useEffect(() => {
    // First mount after refresh: keep persisted allFlags (spans reflect prior edits)
    if (didHydrateFlagsRef.current === undefined) {
      didHydrateFlagsRef.current = allFlags.length > 0;
      if (didHydrateFlagsRef.current) return;
    }
    if (!currentScene?.validation?.dimensions) {
      setAllFlags([]);
      return;
    }
    const validationData = currentScene.validation;
    const rawConflicts = currentScene.validation?.conflicts;
    const conflictsList = Array.isArray(rawConflicts) ? rawConflicts : rawConflicts?.conflicts || [];
    const standalonesList = currentScene.validation?.standalone_flags || []; // eslint-disable-line no-unused-vars

    const flagsList = [];

    Object.keys(validationData.dimensions).forEach(dimensionName => {
      const dimension = validationData.dimensions[dimensionName];
      if (dimension && dimension.json && dimension.json.segments) {
        dimension.json.segments.forEach(segment => {
          if (segment.flags && segment.flags.length > 0) {
            segment.flags.forEach((flag) => {
              const existingFlag = flagsList.find(f =>
                f.spanStart === flag.span_start &&
                f.spanEnd === flag.span_end
              );
              if (existingFlag) {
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
                    policies_resolved: flag.policies_resolved || []
                  });
                }
              } else {
                const flagId = `flag_${flag.span_start}_${flag.span_end}`;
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
      const spanKey = `${flag.spanStart}-${flag.spanEnd}`;
      if (!seenSpans.has(spanKey)) {
        seenSpans.add(spanKey);
        dedupedFlags.push(flag);
      }
    });

    // Only treat conflicts involving >1 dimension as true conflicts; 1-way "conflicts" fall through as standalone flags
    const trueConflicts = conflictsList.filter(c =>
      c.flags_by_dimension ? Object.keys(c.flags_by_dimension).length > 1 : (c.dimensions_count || 0) > 1
    );

    // Filter out individual flags that are part of any conflict
    const standaloneFlags = dedupedFlags.filter(flag => !isFlagInConflict(flag, trueConflicts));

    // Create synthetic conflict flags
    const conflictFlags = trueConflicts.map((conflict, idx) => {
      const conflictDimensions = [];
      if (conflict.flags_by_dimension) {
        Object.entries(conflict.flags_by_dimension).forEach(([dimName, flagData]) => {
          conflictDimensions.push({
            name: dimName,
            severity: flagData.severity,
            flag_labels: flagData.flag_labels || [],
            description: flagData.description || '',
            suggestion: flagData.suggestion || '',
            policy_ids: flagData.policy_ids || [],
            policies_resolved: flagData.policies_resolved || []
          });
        });
      } else if (conflict.dimensions_involved) {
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
        dimensions: conflictDimensions,
        isConflict: true,
        conflictData: conflict
      };
    });

    const combinedFlags = [...standaloneFlags, ...conflictFlags];
    combinedFlags.sort((a, b) => {
      if (a.spanStart !== b.spanStart) return a.spanStart - b.spanStart;
      return a.spanEnd - b.spanEnd;
    });

    setAllFlags(combinedFlags);
    setConflicts(conflictsList);

    if (combinedFlags.length > 0 && combinedFlags[0].dimensions.length > 1) {
      setSelectedDimension(combinedFlags[0].dimensions[0].name);
    }
    if (combinedFlags.length > 0 && combinedFlags[0].isConflict) {
      setViewMode('validation');
    } else {
      setViewMode('validation');
    }
  }, [currentScene]); // eslint-disable-line react-hooks/exhaustive-deps

  // ===== RESET FLAG NAVIGATION WHEN SCENE CHANGES =====
  useEffect(() => {
    setCurrentFlagIndex(0);
    setFlagReviewStatus({});
    setHasReachedLastFlag(false);
    setSelectedDimension(null);
    setSelectedTradeoffDimension(null);
    setIsEpvlRationaleExpanded(false);
    setViewModeScrollPositions({});
    setResolutionMessage(null);
    setIsCustomMode(false);
    setCustomRevisionText('');
    setAppliedFlagIds(new Set());
    setEditHistory([]);
    setRedoStack([]);
  }, [currentSceneIndex]);

  // ===== RESTORE SCROLL POSITION AFTER VIEW MODE CHANGE =====
  useEffect(() => {
    const savedPos = viewModeScrollPositions[viewMode];
    if (savedPos != null) {
      requestAnimationFrame(() => {
        const scrollableEl = validationContentRef.current?.querySelector(
          '.simplification-dimensions-view, .simplification-tradeoffs-view, .scene-details-container'
        );
        if (scrollableEl) scrollableEl.scrollTop = savedPos;
      });
    }
  }, [viewMode]); // eslint-disable-line react-hooks/exhaustive-deps

  // ===== AUTO-SIZE CUSTOM REVISION TEXTAREA TO FIT PLACEHOLDER ON OPEN =====
  useEffect(() => {
    if (!isCustomMode || !customTextareaRef.current) return;
    const ta = customTextareaRef.current;
    const placeholder = ta.placeholder;
    if (placeholder) {
      // Measure height the placeholder would need
      ta.value = placeholder;
      ta.style.height = 'auto';
      const measured = ta.scrollHeight;
      ta.value = '';
      ta.style.height = measured + 'px';
    }
    ta.focus();
  }, [isCustomMode]);

  // ===== RESET SCROLL POSITIONS WHEN NAVIGATING TO NEW FLAG =====
  useEffect(() => {
    setViewModeScrollPositions({});
  }, [currentFlagIndex]);

  // ===== DRAGGABLE DIVIDER (LEFT PANEL) =====
  useEffect(() => {
    const handleMouseMove = (e) => {
      if (!isDragging || !contentPanelRef.current) return;
      const panel = contentPanelRef.current;
      const rect = panel.getBoundingClientRect();
      const y = e.clientY - rect.top;
      const percentage = (y / rect.height) * 100;
      const constrainedPercentage = Math.min(Math.max(percentage, 30), 70);
      setTopPanelHeight(constrainedPercentage);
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

  // ===== FULLSCREEN ESCAPE KEY =====
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && isFullscreen) setIsFullscreen(false);
    };
    if (isFullscreen) {
      document.addEventListener('keydown', handleKeyDown);
      document.body.style.overflow = 'hidden';
    }
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.body.style.overflow = '';
    };
  }, [isFullscreen]);

  // ===== KEYBOARD SHORTCUTS (Ctrl+Z undo, Ctrl+Y redo) =====
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'z' && e.ctrlKey && !e.shiftKey) {
        e.preventDefault();
        handleUndoRef.current?.();
      }
      if (e.key === 'y' && e.ctrlKey) {
        e.preventDefault();
        handleRedoRef.current?.();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // ===== LEFT PANEL TOGGLE FUNCTIONS =====
  const toggleImageVisibility = () => {
    if (isImageVisible) {
      if (!isSourceTextVisible) return;
      setSavedTopPanelHeight(topPanelHeight);
      setTopPanelHeight(0);
      setIsImageVisible(false);
    } else {
      setTopPanelHeight(savedTopPanelHeight);
      setIsImageVisible(true);
    }
  };

  const toggleSourceTextVisibility = () => {
    if (isSourceTextVisible) {
      if (!isImageVisible) return;
      setSavedTopPanelHeight(topPanelHeight);
      setTopPanelHeight(100);
      setIsSourceTextVisible(false);
    } else {
      setTopPanelHeight(savedTopPanelHeight);
      setIsSourceTextVisible(true);
    }
  };

  const toggleFullscreen = () => setIsFullscreen(!isFullscreen);

  // ===== SCENE NAVIGATION =====
  const handlePreviousScene = () => {
    if (currentSceneIndex > 0) setCurrentSceneIndex(currentSceneIndex - 1);
  };

  const handleNextScene = () => {
    if (currentSceneIndex < totalScenes - 1) setCurrentSceneIndex(currentSceneIndex + 1);
  };

  // ===== SCENE APPROVAL & NOTES =====
  const handleSceneApproval = (approved) => {
    setSceneApprovals({ ...sceneApprovals, [currentSceneIndex]: approved });
  };

  const handleNotesChange = (notes) => {
    setSceneNotes({ ...sceneNotes, [currentSceneIndex]: notes });
  };

  // ===== SAVE & CLOSE =====
  const handleSave = () => {
    onSaveChanges({
      sceneApprovals,
      sceneNotes,
      totalScenes,
      reviewedScenes: Object.keys(sceneApprovals).length
    });
  };

  // ===== SWITCH VIEW MODE WITH SCROLL PRESERVATION =====
  const switchViewMode = (newMode) => {
    const scrollableEl = validationContentRef.current?.querySelector(
      '.simplification-validation-view, .scene-details-container'
    );
    if (scrollableEl) {
      setViewModeScrollPositions(prev => ({ ...prev, [viewMode]: scrollableEl.scrollTop }));
    }
    setViewMode(newMode);
  };

  // ===== NAVIGATE TO FLAG BY INDEX =====
  const navigateToFlag = (index) => {
    if (index >= 0 && index < totalFlags) {
      setCurrentFlagIndex(index);
      if (index === totalFlags - 1) setHasReachedLastFlag(true);

      setSelectedTradeoffDimension(null);
      setIsEpvlRationaleExpanded(false);
      setIsCustomMode(false);
      setCustomRevisionText('');

      const flag = allFlags[index];
      if (flag) {
        setSelectedDimension(flag.dimensions[0]?.name);
        setViewMode('validation');
      }
    }
  };


  // ===== PROMPT EDITING =====

  // Single apply entry point: updates description display, prompt, flag spans, and history.
  // flaggedTextForPrompt: the text to reference in the prompt instruction (conflicts use
  //   conflict.flagged_text; standalone flags use flag.flaggedText).
  // type: 'suggestion' | 'custom' | 'conflict'
  const applyEdit = (appliedFlag, suggestion, type = 'suggestion', flaggedTextForPrompt = null) => {
    if (!suggestion) return;
    const { spanStart, spanEnd, id, flaggedText } = appliedFlag;
    const promptFlaggedText = flaggedTextForPrompt ?? flaggedText;

    // --- Description update ---
    const currentDesc = workingDescriptions[currentSceneIndex] ?? currentScene?.image_description ?? '';
    const updatedDesc = currentDesc.substring(0, spanStart) + suggestion + currentDesc.substring(spanEnd);
    const delta = suggestion.length - (spanEnd - spanStart);

    // --- Prompt update ---
    const promptBefore = editedPrompts[currentSceneIndex] ?? currentScene?.visual_prompt ?? '';
    const instruction = promptFlaggedText
      ? `\n\nRevise: instead of showing "${promptFlaggedText}", show "${suggestion}".`
      : `\n\nRevise: ${suggestion}`;
    const promptAfter = promptBefore + instruction;

    // --- History record ---
    const historyRecord = {
      timestamp: Date.now(),
      flagId: id,
      sceneIndex: currentSceneIndex,
      spanStart,
      spanEnd,
      oldText: flaggedText,
      newText: suggestion,
      type,
      promptBefore,
      promptAfter,
      savedFlagIndex: currentFlagIndex,
    };

    setWorkingDescriptions(prev => ({ ...prev, [currentSceneIndex]: updatedDesc }));
    setAppliedFlagIds(prev => new Set([...prev, id]));
    setEditedPrompts(prev => ({ ...prev, [currentSceneIndex]: promptAfter }));
    setEditHistory(prev => [...prev, historyRecord]);
    setRedoStack([]);

    logEducatorAction({
      jobId,
      dimensions: (appliedFlag.dimensions || []).map(d => d.name),
      spanStart,
      spanEnd,
      action: type === 'custom' ? 'custom' : 'apply',
      appliedText: suggestion,
    });

    if (delta !== 0) {
      setAllFlags(prev => prev.map(f => {
        if (f.id === id) return f; // applied flag kept at original span (hidden via appliedFlagIds)
        if (f.spanStart >= spanEnd) {
          return { ...f, spanStart: f.spanStart + delta, spanEnd: f.spanEnd + delta };
        }
        return f;
      }));
    }

    navigateToFlag(currentFlagIndex + 1 < totalFlags ? currentFlagIndex + 1 : currentFlagIndex);
  };

  // Enter custom mode: pre-fill textarea with the EPVL suggestion for the current flag
  // so the user can tweak it rather than starting from scratch.
  // The textarea appears inline in the right panel where the suggestion was shown.
  const handleEnterCustomMode = () => {
    if (!currentFlag) return;
    let suggestion = '';
    if (currentFlag.isConflict) {
      const conflict = currentFlag.conflictData;
      const dimFlag = selectedTradeoffDimension
        ? conflict?.flags_by_dimension?.[selectedTradeoffDimension]
        : null;
      suggestion = dimFlag?.suggestion || conflict?.suggested_resolution || '';
    } else {
      const dim = currentFlag.dimensions.find(d => d.name === selectedDimension) || currentFlag.dimensions[0];
      suggestion = dim?.suggestion || '';
    }
    customSuggestionRef.current = suggestion; // store for handleApplyCustom fallback
    setCustomRevisionText('');
    setIsCustomMode(true);
  };

  // Apply custom revision: use the user-written text as the revision instruction.
  // Falls back to the placeholder (the EPVL suggestion) if the field is left empty.
  const handleApplyCustom = () => {
    const text = customRevisionText.trim() || customSuggestionRef.current || '';
    if (!text || !currentFlag) return;
    applyEdit(currentFlag, text, 'custom');
    setIsCustomMode(false);
    setCustomRevisionText('');
    customSuggestionRef.current = '';
  };

  // Cancel custom mode without applying
  const handleCancelCustom = () => {
    setIsCustomMode(false);
    setCustomRevisionText('');
    customSuggestionRef.current = '';
  };

  // Keep / dismiss current flag without editing prompt
  const handleKeep = () => {
    if (!currentFlag) return;
    setFlagReviewStatus(prev => ({ ...prev, [currentFlag.id]: { status: 'accepted' } }));
    logEducatorAction({
      jobId,
      dimensions: (currentFlag.dimensions || []).map(d => d.name),
      spanStart: currentFlag.spanStart,
      spanEnd: currentFlag.spanEnd,
      action: 'keep_original',
    });
    navigateToFlag(currentFlagIndex + 1 < totalFlags ? currentFlagIndex + 1 : currentFlagIndex);
  };

  // Regenerate current scene with edited prompt
  const handleRegenerate = async () => {
    const prompt = editedPrompts[currentSceneIndex] ?? currentScene?.visual_prompt;
    if (!prompt || isRegenerating) return;

    setIsRegenerating(true);
    setRegenError(null);

    try {
      const response = await fetch('http://localhost:5000/api/regenerate-visual-scene', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          visual_prompt: prompt,
          age: metadata?.age || 8,
          style: metadata?.style || 'painterly',
          original_text: originalText || '',
        }),
      });
      const rawText = await response.text();
      let data;
      try {
        data = JSON.parse(rawText);
      } catch {
        setRegenError(`Server error (${response.status}): empty or unreadable response — check terminal logs`);
        return;
      }

      if (!data.success) {
        setRegenError(data.error || 'Regeneration failed');
        return;
      }

      // Update localScenes in-place for this scene
      setLocalScenes(prev => {
        const updated = [...prev];
        updated[currentSceneIndex] = {
          ...updated[currentSceneIndex],
          image: data.image,
          validation: data.validation,
          image_description: data.image_description,
          visual_prompt: prompt,  // Save the edited prompt as the new prompt
        };
        return updated;
      });

      // Clear the edit (it's now the saved prompt) and reset flag state
      setEditedPrompts(prev => { const n = { ...prev }; delete n[currentSceneIndex]; return n; });
      setWorkingDescriptions(prev => { const n = { ...prev }; delete n[currentSceneIndex]; return n; });
      setAppliedFlagIds(new Set());
      setEditHistory([]);
      setRedoStack([]);
      setRegenCounts(prev => ({ ...prev, [currentSceneIndex]: (prev[currentSceneIndex] || 0) + 1 }));
      setFlagReviewStatus({});
      setCurrentFlagIndex(0);
      setResolutionMessage('Scene regenerated successfully!');
      setTimeout(() => setResolutionMessage(null), 3000);

    } catch (err) {
      setRegenError('Network error: ' + err.message);
    } finally {
      setIsRegenerating(false);
    }
  };

  // ===== UNDO / REDO HANDLERS =====

  const handleUndo = () => {
    if (editHistory.length === 0) return;
    const lastEdit = editHistory[editHistory.length - 1];
    const newHistory = editHistory.slice(0, -1);

    const flag = allFlags.find(f => f.id === lastEdit.flagId);
    if (!flag) return;

    // The applied newText currently sits at [flag.spanStart, flag.spanStart + newText.length]
    const currentEnd = flag.spanStart + lastEdit.newText.length;
    const currentDesc = workingDescriptions[currentSceneIndex] ?? currentScene?.image_description ?? '';

    // Restore old text
    const restoredDesc =
      currentDesc.substring(0, flag.spanStart) +
      lastEdit.oldText +
      currentDesc.substring(currentEnd);

    const undoDelta = lastEdit.oldText.length - lastEdit.newText.length; // = -(original delta)

    setWorkingDescriptions(prev => ({ ...prev, [currentSceneIndex]: restoredDesc }));
    setAppliedFlagIds(prev => { const n = new Set(prev); n.delete(lastEdit.flagId); return n; });

    // Restore prompt
    if (lastEdit.promptBefore === (localScenes[currentSceneIndex]?.visual_prompt ?? '')) {
      setEditedPrompts(prev => { const n = { ...prev }; delete n[currentSceneIndex]; return n; });
    } else {
      setEditedPrompts(prev => ({ ...prev, [currentSceneIndex]: lastEdit.promptBefore }));
    }

    // Restore the flag's span to its original (pre-apply) end, and shift subsequent flags back
    setAllFlags(prev => prev.map(f => {
      if (f.id === lastEdit.flagId) {
        return { ...f, spanEnd: flag.spanStart + lastEdit.oldText.length };
      }
      if (undoDelta !== 0 && f.spanStart >= currentEnd) {
        return { ...f, spanStart: f.spanStart + undoDelta, spanEnd: f.spanEnd + undoDelta };
      }
      return f;
    }));

    setEditHistory(newHistory);
    setRedoStack(prev => [...prev, lastEdit]);

    // Navigate to the undone flag
    const flagIndex = allFlags.findIndex(f => f.id === lastEdit.flagId);
    if (flagIndex !== -1) navigateToFlag(flagIndex);
  };

  const handleRedo = () => {
    if (redoStack.length === 0) return;
    const editToRedo = redoStack[redoStack.length - 1];
    const newRedoStack = redoStack.slice(0, -1);

    const flag = allFlags.find(f => f.id === editToRedo.flagId);
    if (!flag) return;

    // Flag's span is its original [spanStart, spanEnd] since it's not in appliedFlagIds
    const currentDesc = workingDescriptions[currentSceneIndex] ?? currentScene?.image_description ?? '';
    const redoDelta = editToRedo.newText.length - (flag.spanEnd - flag.spanStart);

    const redoneDesc =
      currentDesc.substring(0, flag.spanStart) +
      editToRedo.newText +
      currentDesc.substring(flag.spanEnd);

    setWorkingDescriptions(prev => ({ ...prev, [currentSceneIndex]: redoneDesc }));
    setAppliedFlagIds(prev => new Set([...prev, editToRedo.flagId]));
    setEditedPrompts(prev => ({ ...prev, [currentSceneIndex]: editToRedo.promptAfter }));

    setAllFlags(prev => prev.map(f => {
      if (f.id === editToRedo.flagId) return f; // keep at original span (hidden)
      if (redoDelta !== 0 && f.spanStart >= flag.spanEnd) {
        return { ...f, spanStart: f.spanStart + redoDelta, spanEnd: f.spanEnd + redoDelta };
      }
      return f;
    }));

    setEditHistory(prev => [...prev, editToRedo]);
    setRedoStack(newRedoStack);

    // Navigate to the redone flag
    const flagIndex = allFlags.findIndex(f => f.id === editToRedo.flagId);
    if (flagIndex !== -1) navigateToFlag(flagIndex);
  };

  // Keep undo/redo refs fresh so the keyboard handler (registered once) always calls current version
  useEffect(() => {
    handleUndoRef.current = handleUndo;
    handleRedoRef.current = handleRedo;
  });

  // ===== HELPERS =====
  const getDimensionDisplayName = (dimension) => {
    return dimension?.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
  };

  const getSeverityIcon = (severity) => {
    switch (severity?.toLowerCase()) {
      case 'critical': return '⚫';
      case 'major': return '🔴';
      case 'moderate': return '🟠';
      case 'minor': return '🟡';
      case 'info': return '🔵';
      default: return '⚪';
    }
  };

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

  // Dimension → color map. Mirrors M1's palette so the M4 highlights show
  // the same dimension cue as the text panels (blue = semantic, etc.).
  const getDimensionColor = (dimensionName) => {
    const colorMap = {
      'semantic_fidelity': '#3b82f6',             // Blue
      'developmental_appropriateness': '#a855f7', // Purple
      'cultural_sensitivity': '#14b8a6',          // Teal
      'ethical_transparency': '#f97316'           // Orange
    };
    return colorMap[dimensionName] || '#6b7280';  // Gray fallback
  };

  // Short slug for `.panel-flag-dot.dim-<slug>` — same palette as
  // `getDimensionColor` above so the strip dots match the highlights.
  const dimensionSlug = (flag) => {
    if (flag?.isConflict || (flag?.dimensions?.length || 0) > 1) return 'conflict';
    const name = flag?.dimensions?.[0]?.name;
    if (name === 'semantic_fidelity') return 'semantic';
    if (name === 'developmental_appropriateness') return 'developmental';
    if (name === 'cultural_sensitivity') return 'cultural';
    if (name === 'ethical_transparency') return 'ethical';
    return 'semantic';
  };

  // M1-style flag color: dimension color for single-dim flags, pink for
  // conflicts. Status only really has two values in M4 (unreviewed vs.
  // current) — applied flags are filtered out of the highlight loop, so
  // we don't need the full M1 status table.
  const getFlagColor = (flag, isCurrent) => {
    const isMulti = flag.dimensions.length > 1;
    const base = isMulti ? '#ec4899' : getDimensionColor(flag.dimensions[0]?.name);
    return {
      base,
      opacity: isMulti ? (isCurrent ? 0.55 : 0.5) : (isCurrent ? 0.45 : 0.4),
      isMultiDimensional: isMulti,
      isConflict: isMulti
    };
  };

  const cleanText = (text) => {
    if (!text) return text;
    let cleaned = text.replace(/^\n{2,}/, '\n');
    cleaned = cleaned.replace(/\n{2,}$/, '\n');
    cleaned = cleaned.trim();
    return cleaned;
  };

  // ===== RENDER HIGHLIGHTED TEXT (M1-style: dimension fill + underline) =====
  // Image-description flags don't nest the way M1's text spans can, so this
  // is a simpler loop than M1's boundary renderer, but the per-span styling
  // matches `simplification-flag-highlight` exactly so the visual reads the
  // same across all four panels.
  const renderHighlightedText = (text) => {
    if (!text) return null;
    if (allFlags.length === 0) {
      return <span style={{ whiteSpace: 'pre-wrap' }}>{text}</span>;
    }

    const sorted = allFlags
      .map((flag, idx) => ({ flag, idx }))
      .sort((a, b) => a.flag.spanStart - b.flag.spanStart);

    const parts = [];
    let pos = 0;

    for (const { flag, idx } of sorted) {
      if (appliedFlagIds.has(flag.id)) continue; // already applied inline — no highlight
      const start = Math.max(0, flag.spanStart);
      const end = Math.min(text.length, flag.spanEnd);
      if (end <= start || start < pos) continue;

      if (start > pos) {
        parts.push(<span key={`t-${pos}`}>{text.slice(pos, start)}</span>);
      }

      const isCurrent = idx === currentFlagIndex;
      const colorInfo = getFlagColor(flag, isCurrent);
      const isConflict = colorInfo.isConflict;
      const borderWidth = isCurrent ? '3px' : '2px';
      const boxShadow = isCurrent
        ? `0 0 12px ${colorInfo.base}80`
        : isConflict ? `0 0 6px ${colorInfo.base}60, inset 0 0 8px ${colorInfo.base}20` : 'none';
      const label = flag.dimensions[0]?.description || flag.flaggedText || '';
      const alphaHex = Math.round(colorInfo.opacity * 255).toString(16).padStart(2, '0');

      parts.push(
        <span
          key={`f-${idx}`}
          onClick={(e) => { e.stopPropagation(); e.preventDefault(); navigateToFlag(idx); }}
          className={`simplification-flag-highlight ${isConflict ? 'conflict-flag' : ''}`}
          data-multi-dimensional={colorInfo.isMultiDimensional}
          data-conflict={isConflict}
          style={{
            position: 'relative',
            backgroundColor: `${colorInfo.base}${alphaHex}`,
            borderBottom: `${borderWidth} solid ${colorInfo.base}`,
            cursor: 'pointer',
            transition: 'all 0.2s ease',
            boxShadow,
            fontWeight: isCurrent ? '600' : (isConflict ? '500' : 'normal'),
            textDecoration: 'none',
            pointerEvents: 'auto'
          }}
          title={label}
        >
          {text.slice(start, end)}
        </span>
      );

      pos = end;
    }

    if (pos < text.length) {
      parts.push(<span key="t-end">{text.slice(pos)}</span>);
    }

    return <>{parts}</>;
  };

  // ===== NO FLAGS FALLBACK =====
  if (scenes && scenes.length > 0 && currentScene && currentScene.validation && totalFlags === 0 &&
      currentScene.validation.dimensions && Object.keys(currentScene.validation.dimensions).length > 0) {
    // Only show no-flags if we've actually processed — allFlags starts empty before useEffect fires
    // We let the normal render handle this gracefully with the "no flags" message inline
  }

  // ===== RENDER =====
  return (
    <div className={`validation-panel-overlay vr-overlay ${theme}`}>
      <div className={`validation-panel-container vr-panel ${theme}`}>

        {/* Header */}
        <div className={`validation-panel-header-container border-bottom ${theme}`}>
          <div className="validation-panel-header-left">
            <h2 className="simplification-header-title">Visual Re-Narration</h2>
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
            <button onClick={onClose} className="simplification-close-button">
              ✕ Close
            </button>
          </div>
        </div>

        {/* Main Content Area */}
        <div className="simplification-panel-body">

          {/* Left Panel — Image & Source Text */}
          <div
            className="visual-content-panel"
            ref={contentPanelRef}
            style={{ borderRight: `1px solid ${theme === 'light' ? '#e5e7eb' : '#374151'}` }}
          >
            {/* Top Section — Generated Image */}
            <div
              className="visual-section"
              style={{ height: isImageVisible ? `${topPanelHeight}%` : 'auto' }}
            >
              {isImageVisible ? (
                <div className="image-display-container">
                  {currentScene && currentScene.image ? (
                    <>
                      {currentScene.image.url ? (
                        <div className="generated-image-wrapper">
                          {isRegenerating && (
                            <div className="image-regenerating-overlay">
                              <div className="regen-spinner" />
                              <span className="regen-spinner-label">Regenerating scene…</span>
                            </div>
                          )}
                          <button
                            className="fullscreen-button"
                            onClick={toggleFullscreen}
                            title="View fullscreen"
                          >
                            ⛶
                          </button>
                          <img
                            src={currentScene.image.url}
                            alt={`Scene ${currentSceneIndex + 1}: ${currentScene.narrative_moment}`}
                            className="generated-image"
                            onError={(e) => {
                              e.target.style.display = 'none';
                              e.target.nextSibling.style.display = 'block';
                            }}
                          />
                          <div className="image-load-error" style={{ display: 'none' }}>
                            <p>⚠️ Image failed to load</p>
                            <p className="error-hint">The image URL may have expired or is inaccessible.</p>
                          </div>
                        </div>
                      ) : currentScene.image.status === 'failed' ? (
                        <div className="image-generation-failed">
                          <div className="failed-icon">✗</div>
                          <h3>Image Generation Failed</h3>
                          <p>{currentScene.image.error || 'Unknown error occurred'}</p>
                        </div>
                      ) : (
                        <div className="image-not-available">
                          <div className="info-icon">ℹ</div>
                          <h3>Image Not Available</h3>
                          <p>This scene was not generated as an image.</p>
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="no-image-data">
                      <p>No image data available for this scene.</p>
                    </div>
                  )}
                </div>
              ) : (
                <div className="text-label-collapsed" onClick={toggleImageVisibility} title="Click to show">
                  <span>Generated Image — Scene {currentSceneIndex + 1}</span>
                  <span className="toggle-arrow">▼</span>
                </div>
              )}
            </div>

            {/* Draggable Divider */}
            {isImageVisible && isSourceTextVisible && (
              <div className="text-divider" onMouseDown={() => setIsDragging(true)} />
            )}

            {/* Bottom Section — Tabbed: Scene analysis / Original prompt */}
            <div
              className="visual-section"
              style={{ height: isSourceTextVisible ? `${100 - topPanelHeight}%` : 'auto' }}
            >
              {isSourceTextVisible ? (
                <div className="bottom-tab-panel" style={{ height: '100%' }}>
                  {/* Tab bar */}
                  <div className={`bottom-tab-bar ${theme}`}>
                    <button
                      className={`bottom-tab-button ${theme} ${activeBottomTab === 'scene' ? 'active' : ''}`}
                      onClick={() => setActiveBottomTab('scene')}
                    >
                      Scene
                      {hasPromptEdits && <span className="prompt-edited-dot" title="Prompt has unsaved edits" />}
                    </button>
                    <button
                      className={`bottom-tab-button ${theme} ${activeBottomTab === 'prompt' ? 'active' : ''}`}
                      onClick={() => setActiveBottomTab('prompt')}
                    >
                      Prompt
                    </button>
                  </div>

                  {/* Tab content */}
                  {activeBottomTab === 'scene' ? (
                    /* Scene tab: working description (inline Apply edits) with flag highlights */
                    <div className={`source-text-content scene-text-highlighted ${theme}`}>
                      {displayDescription
                        ? <p style={{ whiteSpace: 'pre-wrap', margin: 0 }}>{renderHighlightedText(displayDescription)}</p>
                        : <p className="no-content-hint">No scene analysis available.</p>
                      }
                    </div>
                  ) : (
                    <div className={`source-text-content ${theme}`}>
                      <ReactMarkdown>{originalText || 'No source text available.'}</ReactMarkdown>
                    </div>
                  )}
                </div>
              ) : (
                <div className="text-label-collapsed" onClick={toggleSourceTextVisibility} title="Click to show">
                  <span>{activeBottomTab === 'scene' ? 'Scene' : 'Prompt'}</span>
                  <span className="toggle-arrow">▲</span>
                </div>
              )}
            </div>
          </div>

          {/* Right Panel — Validation Results */}
          <div className="simplification-validation-content" ref={validationContentRef}>

            {/* View Mode Toggle */}
            <div className={`simplification-view-mode-selector border-bottom ${theme}`}>
              <button
                className={`simplification-view-button ${theme} ${viewMode === 'validation' ? 'active' : ''}`}
                onClick={() => switchViewMode('validation')}
              >
                Validation
              </button>
              <button
                className={`simplification-view-button ${theme} ${viewMode === 'scene-details' ? 'active' : ''}`}
                onClick={() => switchViewMode('scene-details')}
              >
                Scene Details
              </button>
            </div>

            {/* Flag progress strip — shared `.panel-flag-progress`. Shows
                the flags inside the current scene so M4 has the same
                "where am I" affordance as the text-based panels. Each dot
                is tinted by DIMENSION so it matches the highlight color;
                hollow → filled marks an applied flag. M4 doesn't use
                flagReviewStatus the way M1/M3 do — `appliedFlagIds`
                tracks which flags have been patched into the working
                description, so we use that as the "reviewed" signal. */}
            {viewMode === 'validation' && totalFlags > 0 && (
              <div className={`panel-flag-progress ${theme}`}>
                <span className="panel-flag-progress-label">Flags</span>
                <div className="panel-flag-progress-dots" role="tablist" aria-label="Flag navigation">
                  {allFlags.map((flag, i) => {
                    const isReviewed = appliedFlagIds.has(flag.id);
                    const isCurrent = i === currentFlagIndex;
                    const isVisited = visitedFlagIdSet.has(flag.id);
                    const dimSlug = dimensionSlug(flag);
                    const sev = (flag.dimensions[0]?.severity || '').toLowerCase();
                    const dimName = flag.dimensions[0]?.name?.replace(/_/g, ' ') || '';
                    return (
                      <button
                        key={flag.id}
                        type="button"
                        role="tab"
                        aria-selected={isCurrent}
                        className={`panel-flag-dot dim-${dimSlug} ${isCurrent ? 'current' : ''} ${isReviewed ? 'reviewed' : ''} ${isVisited ? 'visited' : ''}`}
                        onClick={() => navigateToFlag(i)}
                        title={`Flag ${i + 1} of ${totalFlags}${flag.isConflict ? ' — conflict' : ` — ${dimName}`}${sev ? ` (${sev})` : ''}${isReviewed ? ' ✓ applied' : ''}`}
                      />
                    );
                  })}
                </div>
                <span className="panel-flag-progress-counter">
                  {`${allFlags.filter(f => appliedFlagIds.has(f.id)).length} / ${totalFlags} applied`}
                </span>
              </div>
            )}

            {/* Unified Validation View */}
            {viewMode === 'validation' && (
              <div className={`simplification-validation-view ${theme}`}>
                {!currentFlag && (
                  <div className="no-segments" style={{ padding: '1.5rem', textAlign: 'center' }}>
                    {totalFlags === 0 && currentScene?.validation?.dimensions ? (
                      <div style={{
                        color: theme === 'light' ? '#16a34a' : '#4ade80',
                        fontSize: '1rem',
                        fontWeight: 500,
                        backgroundColor: theme === 'light' ? 'rgba(34, 197, 94, 0.05)' : 'rgba(34, 197, 94, 0.1)',
                        border: `1px solid ${theme === 'light' ? 'rgba(34, 197, 94, 0.2)' : 'rgba(34, 197, 94, 0.3)'}`,
                        borderRadius: '0.5rem',
                        padding: '1.5rem'
                      }}>
                        ✓ No validation flags for this scene
                      </div>
                    ) : (
                      <p>No validation data available for this scene.</p>
                    )}
                  </div>
                )}
                {currentFlag && currentFlag.isConflict && (() => {
                  // ── Conflict flag: full conflict card ──────────────────────────
                  const conflict = currentFlag.conflictData;
                  if (!conflict) {
                    return (
                      <div className={`no-conflict-message ${theme}`}>
                        <p>No conflict analysis available for this flag.</p>
                        <p className="no-conflict-subtext">
                          Flag span: {currentFlag.spanStart}-{currentFlag.spanEnd} | Dimensions: {currentFlag.dimensions.length}
                        </p>
                      </div>
                    );
                  }

                  const dimensionValidations = [];
                  if (conflict.flags_by_dimension) {
                    Object.entries(conflict.flags_by_dimension).forEach(([dimName, flagData]) => {
                      if (!dimensionValidations.find(d => d.name === dimName)) {
                        dimensionValidations.push({
                          name: dimName,
                          severity: flagData.severity,
                          description: flagData.description || '',
                          suggestion: flagData.suggestion || '',
                          flag_labels: flagData.flag_labels || [],
                          policy_ids: flagData.policy_ids || [],
                          policies_resolved: flagData.policies_resolved || []
                        });
                      }
                    });
                  } else if (conflict.dimensions_involved) {
                    conflict.dimensions_involved.forEach(dimName => {
                      const dimFromFlag = currentFlag.dimensions.find(d => d.name === dimName);
                      if (dimFromFlag && !dimensionValidations.find(d => d.name === dimName)) {
                        dimensionValidations.push({
                          name: dimName,
                          severity: dimFromFlag.severity,
                          description: dimFromFlag.description || '',
                          suggestion: dimFromFlag.suggestion || '',
                          flag_labels: dimFromFlag.flag_labels || [],
                          policy_ids: dimFromFlag.policy_ids || [],
                          policies_resolved: dimFromFlag.policies_resolved || []
                        });
                      }
                    });
                  }

                  const activeDim = selectedTradeoffDimension;
                  const isEpvlSelected = !selectedTradeoffDimension;

                  return (
                      <>
                        {/* Conflict Header */}
                        <div className={`conflict-header-container ${theme}`}>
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
                          <div className={`conflict-flagged-text ${theme}`}>
                            <strong>Flagged content:</strong> "{conflict.flagged_text}"
                          </div>
                        </div>

                        {/* Compact Conflict Summary */}
                        <div className={`conflict-summary-compact ${theme}`}>
                          <span className={`conflict-summary-text ${theme}`}>
                            {conflict.description}
                            {conflict.precedence && conflict.precedence_reasoning && (
                              <> <strong>Priority: {getDimensionDisplayName(conflict.precedence)}</strong> — {conflict.precedence_reasoning}</>
                            )}
                          </span>
                        </div>

                        {/* Individual Dimension Perspectives */}
                        <div className="mb-1">
                          <h4 className={`conflict-section-heading large-margin ${theme}`}>
                            Individual Dimension Perspectives ({conflict.dimensions_involved?.length || 0})
                          </h4>

                          {dimensionValidations.length > 0 ? (
                            <>
                              {/* EPVL Synthesized Resolution card (read-only in M4) */}
                              <div
                                className={`dimension-perspective-card clickable ${isEpvlSelected ? 'priority' : ''} epvl-card ${theme}`}
                                onClick={() => setSelectedTradeoffDimension(null)}
                              >
                                <div className="epvl-card-body">
                                  <div className="dimension-perspective-header">
                                    <div className={`dimension-perspective-name epvl-label ${theme}`}>
                                      EPVL Synthesized Resolution
                                      {isEpvlSelected && (
                                        <span className="dimension-priority-badge">✓ SELECTED</span>
                                      )}
                                    </div>
                                  </div>
                                  {isCustomMode && isEpvlSelected ? (
                                    <div className={`dimension-perspective-suggestion ${theme}`}>
                                      <strong className={`dimension-perspective-name ${theme}`}>Your Revision:</strong>
                                      <textarea
                                        ref={customTextareaRef}
                                        className={`custom-revision-textarea ${theme}`}
                                        value={customRevisionText}
                                        onChange={e => {
                                          setCustomRevisionText(e.target.value);
                                          e.target.style.height = 'auto';
                                          e.target.style.height = e.target.scrollHeight + 'px';
                                        }}
                                        placeholder={conflict.suggested_resolution || ''}
                                        onClick={e => e.stopPropagation()}
                                      />
                                    </div>
                                  ) : (
                                    <div className={`dimension-perspective-suggestion ${theme}`}>
                                      <strong className={`dimension-perspective-name ${theme}`}>Suggestion:</strong> "{conflict.suggested_resolution || 'No automated suggestion available'}"
                                    </div>
                                  )}
                                  {!isCustomMode && conflict.resolution_rationale && (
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
                                  {!isCustomMode && (
                                    <p className="regeneration-note" style={{ marginTop: '0.5rem' }}>
                                      💡 Apply patches the generation prompt. Regenerate to create a new image.
                                    </p>
                                  )}
                                </div>
                              </div>

                              {/* Individual dimension cards */}
                              {dimensionValidations.map((dim, idx) => (
                                <div
                                  key={idx}
                                  className={`dimension-perspective-card clickable ${dim.name === activeDim ? 'priority' : ''} ${theme}`}
                                  onClick={() => setSelectedTradeoffDimension(dim.name)}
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
                                      backgroundColor: getSeverityColor(dim.severity)
                                    }}>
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
                            </>
                          ) : (
                            conflict.dimensions_involved?.map((dim, idx) => (
                              <div
                                key={idx}
                                className={`dimension-fallback-card ${dim === conflict.precedence ? 'priority' : 'normal'} ${theme}`}
                              >
                                {getDimensionDisplayName(dim)}
                                {dim === conflict.precedence && ' ✓ PRIORITY'}
                              </div>
                            ))
                          )}
                        </div>

                        {/* Resolvability Status */}
                        <div className={`resolvability-status ${conflict.resolvable ? 'resolvable' : 'not-resolvable'} ${theme}`} style={{
                          color: theme === 'dark' ? '#d1d5db' : '#374151'
                        }}>
                          <strong>{conflict.resolvable ? '✅ Resolvable' : '⚠️ Requires Significant Revision'}</strong>
                          {conflict.resolvable
                            ? ' — This conflict can be addressed with prompt refinement.'
                            : ' — This conflict may require substantial reworking of the visual prompt.'}
                        </div>
                      </>
                    );
                  })()}
                {currentFlag && !currentFlag.isConflict && (() => {
                  // ── Standalone flag: unified card (M1-style) ───────────────────
                  const dim = currentFlag.dimensions.find(d => d.name === selectedDimension) || currentFlag.dimensions[0];
                  return (
                    <>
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
                        className={`dimension-perspective-card epvl-card ${isCustomMode ? 'priority' : ''} ${isEpvlWiping ? 'wiping' : ''} ${theme}`}
                      >
                        <div className={`epvl-card-body${isEpvlWiping ? ' dimming' : ''}`}>
                          <div className="dimension-perspective-header">
                            <div className={`dimension-perspective-name epvl-label ${theme}`}>
                              {getDimensionDisplayName(dim.name)}
                              {!isCustomMode && (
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
                              <strong className={`dimension-perspective-name ${theme}`}>Issue:</strong> {dim.description}
                            </div>
                          )}
                          {dim.additional_issues?.map((ai, idx) => (
                            <div key={idx} className={`dimension-perspective-issue ${theme}`}
                              style={{ marginTop: '0.35rem', paddingTop: '0.35rem', borderTop: `1px dashed ${theme === 'dark' ? '#374151' : '#d1d5db'}` }}>
                              <strong className={`dimension-perspective-name ${theme}`}>Also:</strong> {ai.description}
                            </div>
                          ))}

                          {isCustomMode ? (
                            <div className={`dimension-perspective-suggestion ${theme}`}>
                              <strong className={`dimension-perspective-name ${theme}`}>Your Revision:</strong>
                              <textarea
                                ref={customTextareaRef}
                                className={`custom-revision-textarea ${theme}`}
                                style={{ fontFamily: 'inherit', fontSize: 'inherit', lineHeight: 'inherit' }}
                                value={customRevisionText}
                                onChange={e => {
                                  setCustomRevisionText(e.target.value);
                                  e.target.style.height = '0px';
                                  e.target.style.height = e.target.scrollHeight + 'px';
                                }}
                                placeholder={dim.suggestion || 'Enter your revision instruction…'}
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
                              <PolicyDisclosure policies={dim.policies_resolved} theme={theme} />
                            </>
                          )}
                        </div>
                      </div>
                    </>
                  );
                })()}
              </div>
            )}

            {/* Scene Details View */}
            {viewMode === 'scene-details' && (
              <div className="scene-details-container">
                {!currentScene ? (
                  <p>No scene data available.</p>
                ) : (
                  <>
                    <h3 className="scene-details-title">
                      Scene {currentSceneIndex + 1}: {currentScene.narrative_moment}
                    </h3>

                    {/* Emotional Tone */}
                    {currentScene.emotional_tone && (
                      <div className="scene-detail-section compact">
                        <h4>Emotional Tone:</h4>
                        <div className="emotional-tone-display">
                          🎭 {currentScene.emotional_tone}
                        </div>
                      </div>
                    )}

                    {/* Symbolic Elements */}
                    {currentScene.symbolic_elements && currentScene.symbolic_elements.length > 0 && (
                      <div className="scene-detail-section">
                        <h4>Symbolic Elements:</h4>
                        <div className="symbolic-elements-list">
                          {currentScene.symbolic_elements.map((element, idx) => (
                            <span key={idx} className="symbolic-element-badge">
                              {element}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Pedagogical Rationale */}
                    {currentScene.pedagogical_rationale && (
                      <div className="scene-detail-section">
                        <h4>Pedagogical Rationale:</h4>
                        <div className="pedagogical-rationale-text">
                          {cleanText(currentScene.pedagogical_rationale)}
                        </div>
                      </div>
                    )}

                    {/* Interpretation Questions */}
                    {currentScene.interpretation_questions && currentScene.interpretation_questions.length > 0 && (
                      <div className="scene-detail-section">
                        <h4>Interpretation Questions for Learners:</h4>
                        <ol className="interpretation-questions-list">
                          {currentScene.interpretation_questions.map((question, idx) => (
                            <li key={idx} className="interpretation-question-item">
                              {cleanText(question)}
                            </li>
                          ))}
                        </ol>
                      </div>
                    )}

                    {/* Educator Notes */}
                    <div className="scene-detail-section">
                      <h4>Educator Notes:</h4>
                      <textarea
                        className="educator-notes-input"
                        placeholder="Add notes about this scene, suggestions for classroom use, modifications needed, etc."
                        value={sceneNotes[currentSceneIndex] || ''}
                        onChange={(e) => handleNotesChange(e.target.value)}
                        rows="4"
                      />
                    </div>
                  </>
                )}
              </div>
            )}

            {/* Footer — matches M1 SimplificationPanel layout exactly */}
            <div className={`validation-panel-footer border-top ${theme}`}>

              {/* Status messages */}
              {resolutionMessage && (
                <div className="resolution-applied-status">{resolutionMessage}</div>
              )}
              {regenError && (
                <div className="regen-error-message">{regenError}</div>
              )}

              {/* Queued revisions bar — appears when prompt edits are staged */}
              {hasPromptEdits && viewMode !== 'scene-details' && (
                <div className="regen-queued-bar">
                  <span className="regen-queued-label">
                    ✎ Revisions queued — regenerate to apply
                  </span>
                  <button
                    className={`regen-queued-button ${isRegenerating ? 'loading' : ''}`}
                    onClick={handleRegenerate}
                    disabled={isRegenerating}
                  >
                    {isRegenerating ? '⟳ Regenerating…' : '⟳ Regenerate Image'}
                  </button>
                </div>
              )}

              {/* Single action-buttons row — identical structure to M1 */}
              <div className="footer-action-buttons">
                {viewMode === 'scene-details' ? (
                  /* Scene Details: Approve / Reject / Complete */
                  <>
                    <button
                      onClick={() => handleSceneApproval(true)}
                      className={`action-button apply-button ${sceneApprovals[currentSceneIndex] === true ? 'active' : ''}`}
                    >
                      ✓ Approve
                    </button>
                    <button
                      onClick={() => handleSceneApproval(false)}
                      className={`action-button keep-original-button ${sceneApprovals[currentSceneIndex] === false ? 'active' : ''}`}
                    >
                      ✗ Needs Revision
                    </button>
                    {totalScenes > 1 && (
                      <button
                        onClick={currentSceneIndex < totalScenes - 1 ? handleNextScene : handlePreviousScene}
                        className="action-button custom-button"
                      >
                        {currentSceneIndex < totalScenes - 1 ? 'Next Scene →' : '← Prev Scene'}
                      </button>
                    )}
                    <button onClick={handleSave} className="action-button complete-button">
                      Complete
                    </button>
                  </>
                ) : (
                  /* Validation: Apply / Custom|Cancel / Keep Original + Regenerate or Complete */
                  <>
                    <button
                      className="action-button apply-button"
                      disabled={(() => {
                        if (!currentFlag) return true;
                        if (isCustomMode) return false; // always enabled; falls back to placeholder
                        if (currentFlag.isConflict) {
                          const conflict = currentFlag.conflictData;
                          const dimFlag = selectedTradeoffDimension
                            ? conflict?.flags_by_dimension?.[selectedTradeoffDimension]
                            : null;
                          return !(dimFlag?.suggestion || conflict?.suggested_resolution);
                        }
                        const dim = currentFlag.dimensions.find(d => d.name === selectedDimension) || currentFlag.dimensions[0];
                        return !dim?.suggestion;
                      })()}
                      onClick={() => {
                        if (!currentFlag) return;
                        if (isCustomMode) {
                          handleApplyCustom();
                          return;
                        }
                        if (currentFlag.isConflict) {
                          const conflict = currentFlag.conflictData;
                          const dimFlag = selectedTradeoffDimension
                            ? conflict?.flags_by_dimension?.[selectedTradeoffDimension]
                            : null;
                          const suggestion = dimFlag?.suggestion || conflict?.suggested_resolution;
                          applyEdit(currentFlag, suggestion, 'conflict', conflict?.flagged_text);
                        } else {
                          const dim = currentFlag.dimensions.find(d => d.name === selectedDimension) || currentFlag.dimensions[0];
                          applyEdit(currentFlag, dim?.suggestion, 'suggestion');
                        }
                      }}
                    >
                      Apply
                    </button>

                    <button
                      className={`action-button ${isCustomMode ? 'epvl-button' : 'custom-button'}`}
                      disabled={!currentFlag}
                      onClick={() => {
                        if (!currentFlag) return;
                        setIsEpvlWiping(true);
                        if (isCustomMode) {
                          setTimeout(() => handleCancelCustom(), 200);
                        } else {
                          setTimeout(() => {
                            handleEnterCustomMode();
                            requestAnimationFrame(() => customTextareaRef.current?.focus());
                          }, 200);
                        }
                        setTimeout(() => setIsEpvlWiping(false), 460);
                      }}
                    >
                      {isCustomMode ? 'Cancel' : 'Custom'}
                    </button>

                    <button
                      className="action-button keep-original-button"
                      disabled={!currentFlag}
                      onClick={handleKeep}
                    >
                      Keep Original
                    </button>

                    <button onClick={handleSave} className="action-button complete-button">
                      Complete
                    </button>
                  </>
                )}
              </div>

              {/* Scene nav row — minimal, M4-specific (below action buttons) */}
              {totalScenes > 1 && viewMode !== 'scene-details' && (
                <div className="footer-navigation-row">
                  <div className="footer-center-navigation">
                    <button
                      onClick={handlePreviousScene}
                      disabled={currentSceneIndex === 0}
                      className="nav-button"
                    >
                      ← Prev Scene
                    </button>
                    <div className="segment-counter-footer">
                      Scene {currentSceneIndex + 1} of {totalScenes}
                    </div>
                    <button
                      onClick={handleNextScene}
                      disabled={currentSceneIndex === totalScenes - 1}
                      className="nav-button"
                    >
                      Next Scene →
                    </button>
                  </div>
                </div>
              )}
            </div>

          </div>
        </div>

      </div>

      {/* Fullscreen Image Overlay */}
      {isFullscreen && currentScene?.image?.url && (
        <div className="fullscreen-overlay" onClick={toggleFullscreen}>
          <button className="fullscreen-close" onClick={toggleFullscreen} title="Exit fullscreen (ESC)">
            ✕
          </button>
          <img
            src={currentScene.image.url}
            alt={`Scene ${currentSceneIndex + 1}: ${currentScene.narrative_moment}`}
            className="fullscreen-image"
            onClick={(e) => e.stopPropagation()}
          />
        </div>
      )}
    </div>
  );
}
