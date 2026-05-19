import React, { useState, useCallback, useEffect } from 'react';
import './App.css';
import CustomDropdown from './components/CustomDropdown';
import NotificationCenter from './components/NotificationCenter';
import SessionListView from './components/SessionListView';
import SessionDetailView from './components/SessionDetailView';
import { useJobsRegistry } from './hooks/useJobsRegistry';
import { useSessionsCache } from './hooks/useSessionsCache';
import { useReportsCache } from './hooks/useReportsCache';
import { usePersistedState } from './hooks/usePersistedState';
import { saveFormDraft, loadFormDraft } from './lib/sessionStorage';

export default function TextTransformationApp() {
  const [textInput, setTextInput] = useState('');
  const [uploadedFile, setUploadedFile] = useState(null);
  const [selectedButton, setSelectedButton] = useState(null);
  const [ageParameter, setAgeParameter] = useState('');
  const [theme, setTheme] = usePersistedState('epvl:ui:theme', 'dark');

  // View routing — single state machine instead of three booleans.
  // 'form' shows the input panels; 'sessions' opens the session list;
  // 'session-detail' opens a single session (live or report).
  const [view, setView] = useState('form');
  const [activeSessionId, setActiveSessionId] = useState(null);

  // Module 3 (Multilingual) state
  const [multilingualStage, setMultilingualStage] = useState(1);
  const [generateAllStages, setGenerateAllStages] = useState(false);
  const [targetLanguage, setTargetLanguage] = useState('German');

  // Module 4 (Visual Re-Narration) state
  const [visualStyle, setVisualStyle] = useState('storybook');

  const buttons = [
    { id: 'simplification', label: 'Text Simplification',     color: 'blue'   },
    { id: 'reinvention',    label: 'Lexical Reinvention',     color: 'purple' },
    { id: 'multilingual',   label: 'Multilingual Integration',color: 'teal'   },
    { id: 'visual',         label: 'Visual Re-Narration',     color: 'red'    },
  ];

  const registry = useJobsRegistry();

  // App-level sessions cache — fetched eagerly on mount so the list view
  // opens with data already in hand. Switches to a faster poll while the
  // list is open.
  const sessionsCache = useSessionsCache();
  const reportsCache = useReportsCache();

  useEffect(() => {
    sessionsCache.setPolling(view === 'sessions');
  }, [view, sessionsCache]);

  // When the user opens the session list, prefetch reports for every
  // reviewed session in the background. By the time they click into one,
  // its report is already in the client cache → instant open.
  useEffect(() => {
    if (view !== 'sessions') return;
    const sessions = sessionsCache.sessions || [];
    const reviewedIds = sessions
      .filter((s) => s.status === 'reviewed')
      .map((s) => s.job_id)
      .filter(Boolean);
    if (reviewedIds.length) reportsCache.prefetch(reviewedIds);
  }, [view, sessionsCache.sessions, reportsCache]);

  // One-shot migration: panels used to persist state under non-namespaced
  // keys like `epvl:panel:simplification:editedText`. After v0.4 every key
  // includes the jobId; old keys can leak stale text/flags into new sessions.
  // This effect runs once on first mount post-upgrade.
  useEffect(() => {
    const flag = 'epvl:migrated:panel-keys-jobid';
    try {
      if (localStorage.getItem(flag)) return;
      const toRemove = [];
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (!k || !k.startsWith('epvl:panel:')) continue;
        // Pre-migration keys have exactly 3 colon-separated segments after
        // `epvl:panel:` (e.g. epvl:panel:simplification:editedText).
        // New keys have 4 (epvl:panel:simplification:<jobId>:editedText).
        if (k.split(':').length === 4) toRemove.push(k);
      }
      toRemove.forEach((k) => localStorage.removeItem(k));
      localStorage.setItem(flag, '1');
      if (toRemove.length) console.info(`[migration] cleared ${toRemove.length} stale panel key(s)`);
    } catch { /* ignore */ }
  }, []);

  const handleFileUpload = (event) => {
    const file = event.target.files[0];
    if (file && file.type === 'text/plain') {
      setUploadedFile(file);
      const reader = new FileReader();
      reader.onload = (e) => setTextInput(e.target.result);
      reader.readAsText(file);
    } else {
      alert('Please upload a text file (.txt)');
    }
  };

  const handleButtonClick = (buttonId) => setSelectedButton(buttonId);

  const handleApply = async () => {
    const payload = {
      text: textInput,
      age: parseInt(ageParameter),
      fileName: uploadedFile?.name || null,
    };
    if (selectedButton === 'multilingual') {
      payload.stage = multilingualStage;
      payload.sourceLanguage = 'English';
      payload.targetLanguage = targetLanguage;
      payload.generateAllStages = generateAllStages;
    }
    if (selectedButton === 'visual') {
      payload.style = visualStyle;
      payload.saveImages = false;
    }

    try {
      await registry.startJob(selectedButton, payload);
      // Form clears after submit so the user can immediately start another.
      setTextInput('');
      setUploadedFile(null);
      setAgeParameter('');
    } catch (error) {
      console.error('Error starting job:', error);
      alert(`❌ ${error.message}\n\nMake sure the API server is running on http://localhost:5000`);
    }
  };

  const getSelectedButtonData = () => buttons.find((btn) => btn.id === selectedButton);
  const toggleTheme = () => setTheme(theme === 'dark' ? 'light' : 'dark');

  // Form draft persistence (unsubmitted state survives a refresh).
  const [hydrated, setHydrated] = useState(false);
  useEffect(() => {
    const draft = loadFormDraft();
    if (draft) {
      if (typeof draft.textInput === 'string') setTextInput(draft.textInput);
      if (draft.ageParameter != null) setAgeParameter(String(draft.ageParameter));
      if (draft.selectedButton) setSelectedButton(draft.selectedButton);
      if (draft.multilingualStage != null) setMultilingualStage(draft.multilingualStage);
      if (typeof draft.generateAllStages === 'boolean') setGenerateAllStages(draft.generateAllStages);
      if (draft.targetLanguage) setTargetLanguage(draft.targetLanguage);
      if (draft.visualStyle) setVisualStyle(draft.visualStyle);
    }
    setHydrated(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    saveFormDraft({
      textInput, ageParameter, selectedButton, multilingualStage,
      generateAllStages, targetLanguage, visualStyle,
      fileName: uploadedFile?.name || null,
    });
  }, [hydrated, textInput, ageParameter, selectedButton, multilingualStage,
      generateAllStages, targetLanguage, visualStyle, uploadedFile]);

  // Scroll persistence for the form panels (kept from earlier UX).
  const textareaScrollRef = React.useRef(null);
  const panelLeftScrollRef = React.useRef(null);
  const panelRightScrollRef = React.useRef(null);

  useEffect(() => {
    if (!hydrated) return;
    let saved = null;
    try {
      const raw = localStorage.getItem('epvl:ui:scroll');
      if (raw) saved = JSON.parse(raw);
    } catch { /* ignore */ }
    const apply = () => {
      if (!saved) return;
      if (panelLeftScrollRef.current && typeof saved.leftY === 'number') {
        panelLeftScrollRef.current.scrollTop = saved.leftY;
      }
      if (panelRightScrollRef.current && typeof saved.rightY === 'number') {
        panelRightScrollRef.current.scrollTop = saved.rightY;
      }
      if (textareaScrollRef.current && typeof saved.textareaY === 'number') {
        textareaScrollRef.current.scrollTop = saved.textareaY;
      }
    };
    requestAnimationFrame(() => {
      apply();
      requestAnimationFrame(apply);
    });

    let rafId = 0;
    const snapshot = () => {
      if (rafId) return;
      rafId = requestAnimationFrame(() => {
        rafId = 0;
        try {
          localStorage.setItem('epvl:ui:scroll', JSON.stringify({
            leftY: panelLeftScrollRef.current?.scrollTop || 0,
            rightY: panelRightScrollRef.current?.scrollTop || 0,
            textareaY: textareaScrollRef.current?.scrollTop || 0,
          }));
        } catch { /* ignore */ }
      });
    };

    const targets = [
      panelLeftScrollRef.current,
      panelRightScrollRef.current,
      textareaScrollRef.current,
    ].filter(Boolean);
    for (const el of targets) el.addEventListener('scroll', snapshot, { passive: true });
    window.addEventListener('beforeunload', snapshot);
    document.addEventListener('visibilitychange', snapshot);
    return () => {
      for (const el of targets) el.removeEventListener('scroll', snapshot);
      window.removeEventListener('beforeunload', snapshot);
      document.removeEventListener('visibilitychange', snapshot);
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [hydrated]);

  // Toast → click handler.  Routes to the session-detail view (or list).
  const handleOpenSession = useCallback((jobId) => {
    if (jobId) {
      setActiveSessionId(jobId);
      setView('session-detail');
    } else {
      setView('sessions');
    }
  }, []);

  const handleCloseSessionDetail = useCallback(() => {
    setActiveSessionId(null);
    setView('sessions');
  }, []);

  const handleCloseSessions = useCallback(() => {
    setView('form');
    setActiveSessionId(null);
  }, []);

  // Active job count for the header badge.
  const activeCount = Object.values(registry.jobs).filter(
    (j) => j.status === 'queued' || j.status === 'transforming' || j.status === 'validating'
  ).length;

  return (
    <div className={`app-container ${theme}`}>
      {/* Header */}
      <div className="app-header">
        <div className="header-content">
          <button className="theme-toggle-button" onClick={toggleTheme} aria-label="Toggle theme">
            {theme === 'dark' ? (
              <svg className="theme-icon" fill="currentColor" viewBox="0 0 20 20">
                <path fillRule="evenodd" d="M10 2a1 1 0 011 1v1a1 1 0 11-2 0V3a1 1 0 011-1zm4 8a4 4 0 11-8 0 4 4 0 018 0zm-.464 4.95l.707.707a1 1 0 001.414-1.414l-.707-.707a1 1 0 00-1.414 1.414zm2.12-10.607a1 1 0 010 1.414l-.706.707a1 1 0 11-1.414-1.414l.707-.707a1 1 0 011.414 0zM17 11a1 1 0 100-2h-1a1 1 0 100 2h1zm-7 4a1 1 0 011 1v1a1 1 0 11-2 0v-1a1 1 0 011-1zM5.05 6.464A1 1 0 106.465 5.05l-.708-.707a1 1 0 00-1.414 1.414l.707.707zm1.414 8.486l-.707.707a1 1 0 01-1.414-1.414l.707-.707a1 1 0 011.414 1.414zM4 11a1 1 0 100-2H3a1 1 0 000 2h1z" clipRule="evenodd" />
              </svg>
            ) : (
              <svg className="theme-icon" fill="currentColor" viewBox="0 0 20 20">
                <path d="M17.293 13.293A8 8 0 016.707 2.707a8.001 8.001 0 1010.586 10.586z" />
              </svg>
            )}
          </button>
          <h1 className="header-title">Literary Transformation Platform</h1>
          <div className="header-right">
            <button
              type="button"
              className={`sessions-button ${activeCount > 0 ? 'has-active' : ''}`}
              onClick={() => setView(view === 'sessions' ? 'form' : 'sessions')}
            >
              Sessions{activeCount > 0 ? ` (${activeCount})` : ''}
            </button>
            <NotificationCenter
              registry={registry}
              currentView={view}
              onOpenSession={handleOpenSession}
            />
          </div>
        </div>
      </div>

      <div className="main-content">
        {/* Left Side - Input Section */}
        <div className="panel-left" ref={panelLeftScrollRef}>
          <div className="panel-container">
            <div className="section-header">
              <div className="section-accent"></div>
              <h2 className="section-title">Input Configuration</h2>
            </div>

            <div className="textarea-container">
              <label className="input-label">Text Content</label>
              <div className="textarea-wrapper">
                <textarea
                  ref={textareaScrollRef}
                  value={textInput}
                  onChange={(e) => setTextInput(e.target.value)}
                  className="text-input"
                  placeholder="Enter or paste text content..."
                />
                <div className="char-counter">{textInput.length} chars</div>
              </div>
            </div>

            <div className="file-upload-container">
              <label className="input-label">Document Upload</label>
              <label className="file-upload-zone">
                <div className="upload-content">
                  <div className="upload-icon-wrapper">
                    <svg className="upload-icon" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
                    </svg>
                  </div>
                  <p className="upload-text">
                    <span className="upload-text-bold">Upload file</span> or drag and drop
                  </p>
                  <p className="upload-hint">TXT format only</p>
                </div>
                <input
                  type="file"
                  className="file-input-hidden"
                  accept=".txt"
                  onChange={handleFileUpload}
                />
              </label>
              {uploadedFile && (
                <div className="file-success">
                  <div className="success-icon-wrapper">
                    <svg className="success-icon" fill="currentColor" viewBox="0 0 20 20">
                      <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                    </svg>
                  </div>
                  <div className="file-info">
                    <p className="file-name">{uploadedFile.name}</p>
                    <p className="file-status">File uploaded successfully</p>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Right Side - Transformation Section */}
        <div className="panel-right" ref={panelRightScrollRef}>
          <div className="panel-container">
            <div className="section-header">
              <div className="section-accent"></div>
              <h2 className="section-title">Transformation Options</h2>
            </div>

            <div className="buttons-container">
              {buttons.map((button) => (
                <button
                  key={button.id}
                  onClick={() => handleButtonClick(button.id)}
                  className={`transform-button ${selectedButton === button.id ? `selected ${button.color}` : ''}`}
                >
                  <span>{button.label}</span>
                  {selectedButton === button.id && (
                    <div className="checkmark-wrapper">
                      <svg className="checkmark-icon" fill="currentColor" viewBox="0 0 20 20">
                        <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" />
                      </svg>
                    </div>
                  )}
                </button>
              ))}
            </div>

            {selectedButton && (
              <div className="age-parameter-container">
                <div className="age-language-row">
                  <div className="age-input-wrapper">
                    <label className="input-label">Age Parameter</label>
                    <input
                      type="text"
                      inputMode="numeric"
                      value={ageParameter}
                      onChange={(e) => {
                        const value = e.target.value;
                        if (value === '' || /^\d{1,2}$/.test(value)) setAgeParameter(value);
                      }}
                      className="age-input"
                      placeholder="Enter age"
                      autoComplete="off"
                    />
                  </div>

                  {selectedButton === 'multilingual' && (
                    <div className="target-language-wrapper">
                      <label className="input-label">Target Language</label>
                      <input
                        type="text"
                        value={targetLanguage}
                        onChange={(e) => setTargetLanguage(e.target.value)}
                        className="language-input"
                        placeholder="German"
                      />
                    </div>
                  )}
                </div>

                {selectedButton === 'multilingual' && (
                  <div className="module-config-section">
                    <div className="config-divider"></div>
                    <div className="config-group">
                      <div className="stage-selector">
                        {[1, 2, 3].map((stage) => (
                          <button
                            key={stage}
                            onClick={() => {
                              setMultilingualStage(stage);
                              setGenerateAllStages(false);
                            }}
                            className={`stage-button ${multilingualStage === stage && !generateAllStages ? 'selected' : ''}`}
                            title={stage === 1 ? '5-10% density' : stage === 2 ? '15-25% density' : '30-40% density'}
                          >
                            <div className="stage-number">Stage {stage}</div>
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="config-group">
                      <button
                        onClick={() => setGenerateAllStages(true)}
                        className={`generate-all-button ${generateAllStages ? 'selected' : ''}`}
                      >
                        <span className="button-text">Generate all 3 stages at once</span>
                      </button>
                    </div>
                  </div>
                )}

                {selectedButton === 'visual' && (
                  <div className="module-config-section">
                    <div className="config-divider"></div>
                    <div className="config-group">
                      <label className="input-label">Visual Style</label>
                      <CustomDropdown
                        value={visualStyle}
                        onChange={setVisualStyle}
                        options={[
                          { value: 'storybook',         label: 'Storybook',         description: "Warm, classic children's book illustration" },
                          { value: 'cartoon',           label: 'Cartoon',           description: 'Bold outlines, bright colors, expressive characters' },
                          { value: 'watercolor',        label: 'Watercolor',        description: 'Soft flowing washes, dreamy and gentle' },
                          { value: 'colored-pencil',    label: 'Colored Pencil',    description: 'Hand-drawn texture, warm and intimate' },
                          { value: 'flat-illustration', label: 'Flat Illustration', description: 'Modern graphic style, clean and vibrant' },
                        ]}
                        placeholder="Select style..."
                        className="module-4-dropdown"
                      />
                    </div>
                  </div>
                )}

                {ageParameter && (
                  <button
                    onClick={handleApply}
                    disabled={!textInput.trim()}
                    className={`apply-button ${getSelectedButtonData()?.color || ''}`}
                  >
                    Apply Transformation
                  </button>
                )}
              </div>
            )}

            {!textInput.trim() && selectedButton && ageParameter && (
              <div className="warning-message">
                <p className="warning-content">
                  <svg className="warning-icon" fill="currentColor" viewBox="0 0 20 20">
                    <path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd" />
                  </svg>
                  <span>Text content is required to proceed with transformation</span>
                </p>
              </div>
            )}
          </div>
        </div>
      </div>

      {view === 'sessions' && (
        <SessionListView
          registry={registry}
          sessionsCache={sessionsCache}
          theme={theme}
          onClose={handleCloseSessions}
          onOpenSession={handleOpenSession}
        />
      )}

      {view === 'session-detail' && activeSessionId && (
        <SessionDetailView
          jobId={activeSessionId}
          registry={registry}
          reportsCache={reportsCache}
          theme={theme}
          onClose={handleCloseSessions}
          onBackToList={handleCloseSessionDetail}
        />
      )}
    </div>
  );
}
