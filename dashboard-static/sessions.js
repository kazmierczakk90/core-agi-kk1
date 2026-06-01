/**
 * =============================================================================
 * KK1 Core v2.0 — Panel Historii Sesji (sessions.js)
 * =============================================================================
 * Zarzadza sesjami czatu w terminalu KK1. Kazda rozmowa to osobna sesja,
 * ktora mozna zapisac, nazwac i do ktorej mozna wrocic.
 *
 * Architektura:
 *   - Vanilla JS, zero zaleznosci frameworkowych
 *   - localStorage jako warstwa persistencji (JSON)
 *   - Integracja z window.KK1Terminal (send, addMessage funkcje)
 *   - FIFO ograniczenia: 50 sesji globalnie, 500 wiadomosci per sesja
 *
 * API Globalne:
 *   window.sessionManager — instancja SessionManager po inicjalizacji
 *
 * Komentarze: po polsku | Zmienne/funkcje: po angielsku
 * =============================================================================
 */

// --- stale konfiguracyjne ---
const SESSIONS_MAX_COUNT = 50;         // maksymalna liczba sesji (FIFO)
const MESSAGES_MAX_COUNT = 500;        // maksymalna liczba wiadomosci per sesja (FIFO)
const STORAGE_KEY = 'kk1_sessions';    // klucz w localStorage
const AUTO_SAVE_INTERVAL = 30000;      // auto-save co 30 sekund [ms]

// --- klasa zarzadzajaca sesjami ---
class SessionManager {

  // ---------------------------------------------------------------------------
  // Konstruktor — inicjalizacja stanu
  // ---------------------------------------------------------------------------
  constructor() {
    this.sessions = [];           // lista sesji [{id, name, messages, created_at, updated_at}]
    this.currentSessionId = null; // ID aktualnie aktywnej sesji
    this.storageKey = STORAGE_KEY;
  }

  // ===========================================================================
  // === ZARZADZANIE SESJAMI ===================================================
  // ===========================================================================

  /**
   * Tworzy nowa sesje z auto-generowana nazwa "Session N" lub podana nazwa.
   * Jesli przekroczono limit 50 sesji — usuwa najstarsza (FIFO).
   * @param {string|null} name — opcjonalna nazwa sesji
   * @returns {string} sessionId — ID nowej sesji
   */
  createSession(name = null) {
    // FIFO: usun najstarsza sesje jesli przekroczono limit
    if (this.sessions.length >= SESSIONS_MAX_COUNT) {
      const oldest = this.sessions.reduce((a, b) =>
        new Date(a.created_at) < new Date(b.created_at) ? a : b
      );
      this.deleteSession(oldest.id, true); // true = bez potwierdzenia
    }

    // Generuj nazwe jesli nie podano
    if (!name) {
      const nextNum = this.sessions.length + 1;
      name = `Session ${nextNum}`;
    }

    const now = new Date().toISOString();
    const sessionId = 'sess_' + Date.now().toString(36) + '_' +
      Math.random().toString(36).slice(2, 6);

    const session = {
      id: sessionId,
      name: name,
      messages: [],       // [{type, content, timestamp}]
      created_at: now,
      updated_at: now,
    };

    this.sessions.push(session);
    this.currentSessionId = sessionId;
    this.saveToStorage();

    console.log(`[SessionManager] Utworzono sesje: "${name}" (${sessionId})`);
    return sessionId;
  }

  /**
   * Przelacza na wybrana sesje.
   * Zapisuje aktualna do localStorage, laduje wiadomosci nowej.
   * @param {string} sessionId — ID sesji docelowej
   */
  switchSession(sessionId) {
    // Zapisz aktualny stan przed przelaczeniem
    this.saveToStorage();

    const target = this.sessions.find(s => s.id === sessionId);
    if (!target) {
      console.warn(`[SessionManager] Sesja ${sessionId} nie istnieje`);
      return;
    }

    // Wyczysc terminal przed zaladowaniem nowych wiadomosci
    this._clearTerminal();

    // Ustaw nowa sesje jako aktywna
    this.currentSessionId = sessionId;

    // Renderuj wszystkie wiadomosci sesji w terminalu
    this.renderSessionMessages(sessionId);

    // Odswiez UI listy sesji (podswietlenie aktywnej)
    this._refreshSessionListUI();

    this.saveToStorage();
    console.log(`[SessionManager] Przelaczono na sesje: "${target.name}" (${sessionId})`);
  }

  /**
   * Zmienia nazwe sesji.
   * @param {string} sessionId — ID sesji
   * @param {string} newName — nowa nazwa
   */
  renameSession(sessionId, newName) {
    const session = this.sessions.find(s => s.id === sessionId);
    if (!session) return;
    if (!newName || !newName.trim()) return;

    const trimmed = newName.trim();
    if (trimmed === session.name) return;

    session.name = trimmed;
    session.updated_at = new Date().toISOString();
    this.saveToStorage();

    // Odswiez liste sesji w UI
    this._refreshSessionListUI();
    console.log(`[SessionManager] Zmieniono nazwe sesji na: "${trimmed}"`);
  }

  /**
   * Usuwa sesje (z potwierdzeniem).
   * @param {string} sessionId — ID sesji do usuniecia
   * @param {boolean} skipConfirm — jesli true, nie pytaj o potwierdzenie
   */
  deleteSession(sessionId, skipConfirm = false) {
    const session = this.sessions.find(s => s.id === sessionId);
    if (!session) return;

    // Potwierdzenie (mozna pominac przy FIFO auto-cleanup)
    if (!skipConfirm) {
      const confirmed = confirm(
        `Czy na pewno chcesz usunac sesje "${session.name}"?\n` +
        `Liczba wiadomosci: ${session.messages.length}`
      );
      if (!confirmed) return;
    }

    // Usun sesje z listy
    this.sessions = this.sessions.filter(s => s.id !== sessionId);

    // Jesli usunieto aktywna sesje — przelacz na inna
    if (this.currentSessionId === sessionId) {
      if (this.sessions.length > 0) {
        // Przelacz na najnowsza
        const newest = this.sessions.reduce((a, b) =>
          new Date(a.updated_at) > new Date(b.updated_at) ? a : b
        );
        this.currentSessionId = newest.id;
        this._clearTerminal();
        this.renderSessionMessages(newest.id);
      } else {
        // Brak sesji — utworz domyslna
        this.currentSessionId = null;
        this.createSession('Session 1');
        this._clearTerminal();
      }
    }

    this.saveToStorage();
    this._refreshSessionListUI();
    console.log(`[SessionManager] Usunieto sesje: "${session.name}" (${sessionId})`);
  }

  // ===========================================================================
  // === WIADOMOSCI ============================================================
  // ===========================================================================

  /**
   * Dodaje wiadomosc do sesji.
   * Jesli przekroczono limit 500 wiadomosci — usuwa najstarsze (FIFO).
   * @param {string} sessionId — ID sesji
   * @param {string} type — 'user' | 'system' | 'layer_w0' | 'layer_w1' | 'layer_fuko' | 'error'
   * @param {string} content — tresc wiadomosci
   */
  addMessage(sessionId, type, content) {
    const session = this.sessions.find(s => s.id === sessionId);
    if (!session) {
      console.warn(`[SessionManager] Nie mozna dodac wiadomosci — sesja ${sessionId} nie istnieje`);
      return;
    }

    // FIFO: ogranicz liczbe wiadomosci per sesja
    while (session.messages.length >= MESSAGES_MAX_COUNT) {
      session.messages.shift();
    }

    session.messages.push({
      type: type,
      content: content,
      timestamp: new Date().toISOString(),
    });

    session.updated_at = new Date().toISOString();

    // Jezeli dodajemy do aktywnej sesji — nie zapisujemy od razu do storage
    // (auto-save co 30s + save przy przelaczeniu sesji)
  }

  /**
   * Zwraca wszystkie wiadomosci sesji.
   * @param {string} sessionId — ID sesji
   * @returns {Array} lista wiadomosci [{type, content, timestamp}]
   */
  getMessages(sessionId) {
    const session = this.sessions.find(s => s.id === sessionId);
    return session ? [...session.messages] : [];
  }

  /**
   * Czysci wiadomosci w sesji (nie usuwa samej sesji).
   * @param {string} sessionId — ID sesji
   */
  clearSession(sessionId) {
    const session = this.sessions.find(s => s.id === sessionId);
    if (!session) return;

    session.messages = [];
    session.updated_at = new Date().toISOString();
    this.saveToStorage();

    // Jesli to aktywna sesja — wyczysc terminal
    if (this.currentSessionId === sessionId) {
      this._clearTerminal();
    }

    this._refreshSessionListUI();
    console.log(`[SessionManager] Wyczyszczono wiadomosci w sesji: "${session.name}"`);
  }

  // ===========================================================================
  // === PERSISTENCJA ==========================================================
  // ===========================================================================

  /**
   * Zapisuje wszystkie sesje do localStorage jako JSON.
   */
  saveToStorage() {
    try {
      const data = {
        sessions: this.sessions,
        currentSessionId: this.currentSessionId,
        savedAt: new Date().toISOString(),
        version: 1,
      };
      localStorage.setItem(this.storageKey, JSON.stringify(data));
    } catch (e) {
      console.error('[SessionManager] Blad zapisu do localStorage:', e);
    }
  }

  /**
   * Laduje sesje z localStorage.
   * Jesli brak danych — tworzy domyslna sesje "Session 1".
   */
  loadFromStorage() {
    try {
      const raw = localStorage.getItem(this.storageKey);
      if (!raw) {
        console.log('[SessionManager] Brak danych w localStorage — rozpoczynam od zera');
        return;
      }

      const data = JSON.parse(raw);
      if (data.sessions && Array.isArray(data.sessions)) {
        this.sessions = data.sessions;
        this.currentSessionId = data.currentSessionId || null;
        console.log(`[SessionManager] Zaladowano ${this.sessions.length} sesji z localStorage`);
      }
    } catch (e) {
      console.error('[SessionManager] Blad odczytu z localStorage:', e);
      this.sessions = [];
      this.currentSessionId = null;
    }
  }

  // ===========================================================================
  // === RENDER UI =============================================================
  // ===========================================================================

  /**
   * Renderuje liste sesji w panelu po prawej stronie.
   * Kazda sesja: nazwa, data ostatniej aktywnosci, liczba wiadomosci, przycisk X.
   * Aktywna sesja ma podswietlenie. Klikniecie przelacza sesje.
   * @param {string} containerId — ID kontenera HTML (np. 'sessions-list')
   */
  renderSessionList(containerId) {
    const container = document.getElementById(containerId);
    if (!container) {
      console.warn(`[SessionManager] Kontener #${containerId} nie istnieje w DOM`);
      return;
    }

    // Wyczysc kontener
    container.innerHTML = '';

    // Posortuj sesje: najnowsza na gorze
    const sorted = [...this.sessions].sort((a, b) =>
      new Date(b.updated_at) - new Date(a.updated_at)
    );

    if (sorted.length === 0) {
      container.innerHTML = '<div class="session-empty">Brak sesji. Kliknij + aby utworzyc.</div>';
      return;
    }

    sorted.forEach(session => {
      const isActive = session.id === this.currentSessionId;
      const messageCount = session.messages.length;
      const lastActivity = this._formatDate(session.updated_at);

      const itemEl = document.createElement('div');
      itemEl.className = `session-item${isActive ? ' active' : ''}`;
      itemEl.dataset.sessionId = session.id;

      itemEl.innerHTML = `
        <div class="session-main">
          <div class="session-name" title="Kliknij dwukrotnie aby edytowac">${this._escapeHtml(session.name)}</div>
          <div class="session-meta">${lastActivity} &bull; ${messageCount} wiad.</div>
        </div>
        <button class="session-delete" title="Usun sesje">&times;</button>
      `;

      // Klikniecie na sesje = przelacz
      itemEl.querySelector('.session-main').addEventListener('click', () => {
        if (session.id !== this.currentSessionId) {
          this.switchSession(session.id);
        }
      });

      // Double-click na nazwe = edycja
      const nameEl = itemEl.querySelector('.session-name');
      nameEl.addEventListener('dblclick', (e) => {
        e.stopPropagation();
        this._makeNameEditable(session.id, nameEl);
      });

      // Klikniecie na X = usun
      const deleteBtn = itemEl.querySelector('.session-delete');
      deleteBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        this.deleteSession(session.id);
      });

      container.appendChild(itemEl);
    });
  }

  /**
   * Renderuje wszystkie wiadomosci sesji w terminalu.
   * Uzywa istniejacych funkcji terminala: addUserMessage, addSystemMessage, addLayerMessage.
   * @param {string} sessionId — ID sesji
   * @param {string|null} containerId — pomijane, uzywa terminala globalnego
   */
  renderSessionMessages(sessionId) {
    const terminal = window.KK1Terminal;
    if (!terminal) {
      console.warn('[SessionManager] window.KK1Terminal niedostepny — nie mozna renderowac wiadomosci');
      return;
    }

    const messages = this.getMessages(sessionId);
    if (messages.length === 0) return;

    messages.forEach(msg => {
      switch (msg.type) {
        case 'user':
          this._safeCall('addUserMessage', msg.content);
          break;
        case 'system':
        case 'error':
          this._safeCall('addSystemMessage', msg.content, msg.type);
          break;
        case 'layer_w0':
          this._safeCall('addLayerMessage', msg.content, 'w0');
          break;
        case 'layer_w1':
          this._safeCall('addLayerMessage', msg.content, 'w1');
          break;
        case 'layer_fuko':
          this._safeCall('addLayerMessage', msg.content, 'fuko');
          break;
        default:
          // Fallback dla nieznanych typow — system message
          this._safeCall('addSystemMessage', msg.content, 'system');
      }
    });
  }

  // ===========================================================================
  // === STATYSTYKI ============================================================
  // ===========================================================================

  /**
   * Zwraca statystyki sesji.
   * @returns {Object} { total_sessions, total_messages, oldest_session, newest_session }
   */
  getStats() {
    if (this.sessions.length === 0) {
      return {
        total_sessions: 0,
        total_messages: 0,
        oldest_session: null,
        newest_session: null,
      };
    }

    const sortedByDate = [...this.sessions].sort((a, b) =>
      new Date(a.created_at) - new Date(b.created_at)
    );

    const totalMessages = this.sessions.reduce((sum, s) => sum + s.messages.length, 0);

    return {
      total_sessions: this.sessions.length,
      total_messages: totalMessages,
      oldest_session: sortedByDate[0].name,
      newest_session: sortedByDate[sortedByDate.length - 1].name,
    };
  }

  // ===========================================================================
  // === METODY POMOCNICZE (prywatne) ==========================================
  // ===========================================================================

  /**
   * Czysci zawartosc terminala (historie wiadomosci).
   */
  _clearTerminal() {
    const historyEl = document.getElementById('term-history');
    if (historyEl) {
      historyEl.innerHTML = '';
    }
  }

  /**
   * Odswieza liste sesji w UI bez pelnego re-renderu (optymalizacja).
   */
  _refreshSessionListUI() {
    // Sprawdz czy istnieje kontener
    const container = document.getElementById('sessions-list');
    if (!container) return;

    // Aktualizuj tylko klasy active (szybsze niz pelny re-render)
    const items = container.querySelectorAll('.session-item');
    items.forEach(item => {
      const sid = item.dataset.sessionId;
      if (sid === this.currentSessionId) {
        item.classList.add('active');
      } else {
        item.classList.remove('active');
      }

      // Aktualizuj liczbe wiadomosci i date
      const session = this.sessions.find(s => s.id === sid);
      if (session) {
        const metaEl = item.querySelector('.session-meta');
        if (metaEl) {
          metaEl.innerHTML = `${this._formatDate(session.updated_at)} &bull; ${session.messages.length} wiad.`;
        }
      }
    });
  }

  /**
   * Upraszczona wersja renderSessionList — uzywana przy zmianie stanu.
   */
  _refreshFullListUI() {
    this.renderSessionList('sessions-list');
  }

  /**
   * Formatuje date wyswietlania:
   *   - dzisiaj -> "HH:MM"
   *   - starsze -> "DD.MM"
   * @param {string} isoDate — data w formacie ISO
   * @returns {string} sformatowana data
   */
  _formatDate(isoDate) {
    const date = new Date(isoDate);
    const now = new Date();

    const isToday = date.getDate() === now.getDate() &&
      date.getMonth() === now.getMonth() &&
      date.getFullYear() === now.getFullYear();

    if (isToday) {
      return date.toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit' });
    }

    return date.toLocaleDateString('pl-PL', { day: '2-digit', month: '2-digit' });
  }

  /**
   * Escapuje HTML (ochrona przed XSS).
   * @param {string} text
   * @returns {string} zescapowany tekst
   */
  _escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  /**
   * Tworzy edytowalne pole input z nazwy sesji (double-click handler).
   * @param {string} sessionId — ID sesji
   * @param {HTMLElement} nameEl — element DOM z nazwa
   */
  _makeNameEditable(sessionId, nameEl) {
    const session = this.sessions.find(s => s.id === sessionId);
    if (!session) return;

    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'session-name-input';
    input.value = session.name;
    input.maxLength = 50;

    // Zapisz po blur
    input.addEventListener('blur', () => {
      this.renameSession(sessionId, input.value);
    });

    // Zapisz po Enter, anuluj po Escape
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        input.blur();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        // Przywroc oryginalna nazwe bez zapisu
        nameEl.textContent = session.name;
      }
    });

    nameEl.innerHTML = '';
    nameEl.appendChild(input);
    input.focus();
    input.select();
  }

  /**
   * Bezpieczne wywolanie metody terminala.
   * @param {string} method — nazwa metody w window.KK1Terminal
   * @param {...any} args — argumenty metody
   */
  _safeCall(method, ...args) {
    const terminal = window.KK1Terminal;
    if (!terminal) return;

    // terminal.js eksponuje funkcje wewnętrzne jako window.KK1Terminal
    // Dodatkowo sprawdzamy czy funkcje istnieja w scope terminala
    if (typeof terminal[method] === 'function') {
      try {
        terminal[method](...args);
      } catch (e) {
        console.warn(`[SessionManager] Blad wywolania ${method}:`, e);
      }
    } else {
      // Fallback: probuj wywolac bezposrednio przez global
      console.warn(`[SessionManager] Metoda ${method} niedostepna w KK1Terminal`);
    }
  }
}

// =============================================================================
// === WSTRZYKNIECIE STYLOW CSS ================================================
// =============================================================================

/**
* Dynamicznie dodaje style CSS dla panelu sesji.
* Style sa dopasowane do ciemnego motywu KK1 Dashboard.
*/
function injectSessionStyles() {
  // Sprawdz czy style juz istnieja
  if (document.getElementById('kk1-session-styles')) return;

  const css = document.createElement('style');
  css.id = 'kk1-session-styles';
  css.textContent = `
    /* === Panel Sesji (Right Panel) === */
    #right-panel {
      width: 260px;
      min-width: 260px;
      background: linear-gradient(180deg, #1E293B 0%, #0F172A 100%);
      border-left: 1px solid var(--border, #334155);
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }

    .rp-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 14px 16px;
      border-bottom: 1px solid var(--border, #334155);
      font-size: 13px;
      font-weight: 700;
      color: var(--text, #F1F5F9);
      letter-spacing: 0.3px;
    }

    .rp-header span {
      display: flex;
      align-items: center;
      gap: 6px;
    }

    #btn-new-session {
      width: 28px;
      height: 28px;
      border-radius: 8px;
      border: 1px solid var(--border-light, #475569);
      background: rgba(99, 102, 241, 0.12);
      color: var(--accent, #6366F1);
      font-size: 18px;
      font-weight: 700;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      transition: all 0.2s ease;
      line-height: 1;
    }

    #btn-new-session:hover {
      background: rgba(99, 102, 241, 0.25);
      border-color: var(--accent, #6366F1);
      transform: scale(1.08);
    }

    #btn-new-session:active {
      transform: scale(0.95);
    }

    #sessions-list {
      flex: 1;
      overflow-y: auto;
      padding: 8px;
    }

    /* Scrollbar styling */
    #sessions-list::-webkit-scrollbar { width: 5px; }
    #sessions-list::-webkit-scrollbar-track { background: transparent; }
    #sessions-list::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.1); border-radius: 3px; }
    #sessions-list::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.18); }

    /* --- Pojedyncza sesja --- */
    .session-item {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 10px 12px;
      margin-bottom: 4px;
      border-radius: 10px;
      background: rgba(255, 255, 255, 0.02);
      border: 1px solid transparent;
      cursor: pointer;
      transition: all 0.2s ease;
      position: relative;
    }

    .session-item:hover {
      background: rgba(255, 255, 255, 0.05);
      border-color: rgba(99, 102, 241, 0.15);
      transform: translateX(2px);
    }

    .session-item.active {
      background: linear-gradient(135deg, rgba(99, 102, 241, 0.15), rgba(139, 92, 246, 0.1));
      border-color: rgba(99, 102, 241, 0.3);
      box-shadow: 0 2px 8px rgba(99, 102, 241, 0.12);
    }

    .session-item.active .session-name {
      color: var(--text, #F1F5F9);
      font-weight: 700;
    }

    .session-main {
      flex: 1;
      min-width: 0;
      overflow: hidden;
    }

    .session-name {
      font-size: 13px;
      font-weight: 600;
      color: var(--text-dim, #94A3B8);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      user-select: none;
      line-height: 1.3;
      min-height: 17px;
    }

    .session-name:hover {
      color: var(--text, #F1F5F9);
    }

    .session-meta {
      font-size: 11px;
      color: var(--text-muted, #64748B);
      margin-top: 2px;
      font-variant-numeric: tabular-nums;
    }

    .session-delete {
      width: 22px;
      height: 22px;
      border-radius: 6px;
      border: none;
      background: transparent;
      color: var(--text-muted, #64748B);
      font-size: 16px;
      font-weight: 700;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      opacity: 0;
      transition: all 0.15s ease;
      flex-shrink: 0;
      line-height: 1;
    }

    .session-item:hover .session-delete {
      opacity: 1;
    }

    .session-delete:hover {
      background: rgba(239, 68, 68, 0.15);
      color: var(--danger, #EF4444);
    }

    /* --- Edycja nazwy sesji --- */
    .session-name-input {
      background: rgba(15, 23, 42, 0.8);
      border: 1px solid var(--accent, #6366F1);
      border-radius: 6px;
      color: var(--text, #F1F5F9);
      font-size: 13px;
      font-weight: 600;
      font-family: inherit;
      padding: 2px 6px;
      width: 100%;
      outline: none;
      box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.15);
    }

    /* --- Pusta lista sesji --- */
    .session-empty {
      padding: 24px 16px;
      text-align: center;
      color: var(--text-muted, #64748B);
      font-size: 12px;
      line-height: 1.5;
    }

    /* --- Animacje --- */
    @keyframes sessionSlideIn {
      from { opacity: 0; transform: translateX(10px); }
      to   { opacity: 1; transform: translateX(0); }
    }

    .session-item {
      animation: sessionSlideIn 0.25s ease;
    }
  `;

  document.head.appendChild(css);
  console.log('[SessionManager] Style CSS wstrzyknięte');
}

// =============================================================================
// === INTEGRACJA Z TERMINALEM (proxy addMessage) ==============================
// =============================================================================

/**
* Podpinamy sie pod istniejace funkcje terminala, aby automatycznie
* zapisywac wiadomosci do aktualnej sesji.
* Uzywamy MutationObserver na #term-history jako fallback.
*/
function hookTerminalMessages() {
  // Sprawdz czy juz podpiety
  if (window.__sessionHooked) return;
  window.__sessionHooked = true;

  // Nasluchuj nowych elementow w #term-history (MutationObserver)
  const historyEl = document.getElementById('term-history');
  if (!historyEl) {
    // Terminal moze jeszcze nie byc gotowy — sprobuj pozniej
    setTimeout(hookTerminalMessages, 500);
    return;
  }

  const observer = new MutationObserver((mutations) => {
    if (!window.sessionManager) return;
    const sm = window.sessionManager;
    const currentId = sm.currentSessionId;
    if (!currentId) return;

    mutations.forEach((mutation) => {
      mutation.addedNodes.forEach((node) => {
        if (node.nodeType !== Node.ELEMENT_NODE) return;

        // Rozpoznaj typ wiadomosci po klasach CSS
        if (node.classList.contains('term-user')) {
          const textEl = node.querySelector('.term-user-text');
          const content = textEl ? textEl.textContent : node.textContent;
          sm.addMessage(currentId, 'user', content);
        } else if (node.classList.contains('term-system')) {
          const preEl = node.querySelector('.term-pre');
          const content = preEl ? preEl.textContent : node.textContent;
          // Rozroznij system od error po klasie
          const type = node.classList.contains('term-error') ? 'error' : 'system';
          sm.addMessage(currentId, type, content);
        } else if (node.classList.contains('term-layer')) {
          const textEl = node.querySelector('.term-layer-text');
          const content = textEl ? textEl.textContent : node.textContent;
          // Rozpoznaj warstwe po klasie
          let type = 'system';
          if (node.classList.contains('term-layer-w0')) type = 'layer_w0';
          else if (node.classList.contains('term-layer-w1')) type = 'layer_w1';
          else if (node.classList.contains('term-layer-fuko')) type = 'layer_fuko';
          else if (node.classList.contains('term-layer-discard')) type = 'layer_fuko';
          sm.addMessage(currentId, type, content);
        }
      });
    });
  });

  observer.observe(historyEl, { childList: true });
  console.log('[SessionManager] Podpiecie pod terminal (MutationObserver) aktywne');
}

// =============================================================================
// === INICJALIZACJA PO ZALADOWANIU DOM ========================================
// =============================================================================

document.addEventListener('DOMContentLoaded', () => {
  // Wstrzyknij style CSS
  injectSessionStyles();

  // Utworz instancje SessionManager
  window.sessionManager = new SessionManager();
  window.sessionManager.loadFromStorage();

  // Jesli nie ma sesji — utworz domyslna
  if (window.sessionManager.sessions.length === 0) {
    window.sessionManager.createSession('Session 1');
  }

  // Renderuj liste sesji
  window.sessionManager.renderSessionList('sessions-list');

  // Obsluga przycisku "Nowa sesja"
  const btnNew = document.getElementById('btn-new-session');
  if (btnNew) {
    btnNew.addEventListener('click', () => {
      const id = window.sessionManager.createSession();
      window.sessionManager.renderSessionList('sessions-list');
      window.sessionManager.switchSession(id);
    });
  }

  // Podpiecie pod terminal (auto-capture wiadomosci)
  // Opoznienie aby terminal.js zdazyl sie zainicjalizowac
  setTimeout(hookTerminalMessages, 300);

  // Auto-save co 30 sekund
  setInterval(() => {
    if (window.sessionManager) {
      window.sessionManager.saveToStorage();
    }
  }, AUTO_SAVE_INTERVAL);

  // --- Komendy terminala dla sesji ---
  // Dodaj obsluge komend /session i /sessions
  const origSend = window.KK1Terminal && window.KK1Terminal.send;

  console.log('[SessionManager] Inicjalizacja zakonczona — panel sesji aktywny');
});

// =============================================================================
// === KOMENDY TERMINALA (rozszerzenie /session) ===============================
// =============================================================================

/**
* Rozszerzenie handlera komend terminala o komendy sesji.
* Komendy:
*   /session list       — lista sesji
*   /session new [nazwa] — nowa sesja
*   /session switch [id] — przelacz sesje
*   /session rename [nazwa] — zmien nazwe aktualnej sesji
*   /session clear      — wyczysc aktualna sesje
*   /session stats      — statystyki
*   /session delete     — usun aktualna sesje
*
* Integracja: wykrywana automatycznie po inicjalizacji.
*/
function setupSessionCommands() {
  if (window.__sessionCommandsSetup) return;
  window.__sessionCommandsSetup = true;

  // Proxy na processInput terminala
  const originalProcessInput = (text) => {
    if (window.KK1Terminal && window.KK1Terminal.send) {
      window.KK1Terminal.send(text);
    }
  };

  // Nadpisz globalne send aby przechwytywac komendy sesji
  const _origSend = window.KK1Terminal?.send;
  if (_origSend) {
    window.KK1Terminal.send = function(text) {
      if (typeof text === 'string' && text.startsWith('/session')) {
        handleSessionCommand(text);
        return;
      }
      return _origSend.call(this, text);
    };
  }
}

/**
* Handler komend /session
* @param {string} text — pelna komenda
*/
function handleSessionCommand(text) {
  const sm = window.sessionManager;
  if (!sm) return;

  const parts = text.split(' ');
  const subCmd = parts[1] ? parts[1].toLowerCase() : 'list';
  const args = parts.slice(2).join(' ');

  switch (subCmd) {
    case 'list':
    case 'ls': {
      const stats = sm.getStats();
      let output = `📁 SESJE (${stats.total_sessions} sesji, ${stats.total_messages} wiadomosci):\n`;
      sm.sessions.forEach((s, i) => {
        const marker = s.id === sm.currentSessionId ? '▸' : ' ';
        output += `  ${marker} [${i + 1}] ${s.name} (${s.messages.length} wiad.)\n`;
      });
      _showSessionSystemMessage(output);
      break;
    }

    case 'new':
    case 'create': {
      const name = args || null;
      const id = sm.createSession(name);
      sm.renderSessionList('sessions-list');
      sm.switchSession(id);
      _showSessionSystemMessage(`✅ Utworzono sesje: "${sm.sessions.find(s => s.id === id)?.name || id}"`);
      break;
    }

    case 'switch':
    case 's': {
      const idx = parseInt(args, 10);
      if (!isNaN(idx) && idx > 0 && idx <= sm.sessions.length) {
        const sorted = [...sm.sessions].sort((a, b) =>
          new Date(b.updated_at) - new Date(a.updated_at)
        );
        sm.switchSession(sorted[idx - 1].id);
        _showSessionSystemMessage(`🔄 Przelaczono na sesje: "${sorted[idx - 1].name}"`);
      } else {
        // Probuj znalezc po nazwie lub ID
        const found = sm.sessions.find(s => s.id === args || s.name === args);
        if (found) {
          sm.switchSession(found.id);
          _showSessionSystemMessage(`🔄 Przelaczono na sesje: "${found.name}"`);
        } else {
          _showSessionSystemMessage('❌ Nie znaleziono sesji. Użyj /session list aby zobaczyć dostepne.');
        }
      }
      break;
    }

    case 'rename':
    case 'rn': {
      if (!args) {
        _showSessionSystemMessage('❌ Podaj nowa nazwe. Uzycie: /session rename Moja Nazwa');
        break;
      }
      const current = sm.sessions.find(s => s.id === sm.currentSessionId);
      if (current) {
        sm.renameSession(sm.currentSessionId, args);
        _showSessionSystemMessage(`✅ Zmieniono nazwe na: "${args}"`);
      }
      break;
    }

    case 'clear':
    case 'c': {
      sm.clearSession(sm.currentSessionId);
      _showSessionSystemMessage('🗑 Wyczyszczono wiadomosci aktualnej sesji');
      break;
    }

    case 'stats':
    case 'st': {
      const st = sm.getStats();
      _showSessionSystemMessage(
        `📊 STATYSTYKI SESJI:\n` +
        `  Sesje: ${st.total_sessions}\n` +
        `  Wiadomosci: ${st.total_messages}\n` +
        `  Najstarsza: ${st.oldest_session || '—'}\n` +
        `  Najnowsza: ${st.newest_session || '—'}`
      );
      break;
    }

    case 'delete':
    case 'del': {
      sm.deleteSession(sm.currentSessionId);
      _showSessionSystemMessage('🗑 Usunieto sesje');
      break;
    }

    default:
      _showSessionSystemMessage(
        `📋 KOMENDY SESJI:\n` +
        `  /session list              — lista sesji\n` +
        `  /session new [nazwa]       — nowa sesja\n` +
        `  /session switch [nr|nazwa] — przelacz sesje\n` +
        `  /session rename [nazwa]    — zmien nazwe\n` +
        `  /session clear             — wyczysc wiadomosci\n` +
        `  /session stats             — statystyki\n` +
        `  /session delete            — usun aktualna sesje`
      );
  }
}

/**
* Wyswietla wiadomosc systemowa w terminalu (helper dla komend).
* @param {string} text — tresc wiadomosci
*/
function _showSessionSystemMessage(text) {
  if (window.KK1Terminal && typeof window.KK1Terminal.addMessage === 'function') {
    window.KK1Terminal.addMessage(text, 'system');
  }
}

// Opoznione podpiecie komend (aby nie kolidowac z inicjalizacja terminala)
setTimeout(setupSessionCommands, 500);
