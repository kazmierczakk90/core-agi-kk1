# Faza 11.6: Warstwa Komunikacyjna (Dual-Output Terminal)

## Cel
Przebudować terminal z modelu "maszyna analityczna" na model "Dual-Output":
- **dialogue** - czysta, konwersacyjna odpowiedz (Cyfrowy Strateg / Partner)
- **strategic_analysis** - pelny zrzut z warstw W1-W6 (twarda analityka)

## Podzial pracy

### Subagent 1: Backend_DualOutput
- Nowy endpoint `/api/v1/chat` (POST)
- Model `ChatRequest` {text, session_id}
- Model `ChatResponse` {dialogue, strategic_analysis, request_id, timestamp}
- Funkcja `_generate_dialogue(analysis)` - synteza konwersacyjna z analizy
- Funkcja `_build_strategic_analysis(w0, w1, fuko)` - pelny zrzut W1-W6
- Integracja z istniejacym `_pipeline_process`

### Subagent 2: Frontend_DualOutput  
- Przebudowa terminal.js na dual-output
- Glowny czat: wyswietla tylko `dialogue`
- Rozwijana karta "Analiza" przy kazdej wiadomosci KK1
- Karta zawiera: W0 summary, W1 identity, FUKO decision, 6D scores, routing
- Toggle do pokazywania/ukrywania szczegolow analitycznych
- Zachowanie drag&drop, auto-process, inline edit (Faza 11.5)

## Pliki docelowe
- Backend: `/mnt/agents/output/kk1-core-v2/api_server.py` (append - nowe modele, endpoint, funkcje)
- Frontend: `/mnt/agents/output/kk1-core-v2/dashboard-static/terminal.js` (overwrite - nowa struktura)

## Kontekst aktualny
- `api_server.py` ma `_pipeline_process()` zwracajacy {w0, w1, fuko, routing, reasoning}
- `terminal.js` ma `displayResult()` renderujacy warstwy W0/W1/FUKO
- Endpoint `/api/v1/process` istnieje - nowy `/api/v1/chat` bedzie go rozszerzal
