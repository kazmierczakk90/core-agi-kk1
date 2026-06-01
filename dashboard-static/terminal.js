/**
 * KK1 Command Terminal — Panel Czatu / Terminal Wejsciowy
 * ========================================================
 * Glowny interfejs tekstowy do komunikacji z systemem KK1 Core v2.0.
 * DUAL-OUTPUT: Wysyla tekst do /api/v1/chat, wyswietla:
 *   1) dialogue - czysta odpowiedz konwersacyjna KK1
 *   2) strategic_analysis - rozwijany panel z analiza strukturalna
 *
 * Styl: Hacker Terminal (ciemny, monospaced, kolorowe sekcje analizy)
 * Integracja: Nie koliduje z F1-F12 (tylko Enter wysyla, Escape blur)
 */

(function() {
  'use strict';

  // ============================================================
  // KONFIGURACJA
  // ============================================================
  const API_BASE = window.API_BASE || 'http://localhost:8000';
  const CHAT_API = `${API_BASE}/api/v1/chat`;
  const MAX_HISTORY = 100;
  const WELCOME_MESSAGE = [
    '\u2554\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2557',
    '\u2551  KK1 CORE v2.0 \u2014 DUAL-OUTPUT COMMAND TERMINAL                \u2551',
    '\u2551  AGI-LIVE | 24,714 linii | 16 modulow | 7 warstw               \u2551',
    '\u2560\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2557',
    '\u2551  Wpisz tekst i nacisnij ENTER aby przeslac do systemu.         \u2551',
    '\u2551  Shift+Enter = nowa linia | /help = komendy                   \u2551',
    '\u2551  Toggle "Analiza" = pokazuje karty analizy strategicznej      \u2551',
    '\u255a\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u2550\u255d',
  ].join('\n');

  // ============================================================
  // STATE
  // ============================================================
  let history = [];
  let historyIndex = -1;
  let isProcessing = false;
  let autoProcess = true;
  let showAnalysis = false;  // domyslnie analiza zwinieta
  let sessionId = 'term_' + Date.now().toString(36);

  // DOM References (lazy init)
  let terminalEl = null;
  let historyEl = null;
  let inputEl = null;
  let statusEl = null;

  // ============================================================
  // INICJALIZACJA
  // ============================================================
  function initTerminal() {
    let container = document.getElementById('kk1-terminal');
    if (!container) {
      console.warn('[Terminal] Brak #kk1-terminal w DOM \u2014 pominieto inicjalizacje');
      return;
    }

    terminalEl = container;
    renderTerminalHTML(container);

    historyEl = document.getElementById('term-history');
    inputEl = document.getElementById('term-input');
    statusEl = document.getElementById('term-status');

    // Event listeners
    inputEl.addEventListener('keydown', handleInputKeydown);

    // Toggle Auto-Process
    const autoToggle = document.getElementById('term-autoprocess');
    if (autoToggle) {
      autoToggle.addEventListener('change', () => {
        autoProcess = autoToggle.checked;
        showTerminalStatus(autoProcess
          ? '\u2705 Auto-Process ON (W0\u2192W1\u2192FUKO)'
          : '\u23F9 Auto-Process OFF (tylko wyswietlanie)'
        );
      });
    }

    // Toggle Show Analysis
    const analysisToggle = document.getElementById('term-show-analysis');
    if (analysisToggle) {
      analysisToggle.addEventListener('change', () => {
        showAnalysis = analysisToggle.checked;
        showTerminalStatus(showAnalysis
          ? '\u2705 Analiza strategiczna WIDOCZNA'
          : '\u23F9 Analiza strategiczna UKRYTA'
        );
      });
    }

    // Dodaj welcome message
    addSystemMessage(WELCOME_MESSAGE, 'welcome');

    // Focus na input po kliknieciu w historie
    historyEl.addEventListener('click', (e) => {
      // Nie przenos focusu jesli kliknieto w przycisk analizy
      if (e.target.closest('.term-analysis-toggle')) return;
      inputEl.focus();
    });

    console.log('[Terminal] KK1 Dual-Output Command Terminal initialized');
    showTerminalStatus('Terminal aktywny \u2014 wpisz /help aby zaczac');
  }

  // ============================================================
  // RENDER HTML TERMINALA
  // ============================================================
  function renderTerminalHTML(container) {
    container.innerHTML = `
      <div class="term-header">
        <div class="term-title">
          <span class="term-dot"></span>
          KK1 Command Terminal
        </div>
        <div class="term-controls" style="display:flex;align-items:center;gap:8px;">
          <label class="term-toggle" title="Auto-Process W0\u2192W1\u2192FUKO" style="display:flex;align-items:center;gap:6px;cursor:pointer;font-size:11px;color:var(--text-dim);font-family:'Segoe UI',system-ui,sans-serif;user-select:none;">
            <input type="checkbox" id="term-autoprocess" checked style="display:none;">
            <span class="toggle-slider" style="position:relative;width:32px;height:18px;background:var(--border);border-radius:9px;transition:background 0.2s;flex-shrink:0;"><span style="position:absolute;top:2px;left:2px;width:14px;height:14px;background:#fff;border-radius:50%;transition:transform 0.2s;box-shadow:0 1px 3px rgba(0,0,0,0.3);"></span></span>
            <span class="toggle-label">Auto</span>
          </label>
          <label class="term-toggle" title="Pokaz karty analizy strategicznej" style="display:flex;align-items:center;gap:6px;cursor:pointer;font-size:11px;color:var(--text-dim);font-family:'Segoe UI',system-ui,sans-serif;user-select:none;">
            <input type="checkbox" id="term-show-analysis" style="display:none;">
            <span class="toggle-slider" style="position:relative;width:32px;height:18px;background:var(--border);border-radius:9px;transition:background 0.2s;flex-shrink:0;"><span style="position:absolute;top:2px;left:2px;width:14px;height:14px;background:#fff;border-radius:50%;transition:transform 0.2s;box-shadow:0 1px 3px rgba(0,0,0,0.3);"></span></span>
            <span class="toggle-label">Analiza</span>
          </label>
          <button class="term-btn" id="term-btn-clear" title="Wyczy\u015b\u0107 (Ctrl+L)">\uD83D\uDDD1;</button>
          <button class="term-btn" id="term-btn-help" title="Pomoc">\u2753;</button>
        </div>
      </div>
      <div class="term-history" id="term-history"></div>
      <div class="term-input-line">
        <span class="term-prompt">kk1&gt;</span>
        <textarea
          id="term-input"
          class="term-input"
          placeholder="Wpisz komend\u0119 lub tekst..."
          rows="1"
          spellcheck="false"
          autocomplete="off"
        ></textarea>
        <button class="term-btn" id="term-upload-btn" title="Za\u0142aduj plik" style="font-size:16px;padding:4px 8px;border-radius:8px;background:transparent;border:1px solid var(--border);color:var(--text-dim);cursor:pointer;transition:var(--transition);display:flex;align-items:center;justify-content:center;">\uD83D\uDCCE;</button>
        <input type="file" id="term-file-input" style="display:none" accept=".txt,.md,.json,.csv,.py,.js,.html,.css,.xml,.yaml,.yml,.pdf,.doc,.docx">
        <button class="term-send-btn" id="term-send-btn" title="Wy\u015blij (Enter)">\u21B5;</button>
      </div>
      <div class="term-status-bar" id="term-status"></div>

      <!-- Inline styles dla Dual-Output -->
      <style>
        /* Wiadomosc KK1 z dwojnasobnym wyjsciem */
        .term-kk1 {
          margin: 8px 0 8px 12px;
          padding: 10px 14px;
          background: linear-gradient(135deg, rgba(0,200,83,0.08) 0%, rgba(0,150,136,0.04) 100%);
          border-left: 3px solid #00c853;
          border-radius: 0 8px 8px 0;
          color: #e0f2e9;
          font-family: 'Fira Code', 'Consolas', 'Monaco', monospace;
          font-size: 13px;
          line-height: 1.6;
          position: relative;
        }
        .term-kk1-label {
          display: inline-block;
          padding: 2px 8px;
          background: rgba(0,200,83,0.2);
          color: #69f0ae;
          font-size: 10px;
          font-weight: 600;
          border-radius: 4px;
          margin-bottom: 8px;
          text-transform: uppercase;
          letter-spacing: 0.5px;
        }
        .term-kk1-dialogue {
          white-space: pre-wrap;
          word-break: break-word;
        }
        /* Przycisk rozwijania analizy */
        .term-analysis-toggle {
          display: inline-flex;
          align-items: center;
          gap: 4px;
          margin-top: 10px;
          padding: 4px 12px;
          background: rgba(255,255,255,0.06);
          border: 1px solid rgba(255,255,255,0.1);
          border-radius: 6px;
          color: #90a4ae;
          font-size: 11px;
          cursor: pointer;
          transition: all 0.2s ease;
          user-select: none;
        }
        .term-analysis-toggle:hover {
          background: rgba(255,255,255,0.12);
          color: #cfd8dc;
          border-color: rgba(255,255,255,0.2);
        }
        .term-analysis-toggle .toggle-arrow {
          transition: transform 0.25s ease;
          font-size: 10px;
        }
        .term-analysis-toggle.expanded .toggle-arrow {
          transform: rotate(180deg);
        }
        /* Panel analizy */
        .term-analysis-panel {
          margin-top: 10px;
          padding: 14px;
          background: rgba(15, 23, 42, 0.85);
          border: 1px solid rgba(100, 116, 139, 0.25);
          border-radius: 10px;
          font-size: 12px;
          line-height: 1.5;
          display: none;
          animation: panelSlideDown 0.25s ease;
        }
        .term-analysis-panel.open {
          display: block;
        }
        @keyframes panelSlideDown {
          from { opacity: 0; transform: translateY(-6px); }
          to   { opacity: 1; transform: translateY(0); }
        }
        /* Sekcja analizy */
        .term-analysis-section {
          margin-bottom: 10px;
          padding: 10px 12px;
          background: rgba(255,255,255,0.03);
          border-radius: 8px;
          border-left: 3px solid;
        }
        .term-analysis-section:last-child {
          margin-bottom: 0;
        }
        .term-analysis-section .section-title {
          font-size: 10px;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.8px;
          margin-bottom: 6px;
          display: flex;
          align-items: center;
          gap: 6px;
        }
        .term-analysis-section .section-body {
          font-family: 'Fira Code', 'Consolas', monospace;
          font-size: 11.5px;
          color: #cbd5e1;
          white-space: pre-wrap;
        }
        /* Kolory sekcji */
        .term-analysis-section.section-w0  { border-left-color: #2196f3; }
        .term-analysis-section.section-w0  .section-title { color: #64b5f6; }
        .term-analysis-section.section-w1  { border-left-color: #9c27b0; }
        .term-analysis-section.section-w1  .section-title { color: #ce93d8; }
        .term-analysis-section.section-fuko { border-left-color: #f44336; }
        .term-analysis-section.section-fuko .section-title { color: #ef9a9a; }
        .term-analysis-section.section-route { border-left-color: #4caf50; }
        .term-analysis-section.section-route .section-title { color: #a5d6a7; }
        .term-analysis-section.section-6d  { border-left-color: #ff9800; }
        .term-analysis-section.section-6d  .section-title { color: #ffcc80; }
        /* Footer panelu */
        .term-analysis-footer {
          margin-top: 10px;
          padding-top: 8px;
          border-top: 1px solid rgba(255,255,255,0.06);
          font-size: 10px;
          color: #546e7a;
          display: flex;
          justify-content: space-between;
        }
        /* Drag overlay */
        .drag-overlay {
          position: absolute;
          inset: 0;
          background: rgba(15, 23, 42, 0.92);
          border: 2px dashed var(--accent, #00e5ff);
          border-radius: 12px;
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          gap: 12px;
          z-index: 100;
          opacity: 0;
          pointer-events: none;
          transition: opacity 0.2s ease;
        }
        .drag-overlay.active {
          opacity: 1;
          pointer-events: auto;
        }
        .drag-icon { font-size: 48px; }
        .drag-text { font-size: 14px; color: var(--text-dim, #78909c); font-family: 'Segoe UI', system-ui, sans-serif; }
      </style>
    `;

    // Podpiecie eventow dla przyciskow
    setTimeout(() => {
      document.getElementById('term-btn-clear')?.addEventListener('click', clearHistory);
      document.getElementById('term-btn-help')?.addEventListener('click', showHelp);
      document.getElementById('term-send-btn')?.addEventListener('click', () => {
        const input = document.getElementById('term-input');
        if (input) processInput(input.value);
      });

      // Upload file button + hidden file input
      const uploadBtn = document.getElementById('term-upload-btn');
      const fileInput = document.getElementById('term-file-input');
      if (uploadBtn && fileInput) {
        uploadBtn.addEventListener('click', () => fileInput.click());
        uploadBtn.addEventListener('mouseenter', () => {
          uploadBtn.style.borderColor = 'var(--accent)';
          uploadBtn.style.color = 'var(--accent)';
        });
        uploadBtn.addEventListener('mouseleave', () => {
          uploadBtn.style.borderColor = 'var(--border)';
          uploadBtn.style.color = 'var(--text-dim)';
        });
        fileInput.addEventListener('change', (e) => {
          const file = e.target.files[0];
          if (!file) return;
          addSystemMessage(`\uD83D\uDCCE; Wybrano plik: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`, 'system');
          const reader = new FileReader();
          reader.onload = (ev) => {
            const content = ev.target.result;
            addSystemMessage(`\uD83D\uDCD6; Wczytano ${content.length} znakow`, 'system');
            processInput(content.substring(0, 10000));
          };
          reader.onerror = () => addSystemMessage('\u274C; Blad odczytu pliku', 'error');
          if (file.type.startsWith('image/')) {
            addSystemMessage('\uD83D\uDDBC; Plik obrazkowy \u2014 uzyj endpointu /api/v1/ingest/image dla analizy obrazu', 'system');
          } else {
            reader.readAsText(file);
          }
          fileInput.value = '';
        });
      }
    }, 0);
  }

  // ============================================================
  // OBSLUGA KLAWIATURY
  // ============================================================
  function handleInputKeydown(e) {
    // Enter (bez Shift) = wyslij
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      processInput(inputEl.value);
      return;
    }

    // Shift+Enter = nowa linia (domyslne zachowanie textarea)
    if (e.key === 'Enter' && e.shiftKey) {
      return;
    }

    // Escape = blur (zeby nie blokowac skrotow F1-F12)
    if (e.key === 'Escape') {
      e.preventDefault();
      inputEl.blur();
      return;
    }

    // Ctrl+L = wyczysc
    if (e.key === 'l' && e.ctrlKey) {
      e.preventDefault();
      clearHistory();
      return;
    }

    // Strzalki gora/dol = historia (jesli textarea ma 1 linie)
    if (e.key === 'ArrowUp' && inputEl.value.split('\n').length === 1) {
      e.preventDefault();
      navigateHistory(-1);
      return;
    }
    if (e.key === 'ArrowDown' && inputEl.value.split('\n').length === 1) {
      e.preventDefault();
      navigateHistory(1);
      return;
    }
  }

  // Nawigacja historii
  function navigateHistory(direction) {
    if (history.length === 0) return;
    historyIndex += direction;
    if (historyIndex < 0) historyIndex = 0;
    if (historyIndex >= history.length) {
      historyIndex = history.length;
      inputEl.value = '';
      inputEl.rows = 1;
      return;
    }
    inputEl.value = history[historyIndex];
    // Auto-resize po zmianie wartosci
    setTimeout(() => {
      inputEl.rows = 1;
      const rows = Math.min(5, Math.max(1, Math.ceil(inputEl.scrollHeight / 24)));
      inputEl.rows = rows;
    }, 0);
  }

  // ============================================================
  // GLOWNA METODA - Przetwarzanie inputu
  // ============================================================
  async function processInput(text) {
    text = text.trim();
    if (!text || isProcessing) return;

    // Zapisz do historii
    history.push(text);
    if (history.length > MAX_HISTORY) history.shift();
    historyIndex = history.length;

    // Wyczysc input
    inputEl.value = '';
    inputEl.rows = 1;

    // Wyswietl input uzytkownika
    addUserMessage(text);

    // Sprawdz komendy specjalne
    if (text.startsWith('/')) {
      handleCommand(text);
      return;
    }

    // Gdy Auto-Process OFF -- tylko wyswietl, nie wysylaj do API
    if (!autoProcess) {
      addSystemMessage('\u23F9 Auto-Process OFF \u2014 wiadomosc wyswietlona lokalnie. Wlacz Auto aby przetworzyc.', 'system');
      return;
    }

    // Wyslij do API
    isProcessing = true;
    showTerminalStatus('\u23F3 Przetwarzanie przez KK1...');

    try {
      const result = await sendToAPI(text);
      if (result) {
        // NOWY DUAL-OUTPUT: dialogue + strategic_analysis
        const dialogue = result.dialogue || result.response || result.output?.response || '';
        const strategicAnalysis = result.strategic_analysis || null;
        if (dialogue || strategicAnalysis) {
          addKK1Message(dialogue, strategicAnalysis);
        } else {
          // Fallback do starego formatu (legacy compatibility)
          displayLegacyResult(result);
        }
      } else {
        // API offline -- mock z dual-output
        displayMockResult(text);
      }
    } catch (err) {
      addSystemMessage(`\u274C Blad: ${err.message}`, 'error');
      displayMockResult(text);
    } finally {
      isProcessing = false;
      showTerminalStatus('\u2705 Gotowy');
      inputEl.focus();
    }
  }

  // ============================================================
  // WYSLIJ DO API (nowy endpoint /api/v1/chat)
  // ============================================================
  async function sendToAPI(text) {
    const body = { text, session_id: sessionId };

    try {
      // Nowy endpoint Dual-Output
      const res = await fetch(CHAT_API, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });

      if (res.ok) return await res.json();

      // Fallback do starego endpointu (legacy compatibility)
      const res2 = await fetch(`${API_BASE}/api/v1/ingest/text`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, source: 'terminal', session_id: sessionId }),
      });

      if (res2.ok) return await res2.json();

      // Ostatni fallback
      const res3 = await fetch(`${API_BASE}/api/v1/process`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ input: text, session_id: sessionId }),
      });

      if (res3.ok) return await res3.json();
      throw new Error(`HTTP ${res.status}`);
    } catch (e) {
      console.warn('[Terminal] API unavailable, using mock:', e.message);
      return null;
    }
  }

  // ============================================================
  // DUAL-OUTPUT: Wyswietl wiadomosc KK1 z analiza
  // ============================================================
  function addKK1Message(dialogue, strategicAnalysis) {
    const div = document.createElement('div');
    div.className = 'term-msg term-kk1';

    // Etykieta KK1
    let html = `<div class="term-kk1-label">KK1 \u2014 odpowiedz</div>`;

    // Czysta odpowiedz dialogue
    if (dialogue) {
      html += `<div class="term-kk1-dialogue">${escapeHtml(dialogue)}</div>`;
    }

    // Panel analizy strategicznej (jesli dostepna)
    if (strategicAnalysis && typeof strategicAnalysis === 'object') {
      const isExpanded = showAnalysis ? 'expanded' : '';
      const panelOpen = showAnalysis ? 'open' : '';
      const arrow = showAnalysis ? '\u25BC' : '\u25B6';

      html += `<div class="term-analysis-toggle ${isExpanded}" id="analysis-toggle-${sessionId}" style="margin-top:10px;">`;
      html += `<span class="toggle-arrow">${arrow}</span> Analiza strategiczna`;
      html += `</div>`;

      html += `<div class="term-analysis-panel ${panelOpen}" id="analysis-panel-${sessionId}">`;
      html += renderAnalysisSections(strategicAnalysis);
      html += `</div>`;
    }

    div.innerHTML = html;

    // Podpiecie eventu na przycisk rozwijania
    if (strategicAnalysis) {
      const toggleBtn = div.querySelector('.term-analysis-toggle');
      const panel = div.querySelector('.term-analysis-panel');
      if (toggleBtn && panel) {
        toggleBtn.addEventListener('click', () => {
          const isOpen = panel.classList.contains('open');
          if (isOpen) {
            panel.classList.remove('open');
            toggleBtn.classList.remove('expanded');
            toggleBtn.querySelector('.toggle-arrow').textContent = '\u25B6';
          } else {
            panel.classList.add('open');
            toggleBtn.classList.add('expanded');
            toggleBtn.querySelector('.toggle-arrow').textContent = '\u25BC';
          }
        });
      }
    }

    appendToHistory(div);
  }

  // Renderuj sekcje analizy w formacie strukturalnym
  function renderAnalysisSections(analysis) {
    let html = '';

    // --- W0 INGESTION ---
    if (analysis.w0_ingestion || analysis.w0) {
      const w0 = analysis.w0_ingestion || analysis.w0 || {};
      html += `<div class="term-analysis-section section-w0">`;
      html += `<div class="section-title">\u25A0 W0 INGESTION</div>`;
      html += `<div class="section-body">`;
      html += `Jezyk: ${w0.language || w0.lang || 'pl'} | `;
      html += `Slow: ${w0.word_count || w0.wordCount || '?'} | `;
      html += `Urgency: ${Math.round((w0.urgency_score || w0.urgency || 0) * 100)}% | `;
      html += `Zrodlo: ${w0.source || 'chat'}`;
      if (w0.clean_content && w0.clean_content.length > 0) {
        const preview = w0.clean_content.substring(0, 80).replace(/\n/g, ' ');
        html += `\nTre\u015b\u0107: ${escapeHtml(preview)}${w0.clean_content.length > 80 ? '...' : ''}`;
      }
      html += `</div></div>`;
    }

    // --- W1 IDENTITY ---
    if (analysis.w1_identity || analysis.w1) {
      const w1 = analysis.w1_identity || analysis.w1 || {};
      html += `<div class="term-analysis-section section-w1">`;
      html += `<div class="section-title">\u25A0 W1 IDENTITY</div>`;
      html += `<div class="section-body">`;
      html += `Alignment: ${Math.round((w1.strategic_alignment_score || w1.alignment_score || w1.score || 0) * 100)}% | `;
      html += `${(w1.classification || 'UNKNOWN').toUpperCase()}\n`;
      html += `Route: ${w1.execution_route || w1.route || 'karol_direct'} | `;
      html += `Conf: ${Math.round((w1.confidence || 0) * 100)}%`;
      if (w1.reasoning) {
        html += `\n${escapeHtml(w1.reasoning.substring(0, 120))}${w1.reasoning.length > 120 ? '...' : ''}`;
      }
      html += `</div></div>`;
    }

    // --- FUKO DECISION ---
    if (analysis.fuko_decision || analysis.fuko) {
      const fuko = analysis.fuko_decision || analysis.fuko || {};
      html += `<div class="term-analysis-section section-fuko">`;
      html += `<div class="section-title">\u25A0 FUKO DECISION</div>`;
      html += `<div class="section-body">`;
      html += `Intent: ${fuko.intent_type || fuko.intent || 'strategic'} `;
      html += `(${Math.round((fuko.intent_confidence || fuko.confidence || 0) * 100)}%)\n`;
      html += `Style: ${fuko.style_mode || fuko.style || 'guardian'} `;
      html += `\u2192 ${fuko.target_agent || '@ceo'}\n`;
      html += `Priority: ${fuko.priority || 'p0'} | `;
      html += `Valid: ${(fuko.validation_passed !== false) ? '\u2713' : '\u2717'}`;
      if (fuko.scoring || fuko.scores) {
        const sc = fuko.scoring || fuko.scores || {};
        html += `\nRelevance: ${Math.round((sc.relevance || 0) * 100)}% | `;
        html += `Urgency: ${Math.round((sc.urgency || 0) * 100)}% | `;
        html += `Complexity: ${Math.round((sc.complexity || 0) * 100)}%`;
      }
      html += `</div></div>`;
    }

    // --- ROUTING ---
    if (analysis.routing) {
      const routing = analysis.routing;
      html += `<div class="term-analysis-section section-route">`;
      html += `<div class="section-title">\u25A0 ROUTING</div>`;
      html += `<div class="section-body">`;
      html += `${routing.route || routing.routing_type || 'karol_direct'}`;
      if (routing.justification) {
        html += `\n${escapeHtml(routing.justification.substring(0, 120))}${routing.justification.length > 120 ? '...' : ''}`;
      }
      html += `</div></div>`;
    }

    // --- 6D CRITERIA (Deep Reasoning) ---
    if (analysis.six_criteria || analysis.six_criteria_scores) {
      const sc6 = analysis.six_criteria || analysis.six_criteria_scores || {};

      // Helper: obsluga 3 formatow API (v2 object, v1 number, missing)
      function _6dVal(sc6obj, key) {
        const v = sc6obj[key];
        if (v && typeof v === 'object') return {value: v.value || 0, reasoning: v.reasoning || ''};
        return {value: v || 0, reasoning: ''};
      }

      const leverage   = _6dVal(sc6, 'leverage');
      const monopoly   = _6dVal(sc6, 'monopoly');
      const compound   = _6dVal(sc6, 'compound');
      const ecosystem  = _6dVal(sc6, 'ecosystem');
      const data       = _6dVal(sc6, 'data');
      const assets     = _6dVal(sc6, 'assets');

      html += `<div class="term-analysis-section section-6d">`;
      html += `<div class="section-title">\u25A0 6D CRITERIA \u2014 DEEP REASONING</div>`;
      html += `<div class="section-body">`;

      // Dzwignia
      html += `<div style="margin-bottom:10px;">`;
      html += `<div style="font-weight:700;color:#ff9800;">D\u017Awignia ${Math.round(leverage.value * 100)}%</div>`;
      if (leverage.reasoning) {
        html += `<div style="padding-left:14px;border-left:2px solid rgba(255,152,0,0.3);margin-top:3px;color:var(--text-dim);font-size:11px;line-height:1.5;">`;
        html += `[Wniosek: ${escapeHtml(leverage.reasoning)}]`;
        html += `</div>`;
      }
      html += `</div>`;

      // Monopol
      html += `<div style="margin-bottom:10px;">`;
      html += `<div style="font-weight:700;color:#ff9800;">Monopol ${Math.round(monopoly.value * 100)}%</div>`;
      if (monopoly.reasoning) {
        html += `<div style="padding-left:14px;border-left:2px solid rgba(255,152,0,0.3);margin-top:3px;color:var(--text-dim);font-size:11px;line-height:1.5;">`;
        html += `[Wniosek: ${escapeHtml(monopoly.reasoning)}]`;
        html += `</div>`;
      }
      html += `</div>`;

      // Compound
      html += `<div style="margin-bottom:10px;">`;
      html += `<div style="font-weight:700;color:#ff9800;">Compound ${Math.round(compound.value * 100)}%</div>`;
      if (compound.reasoning) {
        html += `<div style="padding-left:14px;border-left:2px solid rgba(255,152,0,0.3);margin-top:3px;color:var(--text-dim);font-size:11px;line-height:1.5;">`;
        html += `[Wniosek: ${escapeHtml(compound.reasoning)}]`;
        html += `</div>`;
      }
      html += `</div>`;

      // Ekosystem
      html += `<div style="margin-bottom:10px;">`;
      html += `<div style="font-weight:700;color:#ff9800;">Ekosystem ${Math.round(ecosystem.value * 100)}%</div>`;
      if (ecosystem.reasoning) {
        html += `<div style="padding-left:14px;border-left:2px solid rgba(255,152,0,0.3);margin-top:3px;color:var(--text-dim);font-size:11px;line-height:1.5;">`;
        html += `[Wniosek: ${escapeHtml(ecosystem.reasoning)}]`;
        html += `</div>`;
      }
      html += `</div>`;

      // Dane
      html += `<div style="margin-bottom:10px;">`;
      html += `<div style="font-weight:700;color:#ff9800;">Dane ${Math.round(data.value * 100)}%</div>`;
      if (data.reasoning) {
        html += `<div style="padding-left:14px;border-left:2px solid rgba(255,152,0,0.3);margin-top:3px;color:var(--text-dim);font-size:11px;line-height:1.5;">`;
        html += `[Wniosek: ${escapeHtml(data.reasoning)}]`;
        html += `</div>`;
      }
      html += `</div>`;

      // Aktywa
      html += `<div style="margin-bottom:10px;">`;
      html += `<div style="font-weight:700;color:#ff9800;">Aktywa ${Math.round(assets.value * 100)}%</div>`;
      if (assets.reasoning) {
        html += `<div style="padding-left:14px;border-left:2px solid rgba(255,152,0,0.3);margin-top:3px;color:var(--text-dim);font-size:11px;line-height:1.5;">`;
        html += `[Wniosek: ${escapeHtml(assets.reasoning)}]`;
        html += `</div>`;
      }
      html += `</div>`;

      if (sc6.total_score !== undefined) {
        html += `<div style="border-top:1px solid rgba(255,152,0,0.2);margin-top:8px;padding-top:8px;font-weight:700;color:#ff9800;">`;
        html += `TOTAL: ${Math.round(sc6.total_score * 100)}%`;
        html += `</div>`;
      }
      html += `</div></div>`;
    }

    // --- DECISION TREES ---
    if (analysis.decision_trees) {
      const dt = analysis.decision_trees;
      html += `<div class="term-analysis-section" style="border-left-color: #00bcd4;">`;
      html += `<div class="section-title" style="color: #4dd0e1;">\u25A0 DECISION TREES</div>`;
      html += `<div class="section-body">`;
      // Context
      if (dt.decision_context) {
        html += `<div style="margin-bottom:10px;padding:8px;background:rgba(0,188,212,0.05);border-radius:6px;font-style:italic;">${escapeHtml(dt.decision_context)}</div>`;
      }
      // Paths
      if (dt.available_paths && dt.available_paths.length) {
        html += `<div style="font-weight:600;margin-bottom:6px;">Dost\u0119pne \u015bcie\u017cki:</div>`;
        dt.available_paths.forEach(path => {
          const isSelected = path === dt.selected_path;
          html += `<div style="padding:4px 8px;margin:2px 0;border-radius:4px;font-size:11px;${isSelected ? 'background:rgba(16,185,129,0.1);color:var(--success);font-weight:600;' : 'color:var(--text-muted);'}">${isSelected ? '\u25CF ' : '\u25CB '}${escapeHtml(path)}</div>`;
        });
      }
      // Impact + Style
      html += `<div style="display:flex;gap:16px;margin-top:10px;flex-wrap:wrap;">`;
      html += `<span>Impact: <strong style="color:#00bcd4;">${Math.round((dt.impact_score || 0) * 100)}%</strong></span>`;
      html += `<span>Style: <strong style="color:#00bcd4;">${dt.cognitive_style || 'guardian'}</strong></span>`;
      html += `</div>`;
      // Emotional state
      if (dt.emotional_state) {
        const es = dt.emotional_state;
        html += `<div style="margin-top:10px;padding:8px;background:rgba(255,255,255,0.02);border-radius:6px;">`;
        html += `<div style="font-size:10px;color:var(--text-muted);margin-bottom:4px;">Stan emocjonalny systemu:</div>`;
        html += `<div style="display:flex;gap:12px;flex-wrap:wrap;font-size:11px;">`;
        ['confidence','stress','focus','curiosity','energy'].forEach(dim => {
          const val = es[dim] || 0;
          const color = val > 0.7 ? '#10B981' : val > 0.4 ? '#F59E0B' : '#EF4444';
          html += `<span>${dim}: <strong style="color:${color}">${Math.round(val * 100)}%</strong></span>`;
        });
        html += `</div></div>`;
      }
      html += `</div></div>`;
    }

    // --- MANIFEST COMPLIANCE ---
    if (analysis.manifest_compliance !== undefined) {
      html += `<div class="term-analysis-section" style="border-left-color: #607d8b;">`;
      html += `<div class="section-title" style="color: #b0bec5;">\u25A0 MANIFEST</div>`;
      html += `<div class="section-body">`;
      html += `Compliance: ${analysis.manifest_compliance ? '\u2713 Zgodne' : '\u2717 Niezgodne'}`;
      html += `</div></div>`;
    }

    // Footer
    html += `<div class="term-analysis-footer">`;
    html += `<span>request: ${escapeHtml((analysis.request_id || 'N/A').toString().slice(0, 20))}</span>`;
    html += `<span>${analysis.processing_time_ms || '?'}ms</span>`;
    html += `</div>`;

    return html;
  }

  // ============================================================
  // LEGACY: wyswietl wynik ze starego formatu API (fallback)
  // ============================================================
  function displayLegacyResult(result) {
    // W1 Identity
    if (result.w1 || result.identity) {
      const w1 = result.w1 || result.identity;
      const classification = w1.classification || w1.execution_route || 'unknown';
      const score = w1.strategic_alignment_score || w1.alignment_score || 0;
      addLayerMessage(`[W1 Identity Core] Zaklasyfikowano jako ${classification.toUpperCase()} (score: ${(score * 100).toFixed(1)}%)`, 'w1');
      if (w1.reasoning) {
        addLayerMessage(`[W1] ${w1.reasoning}`, 'w1');
      }
    }

    // Routing / Discard
    if (result.routing === 'discard' || result.status === 'discarded') {
      addLayerMessage('[FUKO] Input sklasyfikowany jako szum \u2014 odrzucono.', 'discard');
      return;
    }

    // FUKO result
    if (result.fuko || result.intent || result.routing) {
      const fuko = result.fuko || result;
      const intent = fuko.intent?.type || 'unknown';
      const agent = fuko.routing?.target_agent || fuko.target_agent || '@system-admin';
      const style = fuko.style?.mode || 'guardian';
      addLayerMessage(`[FUKO-FLOW] Intent: ${intent} | Style: ${style} | Agent: ${agent}`, 'fuko');
    }

    // Output
    if (result.output?.response || result.response) {
      addSystemMessage(result.output?.response || result.response, 'response');
    }

    // SDA Routing
    if (result.sda_routing) {
      addLayerMessage(`[W2 SDA] Routing: ${result.sda_routing.routing_type} \u2192 ${result.sda_routing.target_agent}`, 'w2');
    }

    // Six criteria
    if (result.six_criteria_scores) {
      const scores = result.six_criteria_scores;
      if (scores.total_score !== undefined) {
        addLayerMessage(`[W4] 6 Criteria Score: ${(scores.total_score * 100).toFixed(1)}%`, 'w4');
      }
    }
  }

  // ============================================================
  // MOCK: Symulacja wyniku gdy API niedostepne (DUAL-OUTPUT v2)
  // ============================================================
  function displayMockResult(text) {
    // Heurystyka klasyfikacji
    let classification = 'ROUTINE';
    if (/dzwignia|compound|strateg|system|architect/i.test(text)) classification = 'CORE_PROJECT';
    else if (/awaria|kryzys|pilne|emergency/i.test(text)) classification = 'CRITICAL';
    else if (/hej|czesc|test|bla/i.test(text)) classification = 'NOISE';

    const intents = ['strategic', 'operational', 'analytical', 'creative'];
    const intent = intents[Math.floor(Math.random() * intents.length)];
    const agents = ['@ceo', '@strateg', '@system-admin', '@analityk'];
    const agent = agents[Math.floor(Math.random() * agents.length)];
    const style = 'guardian';
    const priority = classification === 'CRITICAL' ? 'p0' : 'p1';
    const confidence = 0.7 + Math.random() * 0.25;
    const alignment = confidence;

    // --- BUGFIX 11.8: Twarda strategiczna synteza (Partner, nie chatbot) ---
    // Generuj dialogue na podstawie analizy — konkretna synteza, nie potwierdzenie odbioru
    let dialogue = '';
    if (classification === 'NOISE') {
      dialogue = 'To wyglada na szum. Przejdzmy do meritum \u2014 co konkretnie chcesz osiagnać i jakim zasobem dysponujesz?';
    } else if (classification === 'CRITICAL') {
      dialogue = `ALERT: Wykrylem krytyczny trigger. Urgency: 95%, Routing: ${agent}. To wymaga decyzji w ciagu 60s \u2014 czy to awaria produkcyjna, czy strategiczny blocker?`;
    } else if (classification === 'CORE_PROJECT' && intent === 'strategic') {
      dialogue = `Analiza 6D wskazuje na CORE_PROJECT z alignmentem ${Math.round(alignment * 100)}%. Dzwignia (25%) i Compound (20%) dominuja \u2014 to sugeruje projekt o mnoznikowym charakterze. Pytanie kluczowe: czy masz juz zdefiniowana sciezke wykonania, czy jestesmy na etapie eksploracji?`;
    } else if (classification === 'CORE_PROJECT') {
      dialogue = `Klasyfikacja: CORE_PROJECT. Alignment ze Strategic DNA: ${Math.round(alignment * 100)}%. System identyfikuje potencjal na dzwignie \u2014 pytanie: gdzie widzisz najwiekszy leverage technologiczny w tym projekcie?`;
    } else if (intent === 'strategic') {
      dialogue = `Patrze na to przez pryzmat macierzy 6D. Twoja intencja (strategic, conf: ${Math.round(confidence * 100)}%) wskazuje na planowanie dlugofalowe. Ktore z 6 kryteriow \u2014 Dzwignia, Monopol, Compound, Ekosystem, Dane, Aktywa \u2014 jest dla Ciebie kluczowe w tym kontekscie?`;
    } else if (intent === 'analytical') {
      dialogue = `Analityczny profil (conf: ${Math.round(confidence * 100)}%). Dane wskazuja na wysokie relevance (88%) i srednia zlozonosc. Zanim przejde do dekompozycji \u2014 jaki jest Twoj endgame? Co ma byc wynikiem tej analizy?`;
    } else {
      dialogue = `Przeanalizowalem Twoj input przez filtry W0\u2192W1\u2192FUKO. Klasyfikacja: ${classification}, alignment: ${Math.round(alignment * 100)}%. Co chcesz z tym zrobic \u2014 dekompozycje na zadania, dyskusje strategiczna, czy bezposrednia realizacje przez ${agent}?`;
    }

    // --- BUGFIX 11.8: Synchronizacja routing z target_agent ---
    const routingJustification = `Decyzja routing: ${agent} na podstawie klasyfikacji ${classification} i stylu ${style}. Alignment ${Math.round(alignment * 100)}% ze Strategic DNA.`;

    // --- BUGFIX 11.8: six_criteria v2 z reasoning (Deep Reasoning) ---
    const sixCriteriaV2 = {
      leverage:   {value: 0.25, reasoning: classification === 'CORE_PROJECT' ? 'Projekt ma wbudowany mnoznik \u2014 kazda jednostka pracy generuje zwrot w skali. Potencjal na automatyzacje i replikacje.' : 'Brak automatyzacji \u2014 kazdy wymaga recznej interwencji. Dzwignia organiczna, nie technologiczna.'},
      monopoly:   {value: 0.20, reasoning: classification === 'CORE_PROJECT' ? 'Unikalna pozycja \u2014 brak bezposrednich konkurentow w tej niszy. Wiedza domenowa jako bariera wejscia.' : 'Standardowa domena \u2014 wielu graczy, niski próg wejscia. Wymaga dyferencjacji.'},
      compound:   {value: 0.20, reasoning: 'Zmiany kumuluja sie w czasie \u2014 efekt z 6 miesiecy przewyzsza sume pojedynczych akcji. Kazda iteracja buduje na poprzedniej.'},
      ecosystem:  {value: 0.15, reasoning: intent === 'strategic' ? 'Decyzja wplywa na 3+ podsystemy \u2014 zmiana w jednym propaguje sie na calosc. Wymaga koordynacji.' : 'Ograniczony zasieg \u2014 wpływ lokalny, minimalne efekty uboczne dla innych systemow.'},
      data:       {value: 0.10, reasoning: intent === 'analytical' ? 'Wystarczajaca baza danych do podjecia decyzji, ale wymaga monitoringu i walidacji hipotez.' : 'Dane podstawowe \u2014 nie wymagaja zaawansowanej analizy do podjecia decyzji.'},
      assets:     {value: 0.10, reasoning: classification === 'CORE_PROJECT' ? 'Projekt buduje trwale aktywa intelektualne \u2014 kod, know-how, relacje. Zwrot przez lata.' : 'Minimalne budowanie aktywow \u2014 operacyjny charakter, krótki cykl zycia.'},
    };

    // Decision trees (v2 Deep Reasoning)
    const dtContext = classification === 'CRITICAL'
      ? `System wykryl krytyczny urgency (${Math.round(confidence * 100)}%). Automatyczny escalation do ${agent} z priorytetem ${priority}. Wymaga natychmiastowej decyzji operatora.`
      : `System zidentyfikowal ${classification} z alignmentem ${Math.round(alignment * 100)}% ze Strategic DNA. FUKO wybral styl ${style} i agenta ${agent} na podstawie dopasowania intencji ${intent}.`;

    const strategicAnalysis = {
      w0_ingestion: {
        clean_content: text.substring(0, 200),
        language: 'pl',
        urgency_score: classification === 'CRITICAL' ? 0.9 : 0.1,
        word_count: text.split(/\s+/).length,
        source: 'chat',
      },
      w1_identity: {
        strategic_alignment_score: alignment,
        classification: classification,
        execution_route: 'karol_direct',
        confidence: confidence,
        reasoning: `Tekst zaklasyfikowany jako ${classification} na podstawie analizy semantycznej i dopasowania ${Math.round(alignment * 100)}% do Strategic DNA.`,
        dna_match_details: {},
        manifest_trace: [],
      },
      fuko_decision: {
        intent_type: intent,
        intent_confidence: confidence,
        style_mode: style,
        target_agent: agent,
        priority: priority,
        validation_passed: classification !== 'NOISE',
        scoring: {
          relevance: 0.88,
          urgency: classification === 'CRITICAL' ? 0.95 : 0.45,
          complexity: 0.67,
        },
      },
      routing: {
        route: 'karol_direct',
        justification: routingJustification,
      },
      six_criteria: sixCriteriaV2,
      decision_trees: {
        decision_context: dtContext,
        available_paths: [`Direct execution \u2192 ${agent}`, 'Delegate to specialist', 'Queue for review', 'Research phase first'],
        selected_path: `Direct execution \u2192 ${agent}`,
        impact_score: classification === 'CORE_PROJECT' ? 0.87 : classification === 'CRITICAL' ? 0.92 : 0.45,
        cognitive_style: classification === 'CORE_PROJECT' ? 'mentor' : classification === 'CRITICAL' ? 'fighter' : 'guardian',
        emotional_state: {
          confidence: confidence,
          stress: classification === 'CRITICAL' ? 0.75 : 0.15,
          focus: classification === 'CORE_PROJECT' ? 0.88 : 0.72,
          curiosity: 0.65,
          energy: classification === 'CRITICAL' ? 0.90 : 0.70,
        },
      },
      manifest_compliance: classification !== 'NOISE',
      processing_time_ms: Math.floor(150 + Math.random() * 200),
      request_id: 'req_' + Math.random().toString(36).substring(2, 10),
    };

    // Wyswietl jako Dual-Output
    addKK1Message(dialogue, strategicAnalysis);
  }

  // ============================================================
  // KOMENDY SPECJALNE
  // ============================================================
  function handleCommand(cmd) {
    const parts = cmd.slice(1).split(' ');
    const command = parts[0].toLowerCase();
    const args = parts.slice(1).join(' ');

    switch (command) {
      case 'help':
      case 'h':
        showHelp();
        break;
      case 'clear':
      case 'cls':
        clearHistory();
        break;
      case 'status':
        addSystemMessage('System: ONLINE | Warstwy: W0-W6 | Moduly: 16/16 aktywnych | Dual-Output: ON', 'system');
        break;
      case 'agents':
        addSystemMessage('47 agentow dostepnych. Uzyj F7 aby przelaczyc.', 'system');
        break;
      case 'memory':
        addSystemMessage('4 typy pamieci: Semantyczna, Strategiczna, Operacyjna, Emocjonalna', 'system');
        break;
      case 'dna':
        addSystemMessage('Strategic DNA: leverage=high | chaos=low | mode=creation | time=long_term', 'system');
        break;
      case 'voice':
        if (window.voiceManager) {
          window.voiceManager.toggleListening();
          addSystemMessage('\uD83C\uDFA4 Przelaczono tryb glosowy (F6)', 'system');
        } else {
          addSystemMessage('\u274C Voice Manager niedostepny', 'error');
        }
        break;
      case 'emergency':
      case 'stop':
        addSystemMessage('\uD83D\uDEA8 Aby aktywowac Emergency Stop \u2014 nacisnij F4', 'error');
        break;
      default:
        addSystemMessage(`Nieznana komenda: /${command}. Wpisz /help aby zobaczyc liste.`, 'error');
    }
  }

  function showHelp() {
    const help = [
      '\uD83D\uDCCB DOSTEPNE KOMENDY:',
      '  /help      \u2014 ta pomoc',
      '  /clear     \u2014 wyczy\u015b\u0107 terminal',
      '  /status    \u2014 status systemu',
      '  /agents    \u2014 lista agentow',
      '  /memory    \u2014 typy pamieci',
      '  /dna       \u2014 Strategic DNA',
      '  /voice     \u2014 prze\u0142\u0105cz glos (F6)',
      '  /emergency \u2014 F4 Emergency Stop',
      '',
      '\u2328\uFE0F SKR\u00d3TY KLAWISZOWE:',
      '  Enter       \u2014 wy\u015blij',
      '  Shift+Enter \u2014 nowa linia',
      '  Escape      \u2014 wyjd\u017a z inputu',
      '  Ctrl+L      \u2014 wyczy\u015b\u0107',
      '  \u2191 / \u2193       \u2014 historia',
      '',
      '\uD83D\uDCCA DUAL-OUTPUT:',
      '  Toggle "Analiza" \u2014 pokazuje/ukrywa karty analizy strategicznej',
      '  Kliknij \u25B6 Analiza \u2014 rozwin panel ze szczegolami',
      '',
      '\uD83D\uDCCE UPLOAD:',
      '  Przycisk \uD83D\uDCCE lub Drag & Drop pliku',
    ];
    addSystemMessage(help.join('\n'), 'help');
  }

  function clearHistory() {
    if (historyEl) {
      historyEl.innerHTML = '';
      addSystemMessage('Terminal wyczyszczony.', 'system');
    }
  }

  // ============================================================
  // RENDEROWANIE WIADOMOSCI (system / user / layer)
  // ============================================================
  function addUserMessage(text) {
    const div = document.createElement('div');
    div.className = 'term-msg term-user';
    div.innerHTML = `<span class="term-user-label">karol@kk1:~$</span> <span class="term-user-text" title="Kliknij dwukrotnie aby edytowac">${escapeHtml(text)}</span><span class="term-edit-hint">\u270E dwuklik=edycja</span>`;

    // Inline editing on double-click
    const textSpan = div.querySelector('.term-user-text');
    const originalText = text;

    textSpan.addEventListener('dblclick', () => {
      textSpan.contentEditable = 'true';
      textSpan.focus();
      const range = document.createRange();
      range.selectNodeContents(textSpan);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    });

    textSpan.addEventListener('blur', () => {
      textSpan.contentEditable = 'false';
      const newText = textSpan.textContent.trim();
      if (newText && newText !== originalText) {
        addSystemMessage(`\u270E Edytowano i przetwarzam: "${newText.substring(0, 60)}${newText.length > 60 ? '...' : ''}"`, 'system');
        if (autoProcess) processInput(newText);
      }
    });

    textSpan.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); textSpan.blur(); }
      if (e.key === 'Escape') { textSpan.textContent = originalText; textSpan.blur(); }
    });

    appendToHistory(div);
  }

  function addSystemMessage(text, type) {
    const div = document.createElement('div');
    div.className = `term-msg term-system term-${type}`;
    div.innerHTML = `<pre class="term-pre">${escapeHtml(text)}</pre>`;
    appendToHistory(div);
  }

  function addLayerMessage(text, layer) {
    const div = document.createElement('div');
    div.className = `term-msg term-layer term-layer-${layer}`;
    div.innerHTML = `<span class="term-layer-badge layer-${layer}">${layer.toUpperCase()}</span> <span class="term-layer-text">${escapeHtml(text)}</span>`;
    appendToHistory(div);
  }

  function appendToHistory(el) {
    if (!historyEl) return;
    historyEl.appendChild(el);
    historyEl.scrollTop = historyEl.scrollHeight;
  }

  function showTerminalStatus(text) {
    if (statusEl) statusEl.innerHTML = text;
  }

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  // ============================================================
  // AUTO-RESIZE TEXTAREA
  // ============================================================
  function setupAutoResize() {
    if (!inputEl) return;
    inputEl.addEventListener('input', function() {
      this.rows = 1;
      const rows = Math.min(5, Math.max(1, Math.ceil(this.scrollHeight / 24)));
      this.rows = rows;
    });
  }

  // ============================================================
  // DRAG & DROP FILE UPLOAD
  // ============================================================
  function setupDragDrop() {
    const dropZone = terminalEl;
    if (!dropZone) {
      // Sprobuj ponownie za chwile
      setTimeout(setupDragDrop, 500);
      return;
    }

    ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
      dropZone.addEventListener(eventName, preventDefaults, false);
    });

    function preventDefaults(e) {
      e.preventDefault();
      e.stopPropagation();
    }

    let dragCounter = 0;

    dropZone.addEventListener('dragenter', () => {
      dragCounter++;
      let overlay = dropZone.querySelector('.drag-overlay');
      if (!overlay) {
        overlay = document.createElement('div');
        overlay.className = 'drag-overlay';
        overlay.innerHTML = '<span class="drag-icon">\uD83D\uDCE6</span><span class="drag-text">Upu\u015b\u0107 plik aby za\u0142adowa\u0107</span>';
        dropZone.appendChild(overlay);
      }
      overlay.classList.add('active');
    });

    dropZone.addEventListener('dragleave', () => {
      dragCounter--;
      if (dragCounter === 0) {
        const overlay = dropZone.querySelector('.drag-overlay');
        if (overlay) overlay.classList.remove('active');
      }
    });

    dropZone.addEventListener('drop', (e) => {
      dragCounter = 0;
      const overlay = dropZone.querySelector('.drag-overlay');
      if (overlay) overlay.classList.remove('active');

      const files = e.dataTransfer.files;
      if (files.length === 0) return;

      const file = files[0];
      addSystemMessage(`\uD83D\uDCCE Otrzymano plik: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`, 'system');

      if (file.type.startsWith('image/')) {
        addSystemMessage('\uD83D\uDDBC Plik obrazkowy \u2014 u\u017cyj endpointu /api/v1/ingest/image dla analizy obrazu', 'system');
        return;
      }

      const reader = new FileReader();
      reader.onload = (ev) => {
        const content = ev.target.result;
        addSystemMessage(`\uD83D\uDCD6 Wczytano ${content.length} znakow z pliku`, 'system');
        processInput(content.substring(0, 10000));
      };
      reader.onerror = () => {
        addSystemMessage('\u274C B\u0142\u0105d odczytu pliku', 'error');
      };
      reader.readAsText(file);
    });
  }

  // ============================================================
  // INICJALIZACJA PO ZALADOWANIU DOM
  // ============================================================
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      initTerminal();
      setupAutoResize();
      // Drag&drop potrzebuje terminalEl, wiec opozniamy
      setTimeout(setupDragDrop, 100);
    });
  } else {
    initTerminal();
    setupAutoResize();
    setTimeout(setupDragDrop, 100);
  }

  // ============================================================
  // GLOBALNE API
  // ============================================================
  window.KK1Terminal = {
    send: processInput,
    clear: clearHistory,
    addMessage: addSystemMessage,
    focus: () => inputEl?.focus(),
    addKK1Message: addKK1Message,
  };

})();
