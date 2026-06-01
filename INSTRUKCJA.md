# KK1 Core v2.0 — Pełna Instrukcja Użytkowania
## Dla Operatora Systemu (Karol) i Zespołu Agentów

---

## 1. Szybki Start (30 sekund)

### 1.1 Uruchomienie Systemu

```bash
# Krok 1: Backend API
cd /mnt/agents/output/kk1-core-v2
python api_server.py
# → Serwer działa na http://localhost:8000

# Krok 2: Dashboard (w nowym terminalu)
# Otworz w przegladarce:
# https://dwy77g5t2dvi4.kimi.page
# LUB lokalnie:
open dashboard-static/index.html
```

### 1.2 Pierwszy Kontakt z Systemem

1. Otworz dashboard w przegladarce
2. Terminal jest widoczny od razu (domyslny widok)
3. Wpisz tekst i nacisnij Enter
4. System zwraca:
   - **dialogue** — konwersacyjna odpowiedz (glowny czat)
   - **strategic_analysis** — karta "Analiza" pod odpowiedzia (rozwin aby zobaczyc)

---

## 2. Architektura Systemu — 7 Warstw Poznawczych

```
W0  DANE WEJSCIOWE    → Ingestia, sanitizer, 6 formatow wejsc
W1  TOZSAMOSC         → Strategic DNA Filter, 5 klasyfikacji
W2  ROUTING           → UniversalSDAGenerator, 15 regul SDA
W3  API/INTERFEJS     → FastAPI, 34+ endpointow, WebSocket
W4  DECYZJE           → FUKO-FLOW v2.0, 6D Criteria, Monte Carlo
W5  PAMIEC            → 4 typy pamieci, 6-wymiarowa FUKO_RAM
W6  META-ewolucja     → 10 pod-agentow, drift detection, failsafe
```

**FUKO-FLOW Pipeline:** `Intent → Score → Style → Route → Validate → Synthesize`

---

## 3. Dashboard — 7 Paneli

### 3.1 Terminal (`#/terminal`) — Glowny Interfejs

| Element | Opis | Skrot |
|---------|------|-------|
| **Input** | Wpisz tekst, komende lub upusc plik | Enter = wyslij |
| **Auto toggle** | ON = pelny pipeline W0→W6 / OFF = tylko wyswietlanie | — |
| **Analiza toggle** | ON = karty analizy domyslnie rozwiniete | — |
| **📎 Upload** | Kliknij lub upusc plik (.txt, .md, .json, .py, etc.) | Ctrl+Plus |
| **Dwuklik** | Dwuklik na wiadomosci uzytkownika = edycja inline | — |

**Komendy terminala:**
```
/help       — lista komend
/clear      — wyczysc terminal
/status     — status systemu (W0-W6, 16 modulow)
/agents     — lista 47 agentow
/memory     — 4 typy pamieci
/dna        — Strategic DNA (leverage, chaos, mode, time)
/voice      — wlacz mikrofon (F6)
/emergency  — F4 = Emergency Stop
```

### 3.2 Overview (`#/`) — Widok Systemu

- **KPI Cards:** Aktywni agenci (47), Podjete decyzje, Przekonania, Emocje, Moduly, Warstwy
- **6D Criteria:** Paski priorytetow (Dzwignia 25%, Monopol 20%, Compound 20%, etc.)
- **Moduly:** Lista 10 zarejestrowanych modulow z kolorami warstw

### 3.3 Agent Map (`#/agents`) — Mapa 47 Agentow

- **Filtry:** Wszystkie / Poznawcza / Systemowa / Wykonawcza / Emocjonalna / Strategiczna
- **Sortowanie:** ID, Nazwa, Warstwa, Stan, Zadania
- **Szukaj:** Wyszukiwarka agentow

### 3.4 Decision Stream (`#/decisions`) — Strumien Decyzji

- Lista decyzji z czasem, intencja, stylem, agentem, confidence
- **Kliknij aby rozwinac:** Temat, Status, Trigger, Wyjasnienie
- **Deep Reasoning:** Kontekst decyzyjny, dostepne sciezki, impact score, styl poznawczy, stan emocjonalny
- Auto-odswiezanie co 10s

### 3.5 Health (`#/health`) — Zdrowie Systemu

- **Gauge:** Health Score (0-100%)
- **Metryki:** CPU, RAM, Disk, Error Rate (paski)
- **Alerty:** Ostrzezenia i informacje

### 3.6 Beliefs (`#/beliefs`) — Eksplorator Przekonan

- **Karty przekonan:** ID, tresc, confidence, kategoria, data
- **Filtry:** Strategiczne / Operacyjne / Analityczne / Kreatywne
- **Oś Czasu Emocji:** Chronologiczne stany emocjonalne

### 3.7 Graph (`#/graph`) — Graf Zaleznosci W0-W6

- Wizualizacja 7 warstw z modulami
- Kliknij modul aby zobaczyc szczegoly
- Strzalki pokazuja przeplyw danych

---

## 4. Kokpit Operatora — Skroty Klawiszowe

| Skrot | Funkcja |
|-------|---------|
| **F1** | Pomoc |
| **F2** | Toggle Voice (STT/TTS) |
| **F3** | Snapshot systemu |
| **F4** | 🚨 EMERGENCY STOP |
| **F5** | Restore checkpoint |
| **F6** | Voice input (mikrofon) |
| **F7** | Przelacz agenta |
| **F8** | Belief memory |
| **F9** | Emotion timeline |
| **F10** | Protocol engine |
| **F11** | Fullscreen |
| **F12** | State dump |
| **Ctrl+B** | Zwijanie sidebaru |
| **Ctrl+J** | Panel sesji (tylko w terminalu) |
| **Ctrl+L** | Wyczysc terminal |
| **Ctrl++** | Upload pliku |

---

## 5. Dual-Output Terminal — Jak To Dziala

### 5.1 Wysylanie Wiadomosci

```
Uzytkownik: "Jaka strategia dla Q3?"
         ↓
    [W0] Ingestia tekstu
         ↓
    [W1] Identity Core — klasyfikacja: CORE_PROJECT
         ↓
    [W4] FUKO-FLOW — intent: strategic, confidence: 92%
         ↓
    DUAL-OUTPUT:
    ┌──────────────────────────────────────────────┐
    │ DIALOGUE (czat):                             │
    │ "Analiza 6D wskazuje na CORE_PROJECT z       │
    │  alignmentem 92%. Dzwignia (25%) i Compound  │
    │  (20%) dominuja. Pytanie: czy masz juz       │
    │  zdefiniowana sciezke wykonania?"            │
    │                                              │
    │ [▼ Analiza strategiczna] ← kliknij          │
    └──────────────────────────────────────────────┘
```

### 5.2 Rozwijanie Analizy (Deep Reasoning)

Po kliknieciu "▼ Analiza strategiczna":

```
┌─ W0 INGESTION ─────────────────────────────┐
│ Jezyk: pl | Slowa: 8 | Urgency: 0%        │
├─ W1 IDENTITY ──────────────────────────────┤
│ Alignment: 92% | CORE_PROJECT              │
│ Route: karol_direct | Conf: 92%            │
├─ FUKO DECISION ────────────────────────────┤
│ Intent: strategic (92%)                    │
│ Style: guardian → @strateg                 │
│ Priority: p0 | Valid: ✓                    │
├─ ROUTING ──────────────────────────────────┤
│ karol_direct                               │
├─ 6D CRITERIA — DEEP REASONING ─────────────┤
│ Dzwignia 25%                               │
│ └─ [Wniosek: Projekt ma wbudowany mnoznik  │
│     — kazda jednostka pracy generuje zwrot  │
│     w skali.]                              │
│ Monopol 20%                                │
│ └─ [Wniosek: Unikalna pozycja rynkowa...]  │
│ ...                                        │
├─ DECISION TREES ───────────────────────────┤
│ "System zidentyfikowal CORE_PROJECT z      │
│  alignmentem 92% ze Strategic DNA..."      │
│ Dostepne sciezki:                          │
│ ● Direct execution → @strateg              │
│ ○ Delegate to specialist                   │
│ ○ Queue for review                         │
│ Impact: 87% | Style: mentor               │
│ Stan emocjonalny:                          │
│ Confidence: 92% | Stress: 15% | Focus: 88% │
└────────────────────────────────────────────┘
```

---

## 6. API — Endpointy dla Deweloperow

### 6.1 Glowne Endpointy

| Metoda | Endpoint | Opis |
|--------|----------|------|
| POST | `/api/v1/chat` | Dual-Output v1 (dialogue + analysis) |
| POST | `/api/v1/chat/v2` | Deep Reasoning v2 (+ reasoning per 6D) |
| POST | `/api/v1/process` | FUKO-FLOW przetwarzanie |
| POST | `/api/v1/ingest/text` | Ingestia tekstu (W0) |
| POST | `/api/v1/ingest/webhook` | Ingestia webhooka |
| GET | `/api/v1/dashboard` | Pelny dashboard (5 paneli) |
| GET | `/api/v1/agents` | Lista 47 agentow |
| GET | `/api/v1/agents/{id}` | Szczegoly agenta |
| GET | `/api/v1/health` | Health check |
| WS | `/ws/dashboard` | Real-time updates |

### 6.2 Przyklad — Chat v2 (Deep Reasoning)

```bash
curl -X POST http://localhost:8000/api/v1/chat/v2 \
  -H "Content-Type: application/json" \
  -d '{"text": "Jaka strategia dla Q3?", "session_id": "sess_001"}'
```

Odpowiedz:
```json
{
  "dialogue": "Analiza 6D wskazuje na CORE_PROJECT...",
  "strategic_analysis": {
    "w0_ingestion": {...},
    "w1_identity": {
      "strategic_alignment_score": 0.92,
      "classification": "CORE_PROJECT",
      "execution_route": "karol_direct",
      "confidence": 0.92,
      "reasoning": "..."
    },
    "fuko_decision": {
      "intent_type": "strategic",
      "intent_confidence": 0.92,
      "style_mode": "guardian",
      "target_agent": "@strateg",
      "priority": "p0"
    },
    "routing": {"route": "karol_direct", "justification": "..."},
    "six_criteria": {
      "leverage": {"value": 0.25, "reasoning": "Projekt ma wbudowany mnoznik..."},
      "monopoly": {"value": 0.20, "reasoning": "Unikalna pozycja rynkowa..."},
      "compound": {"value": 0.20, "reasoning": "..."},
      "ecosystem": {"value": 0.15, "reasoning": "..."},
      "data": {"value": 0.10, "reasoning": "..."},
      "assets": {"value": 0.10, "reasoning": "..."}
    },
    "decision_trees": {
      "decision_context": "System zidentyfikowal CORE_PROJECT...",
      "available_paths": ["Direct execution", "Delegate", "Queue", "Research"],
      "selected_path": "Direct execution",
      "impact_score": 0.87,
      "cognitive_style": "mentor",
      "emotional_state": {"confidence": 0.92, "stress": 0.15, "focus": 0.88}
    }
  },
  "request_id": "req_abc123",
  "timestamp": "2026-06-02T10:00:00Z"
}
```

---

## 7. Komendy CLI (kk1.py)

```bash
python kk1.py /init-layer      # Inicjalizacja warstwy
python kk1.py /inject-context  # Wstrzykniecie kontekstu
python kk1.py /state-dump      # Zrzut stanu systemu
python kk1.py /execute         # Wykonanie komendy
python kk1.py /checkpoint      # Snapshot/restore
```

---

## 8. Voice — Komendy Głosowe

| Komenda glosowa | Efekt |
|-----------------|-------|
| "Status systemu" | Wyswietla metryki |
| "Stop awaryjny" | F4 Emergency Stop |
| "Optymalizuj" | Uruchamia cykl auto-ulepszania |

Wlacz: F6 lub klawisz mikrofonu w terminalu.

---

## 9. Troubleshooting

| Problem | Rozwiazanie |
|---------|-------------|
| "API Offline" | Uruchom `python api_server.py` |
| Brak analizy w terminalu | Wlacz toggle "Analiza" w headerze |
| Panel sesji nie widoczny | Wejdz do Terminal (sidebar), Ctrl+J |
| Nie dziala voice | Sprawdz uprawnienia mikrofonu w przegladarce |
| Emergency Stop | F4 → potwierdz → system halt |

---

## 10. Wersja i Status

- **Wersja:** 2.7.0
- **Moduly:** 16/16 aktywne
- **Agenci:** 47 zarejestrowanych
- **Warstwy:** W0–W6 (7/7)
- **Testy:** 26/26 przechodzi
- **Dashboard:** https://dwy77g5t2dvi4.kimi.page
