/**
 * =============================================================================
 * VoiceManager — System Głosowy STT + TTS
 * Kokpit Operatora KK1 Core v2.0 (Karol-Core AGI)
 * =============================================================================
 * Czysty vanilla JS (ES6+). Bez frameworków.
 * Obsługuje SpeechRecognition (STT) i SpeechSynthesis (TTS).
 * Języki: PL + EN. Komendy głosowe z dopasowaniem fuzzy.
 *
 * Eksponowane globalnie:
 *   window.voiceManager — instancja VoiceManager
 *   window.speakText    — skrót do voiceManager.speak()
 *   window.startVoice   — skrót do voiceManager.startListening()
 *   window.stopVoice    — skrót do voiceManager.stopListening()
 * =============================================================================
 */

(function () {
    'use strict';

    /* ────────────────────────────── Konfiguracja ───────────────────────────── */

    const BASE = (typeof window !== 'undefined' && window.API_BASE) || 'http://localhost:8000';
    const LANG_DEFAULT = 'pl-PL';
    const LOG_PREFIX = '[VoiceManager]';

    /* ────────────────────────────── API Helper ─────────────────────────────── */

    /**
     * Wykonuje żądanie HTTP do API backendu KK1 Core.
     * @param {string} path  — ścieżka endpointu (np. '/api/v1/system/stats')
     * @param {string} method — HTTP method: 'GET' | 'POST' | 'PUT' | 'DELETE'
     * @param {object} body  — opcjonalne body dla POST/PUT
     * @returns {Promise<object|null>} — sparsowana odpowiedź JSON lub null
     */
    async function apiCall(path, method = 'GET', body = null) {
        const url = `${BASE}${path}`;
        const opts = {
            method,
            headers: {
                'Content-Type': 'application/json',
                'Accept': 'application/json',
            },
        };
        if (body && (method === 'POST' || method === 'PUT')) {
            opts.body = JSON.stringify(body);
        }
        try {
            const response = await fetch(url, opts);
            if (!response.ok) {
                console.warn(`${LOG_PREFIX} API error: ${response.status} ${response.statusText} — ${url}`);
                return null;
            }
            const data = await response.json().catch(() => null);
            return data;
        } catch (err) {
            console.error(`${LOG_PREFIX} API call failed: ${url}`, err.message);
            return null;
        }
    }

    /* ───────────────────── Sprawdzenie wsparcia Web Speech ─────────────────── */

    /**
     * Sprawdza czy przeglądarka wspiera Web Speech API (STT + TTS).
     * @returns {{stt: boolean, tts: boolean}}
     */
    function checkSpeechSupport() {
        const hasSTT = 'SpeechRecognition' in window || 'webkitSpeechRecognition' in window;
        const hasTTS = 'speechSynthesis' in window;
        if (!hasSTT) console.warn(`${LOG_PREFIX} STT (SpeechRecognition) not supported in this browser`);
        if (!hasTTS) console.warn(`${LOG_PREFIX} TTS (speechSynthesis) not supported in this browser`);
        return { stt: hasSTT, tts: hasTTS };
    }

    /* ───────────────────── Komendy głosowe (PL + EN) ───────────────────────── */

    const VOICE_COMMANDS = [
        {
            triggers: ['status systemu', 'system status', 'jaki status', 'co słychać'],
            action: async () => {
                try {
                    const stats = await apiCall('/api/v1/system/stats');
                    const msg = `System Karol Core. Wersja ${stats?.kk1_version || '2.0'}. Sesje: ${stats?.session_count || 0}. Agenci: ${stats?.orchestrator?.total_agents || 47}.`;
                    window.voiceManager.speak(msg);
                } catch (err) {
                    console.error(`${LOG_PREFIX} Status command failed:`, err);
                    window.voiceManager.speak('Nie udało się pobrać statusu systemu.');
                }
            },
            description: 'Odczytuje status systemu'
        },
        {
            triggers: ['stop awaryjny', 'emergency stop', 'zatrzymaj system', 'halt'],
            action: async () => {
                try {
                    await apiCall('/api/v1/system/emergency-stop', 'POST');
                    window.voiceManager.speak('Emergency stop activated. System halted.');
                    if (window.showToast) showToast('🚨 Emergency Stop via voice!', 'error');
                } catch (err) {
                    console.error(`${LOG_PREFIX} Emergency stop failed:`, err);
                    window.voiceManager.speak('Emergency stop command failed.');
                }
            },
            description: 'Emergency stop'
        },
        {
            triggers: ['aktywuj agenta', 'activate agent', 'włącz agenta'],
            action: () => {
                window.voiceManager.speak('Agent activated. Ready for commands.');
            },
            description: 'Aktywacja agenta'
        },
        {
            triggers: ['zmień styl', 'style shift', 'nowy styl'],
            action: () => {
                window.voiceManager.speak('Style shift initiated. Select new mode.');
            },
            description: 'Zmiana stylu decyzyjnego'
        },
        {
            triggers: ['optymalizuj', 'optimize', 'optymalizacja'],
            action: async () => {
                try {
                    await apiCall('/api/v1/improve/cycle', 'POST');
                    window.voiceManager.speak('System optimization initiated.');
                } catch (err) {
                    console.error(`${LOG_PREFIX} Optimize command failed:`, err);
                    window.voiceManager.speak('Optimization command failed.');
                }
            },
            description: 'Optymalizacja systemu'
        },
        {
            triggers: ['skanuj', 'scan', 'system scan'],
            action: async () => {
                try {
                    const health = await apiCall('/api/v1/system/health');
                    window.voiceManager.speak(`System scan complete. Status: ${health?.status || 'unknown'}.`);
                } catch (err) {
                    console.error(`${LOG_PREFIX} Scan command failed:`, err);
                    window.voiceManager.speak('System scan failed.');
                }
            },
            description: 'Skanowanie systemu'
        },
        {
            triggers: ['raport', 'report', 'generuj raport'],
            action: async () => {
                try {
                    const dump = await apiCall('/api/v1/protocol/state-dump');
                    const msg = `Raport: ${dump?.open_loops_count || 0} otwartych pętli. ${dump?.modules?.length || 10} modułów aktywnych.`;
                    window.voiceManager.speak(msg);
                } catch (err) {
                    console.error(`${LOG_PREFIX} Report command failed:`, err);
                    window.voiceManager.speak('Report generation failed.');
                }
            },
            description: 'Generowanie raportu'
        },
        {
            triggers: ['wycisz', 'mute', 'ciszej'],
            action: () => {
                window.voiceManager.stopSpeaking();
                if (window.showToast) showToast('🔇 TTS muted', 'info');
            },
            description: 'Wyciszenie syntezy głosu'
        },
        {
            triggers: ['help', 'pomoc', 'jakie komendy', 'komendy'],
            action: () => {
                const allTriggers = VOICE_COMMANDS.map(c => `"${c.triggers[0]}"`).join(', ');
                window.voiceManager.speak('Dostępne komendy: ' + allTriggers);
            },
            description: 'Lista dostępnych komend'
        },
        {
            triggers: ['lista agentów', 'agents list', 'pokaż agentów', 'show agents'],
            action: async () => {
                try {
                    const agents = await apiCall('/api/v1/agents');
                    const count = Array.isArray(agents) ? agents.length : (agents?.count || 47);
                    window.voiceManager.speak(`Aktualnie ${count} agentów w systemie.`);
                } catch (err) {
                    console.error(`${LOG_PREFIX} Agents list failed:`, err);
                    window.voiceManager.speak('Nie udało się pobrać listy agentów.');
                }
            },
            description: 'Lista agentów'
        },
    ];

    /* ────────────────────────────── processCommand ─────────────────────────── */

    /**
     * Przetwarza rozpoznany tekst — dopasowuje do komend lub wysyła do pipeline'u.
     * @param {string} transcript — rozpoznany tekst z STT
     */
    function processCommand(transcript) {
        const text = transcript.toLowerCase().trim();
        if (!text) return;

        console.log(`${LOG_PREFIX} Processing: "${text}"`);

        for (const cmd of VOICE_COMMANDS) {
            for (const trigger of cmd.triggers) {
                if (text.includes(trigger.toLowerCase())) {
                    console.log(`${LOG_PREFIX} Command matched: "${text}" → ${cmd.description}`);
                    try {
                        cmd.action();
                    } catch (err) {
                        console.error(`${LOG_PREFIX} Command action failed:`, err);
                    }
                    if (window.showToast) showToast(`🎤 ${cmd.description}`, 'success');
                    return;
                }
            }
        }

        // Brak dopasowania — wyślij jako input do systemu
        console.log(`${LOG_PREFIX} Unknown command: "${text}". Sending to pipeline.`);
        apiCall('/api/v1/ingest/text', 'POST', { text: transcript, source: 'voice' })
            .then(() => {
                const short = transcript.substring(0, 50);
                window.voiceManager.speak('Przetwarzam: ' + short);
            })
            .catch(err => {
                console.error(`${LOG_PREFIX} Pipeline send failed:`, err);
                window.voiceManager.speak('Nie udało się wysłać komendy do systemu.');
            });
    }

    /* ─────────────────────── Visual Indicator — Mikrofon ───────────────────── */

    /**
     * Aktualizuje wizualny indicator stanu mikrofonu.
     * Tworzy element #mic-indicator jeśli nie istnieje.
     * @param {boolean} listening — czy mikrofon jest aktywny
     */
    function updateMicIndicator(listening) {
        let indicator = document.getElementById('mic-indicator');

        if (!indicator) {
            indicator = document.createElement('div');
            indicator.id = 'mic-indicator';
            indicator.style.cssText = `
                position: fixed;
                bottom: 20px;
                left: 20px;
                z-index: 9999;
                display: flex;
                align-items: center;
                gap: 8px;
                padding: 8px 14px;
                border-radius: 24px;
                background: rgba(15, 23, 42, 0.85);
                backdrop-filter: blur(8px);
                border: 1px solid rgba(255,255,255,0.08);
                font-family: 'JetBrains Mono', 'SF Mono', monospace;
                font-size: 12px;
                color: #94a3b8;
                transition: all 0.3s ease;
                user-select: none;
                pointer-events: none;
            `;
            const dot = document.createElement('span');
            dot.id = 'mic-dot';
            dot.style.cssText = `
                width: 10px;
                height: 10px;
                border-radius: 50%;
                background: #64748b;
                transition: all 0.3s ease;
                box-shadow: 0 0 0 0 rgba(34, 197, 94, 0);
            `;
            const label = document.createElement('span');
            label.id = 'mic-label';
            label.textContent = 'Voice Off';
            indicator.appendChild(dot);
            indicator.appendChild(label);
            document.body.appendChild(indicator);
        }

        const dot = indicator.querySelector('#mic-dot');
        const label = indicator.querySelector('#mic-label');

        if (listening) {
            dot.style.background = '#22c55e';
            dot.style.boxShadow = '0 0 0 0 rgba(34, 197, 94, 0.7)';
            label.textContent = 'Listening...';
            label.style.color = '#22c55e';
            // Animacja pulsowania
            startPulseAnimation(dot);
        } else {
            stopPulseAnimation(dot);
            dot.style.background = '#64748b';
            dot.style.boxShadow = '0 0 0 0 rgba(34, 197, 94, 0)';
            label.textContent = 'Voice Off';
            label.style.color = '#94a3b8';
        }
    }

    let _pulseInterval = null;

    /** Uruchamia animację pulsującej kropki. */
    function startPulseAnimation(dot) {
        stopPulseAnimation(dot);
        let scale = 1;
        let growing = true;
        _pulseInterval = setInterval(() => {
            if (growing) {
                scale += 0.05;
                if (scale >= 1.4) growing = false;
            } else {
                scale -= 0.05;
                if (scale <= 1.0) growing = true;
            }
            dot.style.transform = `scale(${scale})`;
            const opacity = 0.4 + (scale - 1) * 1.0;
            dot.style.boxShadow = `0 0 ${8 * scale}px ${4 * scale}px rgba(34, 197, 94, ${opacity})`;
        }, 60);
    }

    /** Zatrzymuje animację pulsującej kropki. */
    function stopPulseAnimation(dot) {
        if (_pulseInterval) {
            clearInterval(_pulseInterval);
            _pulseInterval = null;
        }
        if (dot) {
            dot.style.transform = 'scale(1)';
        }
    }

    /**
     * Wyświetla tymczasowy tekst (interim results) w UI.
     * Tworzy element #voice-interim jeśli nie istnieje.
     * @param {string} text — tekst interim do wyświetlenia
     */
    function showInterimText(text) {
        let el = document.getElementById('voice-interim');
        if (!el) {
            el = document.createElement('div');
            el.id = 'voice-interim';
            el.style.cssText = `
                position: fixed;
                bottom: 58px;
                left: 20px;
                z-index: 9998;
                padding: 6px 14px;
                border-radius: 12px;
                background: rgba(15, 23, 42, 0.75);
                backdrop-filter: blur(6px);
                border: 1px solid rgba(255,255,255,0.06);
                font-family: 'JetBrains Mono', 'SF Mono', monospace;
                font-size: 13px;
                color: #22c55e;
                max-width: 320px;
                opacity: 0;
                transition: opacity 0.2s ease;
                pointer-events: none;
                word-break: break-word;
            `;
            document.body.appendChild(el);
        }
        el.textContent = text;
        el.style.opacity = text ? '1' : '0';
    }

    /** Ukrywa element interim tekstu. */
    function hideInterimText() {
        const el = document.getElementById('voice-interim');
        if (el) el.style.opacity = '0';
    }

    /* ────────────────────────────── VoiceManager ───────────────────────────── */

    class VoiceManager {
        constructor() {
            this.recognition = null;
            this.synthesis = window.speechSynthesis || null;
            this.isListening = false;
            this.isSpeaking = false;
            this.volume = 1.0;
            this.language = LANG_DEFAULT;
            this.commands = {};
            this.voices = [];
            this.preferredVoice = null;
            this.interimBuffer = '';
            this.autoRestart = true;
        }

        /**
         * Inicjalizuje Web Speech API — STT i TTS.
         * Ustawia eventy dla SpeechRecognition oraz ładuje dostępne głosy TTS.
         */
        init() {
            const support = checkSpeechSupport();

            // ── STT: SpeechRecognition ──
            if (support.stt) {
                const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
                this.recognition = new SpeechRecognition();
                this.recognition.continuous = true;
                this.recognition.interimResults = true;
                this.recognition.lang = this.language;
                this.recognition.maxAlternatives = 1;

                this.recognition.onstart = () => {
                    this.isListening = true;
                    console.log(`${LOG_PREFIX} Listening started (lang: ${this.language})`);
                    updateMicIndicator(true);
                };

                this.recognition.onresult = (event) => {
                    this.handleResult(event);
                };

                this.recognition.onerror = (event) => {
                    this.handleError(event);
                };

                this.recognition.onend = () => {
                    this.isListening = false;
                    console.log(`${LOG_PREFIX} Listening ended`);
                    updateMicIndicator(false);
                    hideInterimText();

                    // Auto-restart jeśli było zamierzone słuchanie
                    if (this.autoRestart) {
                        console.log(`${LOG_PREFIX} Auto-restarting listener...`);
                        try {
                            this.recognition.start();
                        } catch (e) {
                            console.warn(`${LOG_PREFIX} Auto-restart failed:`, e.message);
                        }
                    }
                };
            }

            // ── TTS: SpeechSynthesis — ładuj głosy ──
            if (support.tts) {
                this.loadVoices();
                // Głosy mogą być ładowane asynchronicznie
                if (this.synthesis.onvoiceschanged !== undefined) {
                    this.synthesis.onvoiceschanged = () => this.loadVoices();
                }
            }

            // ── Globalne skróty klawiaturowe ──
            this._setupKeyboardShortcuts();

            console.log(`${LOG_PREFIX} Initialized. STT: ${support.stt}, TTS: ${support.tts}`);
        }

        /**
         * Ładuje dostępne głosy TTS i wybiera najlepszy polski (lub domyślny).
         */
        loadVoices() {
            if (!this.synthesis) return;
            this.voices = this.synthesis.getVoices() || [];

            // Priorytet: polski głos > domyślny > pierwszy dostępny
            const plVoice = this.voices.find(v => v.lang && v.lang.startsWith('pl'));
            const defaultVoice = this.voices.find(v => v.default);
            this.preferredVoice = plVoice || defaultVoice || this.voices[0] || null;

            if (this.preferredVoice) {
                console.log(`${LOG_PREFIX} TTS voice selected: "${this.preferredVoice.name}" (${this.preferredVoice.lang})`);
            } else {
                console.warn(`${LOG_PREFIX} No TTS voices available`);
            }
        }

        /**
         * Konfiguruje globalne skróty klawiaturowe.
         * F6 — toggle nasłuchiwania
         * Alt+M — toggle nasłuchiwania (alternatywa)
         */
        _setupKeyboardShortcuts() {
            this._keyHandler = (e) => {
                // F6
                if (e.key === 'F6') {
                    e.preventDefault();
                    this.toggleListening();
                }
                // Alt+M
                if (e.altKey && (e.key === 'm' || e.key === 'M')) {
                    e.preventDefault();
                    this.toggleListening();
                }
                // Escape — stop speaking
                if (e.key === 'Escape') {
                    this.stopSpeaking();
                    hideInterimText();
                }
            };
            document.addEventListener('keydown', this._keyHandler);
        }

        /**
         * Usuwa skróty klawiaturowe (cleanup).
         */
        destroy() {
            this.autoRestart = false;
            if (this.recognition) {
                try { this.recognition.stop(); } catch (_) { /* ignore */ }
            }
            this.stopSpeaking();
            if (this._keyHandler) {
                document.removeEventListener('keydown', this._keyHandler);
            }
            if (_pulseInterval) clearInterval(_pulseInterval);
            console.log(`${LOG_PREFIX} Destroyed`);
        }

        /* ── STT — Nasłuchiwanie ── */

        /** Rozpoczyna nasłuchiwanie mowy. */
        startListening() {
            if (!this.recognition) {
                console.warn(`${LOG_PREFIX} SpeechRecognition not available`);
                if (window.showToast) showToast('🎤 Mikrofon niedostępny', 'warning');
                return;
            }
            if (this.isListening) {
                console.log(`${LOG_PREFIX} Already listening`);
                return;
            }
            this.autoRestart = true;
            try {
                this.recognition.lang = this.language;
                this.recognition.start();
            } catch (err) {
                console.error(`${LOG_PREFIX} startListening() failed:`, err.message);
                this.isListening = false;
                updateMicIndicator(false);
            }
        }

        /** Zatrzymuje nasłuchiwanie mowy. */
        stopListening() {
            this.autoRestart = false;
            if (!this.recognition) return;
            try {
                this.recognition.stop();
            } catch (err) {
                console.warn(`${LOG_PREFIX} stopListening() error:`, err.message);
            }
            this.isListening = false;
            updateMicIndicator(false);
            hideInterimText();
        }

        /** Przełącza stan nasłuchiwania (ON/OFF). */
        toggleListening() {
            if (this.isListening) {
                this.stopListening();
                this.speak('Nasłuchiwanie wyłączone.');
            } else {
                this.startListening();
                this.speak('Nasłuchiwanie aktywne. Mów teraz.');
            }
        }

        /**
         * Przetwarza wynik rozpoznawania mowy (event.results).
         * @param {SpeechRecognitionEvent} event
         */
        handleResult(event) {
            let interimTranscript = '';
            let finalTranscript = '';

            for (let i = event.resultIndex; i < event.results.length; i++) {
                const result = event.results[i];
                const transcript = result[0].transcript;
                if (result.isFinal) {
                    finalTranscript += transcript + ' ';
                } else {
                    interimTranscript += transcript;
                }
            }

            // Wyświetl interim w czasie rzeczywistym
            if (interimTranscript) {
                this.interimBuffer = interimTranscript;
                showInterimText(interimTranscript);
            }

            // Przetwórz finalny tekst
            if (finalTranscript.trim()) {
                const text = finalTranscript.trim();
                hideInterimText();
                this.interimBuffer = '';
                console.log(`${LOG_PREFIX} Final transcript: "${text}"`);
                processCommand(text);
            }
        }

        /**
         * Obsługuje błędy SpeechRecognition.
         * @param {SpeechRecognitionErrorEvent} event
         */
        handleError(event) {
            const errorMessages = {
                'no-speech': 'Nie wykryto mowy. Spróbuj ponownie.',
                'audio-capture': 'Nie wykryto mikrofonu. Podłącz urządzenie audio.',
                'not-allowed': 'Brak dostępu do mikrofonu. Sprawdź uprawnienia.',
                'network': 'Błąd sieci. Sprawdź połączenie.',
                'aborted': 'Nasłuchiwanie przerwane.',
                'language-not-supported': 'Język nieobsługiwany.',
                'service-not-allowed': 'Usługa niedostępna.',
            };
            const msg = errorMessages[event.error] || `Błąd: ${event.error}`;
            console.error(`${LOG_PREFIX} STT Error [${event.error}]: ${msg}`);

            // Toast dla krytycznych błędów
            if (event.error === 'not-allowed' || event.error === 'audio-capture') {
                if (window.showToast) showToast(`🎤 ${msg}`, 'error');
            }

            // Nie restartuj przy perm denied
            if (event.error === 'not-allowed' || event.error === 'audio-capture') {
                this.autoRestart = false;
            }
        }

        /* ── TTS — Synteza głosu ── */

        /**
         * Syntetyzuje tekst na mowę.
         * @param {string} text — tekst do przeczytania
         * @param {string} lang — język (domyślnie 'pl-PL')
         */
        speak(text, lang = this.language) {
            if (!this.synthesis) {
                console.warn(`${LOG_PREFIX} TTS not available`);
                return;
            }
            if (!text || typeof text !== 'string') return;

            // Przerwij obecne mówienie
            this.synthesis.cancel();

            const utterance = new SpeechSynthesisUtterance(text);
            utterance.lang = lang;
            utterance.volume = this.volume;
            utterance.rate = 1.0;
            utterance.pitch = 1.0;

            // Wybierz najlepszy głos dla języka
            if (this.voices.length === 0) {
                this.loadVoices();
            }
            const langVoice = this.voices.find(v => v.lang && v.lang.startsWith(lang.split('-')[0]));
            utterance.voice = langVoice || this.preferredVoice || null;

            utterance.onstart = () => {
                this.isSpeaking = true;
                console.log(`${LOG_PREFIX} [TTS] Speaking: "${text.substring(0, 60)}${text.length > 60 ? '...' : ''}"`);
            };

            utterance.onend = () => {
                this.isSpeaking = false;
            };

            utterance.onerror = (event) => {
                this.isSpeaking = false;
                if (event.error !== 'canceled' && event.error !== 'interrupted') {
                    console.error(`${LOG_PREFIX} [TTS] Error: ${event.error}`);
                }
            };

            this.synthesis.speak(utterance);
        }

        /** Zatrzymuje syntezę głosu. */
        stopSpeaking() {
            if (!this.synthesis) return;
            this.synthesis.cancel();
            this.isSpeaking = false;
        }

        /* ── Ustawienia ── */

        /**
         * Ustawia głośność TTS (0.0 - 1.0).
         * @param {number} vol
         */
        setVolume(vol) {
            this.volume = Math.max(0, Math.min(1, parseFloat(vol) || 0));
            console.log(`${LOG_PREFIX} Volume set to ${this.volume}`);
        }

        /**
         * Ustawia język rozpoznawania i syntezy.
         * @param {string} lang — kod języka np. 'pl-PL', 'en-US'
         */
        setLanguage(lang) {
            this.language = lang;
            if (this.recognition) {
                this.recognition.lang = lang;
            }
            console.log(`${LOG_PREFIX} Language set to ${lang}`);
        }

        /**
         * Zwraca dostępne głosy TTS dla danego języka.
         * @param {string} langPrefix — prefiks języka np. 'pl'
         * @returns {SpeechSynthesisVoice[]}
         */
        getVoicesForLanguage(langPrefix = 'pl') {
            if (!this.voices.length) this.loadVoices();
            return this.voices.filter(v => v.lang && v.lang.startsWith(langPrefix));
        }

        /** Sprawdza czy przeglądarka wspiera głosowe API. */
        get support() {
            return checkSpeechSupport();
        }
    }

    /* ───────────────────────── Inicjalizacja po DOM ────────────────────────── */

    function initVoiceManager() {
        const support = checkSpeechSupport();

        if (support.stt || support.tts) {
            window.voiceManager = new VoiceManager();
            window.voiceManager.init();

            // Globalne helpery
            window.speakText = (text, lang) => {
                if (window.voiceManager) window.voiceManager.speak(text, lang);
            };
            window.startVoice = () => {
                if (window.voiceManager) window.voiceManager.startListening();
            };
            window.stopVoice = () => {
                if (window.voiceManager) window.voiceManager.stopListening();
            };
            window.toggleVoice = () => {
                if (window.voiceManager) window.voiceManager.toggleListening();
            };

            console.log(`${LOG_PREFIX} Initialized successfully. STT: ${support.stt}, TTS: ${support.tts}`);

            // Krótki welcome message (opcjonalny, po 1s delay)
            setTimeout(() => {
                if (support.tts && window.voiceManager) {
                    window.voiceManager.speak('System głosowy gotowy. Naciśnij F6 lub Alt+M, aby aktywować mikrofon.');
                }
            }, 1200);

        } else {
            console.warn(`${LOG_PREFIX} Web Speech API not supported in this browser`);
            // Noop fallback
            window.speakText = () => {};
            window.startVoice = () => {};
            window.stopVoice = () => {};
            window.toggleVoice = () => {};
        }
    }

    // Inicjalizacja po załadowaniu DOM
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initVoiceManager);
    } else {
        // DOM już załadowany
        initVoiceManager();
    }

})();
