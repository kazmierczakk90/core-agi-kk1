/**
 * emergency.js — Emergency System, KPI Monitoring & UI Enhancements
 * Kokpit Operatora KK1 Core v2.0
 *
 * Moduly:
 *   - EmergencySystem    : zatrzymanie awaryjne (overlay, API, polling)
 *   - KPIMonitor         : monitoring progów KPI, alerty
 *   - StickyHeader       : sticky header (zegar, health, voice, E-STOP)
 *   - Toast / apiCall    : wspólne utility (showToast, apiCall)
 *   - injectStyles       : dynamiczne wstrzykniecie CSS
 *
 * API Base URL: window.API_BASE || 'http://localhost:8000'
 */

'use strict';

/* =============================================================================
   1. WSPÓLNE UTILITY
   ========================================================================== */

/**
 * Wykonuje zapytanie REST do backendu z fallbackiem (null przy bledzie).
 */
function apiCall(endpoint, method = 'GET', body = null) {
    const base = window.API_BASE || 'http://localhost:8000';
    return fetch(`${base}${endpoint}`, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: body ? JSON.stringify(body) : null,
    })
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null);
}

/**
 * Wyswietla toast-notyfikacje (shared — uzywany przez shortcuts.js, voice.js, ...).
 */
function showToast(message, type = 'info', duration = 3000) {
    let container = document.getElementById('toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toast-container';
        container.className = 'toast-container';
        document.body.appendChild(container);
    }
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);

    // Auto-remove
    const hideTimer = setTimeout(() => {
        toast.classList.add('hiding');
        setTimeout(() => toast.remove(), 300);
    }, duration);

    // Click to dismiss
    toast.addEventListener('click', () => {
        clearTimeout(hideTimer);
        toast.classList.add('hiding');
        setTimeout(() => toast.remove(), 300);
    });

    // Hover = pause auto-remove (klonujemy logikę przez clearTimeout)
    // (opcjonalnie — mozna rozbudowac)
}

/**
 * Tekst na mowe TTS (fallback — spodziewamy sie voice.js, ale tu stub).
 */
function speakTextFallback(text) {
    if (typeof window.speakText === 'function') {
        window.speakText(text);
        return;
    }
    if ('speechSynthesis' in window) {
        const utter = new SpeechSynthesisUtterance(text);
        utter.lang = 'pl-PL';
        utter.rate = 1.0;
        window.speechSynthesis.speak(utter);
    }
}

/* =============================================================================
   2. INJEKCJA STYLI CSS
   ========================================================================== */

function injectEmergencyStyles() {
    if (document.getElementById('kk1-emergency-styles')) return; // juz wstrzykniety

    const css = `
/* ── Emergency Overlay ─────────────────────────────────────────────── */
.emergency-overlay {
    position: fixed; top: 0; left: 0; width: 100%; height: 100%;
    background: rgba(220, 38, 38, 0.95); z-index: 99999;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    animation: emergencyPulse 1s infinite;
    font-family: system-ui, -apple-system, 'Segoe UI', sans-serif;
}
.emergency-overlay.hidden {
    display: none !important;
}
@keyframes emergencyPulse {
    0%, 100% { background: rgba(220, 38, 38, 0.95); }
    50%       { background: rgba(185, 28, 28, 0.98); }
}
.emergency-overlay h1 {
    font-size: 4rem; color: white; font-weight: 900; text-transform: uppercase;
    letter-spacing: 0.2em; text-shadow: 0 0 30px rgba(255,0,0,0.8);
    animation: emergencyTextPulse 0.5s infinite;
    margin: 0 0 1rem 0;
    text-align: center;
}
.emergency-overlay p {
    font-size: 1.2rem; color: #fecaca; margin: 0 0 2rem 0;
    text-align: center; max-width: 600px; line-height: 1.6;
}
@keyframes emergencyTextPulse {
    0%, 100% { opacity: 1; transform: scale(1); }
    50%       { opacity: 0.8; transform: scale(1.05); }
}
.emergency-icon {
    font-size: 6rem; margin-bottom: 1rem;
    animation: emergencyIconShake 0.5s infinite;
}
@keyframes emergencyIconShake {
    0%, 100% { transform: rotate(0deg); }
    25%       { transform: rotate(-5deg); }
    75%       { transform: rotate(5deg); }
}

/* ── Przyciski Emergency ────────────────────────────────────────────── */
.emergency-btn {
    background: linear-gradient(135deg, #dc2626, #991b1b);
    color: white; border: 2px solid #fca5a5; border-radius: 12px;
    padding: 12px 24px; font-size: 1rem; font-weight: 700;
    cursor: pointer; text-transform: uppercase; letter-spacing: 0.1em;
    box-shadow: 0 0 20px rgba(220, 38, 38, 0.5);
    transition: all 0.2s; user-select: none; font-family: inherit;
}
.emergency-btn:hover {
    background: linear-gradient(135deg, #ef4444, #dc2626);
    box-shadow: 0 0 40px rgba(220, 38, 38, 0.8);
    transform: scale(1.05);
}
.emergency-btn:active {
    transform: scale(0.98);
}
.emergency-btn.small {
    padding: 8px 16px; font-size: 0.8rem; border-radius: 8px;
}
.emergency-btn.resume {
    background: linear-gradient(135deg, #16a34a, #15803d);
    border-color: #86efac;
    box-shadow: 0 0 20px rgba(22, 163, 74, 0.5);
}
.emergency-btn.resume:hover {
    background: linear-gradient(135deg, #22c55e, #16a34a);
    box-shadow: 0 0 40px rgba(22, 163, 74, 0.8);
}

/* ── Toast System ───────────────────────────────────────────────────── */
.toast-container {
    position: fixed; bottom: 20px; right: 20px; z-index: 10000;
    display: flex; flex-direction: column; gap: 8px;
    max-width: 450px; font-family: system-ui, sans-serif;
}
.toast {
    padding: 14px 22px; border-radius: 10px; color: white; font-weight: 500;
    max-width: 420px; animation: toastSlideIn 0.3s ease;
    box-shadow: 0 6px 20px rgba(0,0,0,0.35);
    cursor: pointer; position: relative; overflow: hidden;
    font-size: 0.95rem; line-height: 1.4;
    word-break: break-word;
}
.toast.info    { background: linear-gradient(135deg, #3b82f6, #2563eb); }
.toast.success { background: linear-gradient(135deg, #10b981, #059669); }
.toast.warning { background: linear-gradient(135deg, #f59e0b, #d97706); }
.toast.error   { background: linear-gradient(135deg, #dc2626, #b91c1c); }
.toast::after {
    content: ''; position: absolute; bottom: 0; left: 0; height: 3px;
    background: rgba(255,255,255,0.5); border-radius: 0 0 10px 10px;
    animation: toastProgress linear forwards;
}
@keyframes toastProgress {
    from { width: 100%; }
    to   { width: 0%; }
}
@keyframes toastSlideIn {
    from { transform: translateX(110%); opacity: 0; }
    to   { transform: translateX(0);   opacity: 1; }
}
@keyframes toastFadeOut {
    to { transform: translateX(110%); opacity: 0; }
}
.toast.hiding { animation: toastFadeOut 0.3s ease forwards; }

/* ── Sticky Header ──────────────────────────────────────────────────── */
.sticky-header {
    position: sticky; top: 0; z-index: 9999;
    background: rgba(15, 23, 42, 0.95); backdrop-filter: blur(12px);
    border-bottom: 1px solid #334155;
    padding: 10px 20px; display: flex; align-items: center; gap: 16px;
    font-family: system-ui, -apple-system, 'Segoe UI', sans-serif;
    flex-wrap: wrap; min-height: 56px;
}
.sticky-header .header-logo {
    font-size: 1.15rem; font-weight: 800; color: #e2e8f0;
    letter-spacing: 0.05em; display: flex; align-items: center; gap: 8px;
    text-decoration: none; white-space: nowrap;
}
.sticky-header .header-logo .logo-dot {
    width: 10px; height: 10px; border-radius: 50%; background: #10b981;
    box-shadow: 0 0 8px #10b981;
}
.sticky-header .header-logo .logo-dot.halted {
    background: #dc2626; box-shadow: 0 0 8px #dc2626;
    animation: logoDotBlink 1s infinite;
}
@keyframes logoDotBlink {
    0%, 100% { opacity: 1; }
    50%       { opacity: 0.3; }
}
.sticky-header .header-spacer { flex: 1; }
.sticky-header .header-section {
    display: flex; align-items: center; gap: 10px;
}

/* ── Health Gauge (SVG) ───────────────────────────────────────────── */
.health-gauge-wrap {
    display: flex; align-items: center; gap: 8px;
}
.health-gauge {
    width: 44px; height: 44px; position: relative; flex-shrink: 0;
}
.health-gauge svg { transform: rotate(-90deg); }
.health-gauge .gauge-track {
    fill: none; stroke: #1e293b; stroke-width: 6;
}
.health-gauge .gauge-fill {
    fill: none; stroke-width: 6; stroke-linecap: round;
    transition: stroke-dashoffset 0.6s ease, stroke 0.4s ease;
}
.health-gauge .gauge-label {
    position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
    font-size: 0.65rem; font-weight: 700; color: #e2e8f0;
}
.health-gauge-text {
    font-size: 0.75rem; color: #94a3b8; font-weight: 500;
}

/* ── Voice / Mic Indicator ────────────────────────────────────────── */
.mic-indicator {
    width: 38px; height: 38px; border-radius: 50%;
    display: flex; align-items: center; justify-content: center;
    transition: all 0.3s; cursor: pointer; border: none;
    font-size: 1.1rem; flex-shrink: 0;
}
.mic-indicator.off       { background: #1e293b; color: #64748b; }
.mic-indicator.listening { background: #10b981; color: white; animation: micPulse 1.2s infinite; }
.mic-indicator.speaking  { background: #3b82f6; color: white; animation: micWave 0.6s infinite alternate; }
@keyframes micPulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7); }
    50%       { box-shadow: 0 0 0 10px rgba(16, 185, 129, 0); }
}
@keyframes micWave {
    from { box-shadow: 0 0 5px rgba(59, 130, 246, 0.5); }
    to   { box-shadow: 0 0 15px rgba(59, 130, 246, 0.9); }
}

/* ── Status Badge ───────────────────────────────────────────────────── */
.status-badge {
    padding: 4px 12px; border-radius: 20px; font-size: 0.7rem;
    font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em;
    white-space: nowrap;
}
.status-badge.ok     { background: rgba(16, 185, 129, 0.15); color: #34d399; border: 1px solid rgba(16,185,129,0.3); }
.status-badge.warn   { background: rgba(245, 158, 11, 0.15); color: #fbbf24; border: 1px solid rgba(245,158,11,0.3); }
.status-badge.error  { background: rgba(220, 38, 38, 0.15); color: #f87171; border: 1px solid rgba(220,38,38,0.3); }
.status-badge.halted { background: rgba(220, 38, 38, 0.25); color: #fca5a5; border: 1px solid rgba(220,38,38,0.5); animation: badgeBlink 1s infinite; }
@keyframes badgeBlink {
    0%, 100% { opacity: 1; }
    50%       { opacity: 0.5; }
}

/* ── Clock ──────────────────────────────────────────────────────────── */
.header-clock {
    font-family: 'SF Mono', Monaco, 'Cascadia Code', monospace;
    font-size: 0.85rem; color: #cbd5e1; font-weight: 600;
    white-space: nowrap; letter-spacing: 0.02em;
}

/* ── Emergency Stop Button (header) ────────────────────────────────── */
.header-estop {
    background: linear-gradient(135deg, #dc2626, #991b1b);
    color: white; border: 2px solid #fca5a5; border-radius: 8px;
    padding: 8px 16px; font-size: 0.8rem; font-weight: 700;
    cursor: pointer; text-transform: uppercase; letter-spacing: 0.08em;
    box-shadow: 0 0 12px rgba(220, 38, 38, 0.4);
    transition: all 0.2s; white-space: nowrap; font-family: inherit;
}
.header-estop:hover {
    background: linear-gradient(135deg, #ef4444, #dc2626);
    box-shadow: 0 0 24px rgba(220, 38, 38, 0.7);
    transform: scale(1.04);
}
.header-estop:active { transform: scale(0.97); }

/* ── KPI Widget (opcjonalne kafelki) ──────────────────────────────── */
.kpi-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 10px; padding: 10px;
}
.kpi-card {
    background: rgba(30, 41, 59, 0.6); border: 1px solid #334155;
    border-radius: 10px; padding: 12px; text-align: center;
    transition: border-color 0.3s, transform 0.2s;
}
.kpi-card:hover { border-color: #475569; transform: translateY(-2px); }
.kpi-card .kpi-value { font-size: 1.5rem; font-weight: 800; color: #e2e8f0; }
.kpi-card .kpi-label { font-size: 0.7rem; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.05em; margin-top: 4px; }
.kpi-card .kpi-bar { height: 4px; border-radius: 2px; margin-top: 8px; background: #1e293b; overflow: hidden; }
.kpi-card .kpi-bar-fill { height: 100%; border-radius: 2px; transition: width 0.5s ease, background 0.3s ease; }
.kpi-card.alert .kpi-value { color: #f87171; }
.kpi-card.alert .kpi-bar-fill { background: #ef4444 !important; }

/* ── Mobile (< 768px) ──────────────────────────────────────────────── */
@media (max-width: 767px) {
    .sticky-header {
        padding: 8px 12px; gap: 8px;
    }
    .sticky-header .header-logo {
        font-size: 0.9rem;
    }
    .sticky-header .header-section.mobile-hide {
        display: none;
    }
    .header-estop {
        padding: 6px 10px; font-size: 0.7rem;
    }
    .health-gauge {
        width: 36px; height: 36px;
    }
    .mic-indicator {
        width: 32px; height: 32px; font-size: 0.9rem;
    }
    .header-clock {
        font-size: 0.7rem;
    }
    .emergency-overlay h1 {
        font-size: 2.2rem;
    }
    .emergency-overlay p {
        font-size: 0.95rem; padding: 0 20px;
    }
    .emergency-icon {
        font-size: 4rem;
    }
    .toast-container {
        left: 10px; right: 10px; bottom: 10px; max-width: none;
    }
    .toast {
        max-width: none;
    }
}

/* ── Scrollbar (dark theme) ───────────────────────────────────────── */
::-webkit-scrollbar { width: 8px; }
::-webkit-scrollbar-track { background: #0f172a; }
::-webkit-scrollbar-thumb { background: #334155; border-radius: 4px; }
::-webkit-scrollbar-thumb:hover { background: #475569; }
`;
    const style = document.createElement('style');
    style.id = 'kk1-emergency-styles';
    style.textContent = css;
    document.head.appendChild(style);
}

/* =============================================================================
   3. KLASA EmergencySystem
   ========================================================================== */

class EmergencySystem {
    constructor() {
        this.isHalted = false;
        this.haltedTimestamp = null;
        this.checkInterval = null;
        this.overlay = null;
        this.resumeBtn = null;
        this.API_POLL_MS = 5000;
        this._boundKeyHandler = null;
    }

    init() {
        this._buildOverlay();
        this._injectHeaderButton();
        this._bindKeyboard();

        // Pierwszy check od razu
        this.checkStatus();

        // Cykliczny polling
        this.checkInterval = setInterval(() => this.checkStatus(), this.API_POLL_MS);

        console.log('[EmergencySystem] Initialized. Polling every', this.API_POLL_MS, 'ms');
    }

    /* ── Overlay (fullscreen) ─────────────────────────────────────────── */
    _buildOverlay() {
        this.overlay = document.createElement('div');
        this.overlay.id = 'emergency-overlay';
        this.overlay.className = 'emergency-overlay hidden';
        this.overlay.innerHTML = `
            <div class="emergency-icon">&#x1F6A8;</div>
            <h1>SYSTEM HALTED</h1>
            <p id="emergency-timestamp">Emergency Stop Active — waiting for operator...</p>
            <button id="emergency-resume-btn" class="emergency-btn resume">
                &#x25B6; Resume System
            </button>
        `;
        document.body.appendChild(this.overlay);

        this.resumeBtn = this.overlay.querySelector('#emergency-resume-btn');
        this.resumeBtn.addEventListener('click', () => this.triggerResume());
    }

    /* ── Przycisk E-STOP w headerze ───────────────────────────────────── */
    _injectHeaderButton() {
        // Czekamy na header (lub tworzymy w StickyHeader)
        const tryInject = () => {
            const header = document.getElementById('kk1-sticky-header') || document.querySelector('.sticky-header');
            if (!header) return false;

            // Nie duplikuj
            if (header.querySelector('#header-estop')) return true;

            const btn = document.createElement('button');
            btn.id = 'header-estop';
            btn.className = 'header-estop';
            btn.innerHTML = '&#x1F6A8; EMERGENCY STOP';
            btn.title = 'Kliknij aby zatrzymać system (Ctrl+Shift+E)';
            btn.addEventListener('click', () => this.triggerStop());

            // Wstaw przed ostatnia sekcja lub na koniec
            const lastSection = header.querySelector('.header-section:last-child');
            if (lastSection) {
                header.insertBefore(btn, lastSection);
            } else {
                header.appendChild(btn);
            }
            return true;
        };

        if (!tryInject()) {
            // Sprobuj ponownie po chwili (header moze jeszcze nie istniec)
            setTimeout(() => tryInject(), 500);
        }
    }

    /* ── Skróty klawiszowe ────────────────────────────────────────────── */
    _bindKeyboard() {
        this._boundKeyHandler = (e) => {
            // Ctrl+Shift+E = Emergency Stop
            if (e.ctrlKey && e.shiftKey && (e.key === 'E' || e.key === 'e')) {
                e.preventDefault();
                this.triggerStop();
            }
            // Ctrl+Shift+R = Resume (tylko gdy halted)
            if (e.ctrlKey && e.shiftKey && (e.key === 'R' || e.key === 'r')) {
                if (this.isHalted) {
                    e.preventDefault();
                    this.triggerResume();
                }
            }
        };
        document.addEventListener('keydown', this._boundKeyHandler);
    }

    /* ── Polling statusu ──────────────────────────────────────────────── */
    async checkStatus() {
        const data = await apiCall('/api/v1/system/emergency-status');

        if (data === null) {
            // API niedostepne — nie zmieniamy stanu (graceful degradation)
            return;
        }

        const wasHalted = this.isHalted;
        const nowHalted = !!data.halted;

        if (nowHalted && !wasHalted) {
            this.haltedTimestamp = data.timestamp || new Date().toISOString();
            this.activateHaltMode();
        } else if (!nowHalted && wasHalted) {
            this.deactivateHaltMode();
        }
    }

    /* ── Akcja: STOP ──────────────────────────────────────────────────── */
    async triggerStop() {
        if (this.isHalted) {
            showToast('System is already halted.', 'warning', 3000);
            return;
        }

        // Potwierdzenie (opcjonalne — mozna pominac dla szybkosci)
        const confirmed = confirm('Czy na pewno chcesz aktywowac EMERGENCY STOP?\n\nTo natychmiast zatrzyma wszystkie procesy KK1 Core.');
        if (!confirmed) return;

        showToast('Sending emergency stop command...', 'warning', 2000);

        const data = await apiCall('/api/v1/system/emergency-stop', 'POST');

        if (data && data.status === 'ok') {
            this.haltedTimestamp = data.timestamp || new Date().toISOString();
            this.activateHaltMode();
            showToast('EMERGENCY STOP ACTIVATED', 'error', 10000);
            speakTextFallback('Uwaga. Emergency stop aktywowany. System zatrzymany.');
        } else {
            // Fallback — aktywuj lokalnie nawet bez API
            this.haltedTimestamp = new Date().toISOString();
            this.activateHaltMode();
            showToast('EMERGENCY STOP ACTIVATED (local mode)', 'error', 10000);
            console.warn('[EmergencySystem] API unreachable — halt activated locally');
        }
    }

    /* ── Akcja: RESUME ────────────────────────────────────────────────── */
    async triggerResume() {
        if (!this.isHalted) return;

        showToast('Resuming system...', 'info', 2000);

        const data = await apiCall('/api/v1/system/emergency-resume', 'POST');

        if (data && data.status === 'ok') {
            this.deactivateHaltMode();
            showToast('System resumed successfully', 'success', 5000);
            speakTextFallback('System wznowiony.');
        } else {
            // Fallback — wznow lokalnie
            this.deactivateHaltMode();
            showToast('System resumed (local mode)', 'success', 5000);
            console.warn('[EmergencySystem] API unreachable — resume executed locally');
        }
    }

    /* ── Aktywacja trybu HALT ─────────────────────────────────────────── */
    activateHaltMode() {
        if (this.isHalted) return; // juz aktywny

        this.isHalted = true;
        console.error('[Emergency] ╔════════════════════════════════════╗');
        console.error('[Emergency] ║  SYSTEM HALTED — EMERGENCY STOP    ║');
        console.error('[Emergency] ╚════════════════════════════════════╝');

        // Pokaż overlay
        if (this.overlay) {
            this.overlay.classList.remove('hidden');
            const tsEl = this.overlay.querySelector('#emergency-timestamp');
            if (tsEl && this.haltedTimestamp) {
                const d = new Date(this.haltedTimestamp);
                tsEl.textContent = `Emergency Stop Active since ${d.toLocaleString('pl-PL')} — waiting for operator...`;
            }
        }

        // Zablokuj interakcję z dashboardem
        document.body.style.overflow = 'hidden';
        document.body.style.pointerEvents = 'none';

        // Overlay musi pozostać klikalny
        if (this.overlay) this.overlay.style.pointerEvents = 'auto';

        // Zaktualizuj status badge w headerze
        const badge = document.getElementById('header-status-badge');
        if (badge) {
            badge.className = 'status-badge halted';
            badge.textContent = 'HALTED';
        }

        // Zaktualizuj logo dot
        const dot = document.getElementById('header-logo-dot');
        if (dot) dot.classList.add('halted');

        // Emituj custom event
        window.dispatchEvent(new CustomEvent('kk1:halt', { detail: { timestamp: this.haltedTimestamp } }));
    }

    /* ── Deaktywacja trybu HALT ───────────────────────────────────────── */
    deactivateHaltMode() {
        if (!this.isHalted) return;

        this.isHalted = false;
        console.log('[Emergency] System resumed');

        // Ukryj overlay
        if (this.overlay) {
            this.overlay.classList.add('hidden');
        }

        // Odblokuj dashboard
        document.body.style.overflow = '';
        document.body.style.pointerEvents = '';

        // Zaktualizuj status badge
        const badge = document.getElementById('header-status-badge');
        if (badge) {
            badge.className = 'status-badge ok';
            badge.textContent = 'ONLINE';
        }

        // Zaktualizuj logo dot
        const dot = document.getElementById('header-logo-dot');
        if (dot) dot.classList.remove('halted');

        // Emituj custom event
        window.dispatchEvent(new CustomEvent('kk1:resume', { detail: { timestamp: new Date().toISOString() } }));
    }

    /* ── Destroy (cleanup) ────────────────────────────────────────────── */
    destroy() {
        if (this.checkInterval) {
            clearInterval(this.checkInterval);
            this.checkInterval = null;
        }
        if (this._boundKeyHandler) {
            document.removeEventListener('keydown', this._boundKeyHandler);
            this._boundKeyHandler = null;
        }
        if (this.overlay) {
            this.overlay.remove();
            this.overlay = null;
        }
    }
}

/* =============================================================================
   4. KLASA KPIMonitor
   ========================================================================== */

class KPIMonitor {
    constructor() {
        this.thresholds = {
            sales_conversion:   { min: 0.70, alert: 'Sales Conversion < 70%',     pct: true },
            user_engagement:    { min: 0.60, alert: 'User Engagement < 60%',      pct: true },
            system_performance: { min: 0.85, alert: 'System Performance < 85%',   pct: true },
            agent_efficiency:   { min: 0.50, alert: 'Agent Efficiency < 50%',     pct: true },
        };
        this.history = [];          // historia pomiarów
        this.activeAlerts = new Set(); // aktualnie aktywne alerty (dedup)
        this.checkInterval = null;
        this.API_POLL_MS = 30000;   // co 30s
    }

    init() {
        this._buildKPIWidget();
        this.checkKPIs();               // pierwszy check od razu
        this.checkInterval = setInterval(() => this.checkKPIs(), this.API_POLL_MS);
        console.log('[KPIMonitor] Initialized. Checking every', this.API_POLL_MS, 'ms');
    }

    /* ── Budowa widgetu KPI ───────────────────────────────────────────── */
    _buildKPIWidget() {
        if (document.getElementById('kpi-widget')) return;

        const widget = document.createElement('div');
        widget.id = 'kpi-widget';
        widget.innerHTML = `
            <div class="kpi-grid" id="kpi-grid">
                <div class="kpi-card" id="kpi-sales">
                    <div class="kpi-value" id="kpi-sales-val">--%</div>
                    <div class="kpi-label">Sales Conversion</div>
                    <div class="kpi-bar"><div class="kpi-bar-fill" id="kpi-sales-bar" style="width:0%"></div></div>
                </div>
                <div class="kpi-card" id="kpi-engagement">
                    <div class="kpi-value" id="kpi-engagement-val">--%</div>
                    <div class="kpi-label">User Engagement</div>
                    <div class="kpi-bar"><div class="kpi-bar-fill" id="kpi-engagement-bar" style="width:0%"></div></div>
                </div>
                <div class="kpi-card" id="kpi-performance">
                    <div class="kpi-value" id="kpi-performance-val">--%</div>
                    <div class="kpi-label">System Performance</div>
                    <div class="kpi-bar"><div class="kpi-bar-fill" id="kpi-performance-bar" style="width:0%"></div></div>
                </div>
                <div class="kpi-card" id="kpi-efficiency">
                    <div class="kpi-value" id="kpi-efficiency-val">--%</div>
                    <div class="kpi-label">Agent Efficiency</div>
                    <div class="kpi-bar"><div class="kpi-bar-fill" id="kpi-efficiency-bar" style="width:0%"></div></div>
                </div>
                <div class="kpi-card" id="kpi-agents">
                    <div class="kpi-value" id="kpi-agents-val">--</div>
                    <div class="kpi-label">Active Agents</div>
                    <div class="kpi-bar"><div class="kpi-bar-fill" id="kpi-agents-bar" style="width:100%;background:#3b82f6"></div></div>
                </div>
                <div class="kpi-card" id="kpi-decisions">
                    <div class="kpi-value" id="kpi-decisions-val">--</div>
                    <div class="kpi-label">Decisions Today</div>
                    <div class="kpi-bar"><div class="kpi-bar-fill" id="kpi-decisions-bar" style="width:75%;background:#8b5cf6"></div></div>
                </div>
            </div>
        `;
        // Wstawiamy jako pierwszy element body (pod headerem) lub szukamy kontenera
        const container = document.getElementById('dashboard-content') || document.body;
        const header = document.querySelector('.sticky-header');
        if (header && header.nextSibling) {
            container.insertBefore(widget, header.nextSibling);
        } else {
            container.insertBefore(widget, container.firstChild);
        }
    }

    /* ── Glówny check KPI ─────────────────────────────────────────────── */
    async checkKPIs() {
        // Proba pobrania realnych danych z API
        let kpis = null;

        const healthData = await apiCall('/api/v1/system/health');
        const agentsData = await apiCall('/api/v1/agents');

        if (healthData && healthData.metrics) {
            // Mapuj dane z API
            kpis = this._mapAPIToKPIs(healthData, agentsData);
        }

        // Fallback: mock data jesli API nieosiągalne
        if (!kpis) {
            kpis = this._generateMockKPIs();
        }

        // Aktualizacja UI
        this.updateKPIDisplay(kpis);

        // Sprawdzenie progów
        for (const [key, config] of Object.entries(this.thresholds)) {
            const value = kpis[key];
            if (typeof value === 'number' && value < config.min) {
                this.triggerAlert(key, value, config);
            }
        }

        // Historia
        const record = { timestamp: new Date().toISOString(), ...kpis };
        this.history.push(record);
        if (this.history.length > 100) this.history.shift();

        // Emituj event
        window.dispatchEvent(new CustomEvent('kk1:kpi-update', { detail: record }));
    }

    /* ── Mapowanie API → KPI ──────────────────────────────────────────── */
    _mapAPIToKPIs(health, agents) {
        const m = health.metrics || {};
        return {
            sales_conversion:   m.sales_conversion   ?? 0.72,
            user_engagement:    m.user_engagement    ?? 0.65,
            system_performance: m.system_performance ?? 0.91,
            agent_efficiency:   m.agent_efficiency   ?? 0.78,
            active_agents:      agents?.total ?? (agents?.agents?.length ?? 47),
            decisions_today:    m.decisions_today    ?? 156,
            uptime_hours:       m.uptime_hours       ?? 720,
        };
    }

    /* ── Mock KPI ─────────────────────────────────────────────────────── */
    _generateMockKPIs() {
        return {
            sales_conversion:   0.72 + (Math.random() * 0.1 - 0.05),
            user_engagement:    0.65 + (Math.random() * 0.1 - 0.05),
            system_performance: 0.91 + (Math.random() * 0.06 - 0.03),
            agent_efficiency:   0.78 + (Math.random() * 0.1 - 0.05),
            active_agents:      47,
            decisions_today:    156 + Math.floor(Math.random() * 20),
            uptime_hours:       720,
        };
    }

    /* ── Aktualizacja wyswietlacza KPI ────────────────────────────────── */
    updateKPIDisplay(kpis) {
        const map = [
            { key: 'sales_conversion',   elVal: 'kpi-sales-val',       elBar: 'kpi-sales-bar',       pct: true },
            { key: 'user_engagement',    elVal: 'kpi-engagement-val',  elBar: 'kpi-engagement-bar',  pct: true },
            { key: 'system_performance', elVal: 'kpi-performance-val', elBar: 'kpi-performance-bar', pct: true },
            { key: 'agent_efficiency',   elVal: 'kpi-efficiency-val',  elBar: 'kpi-efficiency-bar',  pct: true },
            { key: 'active_agents',      elVal: 'kpi-agents-val',      elBar: 'kpi-agents-bar',      pct: false },
            { key: 'decisions_today',    elVal: 'kpi-decisions-val',   elBar: 'kpi-decisions-bar',   pct: false },
        ];

        for (const item of map) {
            const valEl = document.getElementById(item.elVal);
            const barEl = document.getElementById(item.elBar);
            const cardEl = valEl?.closest('.kpi-card');
            const value = kpis[item.key];

            if (!valEl) continue;

            if (item.pct && typeof value === 'number') {
                const pct = Math.max(0, Math.min(100, value * 100));
                valEl.textContent = pct.toFixed(1) + '%';

                if (barEl) {
                    barEl.style.width = pct + '%';
                    // Kolor w zaleznosci od wartosci
                    const threshold = this.thresholds[item.key];
                    if (threshold && value < threshold.min) {
                        barEl.style.background = '#ef4444';
                        cardEl?.classList.add('alert');
                    } else if (pct >= 90) {
                        barEl.style.background = '#10b981';
                        cardEl?.classList.remove('alert');
                    } else if (pct >= 70) {
                        barEl.style.background = '#3b82f6';
                        cardEl?.classList.remove('alert');
                    } else {
                        barEl.style.background = '#f59e0b';
                        cardEl?.classList.remove('alert');
                    }
                }
            } else {
                valEl.textContent = value ?? '--';
            }
        }
    }

    /* ── Trigger alertu KPI ───────────────────────────────────────────── */
    triggerAlert(key, value, config) {
        const pctStr = (typeof value === 'number') ? (value * 100).toFixed(1) + '%' : value;
        const msg = `${config.alert} (Current: ${pctStr})`;

        // Deduplikacja alertów (co najmniej 60s miedzy tymi samymi)
        const dedupKey = `${key}_${Math.floor(Date.now() / 60000)}`;
        if (this.activeAlerts.has(dedupKey)) return;
        this.activeAlerts.add(dedupKey);
        setTimeout(() => this.activeAlerts.delete(dedupKey), 60000);

        console.warn('[KPI ALERT]', msg);
        showToast(msg, 'warning', 8000);
        speakTextFallback(`Uwaga. ${config.alert}`);

        // Emituj event
        window.dispatchEvent(new CustomEvent('kk1:kpi-alert', {
            detail: { key, value, message: config.alert, threshold: config.min }
        }));
    }

    /* ── Destroy ──────────────────────────────────────────────────────── */
    destroy() {
        if (this.checkInterval) {
            clearInterval(this.checkInterval);
            this.checkInterval = null;
        }
    }
}

/* =============================================================================
   5. KLASA StickyHeader
   ========================================================================== */

class StickyHeader {
    constructor() {
        this.healthScore = 100;
        this.voiceStatus = 'off';       // off | listening | speaking
        this.updateInterval = null;
        this.clockInterval = null;
        this.headerEl = null;
        this.API_POLL_MS = 5000;
    }

    init() {
        // Sprawdz czy header juz istnieje
        this.headerEl = document.getElementById('kk1-sticky-header');
        if (!this.headerEl) {
            this.headerEl = this._createHeader();
            document.body.insertBefore(this.headerEl, document.body.firstChild);
        }

        this.startClock();
        this.update();

        this.updateInterval = setInterval(() => this.update(), this.API_POLL_MS);
        console.log('[StickyHeader] Initialized');
    }

    /* ── Tworzenie HTML headera ───────────────────────────────────────── */
    _createHeader() {
        const header = document.createElement('header');
        header.id = 'kk1-sticky-header';
        header.className = 'sticky-header';
        header.innerHTML = `
            <a href="#" class="header-logo" id="header-logo">
                <span class="logo-dot" id="header-logo-dot"></span>
                KK1 Core <span style="color:#64748b;font-weight:500">v2.0</span>
            </a>

            <div class="header-spacer"></div>

            <!-- Health Gauge -->
            <div class="header-section" id="header-health-section">
                <div class="health-gauge-wrap">
                    <div class="health-gauge" id="header-health-gauge">
                        <svg viewBox="0 0 44 44" width="44" height="44">
                            <circle class="gauge-track" cx="22" cy="22" r="18"/>
                            <circle class="gauge-fill" id="health-gauge-fill" cx="22" cy="22" r="18"
                                stroke-dasharray="113.1" stroke-dashoffset="0" stroke="#10b981"/>
                        </svg>
                        <span class="gauge-label" id="health-gauge-label">100</span>
                    </div>
                    <span class="health-gauge-text">Health</span>
                </div>
            </div>

            <!-- Voice Indicator -->
            <div class="header-section" id="header-voice-section">
                <button class="mic-indicator off" id="header-mic" title="Voice status">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                        <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/>
                        <path d="M19 10v2a7 7 0 0 1-14 0v-2"/>
                        <line x1="12" y1="19" x2="12" y2="23"/>
                        <line x1="8" y1="23" x2="16" y2="23"/>
                    </svg>
                </button>
            </div>

            <!-- Status Badge -->
            <div class="header-section" id="header-status-section">
                <span class="status-badge ok" id="header-status-badge">ONLINE</span>
            </div>

            <!-- Clock -->
            <div class="header-section mobile-hide" id="header-clock-section">
                <span class="header-clock" id="header-clock">--:--:--</span>
            </div>

            <!-- E-STOP placeholder (EmergencySystem wstawi tutaj przycisk) -->
            <div class="header-section" id="header-estop-section"></div>
        `;
        return header;
    }

    /* ── Zegar live ───────────────────────────────────────────────────── */
    startClock() {
        const tick = () => {
            const el = document.getElementById('header-clock');
            if (el) {
                const now = new Date();
                const date = now.toLocaleDateString('pl-PL');
                const time = now.toLocaleTimeString('pl-PL', { hour12: false });
                el.textContent = `${date} ${time}`;
            }
        };
        tick();
        this.clockInterval = setInterval(tick, 1000);
    }

    /* ── Aktualizacja health / status ─────────────────────────────────── */
    async update() {
        const data = await apiCall('/api/v1/system/health');

        if (data && data.metrics) {
            const metrics = data.metrics;
            // Oblicz sredni health score (0-100)
            const perf = metrics.system_performance ?? 1.0;
            const eff  = metrics.agent_effagement  ?? 1.0;
            const score = Math.round(((perf + eff) / 2) * 100);
            this.setHealthScore(score);
        }

        // Sprawdz alerty
        if (data && data.alerts && data.alerts.length > 0) {
            const critical = data.alerts.filter((a) => a.severity === 'critical');
            if (critical.length > 0) {
                this._setStatusBadge('error', `${critical.length} ALERT`);
            } else {
                this._setStatusBadge('warn', 'WARN');
            }
        } else {
            // Sprawdz emergency
            const emergency = window.emergencySystem;
            if (emergency && emergency.isHalted) {
                this._setStatusBadge('halted', 'HALTED');
            } else {
                this._setStatusBadge('ok', 'ONLINE');
            }
        }
    }

    /* ── Health Score (gauge SVG) ─────────────────────────────────────── */
    setHealthScore(score) {
        this.healthScore = Math.max(0, Math.min(100, score));

        const fillEl = document.getElementById('health-gauge-fill');
        const labelEl = document.getElementById('health-gauge-label');
        if (!fillEl || !labelEl) return;

        // Obwod kola: 2 * PI * 18 ≈ 113.1
        const circumference = 113.1;
        const offset = circumference - (this.healthScore / 100) * circumference;

        fillEl.style.strokeDashoffset = offset;
        labelEl.textContent = this.healthScore;

        // Kolor w zaleznosci od score
        let color = '#10b981'; // green
        if (this.healthScore < 50) color = '#ef4444';      // red
        else if (this.healthScore < 80) color = '#f59e0b'; // yellow

        fillEl.style.stroke = color;
        labelEl.style.color = color;
    }

    /* ── Status Badge ─────────────────────────────────────────────────── */
    _setStatusBadge(type, text) {
        const badge = document.getElementById('header-status-badge');
        if (!badge) return;
        badge.className = `status-badge ${type}`;
        badge.textContent = text;
    }

    /* ── Voice Status ─────────────────────────────────────────────────── */
    setVoiceStatus(status) {
        this.voiceStatus = status;
        const mic = document.getElementById('header-mic');
        if (!mic) return;

        mic.classList.remove('off', 'listening', 'speaking');
        mic.classList.add(status);

        // Tooltip
        const labels = { off: 'Voice: off', listening: 'Voice: listening...', speaking: 'Voice: speaking...' };
        mic.title = labels[status] || 'Voice status';
    }

    /* ── Destroy ──────────────────────────────────────────────────────── */
    destroy() {
        if (this.updateInterval) {
            clearInterval(this.updateInterval);
            this.updateInterval = null;
        }
        if (this.clockInterval) {
            clearInterval(this.clockInterval);
            this.clockInterval = null;
        }
    }
}

/* =============================================================================
   6. WEBSOCKET DASHBOARD (real-time updates)
   ========================================================================== */

class DashboardWebSocket {
    constructor() {
        this.ws = null;
        this.reconnectTimer = null;
        this.reconnectDelay = 3000;
        this.maxReconnectDelay = 30000;
        this.isConnected = false;
    }

    connect() {
        const base = window.API_BASE || 'http://localhost:8000';
        const wsUrl = base.replace(/^http/, 'ws') + '/ws/dashboard';

        try {
            this.ws = new WebSocket(wsUrl);

            this.ws.onopen = () => {
                this.isConnected = true;
                this.reconnectDelay = 3000;
                console.log('[WebSocket] Connected to', wsUrl);
                showToast('Real-time connection established', 'success', 3000);
            };

            this.ws.onmessage = (event) => {
                try {
                    const msg = JSON.parse(event.data);
                    this._handleMessage(msg);
                } catch (e) {
                    console.warn('[WebSocket] Invalid message:', event.data);
                }
            };

            this.ws.onclose = () => {
                this.isConnected = false;
                console.log('[WebSocket] Disconnected');
                this._scheduleReconnect();
            };

            this.ws.onerror = (err) => {
                console.error('[WebSocket] Error:', err);
                this.isConnected = false;
            };
        } catch (e) {
            console.warn('[WebSocket] Connection failed:', e.message);
            this._scheduleReconnect();
        }
    }

    _handleMessage(msg) {
        // Rozpoznaj typ wiadomosci
        const type = msg.type || 'unknown';

        switch (type) {
            case 'health_update':
                if (window.stickyHeader && msg.score != null) {
                    window.stickyHeader.setHealthScore(msg.score);
                }
                break;
            case 'kpi_update':
                if (window.kpiMonitor && msg.kpis) {
                    window.kpiMonitor.updateKPIDisplay(msg.kpis);
                }
                break;
            case 'emergency_status':
                if (window.emergencySystem) {
                    if (msg.halted) window.emergencySystem.activateHaltMode();
                    else window.emergencySystem.deactivateHaltMode();
                }
                break;
            case 'alert':
                showToast(msg.message || 'Alert', msg.severity || 'warning', 8000);
                break;
            case 'agent_update':
                // Aktualizacja agenta — mozna rozbudowac
                break;
            default:
                // Nieznany typ — loguj
                // console.log('[WebSocket] Message:', msg);
        }

        // Emituj generyczny event
        window.dispatchEvent(new CustomEvent('kk1:ws-message', { detail: msg }));
    }

    _scheduleReconnect() {
        if (this.reconnectTimer) return;
        this.reconnectTimer = setTimeout(() => {
            this.reconnectTimer = null;
            console.log('[WebSocket] Reconnecting...');
            this.connect();
        }, this.reconnectDelay);
        this.reconnectDelay = Math.min(this.reconnectDelay * 1.5, this.maxReconnectDelay);
    }

    send(data) {
        if (this.ws && this.isConnected) {
            this.ws.send(typeof data === 'string' ? data : JSON.stringify(data));
        }
    }

    disconnect() {
        if (this.reconnectTimer) {
            clearTimeout(this.reconnectTimer);
            this.reconnectTimer = null;
        }
        if (this.ws) {
            this.ws.close();
            this.ws = null;
        }
        this.isConnected = false;
    }
}

/* =============================================================================
   7. INICJALIZACJA
   ========================================================================== */

document.addEventListener('DOMContentLoaded', () => {
    // 1. Wstrzyknij style CSS
    injectEmergencyStyles();

    // 2. Emergency System
    window.emergencySystem = new EmergencySystem();
    window.emergencySystem.init();

    // 3. KPI Monitor
    window.kpiMonitor = new KPIMonitor();
    window.kpiMonitor.init();

    // 4. Sticky Header
    window.stickyHeader = new StickyHeader();
    window.stickyHeader.init();

    // 5. WebSocket (real-time)
    window.dashboardWS = new DashboardWebSocket();
    // Polaczenie opoznione — dajmy czas na inicjalizacje
    setTimeout(() => window.dashboardWS.connect(), 1000);

    // 6. Globalne funkcje (shared)
    window.showToast = showToast;
    window.apiCall   = apiCall;

    // 7. Stub speakText (fallback na speechSynthesis)
    if (typeof window.speakText !== 'function') {
        window.speakText = speakTextFallback;
    }

    // Toast powitalny
    setTimeout(() => {
        showToast('Emergency System online. KPI Monitoring active.', 'info', 5000);
    }, 500);

    console.log('[EmergencyUI] ╔══════════════════════════════════════════╗');
    console.log('[EmergencyUI] ║  Systems initialized:                    ║');
    console.log('[EmergencyUI] ║    EmergencySystem, KPIMonitor,          ║');
    console.log('[EmergencyUI] ║    StickyHeader, WebSocket               ║');
    console.log('[EmergencyUI] ╚══════════════════════════════════════════╝');
    console.log('[EmergencyUI] Shortcuts: Ctrl+Shift+E = STOP | Ctrl+Shift+R = RESUME');
});
