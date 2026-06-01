---
name: kk1-core-v2
description: >
  KK1 Core v2.0 — Cyfrowy Strateg. Kompletny system AGI z 7 warstwami
  poznawczymi (W0-W6), 16 modułami, Dual-Output Terminal, Deep Reasoning
  UI, FUKO-FLOW v2.0, 47 agentów. FastAPI backend + vanilla JS dashboard.
version: 2.7.0
author: KK1 Core Team
---

# KK1 Core v2.0 — Repozytorium Projektu

## Struktura

```
kk1-core-v2/
├── api_server.py              # FastAPI (3307 linii) — 34+ endpointów
├── kk1.py                     # CLI (2259 linii) — 18 komend
├── modules/
│   ├── __init__.py            # KarolCoreV2 singleton integrator
│   ├── w0_ingestion.py        # W0 Data Ingestion (6 formatów)
│   ├── w1_identity_core.py    # W1 Identity + Strategic DNA + Manifesty
│   ├── w2_routing.py          # W2 UniversalSDAGenerator
│   ├── fuko_flow_v2.py        # W3/W4 FUKO-FLOW v2.0
│   ├── w4_fuko_prob.py        # W4 FUKO_PROB + Monte Carlo
│   ├── w5_fuko_ram.py         # W5 FUKO_RAM + 6-wymiarowa pamięć
│   ├── w6_meta_auditor.py     # W6 Meta Auditor + 10 pod-agentów
│   ├── agent_orchestrator.py  # Orchestracja 47 agentów
│   ├── belief_memory.py       # Drzewo przekonań
│   ├── checkpoint_manager.py  # Snapshot/restore
│   ├── protocol_engine.py     # 5 komend protokołowych
│   ├── auto_improvement.py    # 5-etapowy cykl
│   ├── fuko_parser.py         # Parser 30 reguł Excel
│   └── integrator.py          # Singleton łączący
├── dashboard-static/          # Frontend (vanilla JS)
│   ├── index.html             # 1782 linie — 7 paneli + routing
│   ├── terminal.js            # 1206 linii — Dual-Output + Deep Reasoning
│   ├── shortcuts.js           # 1090 linii — 34+ skróty klawiszowe
│   ├── voice.js               # 773 linie — Web Speech API STT/TTS
│   ├── emergency.js           # 1207 linii — Emergency System + KPI
│   └── sessions.js            # 390 linii — SessionManager
├── tests/
│   ├── test_all_modules.py    # 26/26 testów
│   └── test_w0_w1.py          # Testy pipeline W0→W1
└── config/
    └── kk1_config.yaml        # Konfiguracja systemu
```

## Fazy wdrożenia

| Faza | Opis | Status |
|------|------|--------|
| Faza 9 | API Server (FastAPI) + Web Dashboard | ✅ |
| Faza 10 | W0 Ingestion + W1 Identity Core | ✅ |
| Faza 11 | Kokpit Operatora (34 skróty, Voice, Emergency) | ✅ |
| Faza 12 | Głęboka ontologia (71 elementów, 21 modułów) | ✅ |
| Faza 11.5 | Terminal wejściowy (drag&drop, inline edit) | ✅ |
| Faza 11.6 | Dual-Output Terminal (dialogue + strategic_analysis) | ✅ |
| Faza 11.7 | Deep Reasoning UI (6D reasoning + decision trees) | ✅ |
| Faza 11.8 | BUGFIX: rendering + pasywny output + routing sync | ✅ |

## Endpointy API

- `POST /api/v1/chat` — Dual-Output v1
- `POST /api/v1/chat/v2` — Deep Reasoning v2 (z reasoning per 6D)
- `POST /api/v1/process` — FUKO-FLOW
- `GET /api/v1/dashboard` — 5 paneli
- `GET /api/v1/agents` — 47 agentów
- `WS /ws/dashboard` — Real-time

## Jak użyć

1. Backend: `python api_server.py` (port 8000)
2. Frontend: Otwórz `dashboard-static/index.html` w przeglądarce
3. Terminal: Wpisz tekst → system zwraca dialogue + strategic_analysis
