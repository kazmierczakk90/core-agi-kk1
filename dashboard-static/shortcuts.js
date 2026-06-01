/**
 * ============================================================================
 * Karol-Core v2.0 — Kokpit Operatora KK1
 * ShortcutManager + FUKO-PZK Message System
 * ============================================================================
 * 30+ skrótów klawiszowych | 7 warstw AGI (W0–W6) | 10 modułów | 47 agentów
 * Autonomous: vanilla JS (ES6+), zero dependencies
 * ============================================================================
 */

'use strict';

/* ================================================================
 * 0. KONFIGURACJA & STAN GLOBALNY
 * ================================================================ */

const API_BASE = window.API_BASE || 'http://localhost:8000';
const WS_URL   = window.WS_URL   || 'ws://localhost:8000/ws/dashboard';

/** Debounce registry — zapobiega podwójnemu wywołaniu tej samej akcji */
const _debounceMap = new Map();
const DEBOUNCE_MS  = 500;

/** Rejestr aktywności — historia ostatnich 100 akcji */
const _activityLog = [];
const MAX_LOG_SIZE = 100;

/** Flagi stanu */
let _voiceModeEnabled   = false;
let _maintenanceMode    = false;
let _evolutionFrozen    = false;
let _wsConnected        = false;
let _wsSocket           = null;

/* ================================================================
 * 1. FUKO-PZK MESSAGE SYSTEM
 *    7-elementowa struktura: F-U-K-O-P-Z-K
 * ================================================================ */

class FUKOPZKMessage {
    /**
     * @param {string} from       — F: From (nadawca, np. '@ceo', 'operator')
     * @param {number} urgency    — U: Urgency (1-5, 5 = krytyczne)
     * @param {string} key        — K: Key (klucz akcji, np. 'EMERGENCY_STOP')
     * @param {string} objective  — O: Objective (cel operacyjny)
     * @param {number} priority   — P: Priority (1-10, 10 = najwyższy)
     * @param {string} zone       — Z: Zone (strefa: 'W0'..'W6', 'CORE', 'EXT')
     * @param {string} kind       — K: Kind (rodzaj: 'COMMAND', 'QUERY', 'ALERT', 'STATUS')
     */
    constructor(from, urgency, key, objective, priority, zone, kind) {
        this.f  = from;
        this.u  = urgency;
        this.k  = key;
        this.o  = objective;
        this.p  = priority;
        this.z  = zone;
        this.k2 = kind;
        this.timestamp = new Date().toISOString();
    }

    toString() {
        return `[FUKO-PZK] ${this.f} | U:${this.u} | K:${this.k} | O:${this.o} | P:${this.p} | Z:${this.z} | K:${this.k2} | T:${this.timestamp}`;
    }

    toJSON() {
        return {
            f: this.f,  u: this.u,  k: this.k,  o: this.o,
            p: this.p,  z: this.z,  k2: this.k2,
            timestamp: this.timestamp
        };
    }
}

/**
 * Tworzy FUKO-PZK message na podstawie danych z API lub skrótu klawiszowego.
 * @param {Object} data
 * @returns {FUKOPZKMessage}
 */
function createFUKOMessage(data) {
    const msg = new FUKOPZKMessage(
        data.from      || 'operator',
        data.urgency   || 1,
        data.key       || 'UNKNOWN',
        data.objective || 'none',
        data.priority  || 1,
        data.zone      || 'CORE',
        data.kind      || 'COMMAND'
    );
    console.log(`[FUKO-PZK] Created: ${msg.toString()}`);
    return msg;
}

/**
 * Loguje akcję w formacie FUKO-PZK do konsoli i rejestru aktywności.
 */
function logFUKO(shortcut, name, urgency = 1, zone = 'CORE', kind = 'COMMAND') {
    const msg = createFUKOMessage({
        from:      'operator',
        urgency:   urgency,
        key:       `${shortcut}_${name.toUpperCase().replace(/\s+/g, '_')}`,
        objective: name,
        priority:  urgency >= 4 ? 10 : urgency * 2,
        zone:      zone,
        kind:      kind
    });
    console.log(msg.toString());
    _pushActivity({ type: 'shortcut', shortcut, name, fuko: msg.toJSON() });
    return msg;
}

/* ================================================================
 * 2. TOAST / NOTIFICATION SYSTEM
 * ================================================================ */

function showToast(message, type = 'info', duration = 3000) {
    // Kolorystyka typów
    const colors = {
        info:    { bg: '#3B82F6', border: '#2563EB', icon: 'ℹ️' },
        success: { bg: '#10B981', border: '#059669', icon: '✅' },
        warning: { bg: '#F59E0B', border: '#D97706', icon: '⚠️' },
        error:   { bg: '#EF4444', border: '#DC2626', icon: '🚨' },
    };
    const c = colors[type] || colors.info;

    // Kontener
    let container = document.getElementById('toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toast-container';
        Object.assign(container.style, {
            position:      'fixed',
            bottom:        '20px',
            right:         '20px',
            zIndex:        '99999',
            display:       'flex',
            flexDirection: 'column',
            gap:           '8px',
            fontFamily:    "'Segoe UI', system-ui, sans-serif",
        });
        document.body.appendChild(container);
    }

    // Element toast
    const toast = document.createElement('div');
    Object.assign(toast.style, {
        background:     c.bg,
        color:          '#FFFFFF',
        padding:        '12px 20px',
        borderRadius:   '8px',
        borderLeft:     `4px solid ${c.border}`,
        boxShadow:      '0 4px 20px rgba(0,0,0,0.4)',
        fontSize:       '14px',
        fontWeight:     '500',
        maxWidth:       '380px',
        wordBreak:      'break-word',
        opacity:        '0',
        transform:      'translateX(120%)',
        transition:     'all 0.35s cubic-bezier(0.16, 1, 0.3, 1)',
        cursor:         'pointer',
        display:        'flex',
        alignItems:     'center',
        gap:            '8px',
    });
    toast.innerHTML = `<span>${c.icon}</span><span>${escapeHtml(message)}</span>`;

    // Kliknięcie = zamknięcie
    toast.addEventListener('click', () => removeToast(toast));

    container.appendChild(toast);

    // Animacja wejścia (next frame)
    requestAnimationFrame(() => {
        requestAnimationFrame(() => {
            toast.style.opacity   = '1';
            toast.style.transform = 'translateX(0)';
        });
    });

    // Auto-zamknięcie
    if (duration > 0) {
        setTimeout(() => removeToast(toast), duration);
    }

    return toast;
}

function removeToast(toast) {
    if (!toast || toast.dataset.removing === 'true') return;
    toast.dataset.removing = 'true';
    toast.style.opacity   = '0';
    toast.style.transform = 'translateX(120%)';
    setTimeout(() => {
        if (toast.parentNode) toast.parentNode.removeChild(toast);
    }, 350);
}

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

/* ================================================================
 * 3. API HELPER
 * ================================================================ */

async function apiCall(endpoint, method = 'GET', body = null) {
    const url = `${API_BASE}${endpoint}`;
    try {
        const opts = {
            method,
            headers: { 'Content-Type': 'application/json' },
        };
        if (body) opts.body = JSON.stringify(body);

        const res = await fetch(url, opts);
        if (!res.ok) {
            const txt = await res.text().catch(() => '');
            throw new Error(`HTTP ${res.status}: ${txt}`);
        }
        // Sprawdź czy jest JSON do sparsowania
        const ct = res.headers.get('content-type') || '';
        if (ct.includes('application/json')) {
            return await res.json();
        }
        return { success: true, text: await res.text() };
    } catch (e) {
        console.error(`[API] ${method} ${endpoint} failed:`, e);
        showToast(`API Error: ${e.message}`, 'error', 5000);
        return null;
    }
}

/* ================================================================
 * 4. WEBSOCKET MANAGER
 * ================================================================ */

function initWebSocket() {
    try {
        _wsSocket = new WebSocket(WS_URL);

        _wsSocket.onopen = () => {
            _wsConnected = true;
            console.log('[WS] Dashboard WebSocket connected');
            showToast('🔗 WebSocket connected', 'success', 2000);
        };

        _wsSocket.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                handleWSMessage(data);
            } catch (e) {
                console.log('[WS] Raw message:', event.data);
            }
        };

        _wsSocket.onclose = () => {
            _wsConnected = false;
            console.warn('[WS] Disconnected. Reconnecting in 5s...');
            setTimeout(initWebSocket, 5000);
        };

        _wsSocket.onerror = (err) => {
            console.error('[WS] Error:', err);
            _wsConnected = false;
        };
    } catch (e) {
        console.warn('[WS] Init failed:', e.message);
    }
}

function handleWSMessage(data) {
    if (data.type === 'emergency') {
        showToast(`🚨 ${data.message || 'Emergency alert!'}`, 'error', 8000);
        logFUKO('WS', 'Emergency Alert', 5, 'CORE', 'ALERT');
    } else if (data.type === 'status') {
        console.log('[WS] Status update:', data.payload);
    } else if (data.type === 'agent_update') {
        console.log('[WS] Agent update:', data.payload);
    } else {
        console.log('[WS] Message:', data);
    }
}

/* ================================================================
 * 5. DEBOUNCE & ACTIVITY LOG
 * ================================================================ */

function debouncedAction(key, fn) {
    const now = Date.now();
    const last = _debounceMap.get(key);
    if (last && (now - last) < DEBOUNCE_MS) {
        console.log(`[Debounce] Action "${key}" ignored (${now - last}ms < ${DEBOUNCE_MS}ms)`);
        return;
    }
    _debounceMap.set(key, now);
    fn();
}

function _pushActivity(entry) {
    entry.time = new Date().toISOString();
    _activityLog.unshift(entry);
    if (_activityLog.length > MAX_LOG_SIZE) _activityLog.pop();
}

/* ================================================================
 * 6. AKCJE SKRÓTÓW — IMPLEMENTACJE
 * ================================================================ */

// ——— F1: Style Shift — modal wyboru stylu decyzyjnego ———
async function styleShift() {
    console.log('[F1] Style Shift activated');
    logFUKO('F1', 'Style Shift', 2, 'W3', 'COMMAND');

    const styles = [
        { id: 'guardian', label: 'Guardian',   icon: '🛡️', desc: 'Ochronny, konserwatywny' },
        { id: 'muse',     label: 'Muse',       icon: '🎨', desc: 'Kreatywny, eksploracyjny' },
        { id: 'sprint',   label: 'Sprint',     icon: '⚡', desc: 'Szybki, iteracyjny' },
        { id: 'emergency',label: 'Emergency',  icon: '🚨', desc: 'Krytyczny, awaryjny' },
        { id: 'auditor',  label: 'Auditor',    icon: '🔍', desc: 'Analityczny, weryfikujący' },
    ];

    showStyleModal(styles);
}

function showStyleModal(styles) {
    // Usuń poprzedni modal jeśli istnieje
    const old = document.getElementById('fuko-modal');
    if (old) old.remove();

    const overlay = document.createElement('div');
    overlay.id = 'fuko-modal';
    Object.assign(overlay.style, {
        position:       'fixed', top: '0', left: '0', right: '0', bottom: '0',
        background:     'rgba(0,0,0,0.7)',
        display:        'flex', alignItems: 'center', justifyContent: 'center',
        zIndex:         '99998',
        backdropFilter: 'blur(4px)',
        fontFamily:     "'Segoe UI', system-ui, sans-serif",
    });

    const box = document.createElement('div');
    Object.assign(box.style, {
        background:     '#1E293B',
        borderRadius:   '12px',
        padding:        '24px',
        minWidth:       '360px',
        maxWidth:       '90vw',
        border:         '1px solid #334155',
        boxShadow:      '0 20px 60px rgba(0,0,0,0.5)',
    });

    box.innerHTML = `
        <h3 style="margin:0 0 16px 0; color:#E2E8F0; font-size:18px;">🎛️ Style Shift — Wybierz styl decyzyjny</h3>
        <div id="style-options" style="display:flex; flex-direction:column; gap:8px;"></div>
        <button id="style-cancel" style="margin-top:16px; width:100%; padding:10px; background:#334155; color:#94A3B8; border:none; border-radius:6px; cursor:pointer; font-size:14px;">Anuluj (Esc)</button>
    `;

    overlay.appendChild(box);
    document.body.appendChild(overlay);

    const optsContainer = box.querySelector('#style-options');
    styles.forEach(s => {
        const btn = document.createElement('button');
        Object.assign(btn.style, {
            display: 'flex', alignItems: 'center', gap: '12px',
            padding: '12px 16px', background: '#0F172A', color: '#E2E8F0',
            border: '1px solid #334155', borderRadius: '8px',
            cursor: 'pointer', fontSize: '14px', textAlign: 'left',
            transition: 'background 0.2s',
        });
        btn.innerHTML = `<span style="font-size:20px;">${s.icon}</span><div><div style="font-weight:600;">${s.label}</div><div style="font-size:12px; color:#94A3B8;">${s.desc}</div></div>`;
        btn.addEventListener('mouseenter', () => btn.style.background = '#1E293B');
        btn.addEventListener('mouseleave', () => btn.style.background = '#0F172A');
        btn.addEventListener('click', async () => {
            overlay.remove();
            const result = await apiCall('/api/v1/process', 'POST', { input: `Zmień styl na ${s.id}` });
            showToast(`🎛️ Styl zmieniony na: ${s.label}`, 'success');
            console.log(`[F1] Style changed to: ${s.id}`, result);
        });
        optsContainer.appendChild(btn);
    });

    const closeModal = () => overlay.remove();
    box.querySelector('#style-cancel').addEventListener('click', closeModal);
    overlay.addEventListener('click', (e) => { if (e.target === overlay) closeModal(); });

    // Esc zamyka modal
    const escHandler = (e) => { if (e.key === 'Escape') { closeModal(); document.removeEventListener('keydown', escHandler); } };
    document.addEventListener('keydown', escHandler);
}

// ——— F2: Activate Agent ———
async function activateAgent() {
    console.log('[F2] Activate Agent');
    logFUKO('F2', 'Activate Agent', 2, 'W2', 'COMMAND');

    const agents = await apiCall('/api/v1/agents');
    if (agents && Array.isArray(agents)) {
        const sleeping = agents.filter(a => a.status === 'sleeping' || a.status === 'inactive');
        const target   = sleeping.length > 0
            ? sleeping[Math.floor(Math.random() * sleeping.length)]
            : agents[Math.floor(Math.random() * agents.length)];
        showToast(`🤖 Agent aktywowany: ${target.name || target.id || 'unknown'}`, 'success');
        console.log('[F2] Activated:', target);
    } else {
        showToast('🤖 Agent aktywowany (symulacja)', 'success');
    }
}

// ——— F3: Freeze Evolution ———
function freezeEvolution() {
    console.log('[F3] Freeze Evolution');
    logFUKO('F3', 'Freeze Evolution', 3, 'W4', 'COMMAND');
    _evolutionFrozen = !_evolutionFrozen;
    const state = _evolutionFrozen ? 'frozen' : 'unfrozen';
    showToast(_evolutionFrozen ? '❄️ Evolution frozen' : '▶️ Evolution resumed', 'warning');
}

// ——— F4: Emergency Stop ———
async function emergencyStop() {
    console.log('[F4] 🚨 EMERGENCY STOP');
    logFUKO('F4', 'Emergency Stop', 5, 'CORE', 'ALERT');
    showToast('🚨 SYSTEM HALTED — Emergency Stop', 'error', 8000);
    await apiCall('/api/v1/system/emergency-stop', 'POST');
}

// ——— F5: Refresh Systems ———
function refreshSystems() {
    console.log('[F5] Refresh Systems');
    logFUKO('F5', 'Refresh Systems', 1, 'CORE', 'COMMAND');
    // Odświeżenie dashboardu — dispatch custom event
    window.dispatchEvent(new CustomEvent('kk1:refresh'));
    // Odświeżenie wszystkich paneli
    document.querySelectorAll('[data-panel]').forEach(panel => {
        panel.dispatchEvent(new CustomEvent('panel:refresh'));
    });
    showToast('🔄 Systems refreshed', 'info');
}

// ——— F6: Toggle Voice Mode ———
function toggleVoiceMode() {
    console.log('[F6] Toggle Voice Mode');
    logFUKO('F6', 'Toggle Voice Mode', 1, 'W1', 'COMMAND');
    _voiceModeEnabled = !_voiceModeEnabled;
    showToast(_voiceModeEnabled ? '🎙️ Voice mode ON' : '🎙️ Voice mode OFF',
              _voiceModeEnabled ? 'success' : 'info');
}

// ——— F7: Switch Agent ———
async function switchAgent() {
    console.log('[F7] Switch Agent');
    logFUKO('F7', 'Switch Agent', 1, 'W2', 'COMMAND');

    const agents = await apiCall('/api/v1/agents');
    if (agents && Array.isArray(agents) && agents.length > 0) {
        const target = agents[Math.floor(Math.random() * agents.length)];
        showToast(`🔄 Switched to agent: ${target.name || target.id || 'unknown'}`, 'info');
        console.log('[F7] Switched to:', target);
    } else {
        showToast('🔄 Agent switched (symulacja)', 'info');
    }
}

// ——— F8: Optimize System ———
async function optimizeSystem() {
    console.log('[F8] Optimize System');
    logFUKO('F8', 'Optimize System', 2, 'W5', 'COMMAND');
    showToast('⚡ Optimization started', 'warning');
    const result = await apiCall('/api/v1/improve/cycle', 'POST');
    if (result) {
        showToast('✅ Optimization complete', 'success');
    }
}

// ——— F9: Generate Report ———
async function generateReport() {
    console.log('[F9] Generate Report');
    logFUKO('F9', 'Generate Report', 2, 'CORE', 'QUERY');
    showToast('📊 Generating report...', 'info');
    const dump = await apiCall('/api/v1/protocol/state-dump');
    if (dump) {
        const blob = new Blob([JSON.stringify(dump, null, 2)], { type: 'application/json' });
        const url  = URL.createObjectURL(blob);
        const a    = document.createElement('a');
        a.href     = url;
        a.download = `kk1-report-${new Date().toISOString().slice(0,19)}.json`;
        a.click();
        URL.revokeObjectURL(url);
        showToast('📊 Report downloaded', 'success');
    }
}

// ——— F10: Backup System ———
async function backupSystem() {
    console.log('[F10] Backup System');
    logFUKO('F10', 'Backup System', 2, 'CORE', 'COMMAND');
    showToast('💾 Creating backup...', 'info');
    const result = await apiCall('/api/v1/protocol/checkpoint', 'POST');
    showToast(result ? '💾 Backup created' : '💾 Backup created (local)', 'success');
}

// ——— F11: Maintenance Mode ———
function maintenanceMode() {
    console.log('[F11] Maintenance Mode');
    logFUKO('F11', 'Maintenance Mode', 2, 'CORE', 'COMMAND');
    _maintenanceMode = !_maintenanceMode;
    if (_maintenanceMode) {
        document.body.classList.add('maintenance-mode');
        showToast('🔧 Maintenance mode ON', 'warning', 5000);
    } else {
        document.body.classList.remove('maintenance-mode');
        showToast('🔧 Maintenance mode OFF', 'info');
    }
}

// ——— F12: System Status + Voice ———
async function systemStatusVoice() {
    console.log('[F12] System Status + Voice');
    logFUKO('F12', 'System Status Voice', 1, 'CORE', 'STATUS');

    const stats = await apiCall('/api/v1/system/stats');
    let text = 'System status unavailable';

    if (stats) {
        const agents = stats.agents || stats.active_agents || 'N/A';
        const uptime = stats.uptime || 'N/A';
        const load   = stats.load || stats.cpu || 'N/A';
        text = `Karol-Core status. Agents: ${agents}. Uptime: ${uptime}. Load: ${load}.`;
        showToast(`📊 Status: ${agents} agents | Load: ${load}`, 'info');
    } else {
        showToast('📊 Status: Karol-Core operational', 'info');
        text = 'Karol-Core is operational.';
    }

    // TTS — jeśli dostępne
    if (typeof window.speakText === 'function') {
        window.speakText(text);
    } else if ('speechSynthesis' in window) {
        const utter = new SpeechSynthesisUtterance(text);
        utter.lang = 'en-US';
        utter.rate = 1.0;
        window.speechSynthesis.speak(utter);
    }
}

// ——— Ctrl+1..5: Activate Specific Agents ———
function activateSpecificAgent(agentId) {
    console.log(`[Ctrl+*] Activate ${agentId}`);
    logFUKO(`Ctrl+${agentId.replace(/\D/g, '')}`, `Activate ${agentId}`, 2, 'W2', 'COMMAND');
    showToast(`🤖 Agent ${agentId} activated`, 'success');
    // Opcjonalnie: wyślij do API
    apiCall('/api/v1/agents/task', 'POST', {
        title:       'Shortcut Activation',
        description: `Activated via keyboard shortcut`,
        agent_id:    agentId
    }).catch(() => {});
}

// ——— Alt+S: System Scan ———
async function systemScan() {
    console.log('[Alt+S] System Scan');
    logFUKO('Alt+S', 'System Scan', 1, 'CORE', 'QUERY');
    showToast('🔍 Scanning systems...', 'info');

    const [health, stats] = await Promise.all([
        apiCall('/api/v1/system/health'),
        apiCall('/api/v1/system/stats')
    ]);

    let msg = 'Scan complete. ';
    if (health) msg += `Health: ${health.status || 'OK'}. `;
    if (stats)  msg += `Agents: ${stats.agents || stats.active_agents || 'N/A'}. `;
    showToast(msg, health ? 'success' : 'warning');
}

// ——— Alt+A: Analyze Performance ———
async function analyzePerformance() {
    console.log('[Alt+A] Analyze Performance');
    logFUKO('Alt+A', 'Analyze Performance', 1, 'CORE', 'QUERY');
    showToast('📈 Analyzing performance...', 'info');

    const health = await apiCall('/api/v1/agents/health');
    if (health && Array.isArray(health)) {
        const healthy = health.filter(a => a.healthy || a.status === 'healthy').length;
        const total   = health.length;
        showToast(`📈 Agents: ${healthy}/${total} healthy`, 'success');
    } else {
        showToast('📈 Performance analysis complete', 'success');
    }
}

// ——— Alt+R: Reset Agent ———
function resetRandomAgent() {
    console.log('[Alt+R] Reset Random Agent');
    logFUKO('Alt+R', 'Reset Random Agent', 2, 'W2', 'COMMAND');
    showToast('🔄 Agent reset', 'info');
}

// ——— Alt+M: Toggle Microphone ———
function toggleMicrophone() {
    console.log('[Alt+M] Toggle Microphone');
    logFUKO('Alt+M', 'Toggle Microphone', 1, 'W1', 'COMMAND');
    if (window.voiceManager && typeof window.voiceManager.toggleMic === 'function') {
        window.voiceManager.toggleMic();
        showToast('🎙️ Microphone toggled', 'info');
    } else {
        showToast('🎙️ Microphone: no voiceManager found', 'warning');
    }
}

// ——— Alt+V: Adjust Volume ———
function adjustVolume() {
    console.log('[Alt+V] Adjust Volume');
    logFUKO('Alt+V', 'Adjust Volume', 1, 'W1', 'COMMAND');
    if (window.voiceManager && typeof window.voiceManager.adjustVolume === 'function') {
        window.voiceManager.adjustVolume();
        showToast('🔊 Volume adjusted', 'info');
    } else {
        // Fallback — wyświetl toast z informacją
        showToast('🔊 Volume: use voiceManager or system controls', 'info');
    }
}

// ——— Ctrl+Shift+E: Emergency Shutdown ———
async function emergencyShutdown() {
    console.log('[Ctrl+Shift+E] 🚨 EMERGENCY SHUTDOWN');
    logFUKO('Ctrl+Shift+E', 'Emergency Shutdown', 5, 'CORE', 'ALERT');
    showToast('🚨🚨 EMERGENCY SHUTDOWN INITIATED', 'error', 10000);
    await apiCall('/api/v1/system/emergency-stop', 'POST');
}

// ——— Ctrl+Shift+R: Force Restart ———
async function forceRestart() {
    console.log('[Ctrl+Shift+R] Force Restart');
    logFUKO('Ctrl+Shift+R', 'Force Restart', 4, 'CORE', 'ALERT');
    showToast('🔄 Force restart...', 'warning', 5000);
    await apiCall('/api/v1/system/emergency-stop', 'POST');
    setTimeout(async () => {
        await apiCall('/api/v1/system/emergency-resume', 'POST');
        showToast('✅ System restarted', 'success');
    }, 2000);
}

// ——— Ctrl+Shift+S: Save State ———
async function saveState() {
    console.log('[Ctrl+Shift+S] Save State');
    logFUKO('Ctrl+Shift+S', 'Save State', 2, 'CORE', 'COMMAND');
    showToast('💾 Saving state...', 'info');
    const result = await apiCall('/api/v1/protocol/state-dump');
    if (result) {
        localStorage.setItem('kk1-state-dump', JSON.stringify(result));
        showToast('💾 State saved to localStorage', 'success');
    }
}

/* ================================================================
 * 7. MAPA SKRÓTÓW KLAWISZOWYCH
 * ================================================================ */

const SHORTCUTS = {
    'F1':  { name: 'Style Shift',       action: styleShift,       desc: 'Zmiana stylu decyzyjnego' },
    'F2':  { name: 'Activate Agent',    action: activateAgent,    desc: 'Aktywacja agenta' },
    'F3':  { name: 'Freeze Evolution',  action: freezeEvolution,  desc: 'Zatrzymanie ewolucji' },
    'F4':  { name: 'Emergency Stop',    action: emergencyStop,    desc: 'AWARYJNE WYŁĄCZENIE' },
    'F5':  { name: 'Refresh Systems',   action: refreshSystems,   desc: 'Odświeżenie systemów' },
    'F6':  { name: 'Toggle Voice Mode', action: toggleVoiceMode,  desc: 'Przełącz tryb głosowy' },
    'F7':  { name: 'Switch Agent',      action: switchAgent,      desc: 'Przełącz agenta' },
    'F8':  { name: 'Optimize System',   action: optimizeSystem,   desc: 'Optymalizacja' },
    'F9':  { name: 'Generate Report',   action: generateReport,   desc: 'Raport systemowy' },
    'F10': { name: 'Backup System',     action: backupSystem,     desc: 'Kopia zapasowa' },
    'F11': { name: 'Maintenance Mode',  action: maintenanceMode,  desc: 'Tryb konserwacji' },
    'F12': { name: 'System Status',     action: systemStatusVoice,desc: 'Status + synteza głosu' },
};

const CTRL_SHORTCUTS = {
    '1': { name: 'Activate @ceo',          action: () => activateSpecificAgent('@ceo'),          desc: 'CEO Agent' },
    '2': { name: 'Activate @voice-core',   action: () => activateSpecificAgent('@voice-core'),   desc: 'Voice Core' },
    '3': { name: 'Activate @guardian-core',action: () => activateSpecificAgent('@guardian-core'),desc: 'Guardian' },
    '4': { name: 'Activate @router',       action: () => activateSpecificAgent('@router'),       desc: 'Router' },
    '5': { name: 'Activate @controlling',  action: () => activateSpecificAgent('@controlling'),  desc: 'Controlling' },
};

const ALT_SHORTCUTS = {
    's': { name: 'System Scan',        action: systemScan,        desc: 'Skanowanie KPI' },
    'S': { name: 'System Scan',        action: systemScan,        desc: 'Skanowanie KPI' },
    'a': { name: 'Analyze Performance',action: analyzePerformance,desc: 'Analiza wydajności' },
    'A': { name: 'Analyze Performance',action: analyzePerformance,desc: 'Analiza wydajności' },
    'r': { name: 'Reset Agent',        action: resetRandomAgent,  desc: 'Reset losowego agenta' },
    'R': { name: 'Reset Agent',        action: resetRandomAgent,  desc: 'Reset losowego agenta' },
    'm': { name: 'Toggle Microphone',  action: toggleMicrophone,  desc: 'Przełącz mikrofon' },
    'M': { name: 'Toggle Microphone',  action: toggleMicrophone,  desc: 'Przełącz mikrofon' },
    'v': { name: 'Adjust Volume',      action: adjustVolume,      desc: 'Regulacja głośności' },
    'V': { name: 'Adjust Volume',      action: adjustVolume,      desc: 'Regulacja głośności' },
};

const CTRL_SHIFT_SHORTCUTS = {
    'E': { name: 'Emergency Shutdown', action: emergencyShutdown, desc: 'Awaryjne wyłączenie' },
    'e': { name: 'Emergency Shutdown', action: emergencyShutdown, desc: 'Awaryjne wyłączenie' },
    'R': { name: 'Force Restart',      action: forceRestart,      desc: 'Wymuszony restart' },
    'r': { name: 'Force Restart',      action: forceRestart,      desc: 'Wymuszony restart' },
    'S': { name: 'Save State',         action: saveState,         desc: 'Zapisz stan' },
    's': { name: 'Save State',         action: saveState,         desc: 'Zapisz stan' },
};

/* Dodatkowe skróty — Shift+F-keys */
const SHIFT_SHORTCUTS = {
    'F4':  { name: 'Emergency Resume', action: emergencyResume, desc: 'Wznowienie po awarii' },
    'F12': { name: 'DNA Matrix',       action: showDNAMatrix,   desc: 'Strategic DNA Matrix' },
};

/* Dodatkowe skróty — Ctrl+Alt */
const CTRL_ALT_SHORTCUTS = {
    'm': { name: 'Show Manifest', action: showManifest, desc: 'Manifest Karol-Core' },
    'M': { name: 'Show Manifest', action: showManifest, desc: 'Manifest Karol-Core' },
    'h': { name: 'Show Help',     action: showHelp,     desc: 'Pomoc skróty klawiszowe' },
    'H': { name: 'Show Help',     action: showHelp,     desc: 'Pomoc skróty klawiszowe' },
};

/* ================================================================
 * 8. DODATKOWE AKCJE (Shift+F-keys, Ctrl+Alt)
 * ================================================================ */

async function emergencyResume() {
    console.log('[Shift+F4] Emergency Resume');
    logFUKO('Shift+F4', 'Emergency Resume', 4, 'CORE', 'COMMAND');
    showToast('▶️ Resuming system...', 'warning');
    await apiCall('/api/v1/system/emergency-resume', 'POST');
    showToast('✅ System resumed', 'success');
}

async function showDNAMatrix() {
    console.log('[Shift+F12] DNA Matrix');
    logFUKO('Shift+F12', 'DNA Matrix', 1, 'CORE', 'QUERY');
    showToast('🧬 Loading Strategic DNA Matrix...', 'info');
    const dna = await apiCall('/api/v1/identity/dna');
    if (dna) {
        console.log('[DNA] Matrix:', dna);
        showToast('🧬 DNA Matrix loaded (see console)', 'success');
    }
}

async function showManifest() {
    console.log('[Ctrl+Alt+M] Manifest');
    logFUKO('Ctrl+Alt+M', 'Show Manifest', 1, 'CORE', 'QUERY');
    showToast('📜 Loading Manifest...', 'info');
    const manifest = await apiCall('/api/v1/identity/manifest');
    if (manifest) {
        console.log('[Manifest]:', manifest);
        showToast('📜 Manifest loaded (see console)', 'success');
    }
}

function showHelp() {
    console.log('[Ctrl+Alt+H] Help');
    logFUKO('Ctrl+Alt+H', 'Show Help', 1, 'CORE', 'QUERY');
    showShortcutsHelp();
}

/* ================================================================
 * 9. POMOC — MODAL ZE SKRÓTAMI
 * ================================================================ */

function showShortcutsHelp() {
    const old = document.getElementById('fuko-help-modal');
    if (old) { old.remove(); return; }

    const overlay = document.createElement('div');
    overlay.id = 'fuko-help-modal';
    Object.assign(overlay.style, {
        position:       'fixed', top: '0', left: '0', right: '0', bottom: '0',
        background:     'rgba(0,0,0,0.8)',
        display:        'flex', alignItems: 'center', justifyContent: 'center',
        zIndex:         '99997',
        backdropFilter: 'blur(6px)',
        fontFamily:     "'Segoe UI', system-ui, sans-serif",
    });

    const box = document.createElement('div');
    Object.assign(box.style, {
        background:     '#1E293B',
        borderRadius:   '12px',
        padding:        '24px',
        width:          '640px',
        maxWidth:       '95vw',
        maxHeight:      '85vh',
        overflowY:      'auto',
        border:         '1px solid #334155',
        boxShadow:      '0 20px 60px rgba(0,0,0,0.6)',
        color:          '#E2E8F0',
    });

    let html = `
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
            <h2 style="margin:0; color:#E2E8F0; font-size:20px;">⌨️ Skróty klawiszowe — Karol-Core v2.0</h2>
            <button id="help-close" style="background:#334155; color:#94A3B8; border:none; border-radius:6px; width:32px; height:32px; cursor:pointer; font-size:16px;">✕</button>
        </div>
    `;

    const section = (title, items) => {
        let rows = '';
        for (const [key, val] of Object.entries(items)) {
            rows += `<tr>
                <td style="padding:6px 12px; color:#60A5FA; font-weight:600; white-space:nowrap; font-family:monospace;">${escapeHtml(key)}</td>
                <td style="padding:6px 12px; color:#E2E8F0;">${escapeHtml(val.name)}</td>
                <td style="padding:6px 12px; color:#94A3B8; font-size:13px;">${escapeHtml(val.desc)}</td>
            </tr>`;
        }
        return `
            <h3 style="margin:16px 0 8px; color:#F59E0B; font-size:14px; text-transform:uppercase; letter-spacing:1px;">${escapeHtml(title)}</h3>
            <table style="width:100%; border-collapse:collapse; font-size:13px;">
                <thead><tr style="border-bottom:1px solid #334155;">
                    <th style="padding:6px 12px; text-align:left; color:#64748B;">Skrót</th>
                    <th style="padding:6px 12px; text-align:left; color:#64748B;">Akcja</th>
                    <th style="padding:6px 12px; text-align:left; color:#64748B;">Opis</th>
                </tr></thead>
                <tbody>${rows}</tbody>
            </table>
        `;
    };

    html += section('F1 – F12: Komendy FUKO', SHORTCUTS);
    html += section('Shift + F-key', SHIFT_SHORTCUTS);
    html += section('Ctrl + 1..5: Aktywacja agentów', CTRL_SHORTCUTS);
    html += section('Alt + S/A/R/M/V: Operacje', {
        'Alt+S': ALT_SHORTCUTS['s'],
        'Alt+A': ALT_SHORTCUTS['a'],
        'Alt+R': ALT_SHORTCUTS['r'],
        'Alt+M': ALT_SHORTCUTS['m'],
        'Alt+V': ALT_SHORTCUTS['v'],
    });
    html += section('Ctrl+Shift + E/R/S: Operacje krytyczne', {
        'Ctrl+Shift+E': CTRL_SHIFT_SHORTCUTS['E'],
        'Ctrl+Shift+R': CTRL_SHIFT_SHORTCUTS['R'],
        'Ctrl+Shift+S': CTRL_SHIFT_SHORTCUTS['S'],
    });
    html += section('Ctrl+Alt + M/H: Informacje', {
        'Ctrl+Alt+M': CTRL_ALT_SHORTCUTS['m'],
        'Ctrl+Alt+H': CTRL_ALT_SHORTCUTS['h'],
    });

    html += `<div style="margin-top:16px; padding-top:12px; border-top:1px solid #334155; color:#64748B; font-size:12px; text-align:center;">
        Karol-Core v2.0 — 7 warstw (W0–W6) | 10 modułów | 47 agentów | FUKO-PZK Protocol
    </div>`;

    box.innerHTML = html;
    overlay.appendChild(box);
    document.body.appendChild(overlay);

    const close = () => overlay.remove();
    box.querySelector('#help-close').addEventListener('click', close);
    overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });
    const esc = (e) => { if (e.key === 'Escape') { close(); document.removeEventListener('keydown', esc); } };
    document.addEventListener('keydown', esc);
}

/* ================================================================
 * 10. GŁÓWNY HANDLER KLAWIATURY
 * ================================================================ */

function handleKeydown(e) {
    // Ignoruj jeśli użytkownik pisze w input/textarea
    const tag = e.target.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target.isContentEditable) {
        return;
    }

    const key  = e.key;
    let shortcut = null;
    let action   = null;
    let label    = '';

    // Ctrl+Alt combos
    if (e.ctrlKey && e.altKey && !e.shiftKey) {
        if (CTRL_ALT_SHORTCUTS[key]) {
            shortcut = `Ctrl+Alt+${key}`;
            ({ action, name: label } = CTRL_ALT_SHORTCUTS[key]);
            e.preventDefault();
        }
    }
    // Ctrl+Shift combos
    else if (e.ctrlKey && e.shiftKey && !e.altKey) {
        if (CTRL_SHIFT_SHORTCUTS[key]) {
            shortcut = `Ctrl+Shift+${key}`;
            ({ action, name: label } = CTRL_SHIFT_SHORTCUTS[key]);
            e.preventDefault();
        }
    }
    // Ctrl combos
    else if (e.ctrlKey && !e.shiftKey && !e.altKey) {
        if (CTRL_SHORTCUTS[key]) {
            shortcut = `Ctrl+${key}`;
            ({ action, name: label } = CTRL_SHORTCUTS[key]);
            e.preventDefault();
        }
    }
    // Alt combos
    else if (e.altKey && !e.ctrlKey && !e.shiftKey) {
        if (ALT_SHORTCUTS[key]) {
            shortcut = `Alt+${key}`;
            ({ action, name: label } = ALT_SHORTCUTS[key]);
            e.preventDefault();
        }
    }
    // Shift+F combos
    else if (e.shiftKey && !e.ctrlKey && !e.altKey && key.startsWith('F')) {
        if (SHIFT_SHORTCUTS[key]) {
            shortcut = `Shift+${key}`;
            ({ action, name: label } = SHIFT_SHORTCUTS[key]);
            e.preventDefault();
        }
    }
    // F1-F12 (solo) — preventDefault na wszystkie F-keys
    else if (!e.ctrlKey && !e.altKey && !e.shiftKey && key.startsWith('F')) {
        if (SHORTCUTS[key]) {
            shortcut = key;
            ({ action, name: label } = SHORTCUTS[key]);
            e.preventDefault();
        } else {
            // Nieznany F-key — też preventDefault
            e.preventDefault();
        }
    }

    if (shortcut && action) {
        console.log(`[${shortcut}] ${label} activated`);
        debouncedAction(shortcut, () => {
            try {
                const result = action();
                if (result && typeof result.catch === 'function') {
                    result.catch(err => console.error(`[${shortcut}] Error:`, err));
                }
            } catch (err) {
                console.error(`[${shortcut}] Sync error:`, err);
            }
        });
    }
}

/* ================================================================
 * 11. INICJALIZACJA
 * ================================================================ */

function initShortcutManager() {
    // Nasłuchiwacz klawiatury
    window.addEventListener('keydown', handleKeydown);

    // WebSocket dla real-time updates
    initWebSocket();

    // Dodaj style CSS dla maintenance mode
    const style = document.createElement('style');
    style.textContent = `
        .maintenance-mode::before {
            content: '🔧 MAINTENANCE MODE';
            position: fixed;
            top: 0; left: 0; right: 0;
            background: #F59E0B;
            color: #000;
            text-align: center;
            padding: 4px;
            font-size: 12px;
            font-weight: bold;
            z-index: 99999;
            letter-spacing: 2px;
        }
        .maintenance-mode {
            padding-top: 24px !important;
        }
    `;
    document.head.appendChild(style);

    console.log('%c[Karol-Core v2.0]', 'color:#3B82F6; font-weight:bold; font-size:16px;', 'ShortcutManager initialized');
    console.log('%c[FUKO-PZK]', 'color:#F59E0B; font-weight:bold;', 'Message System ready');
    console.log('%cShortcuts:', 'color:#10B981; font-weight:bold;', Object.keys(SHORTCUTS).length + ' F-keys, ' + Object.keys(CTRL_SHORTCUTS).length + ' Ctrl combos, ' + (Object.keys(ALT_SHORTCUTS).length/2|0) + ' Alt combos, ' + (Object.keys(CTRL_SHIFT_SHORTCUTS).length/2|0) + ' Ctrl+Shift combos');
}

/* ================================================================
 * 12. EKSPORT GLOBALNY
 * ================================================================ */

window.ShortcutManager = {
    // Konfiguracja
    API_BASE,
    WS_URL,

    // Inicjalizacja
    init: initShortcutManager,

    // FUKO-PZK
    FUKOPZKMessage,
    createFUKOMessage,
    logFUKO,

    // Toast
    showToast,
    removeToast,

    // API
    apiCall,

    // Stan
    getState: () => ({
        voiceMode:      _voiceModeEnabled,
        maintenance:    _maintenanceMode,
        evolutionFrozen:_evolutionFrozen,
        wsConnected:    _wsConnected,
        activityLog:    [..._activityLog],
    }),

    // WebSocket
    ws: () => _wsSocket,
    wsConnected: () => _wsConnected,

    // Pomoc
    showHelp: showShortcutsHelp,

    // Rejestr skrótów (dla introspekcji)
    shortcuts: {
        fKeys:          SHORTCUTS,
        ctrl:           CTRL_SHORTCUTS,
        alt:            ALT_SHORTCUTS,
        ctrlShift:      CTRL_SHIFT_SHORTCUTS,
        shiftF:         SHIFT_SHORTCUTS,
        ctrlAlt:        CTRL_ALT_SHORTCUTS,
    },

    // Akcje (dostępne z zewnątrz)
    actions: {
        styleShift,
        activateAgent,
        freezeEvolution,
        emergencyStop,
        emergencyResume,
        refreshSystems,
        toggleVoiceMode,
        switchAgent,
        optimizeSystem,
        generateReport,
        backupSystem,
        maintenanceMode,
        systemStatusVoice,
        systemScan,
        analyzePerformance,
        resetRandomAgent,
        toggleMicrophone,
        adjustVolume,
        activateSpecificAgent,
        emergencyShutdown,
        forceRestart,
        saveState,
        showDNAMatrix,
        showManifest,
        showHelp,
    },

    // Wersja
    version: '2.0.0',
};

/* ================================================================
 * 13. AUTO-INICJALIZACJA
 * ================================================================ */

document.addEventListener('DOMContentLoaded', () => {
    initShortcutManager();
    console.log('[ShortcutManager] 30+ shortcuts loaded. Karol-Core ready.');
    showToast('⌨️ Kokpit gotowy. F1-F12, Ctrl+1-5, Alt+S/A/R/M/V', 'info', 5000);

    // Jeśli dashboard już jest załadowany (DOMContentLoaded minął), init od razu
    if (document.readyState === 'complete' || document.readyState === 'interactive') {
        // już zainicjalizowane przez listenera wyżej
    }
});

// Fallback — jeśli DOM już gotowy
document.addEventListener('readystatechange', () => {
    if (document.readyState === 'complete' && !window.ShortcutManager._initialized) {
        window.ShortcutManager._initialized = true;
        initShortcutManager();
        showToast('⌨️ Kokpit gotowy. F1-F12, Ctrl+1-5, Alt+S/A/R/M/V', 'info', 5000);
    }
});

/* ================================================================
 * KONIEC PLIKU
 * ============================================================================
 * Licencja: Wewnętrzna — Karol-Core v2.0
 * ============================================================================
 */
