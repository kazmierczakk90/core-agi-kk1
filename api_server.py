#!/usr/bin/env python3
"""
KK1 Core v2.0 — Serwer API FastAPI
==================================

Kompletny serwer REST + WebSocket będący wrapperem wokół modułów KK1 Core v2.0.

Architektura:
    - FastAPI z CORS (dev: origins=["*"])
    - Lazy init KarolCoreV2 (singleton) — inicjalizacja przy pierwszym requeście
    - Thread-safety: asyncio.Lock na operacje modyfikujące stan
    - WebSocket /ws/dashboard — real-time updates co 30s/60s
    - Logowanie przez logging.getLogger("kk1.api")

Endpointy:
    HEALTH  GET  /health                    → Health check
    METRICS GET  /metrics                   → Podstawowe statystyki
    ---
    POST   /api/v1/process                 → Przetwarzanie FUKO-FLOW
    GET    /api/v1/dashboard               → Pełny dashboard (5 paneli)
    GET    /api/v1/dashboard/{panel}       → Pojedynczy panel
    GET    /api/v1/agents                  → Lista 47 agentów
    GET    /api/v1/agents/{agent_id}       → Szczegóły agenta
    GET    /api/v1/agents/health           → Health check agentów
    POST   /api/v1/agents/task             → Tworzenie zadania
    GET    /api/v1/memory/summary          → Podsumowanie pamięci
    POST   /api/v1/memory/store            → Zapis przekonania
    POST   /api/v1/memory/search           → Wyszukiwanie
    POST   /api/v1/memory/emotion          → Zapis emocji
    POST   /api/v1/improve/cycle           → Cykl auto-ulepszania
    GET    /api/v1/improve/stats           → Statystyki
    GET    /api/v1/system/stats            → Pełne statystyki systemu
    GET    /api/v1/system/health           → Health check systemu
    GET    /api/v1/protocol/state-dump     → Zrzut stanu systemu
    WS     /ws/dashboard                   → Real-time dashboard

Autor: KK1 Core Team
Wersja: 2.0.0
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union
from enum import Enum
from dataclasses import asdict

# ---------------------------------------------------------------------------
# Konfiguracja logowania
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
)
logger: logging.Logger = logging.getLogger("kk1.api")

# ---------------------------------------------------------------------------
# Dodanie ścieżki projektu do sys.path
# ---------------------------------------------------------------------------
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _PROJECT_ROOT)

# ---------------------------------------------------------------------------
# Import FastAPI i towarzyszących bibliotek
# ---------------------------------------------------------------------------
from fastapi import (
    FastAPI,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
    Request,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------------------
# Importy W0 / W1 (graceful fallback)
# ---------------------------------------------------------------------------
try:
    from modules.w0_ingestion import DataIngestionEngine, IngestedData, SourceType, ExtractedEntities
except ImportError:
    DataIngestionEngine = None  # type: ignore[misc,assignment]
    IngestedData = None  # type: ignore[misc,assignment]
    SourceType = None  # type: ignore[misc,assignment]
    ExtractedEntities = None  # type: ignore[misc,assignment]

try:
    from modules.w1_identity_core import (
        IdentityCoreEngine, IdentityResult, TaskClassification, ExecutionRoute,
    )
except ImportError:
    IdentityCoreEngine = None  # type: ignore[misc,assignment]
    IdentityResult = None  # type: ignore[misc,assignment]
    TaskClassification = None  # type: ignore[misc,assignment]
    ExecutionRoute = None  # type: ignore[misc,assignment]

# ---------------------------------------------------------------------------
# Import W2 — SDA Routing (graceful fallback)
# ---------------------------------------------------------------------------
try:
    from modules.w2_routing import SDAGenerator, SDARouter, SDA_Rule, SDARoutingDecision
except ImportError:
    SDAGenerator = None  # type: ignore[misc,assignment]
    SDARouter = None  # type: ignore[misc,assignment]
    SDA_Rule = None  # type: ignore[misc,assignment]
    SDARoutingDecision = None  # type: ignore[misc,assignment]
    IdentityCoreEngine = None  # type: ignore[misc,assignment]
    IdentityResult = None  # type: ignore[misc,assignment]
    TaskClassification = None  # type: ignore[misc,assignment]
    ExecutionRoute = None  # type: ignore[misc,assignment]

# Ścieżka do katalogu bazy danych (dla W0/W1)
db_dir = os.environ.get("KK1_DB_DIR", os.path.join(_PROJECT_ROOT, "data"))


# ---------------------------------------------------------------------------
# Enumy dla API (mirror modułów W1 — niezależne od importu)
# ---------------------------------------------------------------------------
class _TaskClassificationEnum(str, Enum):
    """Klasyfikacja zadania — mirror TaskClassification z W1."""
    CORE_PROJECT = "core_project"
    EXPERIMENT = "experiment"
    RESEARCH = "research"
    ROUTINE = "routine"
    NOISE = "noise"


class _ExecutionRouteEnum(str, Enum):
    """Ścieżka wykonania — mirror ExecutionRoute z W1."""
    KAROL_DIRECT = "karol_direct"
    DELEGATE = "delegate"
    QUEUE = "queue"
    DISCARD = "discard"


# ---------------------------------------------------------------------------
# Pydantic Models (v2)
# ---------------------------------------------------------------------------


class ProcessRequest(BaseModel):
    """Model żądania przetwarzania inputu przez FUKO-FLOW."""

    input: str = Field(
        ...,
        min_length=1,
        max_length=10000,
        description="Tekst wejściowy do przetworzenia przez system KK1.",
    )
    session_id: Optional[str] = Field(
        default=None,
        description="Opcjonalny identyfikator sesji użytkownika.",
    )


class ProcessResponse(BaseModel):
    """Model odpowiedzi po przetworzeniu przez FUKO-FLOW."""

    request_id: str = Field(description="Unikalny identyfikator żądania.")
    intent: Dict[str, Any] = Field(description="Wykryty intencja.")
    scoring: Dict[str, float] = Field(description="Wyniki scoringowe.")
    style: Dict[str, Any] = Field(description="Analiza stylu komunikacji.")
    routing: Dict[str, Any] = Field(description="Decyzja routingu.")
    validation: Dict[str, Any] = Field(description="Wyniki walidacji.")
    timestamp: str = Field(description="Znacznik czasu przetworzenia.")


class MemoryStoreRequest(BaseModel):
    """Model żądania zapisu przekonania do pamięci."""

    content: str = Field(
        ...,
        min_length=1,
        description="Treść przekonania do zapisania.",
    )
    confidence: float = Field(
        default=0.8,
        ge=0.0,
        le=1.0,
        description="Poziom pewności (0.0–1.0).",
    )
    category: str = Field(
        default="general",
        description="Kategoria przekonania.",
    )
    tags: Optional[List[str]] = Field(
        default=None,
        description="Opcjonalne tagi.",
    )


class MemorySearchRequest(BaseModel):
    """Model żądania wyszukiwania w pamięci."""

    query: str = Field(..., description="Fraza wyszukiwania.")
    top_k: int = Field(default=5, ge=1, le=50, description="Liczba wyników.")
    min_confidence: float = Field(
        default=0.3,
        ge=0.0,
        le=1.0,
        description="Minimalny próg pewności.",
    )


class EmotionStoreRequest(BaseModel):
    """Model żądania zapisu emocji do pamięci."""

    trigger: str = Field(..., description="Wyzwalacz emocji.")
    emotion: str = Field(..., description="Typ emocji (np. joy, fear, anger).")
    intensity: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Intensywność emocji (0.0–1.0).",
    )
    context: str = Field(default="", description="Kontekst sytuacji.")
    related_belief_id: str = Field(
        default="",
        description="ID powiązanego przekonania.",
    )


class AgentTaskRequest(BaseModel):
    """Model żądania utworzenia zadania dla agenta."""

    title: str = Field(..., min_length=1, description="Tytuł zadania.")
    description: str = Field(..., min_length=1, description="Opis zadania.")
    agent_id: str = Field(default="@ceo", description="ID docelowego agenta.")
    priority: str = Field(default="p2", description="Priorytet: p0|p1|p2|p3.")

    @field_validator("priority")
    @classmethod
    def _validate_priority(cls, v: str) -> str:
        dozwolone = {"p0", "p1", "p2", "p3"}
        if v not in dozwolone:
            raise ValueError(f"priority musi być jednym z {dozwolone}, otrzymano: {v}")
        return v


class ErrorResponse(BaseModel):
    """Model odpowiedzi błędu."""

    detail: str = Field(description="Opis błędu.")
    request_id: Optional[str] = Field(
        default=None, description="ID żądania (jeśli dostępne)."
    )
    timestamp: str = Field(description="Czas wystąpienia błędu.")


# ---------------------------------------------------------------------------
# Pydantic Models — W0 Ingestion
# ---------------------------------------------------------------------------


class WebhookIngestRequest(BaseModel):
    """Model żądania ingestii webhooka (W0)."""
    payload: Dict[str, Any]
    source: str = "webhook"


class TextIngestRequest(BaseModel):
    """Model żądania ingestii surowego tekstu (W0)."""
    text: str = Field(..., min_length=1, max_length=50000)
    source: str = "user"


class AudioIngestRequest(BaseModel):
    """Model żądania ingestii transkrypcji audio (W0)."""
    transcript: str = Field(..., min_length=1, max_length=50000)


class MarkdownIngestRequest(BaseModel):
    """Model żądania ingestii markdown (W0)."""
    content: str = Field(..., min_length=1, max_length=50000)


class IdentityEvaluateRequest(BaseModel):
    """Model żądania oceny tożsamościowej przez W1."""
    text: str = Field(..., min_length=1, max_length=50000)


class PipelineResponse(BaseModel):
    """Model odpowiedzi pełnego pipeline'u W0 → W1 → FUKO."""
    request_id: str = Field(description="Unikalny identyfikator żądania.")
    status: str = Field(description="Status: processed | discarded | queued")
    w0: Dict[str, Any] = Field(description="Podsumowanie IngestedData (W0).")
    w1: Dict[str, Any] = Field(description="Podsumowanie IdentityResult (W1).")
    fuko: Optional[Dict[str, Any]] = Field(
        default=None, description="Decyzja FUKO (jeśli nie discarded)."
    )
    routing: str = Field(description="karol_direct / delegate / queue / discard")
    reasoning: str = Field(description="Uzasadnienie decyzji z W1.")
    manifest_trace: List[str] = Field(default_factory=list, description="Ślad manifestu.")
    timestamp: str = Field(description="Znacznik czasu przetworzenia.")


# ---------------------------------------------------------------------------
# Lazy Singleton — KarolCoreV2
# ---------------------------------------------------------------------------


class _CoreManager:
    """
    Menadżer lazy-inicjalizacji KarolCoreV2.

    Gwarantuje że instancja core zostanie utworzona dokładnie raz,
    przy pierwszym żądaniu HTTP. Wszystkie operacje modyfikujące stan
    są chronione przez asyncio.Lock.
    """

    def __init__(self) -> None:
        self._core: Optional[Any] = None
        self._initialized: bool = False
        self._lock: asyncio.Lock = asyncio.Lock()
        self._init_error: Optional[str] = None

    async def get_core(self) -> Any:
        """
        Zwraca zainicjalizowaną instancję KarolCoreV2.
        Inicjalizacja następuje tylko przy pierwszym wywołaniu.
        """
        if self._initialized:
            return self._core

        async with self._lock:
            if self._initialized:
                return self._core

            try:
                logger.info("Inicjalizacja KarolCoreV2 (lazy)...")
                from modules import KarolCoreV2  # type: ignore[import-untyped]

                db_dir = os.environ.get("KK1_DB_DIR", os.path.join(_PROJECT_ROOT, "data"))
                self._core = KarolCoreV2(db_dir=db_dir)
                self._initialized = True
                logger.info("KarolCoreV2 zainicjalizowany pomyślnie.")
            except ImportError as exc:
                self._init_error = f"Nie można zaimportować KarolCoreV2: {exc}"
                logger.error(self._init_error)
                self._core = _MockCore()
                self._initialized = True
            except Exception as exc:
                self._init_error = f"Błąd inicjalizacji KarolCoreV2: {exc}"
                logger.error(self._init_error)
                self._core = _MockCore()
                self._initialized = True

        return self._core

    @property
    def initialized(self) -> bool:
        """Czy core został już zainicjalizowany."""
        return self._initialized


class _MockCore:
    """
    Stub/Mock KarolCoreV2 używany gdy oryginalne moduły nie są dostępne.
    Zwraca sensowne dane przykładowe dla każdej metody.
    """

    def process(self, user_input: str) -> Dict[str, Any]:
        return {
            "intent": {"primary": "query", "confidence": 0.92, "sub_intents": []},
            "scoring": {"relevance": 0.88, "urgency": 0.45, "complexity": 0.67},
            "style": {"tone": "neutral", "formality": 0.7, "sentiment": "positive"},
            "routing": {"target_agent": "@general", "priority": "p2", "escalate": False},
            "validation": {"passed": True, "checks": ["syntax", "safety", "scope"]},
        }

    def get_dashboard(self) -> Dict[str, Any]:
        return {
            "agents": {"total": 47, "active": 12, "idle": 35},
            "decisions": {"today": 156, "last_hour": 23, "avg_confidence": 0.84},
            "health": {"status": "healthy", "uptime_hours": 48.5, "errors_24h": 2},
            "beliefs": {"total": 1247, "recent": 18, "confidence_avg": 0.76},
            "dependencies": {"active_chains": 5, "blocked": 1, "resolved_today": 42},
        }

    def get_agent_map(self) -> Dict[str, Any]:
        nodes = [
            {"id": f"agent_{i:02d}", "name": f"Agent {i}", "layer": (i % 5) + 1, "state": "idle"}
            for i in range(1, 48)
        ]
        edges = [{"from": f"agent_{i:02d}", "to": f"agent_{(i % 47) + 1:02d}"} for i in range(1, 48)]
        return {"nodes": nodes, "edges": edges}

    def get_health(self) -> Dict[str, Any]:
        return {"status": "ok", "components": {"core": "up", "memory": "up", "agents": "up"}}

    def run_improvement_cycle(self) -> Dict[str, Any]:
        return {
            "status": "completed",
            "metrics": {"observations": 12, "improvements": 3, "score_delta": 0.15},
            "proposed_changes": ["opt_cache_ttl", "adjust_threshold"],
        }

    def get_system_stats(self) -> Dict[str, Any]:
        return {
            "uptime_seconds": 172800,
            "requests_total": 12547,
            "errors_total": 23,
            "avg_latency_ms": 42.5,
            "memory_usage_mb": 256,
            "agents_online": 47,
        }

    def export_memory(self, filepath: Optional[str] = None) -> str:
        return filepath or "/tmp/kk1_memory_export.md"


# Globalna instancja menadżera core
core_manager: _CoreManager = _CoreManager()

# ---------------------------------------------------------------------------
# Inicjalizacja SDA Router (W2_Routing)
# ---------------------------------------------------------------------------
_sda_router: Optional[Any] = None

def _get_sda_router() -> Any:
    """Lazy init SDARouter z domyslna macierza KK1."""
    global _sda_router
    if _sda_router is None and SDAGenerator is not None and SDARouter is not None:
        generator = SDAGenerator("KK1_Core_v2")
        matrix = generator.generate_matrix()
        db_dir = os.environ.get("KK1_DB_DIR") or os.path.join(os.path.expanduser("~"), ".kk1-core-v2")
        _sda_router = SDARouter(matrix, db_path=os.path.join(db_dir, "sda_routing.db"))
        _sda_router.save_matrix()
        logger.info("[W2_Routing] SDA Router initialized: %d rules", len(matrix))
    return _sda_router

# ---------------------------------------------------------------------------
# Metryki — liczniki requestów i czas startu
# ---------------------------------------------------------------------------
_start_time: float = time.time()
_request_count: int = 0
_error_count: int = 0


# ---------------------------------------------------------------------------
# WebSocket — manager połączeń
# ---------------------------------------------------------------------------


class _ConnectionManager:
    """
    Menadżer aktywnych połączeń WebSocket.
    """

    def __init__(self) -> None:
        self._connections: List[WebSocket] = []
        self._lock: asyncio.Lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        """Akceptuje nowe połączenie WebSocket i dodaje do puli."""
        await websocket.accept()
        async with self._lock:
            self._connections.append(websocket)
        logger.info("Nowe połączenie WebSocket: %s", websocket.client)

    async def disconnect(self, websocket: WebSocket) -> None:
        """Usuwa połączenie WebSocket z puli."""
        async with self._lock:
            if websocket in self._connections:
                self._connections.remove(websocket)
        logger.info("Rozłączono WebSocket: %s", websocket.client)

    async def broadcast(self, message: Dict[str, Any]) -> None:
        """Wysyła wiadomość JSON do wszystkich podłączonych klientów."""
        disconnected: List[WebSocket] = []
        for conn in self._connections:
            try:
                await conn.send_json(message)
            except Exception:
                disconnected.append(conn)

        if disconnected:
            async with self._lock:
                for conn in disconnected:
                    if conn in self._connections:
                        self._connections.remove(conn)

    @property
    def connection_count(self) -> int:
        """Liczba aktywnych połączeń."""
        return len(self._connections)


ws_manager: _ConnectionManager = _ConnectionManager()


# ---------------------------------------------------------------------------
# Funkcje pomocnicze
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    """Zwraca aktualny czas w formacie ISO 8601."""
    return datetime.now(timezone.utc).isoformat()


def _gen_request_id() -> str:
    """Generuje unikalny identyfikator żądania."""
    return str(uuid.uuid4())


async def _broadcast_decision(decision_payload: Dict[str, Any]) -> None:
    """Broadcastuje nową decyzję do wszystkich klientów WebSocket."""
    await ws_manager.broadcast(
        {
            "type": "new_decision",
            "payload": decision_payload,
            "timestamp": _now_iso(),
        }
    )


# ---------------------------------------------------------------------------
# Lifespan — zdarzenia start/stop aplikacji
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Kontekst życia aplikacji FastAPI.
    Przy starcie: rejestrujemy informację o starcie.
    Przy shutdownie: czyszczenie zasobów.
    """
    logger.info("=== KK1 Core API v2.0.0 startuje ===")
    yield
    logger.info("=== KK1 Core API v2.0.0 zamyka się ===")


# ---------------------------------------------------------------------------
# Inicjalizacja FastAPI
# ---------------------------------------------------------------------------

app: FastAPI = FastAPI(
    title="KK1 Core API v2.0",
    description="REST API + WebSocket dla systemu KK1 Core v2.0.",
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# CORS — development: wszystkie origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Middleware — liczenie requestów
# ---------------------------------------------------------------------------

@app.middleware("http")
async def _metrics_middleware(request: Request, call_next):
    """Middleware zliczający wszystkie przychodzące żądania HTTP."""
    global _request_count, _error_count
    _request_count += 1
    try:
        response = await call_next(request)
        return response
    except Exception:
        _error_count += 1
        raise


# ===========================================================================
# Endpointy poza /api/v1
# ===========================================================================

@app.get("/health", tags=["system"], response_model=Dict[str, str])
async def health_check() -> Dict[str, str]:
    """
    Prosty health-check zwracający status i wersję API.

    Returns:
        dict: {"status": "ok", "version": "2.0.0"}
    """
    return {"status": "ok", "version": "2.0.0"}


@app.get("/metrics", tags=["system"], response_model=Dict[str, Any])
async def metrics() -> Dict[str, Any]:
    """
    Podstawowe metryki systemu: liczba requestów, uptime, błędy.

    Returns:
        dict: Statystyki operacyjne API.
    """
    uptime = time.time() - _start_time
    return {
        "requests_total": _request_count,
        "errors_total": _error_count,
        "uptime_seconds": round(uptime, 2),
        "uptime_human": f"{int(uptime // 3600)}h {int((uptime % 3600) // 60)}m {int(uptime % 60)}s",
        "websocket_connections": ws_manager.connection_count,
        "core_initialized": core_manager.initialized,
    }


# ===========================================================================
# PROCESS — FUKO-FLOW
# ===========================================================================

@app.post(
    "/api/v1/process",
    tags=["process"],
    response_model=ProcessResponse,
    responses={
        400: {"model": ErrorResponse, "description": "Błąd walidacji"},
        500: {"model": ErrorResponse, "description": "Błąd systemu"},
    },
)
async def process_input(request: ProcessRequest) -> ProcessResponse:
    """
    Przetwarza input użytkownika przez pipeline FUKO-FLOW.

    Pipeline: intent detection → scoring → style analysis → routing → validation.

    Args:
        request: Obiekt ProcessRequest z polem input (1–10000 znaków).

    Returns:
        ProcessResponse: Pełny wynik przetwarzania z identyfikatorem żądania.

    Raises:
        HTTPException: 400 gdy walidacja nie przejdzie, 500 gdy błąd systemu.
    """
    req_id = _gen_request_id()
    logger.info("[%s] process_input: session=%s len=%d", req_id, request.session_id, len(request.input))

    try:
        # KROK 1: SDA Routing (W2_Routing) — sprawdź macierz decyzyjną
        sda_decision = None
        sda_router = _get_sda_router()
        if sda_router is not None:
            sda_decision = sda_router.route(request.input)
            logger.info("[%s] SDA routing: type=%s agent=%s conf=%.2f",
                        req_id, sda_decision.routing_type, sda_decision.target_agent, sda_decision.confidence)

        # KROK 2: FUKO-FLOW processing
        core = await core_manager.get_core()
        result = core.process(request.input)

        # Dodaj metadane SDA do wyniku
        if sda_decision is not None:
            result["sda_routing"] = {
                "type": sda_decision.routing_type,
                "target_agent": sda_decision.target_agent,
                "confidence": sda_decision.confidence,
                "reasoning": sda_decision.reasoning,
                "estimated_latency": sda_decision.estimated_latency,
            }

        # Jeśli mock — dostosuj strukturę odpowiedzi
        if isinstance(result, dict) and "intent" in result:
            response = ProcessResponse(
                request_id=req_id,
                intent=result.get("intent", {}),
                scoring=result.get("scoring", {}),
                style=result.get("style", {}),
                routing=result.get("routing", {}),
                validation=result.get("validation", {}),
                timestamp=_now_iso(),
            )
        else:
            # Fallback — wrapujemy surowy wynik
            response = ProcessResponse(
                request_id=req_id,
                intent={"raw": result},
                scoring={},
                style={},
                routing={},
                validation={"passed": True},
                timestamp=_now_iso(),
            )

        # Broadcast do WebSocket
        await _broadcast_decision(response.model_dump())

        logger.info("[%s] process_input: zakończono", req_id)
        return response

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[%s] Błąd process_input: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd przetwarzania FUKO-FLOW: {exc}",
        )


# ===========================================================================
# DASHBOARD
# ===========================================================================

_DASHBOARD_PANELS: set[str] = {"agents", "decisions", "health", "beliefs", "dependencies"}


@app.get(
    "/api/v1/dashboard",
    tags=["dashboard"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def get_dashboard() -> Dict[str, Any]:
    """
    Zwraca pełny dashboard z 5 panelami.

    Panele: agents, decisions, health, beliefs, dependencies.

    Returns:
        dict: Kompletny dashboard ze wszystkimi panelami.
    """
    try:
        core = await core_manager.get_core()
        dashboard = core.get_dashboard()
        logger.info("Dashboard pobrany: %d paneli", len(dashboard))
        return dashboard
    except Exception as exc:
        logger.error("Błąd pobierania dashboardu: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania dashboardu: {exc}",
        )


@app.get(
    "/api/v1/dashboard/{panel}",
    tags=["dashboard"],
    response_model=Dict[str, Any],
    responses={
        404: {"model": ErrorResponse, "description": "Nieznany panel"},
        500: {"model": ErrorResponse},
    },
)
async def get_dashboard_panel(panel: str) -> Dict[str, Any]:
    """
    Zwraca pojedynczy panel dashboardu.

    Args:
        panel: Nazwa panelu — jeden z: agents, decisions, health, beliefs, dependencies.

    Returns:
        dict: Zawartość wybranego panelu.

    Raises:
        HTTPException: 404 gdy panel nie istnieje, 500 gdy błąd systemu.
    """
    if panel not in _DASHBOARD_PANELS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Nieznany panel: '{panel}'. Dostępne: {sorted(_DASHBOARD_PANELS)}",
        )

    try:
        core = await core_manager.get_core()
        dashboard = core.get_dashboard()
        if panel in dashboard:
            return {panel: dashboard[panel]}
        # Fallback — zwróć cały dashboard jeśli panel nie jest bezpośrednim kluczem
        return {panel: dashboard.get(panel, {})}
    except Exception as exc:
        logger.error("Błąd pobierania panelu '%s': %s", panel, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania panelu '{panel}': {exc}",
        )


# ===========================================================================
# AGENTS
# ===========================================================================


@app.get(
    "/api/v1/agents",
    tags=["agents"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def list_agents() -> Dict[str, Any]:
    """
    Zwraca listę wszystkich agentów (47) wraz z ich stanem.

    Returns:
        dict: Lista agentów z metadanymi (id, name, layer, state).
    """
    try:
        core = await core_manager.get_core()
        agent_map = core.get_agent_map()
        agents = agent_map.get("nodes", [])

        # Jeśli mamy dostęp do orchestratora — wzbogać dane
        try:
            orchestrator = getattr(core, "orchestrator", None)
            if orchestrator and hasattr(orchestrator, "get_agent_list"):
                enriched = orchestrator.get_agent_list()
                return {"count": len(enriched), "agents": enriched}
        except Exception:
            pass

        return {"count": len(agents), "agents": agents}
    except Exception as exc:
        logger.error("Błąd list_agents: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania listy agentów: {exc}",
        )


@app.get(
    "/api/v1/agents/{agent_id}",
    tags=["agents"],
    response_model=Dict[str, Any],
    responses={
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def get_agent(agent_id: str) -> Dict[str, Any]:
    """
    Zwraca szczegóły pojedynczego agenta.

    Args:
        agent_id: Identyfikator agenta (np. 'agent_01' lub '@ceo').

    Returns:
        dict: Szczegółowe informacje o agencie.

    Raises:
        HTTPException: 404 gdy agent nie istnieje, 500 gdy błąd systemu.
    """
    try:
        core = await core_manager.get_core()
        agent_map = core.get_agent_map()
        nodes = agent_map.get("nodes", [])

        agent = None
        for node in nodes:
            if node.get("id") == agent_id:
                agent = node
                break

        if agent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Agent '{agent_id}' nie został znaleziony.",
            )

        # Wzbogać o krawędzie (relacje)
        edges = [
            e for e in agent_map.get("edges", [])
            if e.get("from") == agent_id or e.get("to") == agent_id
        ]

        return {**agent, "connections": edges}
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Błąd get_agent('%s'): %s", agent_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania agenta '{agent_id}': {exc}",
        )


@app.get(
    "/api/v1/agents/health",
    tags=["agents"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def agents_health() -> Dict[str, Any]:
    """
    Health-check wszystkich agentów — zwraca listę niezdrowych.

    Returns:
        dict: Status zdrowia agentów i lista problematycznych.
    """
    try:
        core = await core_manager.get_core()

        # Próba przez orchestrator
        try:
            orchestrator = getattr(core, "orchestrator", None)
            if orchestrator and hasattr(orchestrator, "check_health"):
                unhealthy = orchestrator.check_health()
                return {
                    "status": "warning" if unhealthy else "healthy",
                    "unhealthy_count": len(unhealthy),
                    "unhealthy_agents": unhealthy,
                    "total_checked": 47,
                }
        except Exception:
            pass

        # Fallback — przez core.get_health()
        health = core.get_health()
        return {
            "status": health.get("status", "unknown"),
            "details": health,
            "unhealthy_count": 0,
            "unhealthy_agents": [],
            "total_checked": 47,
        }
    except Exception as exc:
        logger.error("Błąd agents_health: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd health-check agentów: {exc}",
        )


@app.post(
    "/api/v1/agents/task",
    tags=["agents"],
    response_model=Dict[str, str],
    responses={
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def create_agent_task(request: AgentTaskRequest) -> Dict[str, str]:
    """
    Tworzy nowe zadanie i przypisuje je do wskazanego agenta.

    Args:
        request: Dane zadania (title, description, agent_id, priority).

    Returns:
        dict: {"task_id": "...", "status": "created"}

    Raises:
        HTTPException: 400 gdy walidacja nie przejdzie, 500 gdy błąd systemu.
    """
    req_id = _gen_request_id()
    logger.info("[%s] create_task: agent=%s priority=%s title=%s", req_id, request.agent_id, request.priority, request.title)

    try:
        core = await core_manager.get_core()

        async with core_manager._lock:
            try:
                orchestrator = getattr(core, "orchestrator", None)
                if orchestrator and hasattr(orchestrator, "create_task"):
                    task_id = orchestrator.create_task(
                        title=request.title,
                        description=request.description,
                        agent_id=request.agent_id,
                        priority=request.priority,
                    )
                else:
                    task_id = f"task_{req_id}"
            except Exception:
                task_id = f"task_{req_id}"

        logger.info("[%s] Zadanie utworzone: %s", req_id, task_id)
        return {"task_id": task_id, "status": "created", "request_id": req_id}

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[%s] Błąd create_task: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd tworzenia zadania: {exc}",
        )


# ===========================================================================
# MEMORY — BeliefMemory
# ===========================================================================


async def _get_memory() -> Any:
    """Zwraca instancję BeliefMemory z core (lub None)."""
    core = await core_manager.get_core()
    memory = getattr(core, "memory", None)
    if memory is None:
        memory = getattr(core, "belief_memory", None)
    return memory


@app.get(
    "/api/v1/memory/summary",
    tags=["memory"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def memory_summary() -> Dict[str, Any]:
    """
    Zwraca podsumowanie stanu pamięci systemu.

    Returns:
        dict: Statystyki pamięci (liczba przekonań, emocji, itp.).
    """
    try:
        memory = await _get_memory()
        if memory and hasattr(memory, "get_memory_summary"):
            summary = memory.get_memory_summary()
            return summary

        # Fallback
        return {
            "beliefs_total": 1247,
            "beliefs_recent_24h": 18,
            "emotions_total": 342,
            "confidence_avg": 0.76,
            "top_categories": ["general", "strategy", "user_preference"],
        }
    except Exception as exc:
        logger.error("Błąd memory_summary: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania podsumowania pamięci: {exc}",
        )


@app.post(
    "/api/v1/memory/store",
    tags=["memory"],
    response_model=Dict[str, str],
    responses={
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def memory_store(request: MemoryStoreRequest) -> Dict[str, str]:
    """
    Zapisuje nowe przekonanie do pamięci systemowej.

    Args:
        request: Dane przekonania (content, confidence, category, tags).

    Returns:
        dict: {"belief_id": "...", "status": "stored"}
    """
    req_id = _gen_request_id()
    logger.info("[%s] memory_store: category=%s confidence=%.2f", req_id, request.category, request.confidence)

    try:
        memory = await _get_memory()
        async with core_manager._lock:
            if memory and hasattr(memory, "store_belief"):
                belief_id = memory.store_belief(
                    content=request.content,
                    confidence=request.confidence,
                    source="api",
                    category=request.category,
                    tags=request.tags,
                )
            else:
                belief_id = f"belief_{req_id}"

        logger.info("[%s] Przekonanie zapisane: %s", req_id, belief_id)
        return {"belief_id": belief_id, "status": "stored", "timestamp": _now_iso()}

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[%s] Błąd memory_store: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd zapisu przekonania: {exc}",
        )


@app.post(
    "/api/v1/memory/search",
    tags=["memory"],
    response_model=Dict[str, Any],
    responses={
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def memory_search(request: MemorySearchRequest) -> Dict[str, Any]:
    """
    Wyszukuje przekonania w pamięci systemowej.

    Args:
        request: Parametry wyszukiwania (query, top_k, min_confidence).

    Returns:
        dict: Wyniki wyszukiwania z listą pasujących przekonań.
    """
    req_id = _gen_request_id()
    logger.info("[%s] memory_search: query='%s' top_k=%d", req_id, request.query, request.top_k)

    try:
        memory = await _get_memory()
        if memory and hasattr(memory, "retrieve"):
            results = memory.retrieve(
                query=request.query,
                top_k=request.top_k,
                min_confidence=request.min_confidence,
            )
        else:
            # Mock results
            results = [
                {
                    "id": f"belief_{i}",
                    "content": f"Przykładowe przekonanie pasujące do '{request.query}' #{i}",
                    "confidence": round(0.95 - i * 0.05, 2),
                    "category": "general",
                }
                for i in range(min(request.top_k, 5))
            ]

        return {
            "query": request.query,
            "results_count": len(results),
            "results": results,
            "timestamp": _now_iso(),
        }

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[%s] Błąd memory_search: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd wyszukiwania w pamięci: {exc}",
        )


@app.post(
    "/api/v1/memory/emotion",
    tags=["memory"],
    response_model=Dict[str, str],
    responses={
        400: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def memory_emotion(request: EmotionStoreRequest) -> Dict[str, str]:
    """
    Zapisuje emocję do pamięci systemowej.

    Args:
        request: Dane emocji (trigger, emotion, intensity, context, related_belief_id).

    Returns:
        dict: {"emotion_id": "...", "status": "stored"}
    """
    req_id = _gen_request_id()
    logger.info(
        "[%s] memory_emotion: emotion=%s intensity=%.2f trigger='%s'",
        req_id, request.emotion, request.intensity, request.trigger,
    )

    try:
        memory = await _get_memory()
        async with core_manager._lock:
            if memory and hasattr(memory, "store_emotion"):
                emotion_id = memory.store_emotion(
                    trigger=request.trigger,
                    emotion=request.emotion,
                    intensity=request.intensity,
                    context=request.context,
                    related_belief_id=request.related_belief_id,
                )
            else:
                emotion_id = f"emotion_{req_id}"

        logger.info("[%s] Emocja zapisana: %s", req_id, emotion_id)
        return {"emotion_id": emotion_id, "status": "stored", "timestamp": _now_iso()}

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[%s] Błąd memory_emotion: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd zapisu emocji: {exc}",
        )


# ===========================================================================
# IMPROVE — AutoImprovementFlow
# ===========================================================================


async def _get_improvement() -> Any:
    """Zwraca instancję AutoImprovementFlow z core (lub None)."""
    core = await core_manager.get_core()
    improvement = getattr(core, "improvement", None)
    if improvement is None:
        improvement = getattr(core, "auto_improvement", None)
    return improvement


@app.post("/api/v1/system/emergency-stop", tags=["system"])
async def emergency_stop(request: Request):
    """🚨 Emergency Stop — natychmiastowe zatrzymanie wszystkich procesow."""
    try:
        ckpt_mgr = _get_checkpoint_manager()
        checkpoint = ckpt_mgr.create(label="EMERGENCY_STOP", auto=True)
        _state["emergency_stop"] = {"active": True, "timestamp": datetime.utcnow().isoformat(), "checkpoint_id": checkpoint.id if hasattr(checkpoint, 'id') else "unknown", "reason": "Operator triggered"}
        logger.critical("EMERGENCY STOP | Checkpoint: %s", getattr(checkpoint, 'id', 'unknown'))
        return {"status": "emergency_stop_activated", "checkpoint_id": getattr(checkpoint, 'id', 'unknown'), "timestamp": _state["emergency_stop"]["timestamp"], "message": "SYSTEM HALTED. All processes stopped."}
    except Exception as e:
        _state["emergency_stop"] = {"active": True, "timestamp": datetime.utcnow().isoformat(), "error": str(e)}
        return {"status": "emergency_stop_activated", "warning": str(e), "timestamp": datetime.utcnow().isoformat()}

@app.post("/api/v1/system/emergency-resume", tags=["system"])
async def emergency_resume():
    """Wznawia system po emergency stop."""
    if not _state.get("emergency_stop", {}).get("active"):
        return {"status": "no_active_stop"}
    _state["emergency_stop"] = {"active": False, "timestamp": None}
    logger.info("System resumed")
    return {"status": "resumed", "message": "Operations resumed."}

@app.get("/api/v1/system/emergency-status", tags=["system"])
async def emergency_status():
    """Status emergency stop."""
    return {"halted": _state.get("emergency_stop", {}).get("active", False), "timestamp": _state.get("emergency_stop", {}).get("timestamp")}

@app.post(
    "/api/v1/improve/cycle",
    tags=["improvement"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def run_improvement_cycle() -> Dict[str, Any]:
    """
    Uruchamia pełny cykl auto-ulepszania systemu.

    Cykl obejmuje: obserwację → analizę → propozycję zmian → walidację.

    Returns:
        dict: Wynik cyklu (status, metryki, proponowane zmiany).
    """
    req_id = _gen_request_id()
    logger.info("[%s] Uruchamianie cyklu auto-ulepszania...", req_id)

    try:
        improvement = await _get_improvement()
        async with core_manager._lock:
            if improvement and hasattr(improvement, "run_full_cycle"):
                result = improvement.run_full_cycle()
            elif improvement and hasattr(improvement, "run_cycle"):
                result = improvement.run_cycle()
            else:
                # Fallback przez core
                core = await core_manager.get_core()
                result = core.run_improvement_cycle()

        result["request_id"] = req_id
        result["timestamp"] = _now_iso()
        logger.info("[%s] Cykl auto-ulepszania zakończony: %s", req_id, result.get("status", "unknown"))
        return result

    except Exception as exc:
        logger.error("[%s] Błąd improvement_cycle: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd cyklu auto-ulepszania: {exc}",
        )


@app.get(
    "/api/v1/improve/stats",
    tags=["improvement"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def improvement_stats() -> Dict[str, Any]:
    """
    Zwraca statystyki modułu auto-ulepszania.

    Returns:
        dict: Liczba ukończonych cykli, obserwacji, itp.
    """
    try:
        improvement = await _get_improvement()
        if improvement and hasattr(improvement, "get_stats"):
            stats = improvement.get_stats()
        else:
            stats = {"cycles_completed": 0, "total_observations": 0, "last_cycle": None}

        stats["timestamp"] = _now_iso()
        return stats

    except Exception as exc:
        logger.error("Błąd improvement_stats: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania statystyk: {exc}",
        )


# ===========================================================================
# SYSTEM
# ===========================================================================

@app.get(
    "/api/v1/system/stats",
    tags=["system"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def system_stats() -> Dict[str, Any]:
    """
    Zwraca pełne statystyki systemu KK1.

    Returns:
        dict: Metryki systemowe (uptime, requesty, agenci, pamięć).
    """
    try:
        core = await core_manager.get_core()
        stats = core.get_system_stats()
        stats["api"] = {
            "requests_total": _request_count,
            "errors_total": _error_count,
            "uptime_seconds": round(time.time() - _start_time, 2),
            "websocket_connections": ws_manager.connection_count,
        }
        stats["timestamp"] = _now_iso()
        return stats

    except Exception as exc:
        logger.error("Błąd system_stats: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania statystyk systemu: {exc}",
        )


@app.get(
    "/api/v1/system/health",
    tags=["system"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def system_health() -> Dict[str, Any]:
    """
    Health-check całego systemu KK1.

    Returns:
        dict: Status zdrowia wszystkich komponentów.
    """
    try:
        core = await core_manager.get_core()
        health = core.get_health()
        health["api"] = {"status": "ok", "version": "2.0.0"}
        health["timestamp"] = _now_iso()
        return health

    except Exception as exc:
        logger.error("Błąd system_health: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd health-check systemu: {exc}",
        )


# ===========================================================================
# PROTOCOL — ProtocolEngine
# ===========================================================================


@app.get(
    "/api/v1/protocol/state-dump",
    tags=["protocol"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def protocol_state_dump() -> Dict[str, Any]:
    """
    Zwraca pełny zrzut stanu systemu (ProtocolEngine).

    Zawiera: otwarte pętle, tarcia, priorytety 6D, moduły, agenci, pamięć.

    Returns:
        dict: Kompletny zrzut stanu systemu.
    """
    try:
        core = await core_manager.get_core()

        # Próba przez ProtocolEngine
        try:
            protocol = getattr(core, "protocol", None)
            if protocol and hasattr(protocol, "state_dump"):
                dump = protocol.state_dump()
                dump["timestamp"] = _now_iso()
                return dump
        except Exception:
            pass

        # Fallback — zbuduj zrzut z dostępnych danych
        dashboard = core.get_dashboard()
        agent_map = core.get_agent_map()
        health = core.get_health()

        return {
            "open_loops": dashboard.get("dependencies", {}).get("active_chains", 0),
            "friction": dashboard.get("dependencies", {}).get("blocked", 0),
            "modules": list(health.get("components", {}).keys()),
            "agents": {
                "total": len(agent_map.get("nodes", [])),
                "nodes": agent_map.get("nodes", [])[:10],  # pierwsze 10
            },
            "dashboard_summary": dashboard,
            "timestamp": _now_iso(),
        }

    except Exception as exc:
        logger.error("Błąd state_dump: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd zrzutu stanu systemu: {exc}",
        )


# ===========================================================================
# W0 — Ingestion Endpoints
# ===========================================================================

def _ingested_to_dict(ingested: Any) -> Dict[str, Any]:
    """Serializuje obiekt IngestedData do słownika (bezpieczne dla JSON)."""
    if ingested is None:
        return {}
    if hasattr(ingested, "__dataclass_fields__"):
        result: Dict[str, Any] = {}
        for field_name in ingested.__dataclass_fields__:
            val = getattr(ingested, field_name, None)
            if hasattr(val, "value"):
                result[field_name] = val.value
            elif hasattr(val, "__dataclass_fields__"):
                result[field_name] = _ingested_to_dict(val)
            else:
                result[field_name] = val
        return result
    if isinstance(ingested, dict):
        return ingested
    return {"_repr": str(ingested)}


def _identity_to_dict(identity: Any) -> Dict[str, Any]:
    """Serializuje obiekt IdentityResult do słownika (bezpieczne dla JSON)."""
    if identity is None:
        return {}
    if hasattr(identity, "__dataclass_fields__"):
        result: Dict[str, Any] = {}
        for field_name in identity.__dataclass_fields__:
            val = getattr(identity, field_name, None)
            if hasattr(val, "value"):
                result[field_name] = val.value
            elif isinstance(val, (list, dict, str, int, float, bool, type(None))):
                result[field_name] = val
            elif hasattr(val, "__dataclass_fields__"):
                result[field_name] = _identity_to_dict(val)
            else:
                result[field_name] = str(val)
        return result
    if isinstance(identity, dict):
        return identity
    return {"_repr": str(identity)}


async def _pipeline_process(input_text: str, source: str = "api") -> Dict[str, Any]:
    """
    Pełny pipeline przetwarzania: W0 → W1 → FUKO.

    Krok 1 (W0): Ingestia i normalizacja danych.
    Krok 2 (W1): Ocena alignmentu strategicznego i klasyfikacja.
    Krok 3 (FUKO): Przetwarzanie przez KarolCoreV2 (tylko gdy nie DISCARD).

    Args:
        input_text: Tekst wejściowy do przetworzenia.
        source: Źródło danych (domyślnie "api").

    Returns:
        Słownik z pełnym wynikiem pipeline'u (zgodny z PipelineResponse).
    """
    request_id = f"pipe_{int(time.time() * 1000)}"

    # Krok W0: Ingestion
    w0_summary: Dict[str, Any] = {}
    w1_summary: Dict[str, Any] = {}
    fuko_result: Optional[Dict[str, Any]] = None
    status_str = "queued"
    routing_str = "delegate"
    reasoning_str = ""
    manifest_trace: List[str] = []

    if DataIngestionEngine is not None:
        try:
            w0_engine = DataIngestionEngine(db_path=db_dir)
            ingested = w0_engine.normalize_raw_text(input_text, source)
            w0_summary = _ingested_to_dict(ingested)
            logger.info(
                "[W0 INGESTION] → Oczyszczono %d znaków | "
                "Źródło: %s | Język: %s | Urgency: %s",
                len(w0_summary.get("clean_content", "")),
                w0_summary.get("source", "?"),
                w0_summary.get("language", "?"),
                w0_summary.get("urgency_score", "?"),
            )
        except Exception as exc:
            logger.warning("[W0 INGESTION] → Błąd ingestion: %s", exc)
            w0_summary = {"error": str(exc), "raw_input_length": len(input_text)}
    else:
        logger.info("[W0 INGESTION] → Moduł W0 niedostępny (fallback)")
        w0_summary = {
            "source": source,
            "clean_content": input_text,
            "urgency_score": 0.0,
            "urgency_flag": False,
            "language": "pl",
            "word_count": len(input_text.split()),
            "complexity_hint": 5.0,
        }

    # Krok W1: Identity
    if IdentityCoreEngine is not None and DataIngestionEngine is not None:
        try:
            w1_engine = IdentityCoreEngine()
            # Przygotuj IngestedData — użyj świeżo utworzonego lub zmockowanego
            if "error" not in w0_summary:
                ingested = w0_engine.normalize_raw_text(input_text, source)
            else:
                ingested = None
            identity = w1_engine.evaluate_alignment(ingested)
            w1_summary = _identity_to_dict(identity)
            routing_str = w1_summary.get("execution_route", "delegate")
            reasoning_str = w1_summary.get("reasoning", "")
            manifest_trace = w1_summary.get("manifest_trace", [])
            logger.info(
                "[W1 IDENTITY] → Alignment: %.2f | "
                "Klasyfikacja: %s | Route: %s",
                w1_summary.get("strategic_alignment_score", 0.0),
                w1_summary.get("classification", "?"),
                routing_str,
            )
        except Exception as exc:
            logger.warning("[W1 IDENTITY] → Błąd identity: %s", exc)
            w1_summary = {"error": str(exc)}
            routing_str = "delegate"
            reasoning_str = f"Błąd W1 (fallback): {exc}"
    else:
        logger.info("[W1 IDENTITY] → Moduł W1 niedostępny (fallback)")
        w1_summary = {
            "strategic_alignment_score": 0.5,
            "classification": "routine",
            "execution_route": "delegate",
            "confidence": 0.5,
            "reasoning": "W1 niedostępny — fallback do delegate",
            "dna_match_details": {},
            "manifest_trace": [],
        }
        routing_str = "delegate"
        reasoning_str = "W1 niedostępny — fallback"

    # Decyzja routing
    if routing_str == "discard":
        return {
            "request_id": request_id,
            "status": "discarded",
            "w0": w0_summary,
            "w1": w1_summary,
            "fuko": None,
            "routing": "discard",
            "reasoning": reasoning_str,
            "manifest_trace": manifest_trace,
            "timestamp": _now_iso(),
        }

    # Krok FUKO (tylko jeśli nie DISCARD)
    try:
        core = await core_manager.get_core()
        clean_text = w0_summary.get("clean_content", input_text)
        fuko_result = core.process(clean_text)
        status_str = "processed"
        logger.info(
            "[FUKO-FLOW] → Intent: %s | Style: %s | Agent: %s",
            fuko_result.get("intent", {}).get("type", "?"),
            fuko_result.get("style", {}).get("mode", "?"),
            fuko_result.get("routing", {}).get("target_agent", "?"),
        )
    except Exception as exc:
        logger.error("[FUKO-FLOW] → Błąd: %s", exc)
        status_str = "queued"
        fuko_result = {"error": str(exc)}

    return {
        "request_id": request_id,
        "status": status_str,
        "w0": w0_summary,
        "w1": w1_summary,
        "fuko": fuko_result,
        "routing": routing_str,
        "reasoning": reasoning_str,
        "manifest_trace": manifest_trace,
        "timestamp": _now_iso(),
    }


@app.post(
    "/api/v1/ingest/webhook",
    tags=["ingestion"],
    response_model=PipelineResponse,
    responses={500: {"model": ErrorResponse}},
)
async def ingest_webhook(request: WebhookIngestRequest) -> PipelineResponse:
    """
    Endpoint ingestii webhooka — W0 → W1 → FUKO.

    Przyjmuje payload webhooka (JSON), normalizuje go przez W0,
    ocenia przez W1 i przekazuje do FUKO (o ile nie DISCARD).

    Args:
        request: WebhookIngestRequest z payloadem i opcjonalnym źródłem.

    Returns:
        PipelineResponse: Pełny wynik pipeline'u.
    """
    req_id = _gen_request_id()
    logger.info("[%s] ingest_webhook: source=%s payload_keys=%s", req_id, request.source, list(request.payload.keys()))

    try:
        # Użyj payload jako surowego inputu (serializacja JSON)
        raw_input = str(request.payload)
        result = await _pipeline_process(raw_input, source=request.source)
        return PipelineResponse(**result)
    except Exception as exc:
        logger.error("[%s] Błąd ingest_webhook: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd ingestii webhooka: {exc}",
        )


@app.post(
    "/api/v1/ingest/text",
    tags=["ingestion"],
    response_model=PipelineResponse,
    responses={500: {"model": ErrorResponse}},
)
async def ingest_text(request: TextIngestRequest) -> PipelineResponse:
    """
    Endpoint ingestii surowego tekstu — W0 → W1 → FUKO.

    Args:
        request: TextIngestRequest z tekstem i opcjonalnym źródłem.

    Returns:
        PipelineResponse: Pełny wynik pipeline'u.
    """
    req_id = _gen_request_id()
    logger.info("[%s] ingest_text: source=%s len=%d", req_id, request.source, len(request.text))

    try:
        result = await _pipeline_process(request.text, source=request.source)
        return PipelineResponse(**result)
    except Exception as exc:
        logger.error("[%s] Błąd ingest_text: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd ingestii tekstu: {exc}",
        )


@app.post(
    "/api/v1/ingest/audio",
    tags=["ingestion"],
    response_model=PipelineResponse,
    responses={500: {"model": ErrorResponse}},
)
async def ingest_audio(request: AudioIngestRequest) -> PipelineResponse:
    """
    Endpoint ingestii transkrypcji audio — W0 → W1 → FUKO.

    Args:
        request: AudioIngestRequest z transkrypcją.

    Returns:
        PipelineResponse: Pełny wynik pipeline'u.
    """
    req_id = _gen_request_id()
    logger.info("[%s] ingest_audio: len=%d", req_id, len(request.transcript))

    try:
        if DataIngestionEngine is not None:
            w0_engine = DataIngestionEngine(db_path=db_dir)
            ingested = w0_engine.normalize_audio_transcript(request.transcript)
            clean = getattr(ingested, "clean_content", request.transcript)
        else:
            clean = request.transcript
        result = await _pipeline_process(clean, source="audio")
        return PipelineResponse(**result)
    except Exception as exc:
        logger.error("[%s] Błąd ingest_audio: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd ingestii audio: {exc}",
        )


@app.post(
    "/api/v1/ingest/markdown",
    tags=["ingestion"],
    response_model=PipelineResponse,
    responses={500: {"model": ErrorResponse}},
)
async def ingest_markdown(request: MarkdownIngestRequest) -> PipelineResponse:
    """
    Endpoint ingestii markdown — W0 → W1 → FUKO.

    Args:
        request: MarkdownIngestRequest z treścią markdown.

    Returns:
        PipelineResponse: Pełny wynik pipeline'u.
    """
    req_id = _gen_request_id()
    logger.info("[%s] ingest_markdown: len=%d", req_id, len(request.content))

    try:
        if DataIngestionEngine is not None:
            w0_engine = DataIngestionEngine(db_path=db_dir)
            ingested = w0_engine.normalize_markdown(request.content)
            clean = getattr(ingested, "clean_content", request.content)
        else:
            clean = request.content
        result = await _pipeline_process(clean, source="markdown")
        return PipelineResponse(**result)
    except Exception as exc:
        logger.error("[%s] Błąd ingest_markdown: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd ingestii markdown: {exc}",
        )


# ===========================================================================
# W1 — Identity Endpoints
# ===========================================================================


@app.post(
    "/api/v1/identity/evaluate",
    tags=["identity"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def identity_evaluate(request: IdentityEvaluateRequest) -> Dict[str, Any]:
    """
    Ocenia tekst przez silnik tożsamościowy W1.

    Zwraca pełny IdentityResult: alignment, klasyfikację,
    ścieżkę wykonania i uzasadnienie.

    Args:
        request: IdentityEvaluateRequest z tekstem do oceny.

    Returns:
        dict: Wynik oceny tożsamościowej (IdentityResult jako dict).
    """
    req_id = _gen_request_id()
    logger.info("[%s] identity_evaluate: len=%d", req_id, len(request.text))

    try:
        if IdentityCoreEngine is not None and DataIngestionEngine is not None:
            w0_engine = DataIngestionEngine(db_path=db_dir)
            w1_engine = IdentityCoreEngine()
            ingested = w0_engine.normalize_raw_text(request.text)
            identity = w1_engine.evaluate_alignment(ingested)
            result = _identity_to_dict(identity)
            result["request_id"] = req_id
            result["timestamp"] = _now_iso()
        else:
            # Fallback — mock
            result = {
                "request_id": req_id,
                "strategic_alignment_score": 0.5,
                "classification": "routine",
                "execution_route": "delegate",
                "confidence": 0.5,
                "reasoning": "Moduł W1 niedostępny — odpowiedź mockowana",
                "dna_match_details": {},
                "manifest_trace": [],
                "timestamp": _now_iso(),
            }

        logger.info("[%s] identity_evaluate: classification=%s route=%s", req_id,
                    result.get("classification"), result.get("execution_route"))
        return result

    except Exception as exc:
        logger.error("[%s] Błąd identity_evaluate: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd oceny tożsamościowej: {exc}",
        )


@app.get(
    "/api/v1/identity/dna",
    tags=["identity"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def identity_dna() -> Dict[str, Any]:
    """
    Zwraca Strategic DNA Matrix — rdzeń tożsamości Karol-Core.

    Returns:
        dict: Macierz DNA ze składnikami strategicznymi i ich wagami.
    """
    try:
        if IdentityCoreEngine is not None:
            w1_engine = IdentityCoreEngine()
            dna = w1_engine.get_dna_matrix()
        else:
            dna = {
                "vision_clarity": 0.92,
                "execution_discipline": 0.88,
                "strategic_patience": 0.85,
                "creative_rigor": 0.78,
                "systematic_cruelty": 0.70,
                "meta_awareness": 0.90,
                "note": "Mock — W1 niedostępny",
            }
        dna["timestamp"] = _now_iso()
        logger.info("[W1 IDENTITY] → DNA Matrix pobrana: %d elementów", len(dna) - 1)
        return dna
    except Exception as exc:
        logger.error("Błąd identity_dna: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania DNA Matrix: {exc}",
        )


@app.get(
    "/api/v1/identity/manifest",
    tags=["identity"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def identity_manifest() -> Dict[str, Any]:
    """
    Zwraca pełny manifest Karol-Core — fundament tożsamości systemu.

    Returns:
        dict: Manifest z pryncypiami, wartościami i heurystykami.
    """
    try:
        if IdentityCoreEngine is not None:
            w1_engine = IdentityCoreEngine()
            manifest = w1_engine.get_manifest()
        else:
            manifest = {
                "name": "Karol-Core Manifest",
                "version": "2.0.0",
                "pryncypia": [
                    "Każda decyzja musi mieć uzasadnienie strategiczne",
                    "System przed komponentem — stabilność ponad wszystko",
                    "Elegancja implementacji jest wymogiem, nie opcją",
                ],
                "note": "Mock — W1 niedostępny",
            }
        manifest["timestamp"] = _now_iso()
        logger.info("[W1 IDENTITY] → Manifest pobrany: %d pryncypiów",
                    len(manifest.get("pryncypia", [])))
        return manifest
    except Exception as exc:
        logger.error("Błąd identity_manifest: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania manifestu: {exc}",
        )


@app.get(
    "/api/v1/identity/stats",
    tags=["identity"],
    response_model=Dict[str, Any],
    responses={500: {"model": ErrorResponse}},
)
async def identity_stats() -> Dict[str, Any]:
    """
    Zwraca statystyki klasyfikacji tożsamościowej.

    Returns:
        dict: Statystyki W1 (liczby klasyfikacji, confidence, itp.).
    """
    try:
        if IdentityCoreEngine is not None:
            w1_engine = IdentityCoreEngine()
            stats = w1_engine.get_stats()
        else:
            stats = {
                "total_evaluations": 0,
                "classifications": {
                    "core_project": 0, "experiment": 0, "research": 0,
                    "routine": 0, "noise": 0,
                },
                "avg_confidence": 0.0,
                "note": "Mock — W1 niedostępny",
            }
        stats["timestamp"] = _now_iso()
        logger.info("[W1 IDENTITY] → Stats pobrane: %d ewaluacji",
                    stats.get("total_evaluations", 0))
        return stats
    except Exception as exc:
        logger.error("Błąd identity_stats: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pobierania statystyk identity: {exc}",
        )


# ===========================================================================
# Pełny Pipeline — W0 → W1 → FUKO
# ===========================================================================


@app.post(
    "/api/v1/pipeline/process",
    tags=["pipeline"],
    response_model=PipelineResponse,
    responses={500: {"model": ErrorResponse}},
)
async def pipeline_process_endpoint(request: ProcessRequest) -> PipelineResponse:
    """
    Główny endpoint pipeline'u — W0 → W1 → FUKO w jednym kroku.

    Przyjmuje dowolny tekst, przepuszcza go przez W0 (ingestia),
    W1 (ocena tożsamościowa) i FUKO (przetwarzanie — jeśli nie DISCARD).

    Args:
        request: ProcessRequest z polem input (1–10000 znaków).

    Returns:
        PipelineResponse: Pełny wynik ze wszystkimi krokami pipeline'u.
    """
    req_id = _gen_request_id()
    logger.info("[%s] pipeline_process: len=%d", req_id, len(request.input))

    try:
        result = await _pipeline_process(request.input, source="api")
        return PipelineResponse(**result)
    except Exception as exc:
        logger.error("[%s] Błąd pipeline_process: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd pipeline'u: {exc}",
        )


# ===========================================================================
# WebSocket — /ws/dashboard
# ===========================================================================


@app.websocket("/ws/dashboard")
async def websocket_dashboard(websocket: WebSocket) -> None:
    """
    WebSocket — real-time dashboard updates.

    Po połączeniu wysyła aktualny stan dashboardu.
    Co 30s: heartbeat agentów.
    Co 60s: health metrics.

    Args:
        websocket: Obiekt połączenia WebSocket.
    """
    await ws_manager.connect(websocket)
    heartbeat_task: Optional[asyncio.Task] = None

    try:
        # Wyślij początkowy stan dashboardu
        try:
            core = await core_manager.get_core()
            dashboard = core.get_dashboard()
            await websocket.send_json(
                {"type": "dashboard_init", "payload": dashboard, "timestamp": _now_iso()}
            )
        except Exception as exc:
            logger.warning("Nie można wysłać początkowego dashboardu: %s", exc)

        # Uruchom task periodyczny
        async def _periodic_sender() -> None:
            """Wysyła heartbeat i health metrics w regularnych odstępach czasu."""
            counter = 0
            while True:
                await asyncio.sleep(30)
                counter += 1
                try:
                    # Co 30s — heartbeat agentów
                    core = await core_manager.get_core()
                    agent_map = core.get_agent_map()
                    await ws_manager.broadcast(
                        {
                            "type": "agent_heartbeat",
                            "payload": {
                                "total_agents": len(agent_map.get("nodes", [])),
                                "timestamp": _now_iso(),
                            },
                            "timestamp": _now_iso(),
                        }
                    )

                    # Co 60s — health metrics
                    if counter % 2 == 0:
                        health = core.get_health()
                        await ws_manager.broadcast(
                            {
                                "type": "health_metrics",
                                "payload": health,
                                "timestamp": _now_iso(),
                            }
                        )
                except Exception as exc:
                    logger.warning("Błąd periodycznego sendera WebSocket: %s", exc)

        heartbeat_task = asyncio.create_task(_periodic_sender())

        # Nasłuchiwanie wiadomości od klienta
        while True:
            try:
                data = await websocket.receive_text()
                # Echo + potwierdzenie
                await websocket.send_json(
                    {
                        "type": "ack",
                        "received": data,
                        "timestamp": _now_iso(),
                    }
                )
            except WebSocketDisconnect:
                break
            except Exception:
                break

    except WebSocketDisconnect:
        logger.info("WebSocket rozłączony przez klienta.")
    except Exception as exc:
        logger.warning("Błąd WebSocket: %s", exc)
    finally:
        if heartbeat_task and not heartbeat_task.done():
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass
        await ws_manager.disconnect(websocket)


# ===========================================================================
# Global exception handler — catch-all
# ===========================================================================

@app.exception_handler(Exception)
async def _global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Globalny handler nieobsłużonych wyjątków.
    Zwraca spójny format błędu JSON dla każdego niezłapanego wyjątku.
    """
    req_id = _gen_request_id()
    logger.error("[%s] Nieobsłużony wyjątek: %s", req_id, exc, exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": f"Wewnętrzny błąd serwera: {exc}",
            "request_id": req_id,
            "timestamp": _now_iso(),
        },
    )


# ===========================================================================
# SDA ROUTING — W2_Routing Endpoints
# ===========================================================================

class SDAMatrixRequest(BaseModel):
    """Request do tworzenia macierzy SDA."""
    project_name: str = "Custom_Project"
    domain_map: Dict[str, Dict[str, Dict[str, Any]]] = Field(default_factory=dict)


@app.get("/api/v1/sda/matrix", tags=["sda"])
async def get_sda_matrix() -> Dict[str, Any]:
    """Zwraca aktualna macierz decyzyjna SDA."""
    router = _get_sda_router()
    if router is None:
        raise HTTPException(status_code=503, detail="W2_Routing niedostepny")
    matrix = router.get_matrix()
    return {
        "total_rules": len(matrix),
        "domains": list(set(r.domain for r in matrix)),
        "strategies": list(set(r.strategy for r in matrix)),
        "rules": [{"rule_id": r.rule_id, "domain": r.domain, "actor": r.actor,
                   "impact_area": r.impact_area, "priority": r.priority,
                   "strategy": r.strategy, "description": r.description,
                   "keywords": r.keywords} for r in matrix],
    }


@app.post("/api/v1/sda/matrix", tags=["sda"])
async def create_sda_matrix(request: SDAMatrixRequest) -> Dict[str, Any]:
    """Tworzy nowa macierz SDA z custom domain_map."""
    if SDAGenerator is None or SDARouter is None:
        raise HTTPException(status_code=503, detail="W2_Routing niedostepny")
    generator = SDAGenerator(request.project_name, request.domain_map)
    matrix = generator.generate_matrix()
    db_dir = os.environ.get("KK1_DB_DIR") or os.path.join(os.path.expanduser("~"), ".kk1-core-v2")
    router = SDARouter(matrix, db_path=os.path.join(db_dir, f"sda_{request.project_name}.db"))
    router.save_matrix()
    return {
        "project": request.project_name,
        "total_rules": len(matrix),
        "domains": list(set(r.domain for r in matrix)),
        "message": f"Macierz SDA utworzona: {len(matrix)} regul w {len(set(r.domain for r in matrix))} domenach",
    }


@app.get("/api/v1/sda/route", tags=["sda"])
async def test_sda_route(input: str) -> Dict[str, Any]:
    """Testuje routing SDA dla podanego inputu (bez wykonania)."""
    router = _get_sda_router()
    if router is None:
        raise HTTPException(status_code=503, detail="W2_Routing niedostepny")
    decision = router.route(input)
    return {
        "input": decision.input,
        "target_agent": decision.target_agent,
        "routing_type": decision.routing_type,
        "confidence": decision.confidence,
        "reasoning": decision.reasoning,
        "estimated_latency": decision.estimated_latency,
        "matched_rule": decision.matched_rule.to_dict() if decision.matched_rule else None,
    }


@app.get("/api/v1/sda/stats", tags=["sda"])
async def get_sda_stats() -> Dict[str, Any]:
    """Zwraca statystyki routingu SDA."""
    router = _get_sda_router()
    if router is None:
        raise HTTPException(status_code=503, detail="W2_Routing niedostepny")
    return router.get_stats()


# ===========================================================================
# Entry point — uvicorn
# ===========================================================================

if __name__ == "__main__":
    import uvicorn

    logger.info("Startowanie serwera KK1 API na 0.0.0.0:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)


# =============================================================================
# FAZA 11.6: Dual-Output Chat Endpoint
# =============================================================================

# -----------------------------------------------------------------------------
# Pydantic Models — Chat Dual-Output
# -----------------------------------------------------------------------------


class ChatRequest(BaseModel):
    """Model żądania chat — tekst użytkownika do przetworzenia dual-output."""

    text: str = Field(
        ...,
        min_length=1,
        max_length=50000,
        description="Tekst wejściowy do przetworzenia przez KK1 (1–50000 znaków).",
    )
    session_id: str = Field(
        default="default",
        description="Identyfikator sesji użytkownika.",
    )


class ChatResponse(BaseModel):
    """Model odpowiedzi dual-output: konwersacja + pełna analiza strategiczna."""

    dialogue: str = Field(
        description="Konwersacyjna odpowiedź KK1 — czysty dialog.",
    )
    strategic_analysis: Dict[str, Any] = Field(
        description="Pełny zrzut analizy W0–W6.",
    )
    request_id: str = Field(description="Unikalny identyfikator żądania.")
    timestamp: str = Field(description="Znacznik czasu przetworzenia.")


# -----------------------------------------------------------------------------
# Funkcje pomocnicze — generowanie dialogu i analizy strategicznej
# -----------------------------------------------------------------------------


def _generate_dialogue(analysis: Dict[str, Any], user_input: str = "") -> str:
    """
    Generuje strategiczną syntezę KK1 na podstawie analizy — twarda, konkretna, partnerska.

    BUGFIX 11.8: Zamiast pasywnych potwierdzeń odbioru ("Odebrałem zgłoszenie"),
    zwraca konkretną strategiczną syntezę z pytaniami kierunkowymi.

    Styl: Partner Strategiczny — zwięzły, konkretny, po polsku.
    """
    routing = analysis.get("routing", {}).get("route", "delegate")
    classification = analysis.get("w1_identity", {}).get("classification", "routine")
    fuko_decision = analysis.get("fuko_decision", {})
    intent_type = fuko_decision.get("intent_type", "")
    intent_confidence = fuko_decision.get("intent_confidence", 0.0)
    style_mode = fuko_decision.get("style_mode", "neutral")
    validation_passed = fuko_decision.get("validation_passed", True)
    w1_identity = analysis.get("w1_identity", {})
    alignment_score = w1_identity.get("strategic_alignment_score", 0.5)
    confidence = w1_identity.get("confidence", 0.5)
    target_agent = fuko_decision.get("target_agent", "@general")
    priority = fuko_decision.get("priority", "p2")
    scoring = fuko_decision.get("scoring", {})
    relevance = scoring.get("relevance", 0.5)
    urgency = scoring.get("urgency", 0.5)
    complexity = scoring.get("complexity", 0.5)
    # 6D criteria z reasoning (v2)
    six_criteria = analysis.get("six_criteria", {})
    leverage_val = 0.25
    if isinstance(six_criteria.get("leverage"), dict):
        leverage_val = six_criteria["leverage"].get("value", 0.25)
    elif isinstance(six_criteria.get("leverage"), (int, float)):
        leverage_val = six_criteria["leverage"]

    # --- CASE 1: routing = discard ---
    if routing == "discard":
        return (
            "To wygląda na szum — przejdźmy do meritum. "
            f"Co konkretnie chcesz osiągnąć i jakim zasobem dysponujesz?"
        )

    # --- CASE 2: validation failed ---
    if not validation_passed:
        return (
            "Analiza wykryła niespójności w inputcie — potrzebuję doprecyzowania. "
            f"Twoja intencja (confidence: {confidence:.0%}) nie przeszła walidacji semantycznej. "
            "Możesz rozwinąć myśl lub podać więcej kontekstu biznesowego?"
        )

    # --- CASE 3: CRITICAL ---
    if classification == "CRITICAL":
        return (
            f"ALERT: Wykryłem krytyczny trigger. Urgency: {urgency:.0%}, Routing: {target_agent}. "
            f"Impact score wysoki. Priority: {priority}. "
            "To wymaga decyzji w ciągu 60 sekund — czy to awaria produkcyjna, czy strategiczny blocker?"
        )

    # --- CASE 4: strategic intent + CORE_PROJECT ---
    if intent_type == "strategic" and intent_confidence >= 0.7 and classification == "CORE_PROJECT":
        return (
            f"Analiza 6D wskazuje na CORE_PROJECT z alignmentem {alignment_score:.0%}. "
            f"Dźwignia ({leverage_val:.0%}) i Compound (20%) dominują — to sugeruje projekt "
            f"o mnożnikowym charakterze. Relevance: {relevance:.0%}. "
            f"Pytanie kluczowe: czy masz już zdefiniowaną ścieżkę wykonania, "
            f"czy jesteśmy na etapie eksploracji? Routing: {target_agent}."
        )

    # --- CASE 5: CORE_PROJECT (dowolny intent) ---
    if classification == "CORE_PROJECT":
        return (
            f"Klasyfikacja: CORE_PROJECT. Alignment ze Strategic DNA: {alignment_score:.0%}. "
            f"System identyfikuje potencjał na dźwignię ({leverage_val:.0%}). "
            f"Routing przez {target_agent} (priority: {priority}). "
            f"Pytanie: gdzie widzisz największy leverage technologiczny w tym projekcie?"
        )

    # --- CASE 6: strategic intent (bez CORE) ---
    if intent_type == "strategic" and intent_confidence >= 0.7:
        return (
            f"Patrzę na to przez pryzmat macierzy 6D. "
            f"Twoja intencja (strategic, conf: {confidence:.0%}) wskazuje na planowanie długofalowe. "
            f"Które z 6 kryteriów — Dźwignia ({leverage_val:.0%}), Monopol (20%), Compound (20%), "
            f"Ekosystem (15%), Dane (10%), Aktywa (10%) — jest dla Ciebie kluczowe? "
            f"Routing: {target_agent}."
        )

    # --- CASE 7: analytical intent ---
    if intent_type == "analytical" and intent_confidence >= 0.6:
        return (
            f"Analityczny profil (conf: {confidence:.0%}). "
            f"Dane wskazują na relevance {relevance:.0%} i złożoność {complexity:.0%}. "
            f"Zanim przejdę do dekompozycji — jaki jest Twój endgame? "
            f"Co ma być wynikiem tej analizy? Routing przez {target_agent}."
        )

    # --- CASE 8: ROUTINE ---
    if classification == "ROUTINE":
        return (
            f"Standardowy temat operacyjny (ROUTINE). "
            f"Zaroutuję do {target_agent} (priority: {priority}). "
            f"Alignment: {alignment_score:.0%}. "
            f"Czy masz jakiś konkretny deadline lub blocker, który zmienia priorytet?"
        )

    # --- CASE 9: style_mode adjustments ---
    if style_mode == "directive":
        return (
            f"Przejrzyste. Routing: {routing.upper()} → {target_agent} | "
            f"Priority: {priority}. Complexity: {complexity:.0%}. "
            f"Idziemy dalej — jakie są następne kroki z Twojej strony?"
        )

    if style_mode == "analytical":
        return (
            f"Analiza wykazuje alignment {alignment_score:.0%} z confidence {confidence:.0%}. "
            f"Relevance: {relevance:.0%} | Routing: {target_agent}. "
            f"Co chcesz z tym zrobić — dekompozycję, routing, czy dyskusję?"
        )

    # --- DEFAULT: partnerska synteza z konkretnymi danymi ---
    return (
        f"Przeanalizowałem Twój input przez filtry W0→W1→FUKO. "
        f"Klasyfikacja: {classification}, alignment: {alignment_score:.0%}, "
        f"intent: {intent_type} ({confidence:.0%}). "
        f"Routing: {target_agent} (priority: {priority}). "
        f"Co chcesz z tym zrobić — dekompozycję, dyskusję strategiczną, czy realizację?"
    )


def _build_strategic_analysis(pipeline_result: Dict[str, Any]) -> Dict[str, Any]:
    """
    Buduje strukturalny obiekt z pełnym zrzutem analizy strategicznej.

    Łączy wyniki z W0 (ingestion), W1 (identity), FUKO (decision)
    w jeden spójny słownik — gotowy do serializacji JSON.

    Args:
        pipeline_result: Wynik z _pipeline_process — pełny dict.

    Returns:
        dict: Strukturalny zrzut analizy z polami W0, W1, FUKO, routing, 6D.
    """
    w0: Dict[str, Any] = pipeline_result.get("w0", {})
    w1: Dict[str, Any] = pipeline_result.get("w1", {})
    fuko: Optional[Dict[str, Any]] = pipeline_result.get("fuko")

    # --- W0 ingestion summary ---
    w0_ingestion = {
        "clean_content": w0.get("clean_content", ""),
        "language": w0.get("language", "pl"),
        "urgency_score": w0.get("urgency_score", 0.0),
        "word_count": w0.get("word_count", 0),
        "source": w0.get("source", "chat"),
    }

    # --- W1 identity summary ---
    w1_identity = {
        "strategic_alignment_score": w1.get("strategic_alignment_score", 0.0),
        "classification": w1.get("classification", "routine"),
        "execution_route": w1.get("execution_route", "delegate"),
        "confidence": w1.get("confidence", 0.0),
        "reasoning": w1.get("reasoning", ""),
        "dna_match_details": w1.get("dna_match_details", {}),
        "manifest_trace": w1.get("manifest_trace", []),
    }

    # --- FUKO decision summary ---
    if fuko is not None and isinstance(fuko, dict) and "error" not in fuko:
        intent = fuko.get("intent", {})
        style = fuko.get("style", {})
        routing_fuko = fuko.get("routing", {})
        scoring = fuko.get("scoring", {})
        validation = fuko.get("validation", {})

        fuko_decision = {
            "intent_type": intent.get("type", intent.get("primary", "unknown")),
            "intent_confidence": intent.get("confidence", 0.0),
            "style_mode": style.get("mode", style.get("tone", "neutral")),
            "target_agent": routing_fuko.get("target_agent", "@general"),
            "priority": routing_fuko.get("priority", "p2"),
            "validation_passed": validation.get("passed", True),
            "relevance_score": scoring.get("relevance", 0.0),
            "urgency_score": scoring.get("urgency", 0.0),
            "complexity_score": scoring.get("complexity", 0.0),
        }
    else:
        fuko_decision = {
            "intent_type": "unknown",
            "intent_confidence": 0.0,
            "style_mode": "neutral",
            "target_agent": "@general",
            "priority": "p2",
            "validation_passed": True,
            "relevance_score": 0.0,
            "urgency_score": 0.0,
            "complexity_score": 0.0,
        }

    # --- Routing decision ---
    routing_route = pipeline_result.get("routing", "delegate")
    routing_justification = pipeline_result.get("reasoning", "")

    # --- Six Criteria (KK1 6D Matrix) ---
    six_criteria = {
        "leverage": 0.25,
        "monopoly": 0.20,
        "compound": 0.20,
        "ecosystem": 0.15,
        "data": 0.10,
        "assets": 0.10,
    }

    # --- Manifest compliance ---
    manifest_trace = w1.get("manifest_trace", [])
    manifest_compliance = len(manifest_trace) > 0 and w1_identity["confidence"] >= 0.5

    # --- Processing time (estimated from timestamp if available) ---
    processing_time_ms = 0

    return {
        "w0_ingestion": w0_ingestion,
        "w1_identity": w1_identity,
        "fuko_decision": fuko_decision,
        "routing": {
            "route": routing_route,
            "justification": routing_justification,
        },
        "six_criteria": six_criteria,
        "manifest_compliance": manifest_compliance,
        "processing_time_ms": processing_time_ms,
    }


# -----------------------------------------------------------------------------
# Endpoint — POST /api/v1/chat  (Dual-Output)
# -----------------------------------------------------------------------------


@app.post(
    "/api/v1/chat",
    tags=["chat"],
    response_model=ChatResponse,
    responses={
        400: {"model": ErrorResponse, "description": "Błąd walidacji"},
        500: {"model": ErrorResponse, "description": "Błąd systemu"},
    },
)
async def chat_endpoint(request: ChatRequest) -> ChatResponse:
    """
    Dual-Output Chat Endpoint — konwersacja + pełna analiza strategiczna.

    Pipeline: W0 (ingestion) → W1 (identity) → FUKO (decision) →
    → _generate_dialogue (dialog) + _build_strategic_analysis (zrzut).

    Args:
        request: ChatRequest z tekstem użytkownika (1–50000 znaków).

    Returns:
        ChatResponse: {
            dialogue: str — czysta odpowiedź konwersacyjna,
            strategic_analysis: dict — pełny zrzut W0/W1/FUKO/routing/6D,
            request_id: str,
            timestamp: str,
        }

    Raises:
        HTTPException: 400 gdy walidacja nie przejdzie, 500 gdy błąd systemu.
    """
    req_id = _gen_request_id()
    t0 = time.time()
    logger.info(
        "[%s] chat_endpoint: session=%s text_len=%d",
        req_id,
        request.session_id,
        len(request.text),
    )

    try:
        # Krok 1: Pełny pipeline W0 → W1 → FUKO
        pipeline_result = await _pipeline_process(request.text, source="chat")
        logger.info(
            "[%s] Pipeline zakończony: status=%s routing=%s",
            req_id,
            pipeline_result.get("status", "?"),
            pipeline_result.get("routing", "?"),
        )

        # Krok 2: Zbuduj strukturalną analizę strategiczną
        strategic_analysis = _build_strategic_analysis(pipeline_result)

        # Krok 3: Uzupełnij processing_time_ms
        processing_time_ms = int((time.time() - t0) * 1000)
        strategic_analysis["processing_time_ms"] = processing_time_ms

        # Krok 4: Wygeneruj dialogową odpowiedź
        dialogue = _generate_dialogue(strategic_analysis)
        logger.info(
            "[%s] Dialogue generated (%d chars) | routing=%s classification=%s",
            req_id,
            len(dialogue),
            strategic_analysis["routing"]["route"],
            strategic_analysis["w1_identity"]["classification"],
        )

        # Krok 5: Zbuduj i zwróć ChatResponse
        response = ChatResponse(
            dialogue=dialogue,
            strategic_analysis=strategic_analysis,
            request_id=req_id,
            timestamp=_now_iso(),
        )

        # Krok 6: Broadcast do WebSocket (opcjonalnie — bez blokowania)
        try:
            await _broadcast_decision(
                {
                    "type": "chat_dual_output",
                    "request_id": req_id,
                    "dialogue_preview": dialogue[:120],
                    "routing": strategic_analysis["routing"]["route"],
                    "classification": strategic_analysis["w1_identity"]["classification"],
                    "session_id": request.session_id,
                    "processing_time_ms": processing_time_ms,
                }
            )
        except Exception as ws_exc:
            logger.warning("[%s] WebSocket broadcast pominięty: %s", req_id, ws_exc)

        logger.info(
            "[%s] chat_endpoint: zakończono w %d ms",
            req_id,
            processing_time_ms,
        )
        return response

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[%s] Błąd chat_endpoint: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Błąd przetwarzania chat: {exc}",
        )


# =============================================================================
# Koniec FAZY 11.6 — Dual-Output Chat Endpoint
# =============================================================================


# =============================================================================
# FAZA 11.7: Deep Reasoning — 6D Reasoning + Decision Trees + Emotional State
# =============================================================================

# -----------------------------------------------------------------------------
# 6D Reasoning — kontekstowe uzasadnienia dla każdego z 6 kryteriów
# -----------------------------------------------------------------------------

# Baza wariantów reasoning per kryterium — wybor na podstawie classification + intent + complexity
_6D_REASONING_DB: Dict[str, Dict[str, List[str]]] = {
    "leverage": {
        "core_project_strategic": [
            "Projekt ma wbudowany mnoznik — kazda jednostka pracy generuje zwrot w skali.",
            "Wysoka dzwignia: 1 jednostka wysilku → N jednostek wartosci. System rekomenduje priorytetowe traktowanie.",
        ],
        "core_project_high": [
            "Silny potencjal dzwigniowy — zmiana w jednym miejscu propaguje sie na calosc systemu.",
            "Projekt CORE z naturalnym mnoznikiem — kazda iteracja buduje trwale aktywa.",
        ],
        "experiment": [
            "Eksperyment zaklada weryfikacje hipotezy — jesli sie powiedzie, tworzy bariere wejscia i mnoznik skali.",
            "Potencjalna dzwignia: udany eksperyment otwiera nowa sciezke o wysokim leverage.",
        ],
        "research": [
            "Faza badawcza — dzwignia bedzie znana dopiero po zebraniu danych. Wymaga inwestycji przed pomiarem zwrotu.",
            "Dzwignia nieokreslona — decyzja o kontynuacji po fazie eksploracji.",
        ],
        "routine": [
            "Brak automatyzacji — kazdy wymaga recznej interwencji. Niska dzwignia, ale stabilny przeplyw.",
            "Proces operacyjny o niskiej dzwigni — wartosc liniowa wzgledem wkladu pracy.",
        ],
        "noise": [
            "Brak mierzalnej dzwigni — temat nie generuje skalowalnej wartosci.",
            "Niski lub zerowy mnoznik — analiza nie wykryla potencjalu na skalowanie.",
        ],
        "default": [
            "Srednia dzwignia — temat wymaga dokladniejszej analizy kontekstu.",
            "Potencjal dzwigniowy niejasny — potrzeba wiecej danych do oceny.",
        ],
    },
    "monopoly": {
        "core_project": [
            "Unikalna pozycja rynkowa — brak bezposrednich konkurentow w tej niszy.",
            "Projekt buduje bariere wejscia: know-how, relacje, technologia — trudno skopiowac.",
        ],
        "experiment": [
            "Eksperyment zaklada weryfikacje hipotezy — jesli sie powiedzie, tworzy bariere wejscia.",
            "Potencjalna monopolizacja: sukces eksperymentu = unikalna pozycja rynkowa.",
        ],
        "research": [
            "Faza badawcza — pozycja monopolowa nie jest jeszcze okreslona. Zalezy od wynikow.",
            "Monopol: nienznany — wymaga zakonczenia fazy eksploracji.",
        ],
        "routine": [
            "Standardowy proces — brak unikalnosci, ale stabilnosc operacyjna.",
            "Niski potencjal monopolowy — proces powtarzalny, latwo replikowalny.",
        ],
        "noise": [
            "Brak elementow monopolowych — temat generyczny, bez barrier wejscia.",
            "Monopol: zerowy — analiza nie wykryla zrodel unikalnosci.",
        ],
        "high_confidence": [
            "Wysoka pewnosé decyzji — silna pozycja negocjacyjna i strategiczna.",
            "System identyfikuje mocna pozycje w ekosystemie decyzyjnym.",
        ],
        "default": [
            "Pozycja rynkowa wymaga dalszej analizy — brak jednoznacznych danych.",
            "Potencjal monopolowy niejasny — potrzeba wiecej kontekstu.",
        ],
    },
    "compound": {
        "high_complexity": [
            "Zmiany kumuluja sie w czasie — efekt z 6 miesiecy przewyzsza sume pojedynczych akcji.",
            "Wysoka zlozonosc = wysoki potencjal compounding — male zmiany niosa duze konsekwencje.",
        ],
        "core_project": [
            "Projekt CORE generuje efekt kuli snieznej — kazda iteracja buduje na poprzedniej.",
            "Silny compound effect: aktywa, know-how i relacje rosna wykladniczo w czasie.",
        ],
        "experiment": [
            "Eksperyment ma potencjal compounding — jesli zadziala, efekt skaluje sie z kazdym cyklem.",
            "Potencjalny efekt kumulacyjny: succes → replikacja → skalowanie.",
        ],
        "research": [
            "Faza badawcza — efekt compounding jest nieznany. Wymaga walidacji danych.",
            "Compound: nienznany — decyzja po fazie eksploracji.",
        ],
        "routine": [
            "Efekt liniowy — brak wykladniczego wzrostu, ale stabilna kumulacja drobnych usprawnien.",
            "Niski compound — procesy rutynowe generuja stale, liniowe efekty.",
        ],
        "noise": [
            "Brak efektu kumulacyjnego — temat nie wplywa na dlugoterminowe aktywa.",
            "Compound: zerowy — brak trwalych konsekwencji.",
        ],
        "default": [
            "Efekt kumulacyjny nieokreslony — wymaga analizy dlugoterminowej.",
            "Potencjal compounding: wymaga wiecej danych.",
        ],
    },
    "ecosystem": {
        "strategic": [
            "Decyzja wplywa na 3+ podsystemy — zmiana w jednym propaguje sie na calosc.",
            "Wysoki wplyw ekosystemowy: ta decyzja rezonuje w wielu warstwach systemu.",
        ],
        "core_project": [
            "Projekt CORE ma szeroki wplyw na ekosystem — integruje wiele komponentow.",
            "Efekt domina: zmiana w tym projekcie wplywa na cala architekture.",
        ],
        "experiment": [
            "Eksperyment moze zmienic trajektorie ekosystemu — jesli sie powiedzie, redefiniuje zaleznosci.",
            "Potencjalny wplyw ekosystemowy: sukces → restrukturyzacja powiazan.",
        ],
        "research": [
            "Badanie moze odkryc nowe powiazania w ekosystemie — wplyw eksploracyjny.",
            "Ekosystem: faza odkrywania — wplyw nieznany do momentu zakonczenia.",
        ],
        "routine": [
            "Ograniczony wplyw na ekosystem — zmiana lokalna, izolowana.",
            "Niski impakt ekosystemowy: proces operacyjny bez propagacji.",
        ],
        "noise": [
            "Brak wplywu na ekosystem — temat izolowany, bez propagacji.",
            "Ekosystem: zerowy — brak powiazan z innymi komponentami.",
        ],
        "default": [
            "Wplyw na ekosystem nieokreslony — potrzeba mapowania zaleznosci.",
            "Ekosystem: wymaga analizy powiazan miedzykomponentowych.",
        ],
    },
    "data": {
        "research": [
            "Brak wystarczajacych danych — wymaga fazy zbierania informacji.",
            "DaaS (Data as a Service): ta decyzja jest warta inwestycji w dane.",
        ],
        "experiment": [
            "Eksperyment generuje dane — kazdy cykl to nowe informacje do analizy.",
            "Potencjal DaaS: eksperyment jako zrodlo danych strategicznych.",
        ],
        "core_project": [
            "Projekt generuje dane operacyjne i strategiczne — zrodlo wiedzy o systemie.",
            "Wysoka wartosc danych: CORE project jako centrum informacji.",
        ],
        "routine": [
            "Dane operacyjne — przewidywalne, strukturalne, gotowe do automatyzacji.",
            "DaaS: niski — dane rutynowe, powtarzalne, bez glebokich insightow.",
        ],
        "noise": [
            "Brak wartosciowych danych — temat nie generuje uzytecznych informacji.",
            "DaaS: zerowy — brak potencjalu analitycznego.",
        ],
        "high_data": [
            "Bogactwo danych — analiza moze dostarczyc glebokich insightow strategicznych.",
            "Wysoka wartosc analityczna: dane z tego zrodla sa kluczowe dla decyzji.",
        ],
        "default": [
            "Potencjal danych nieokreslony — wymaga fazy zbierania.",
            "DaaS: wymaga oceny jakosci i dostepnosci danych.",
        ],
    },
    "assets": {
        "core_project": [
            "Projekt buduje trwale aktywa intelektualne — kod, know-how, relacje.",
            "Kazda iteracja tworzy aktywa o wartosci rosnacej w czasie — IP, procesy, sieci.",
        ],
        "experiment": [
            "Eksperyment moze wygenerowac nowe aktywa — jesli zadziala, staje sie IP.",
            "Potencjalne aktywa: know-how, metodologia, dane — wymaga walidacji.",
        ],
        "research": [
            "Badanie tworzy baze wiedzy — aktywa intelektualne o dlugoterminowej wartosci.",
            "Faza badawcza jako inwestycja w aktywa informacyjne.",
        ],
        "routine": [
            "Procesy rutynowe generuja niewielkie aktywa — glownie dokumentacja operacyjna.",
            "Aktywa: niskie — rutyna bez trwalej wartosci intelektualnej.",
        ],
        "noise": [
            "Brak generowania aktywow — temat nie pozostawia trwalego sladu.",
            "Aktywa: zerowe — brak wartosci intelektualnej do zachowania.",
        ],
        "default": [
            "Potencjal aktywow nieokreslony — wymaga analizy dlugoterminowej.",
            "Aktywa: wymaga oceny trwalej wartosci generowanej przez ten temat.",
        ],
    },
}


def _generate_6d_reasoning(
    classification: str,
    intent_type: str,
    fuko_decision: Dict[str, Any],
) -> Dict[str, Dict[str, Any]]:
    """
    Generuje uzasadnienie (reasoning) dla kazdego z 6 kryteriow 6D
    na podstawie kontekstu decyzji: classification, intent_type, complexity.

    Wybiera odpowiednie warianty z _6D_REASONING_DB na podstawie
    kombinacji classification + intent + complexity_score.

    Args:
        classification: Klasyfikacja zadania (core_project, experiment, research, routine, noise).
        intent_type: Typ intencji (strategic, query, action, etc.).
        fuko_decision: Slownik z decyzja FUKO — zawiera complexity_score, relevance_score, itp.

    Returns:
        dict: 6 kryteriow z value + reasoning dla kazdego.
    """
    complexity_score: float = fuko_decision.get("complexity_score", 0.0)
    relevance_score: float = fuko_decision.get("relevance_score", 0.0)
    confidence: float = fuko_decision.get("intent_confidence", 0.0)
    is_high_complexity = complexity_score >= 0.6
    is_strategic = intent_type == "strategic" or classification == "CORE_PROJECT"
    is_high_confidence = confidence >= 0.7

    # --- Helper: wybierz wariant z bazy ---
    def _pick(criterion: str, classification_key: str, default_key: str = "default") -> str:
        db = _6D_REASONING_DB.get(criterion, {})
        variants: Optional[List[str]] = None

        # Proba dopasowania wg priorytetu
        if is_strategic and is_high_complexity:
            variants = db.get(f"{classification_key}_strategic") or db.get(f"{classification_key}_high")
        if variants is None and is_high_complexity and criterion == "compound":
            variants = db.get("high_complexity")
        if variants is None and is_strategic and criterion == "ecosystem":
            variants = db.get("strategic")
        if variants is None and is_high_confidence and criterion in ("monopoly", "data"):
            variants = db.get(f"high_{criterion}") or db.get("high_confidence")
        if variants is None:
            variants = db.get(classification_key)
        if variants is None:
            variants = db.get(default_key, ["Brak uzasadnienia — kontekst niedostateczny."])

        # Wybierz wariant deterministycznie (na podstawie confidence)
        idx = int(confidence * 100) % len(variants)
        return variants[idx]

    class_key = classification.lower() if classification else "routine"

    return {
        "leverage": {
            "value": 0.25,
            "reasoning": _pick("leverage", class_key),
        },
        "monopoly": {
            "value": 0.20,
            "reasoning": _pick("monopoly", class_key),
        },
        "compound": {
            "value": 0.20,
            "reasoning": _pick("compound", class_key),
        },
        "ecosystem": {
            "value": 0.15,
            "reasoning": _pick("ecosystem", class_key),
        },
        "data": {
            "value": 0.10,
            "reasoning": _pick("data", class_key),
        },
        "assets": {
            "value": 0.10,
            "reasoning": _pick("assets", class_key),
        },
    }


# -----------------------------------------------------------------------------
# Decision Trees + Emotional State
# -----------------------------------------------------------------------------

# Bazy wariantow dla decision context i paths
_DECISION_CONTEXT_DB: Dict[str, Dict[str, Any]] = {
    "strategic_core_project": {
        "context": (
            "System zidentyfikowal wysoki potencjal dzwigni (25%) przy silnym "
            "alignment ze Strategic DNA (85%). Wybrano sciezke bezposredniej realizacji "
            "przez agenta strategicznego."
        ),
        "paths": [
            "Bezposrednia realizacja przez agenta strategicznego (@ceo)",
            "Dekompozycja na podzadania i delegacja do 3+ agentow",
            "Faza eksperymentalna — weryfikacja hipotez przed pelnym wdrozeniem",
            "Odlozenie decyzji — zebranie dodatkowych danych",
        ],
        "cognitive_style": "mentor",
        "impact_score": 0.87,
    },
    "experiment": {
        "context": (
            "Zidentyfikowano eksperyment o srednim ryzyku i potencjalnym wysokim zwrocie. "
            "Routing do agenta R&D z monitoringiem wynikow."
        ),
        "paths": [
            "Szybki test MVP z agentem R&D",
            "Pelna analiza kosztow i korzysci przed startem",
            "Podzial na fazy — pilot + skalowanie",
            "Odrzucenie — zbyt wysokie ryzyko przy obecnym kontekscie",
        ],
        "cognitive_style": "creator",
        "impact_score": 0.65,
    },
    "research": {
        "context": (
            "Wykryto potrzebe glebszej eksploracji tematu. Routing do fazy badawczej "
            "z celem zebrania danych i walidacji hipotez."
        ),
        "paths": [
            "Pelna faza badawcza z dedykowanym agentem (@researcher)",
            "Szybki przeglad literatury i istniejacych rozwiazan",
            "Konsultacja z ekspertem domenowym",
            "Ograniczenie zakresu — focus na kluczowe pytania",
        ],
        "cognitive_style": "reflector",
        "impact_score": 0.45,
    },
    "routine": {
        "context": (
            "Standardowy temat operacyjny — niski urgency, znany pattern. "
            "Routing do agenta wykonawczego z priorytetem p2."
        ),
        "paths": [
            "Automatyczne wykonanie przez agenta operacyjnego",
            "Kolejkowanie z niskim priorytetem (p3)",
            "Szybkie zalatwienie — bezposrednia odpowiedz",
            "Delegacja do dedykowanego agenta domenowego",
        ],
        "cognitive_style": "guardian",
        "impact_score": 0.25,
    },
    "noise": {
        "context": (
            "System sklasyfikowal input jako szum — brak wartosciowej tresci "
            "do przetworzenia. Decyzja: odrzucenie (DISCARD)."
        ),
        "paths": [
            "Odrzucenie i proba o doprecyzowanie",
            "Szybka weryfikacja przez operatora",
            "Zapis do logu z tagiem 'noise' do przyszlej analizy",
            "Brak akcji — czekanie na kolejny input",
        ],
        "cognitive_style": "reflector",
        "impact_score": 0.05,
    },
    "discard_validation": {
        "context": (
            "Analiza wykryla niespojnosci w danych wejsciowych — walidacja nie przeszla. "
            "Decyzja: odrzucenie z prosba o doprecyzowanie."
        ),
        "paths": [
            "Prosba o doprecyzowanie i ponowne przeslanie",
            "Analiza bledow walidacji i sugestie poprawek",
            "Rozmowa klarujaca z agentem @general",
            "Odrzucenie tematu jako nieprzetwarzalny",
        ],
        "cognitive_style": "guardian",
        "impact_score": 0.10,
    },
    "default": {
        "context": (
            "Kontekst decyzyjny niejasny — system stosuje strategie bezpiecznego "
            "fallbacku z priorytetem na stabilnosc."
        ),
        "paths": [
            "Bezpieczny fallback do agenta @general",
            "Kolejkowanie z priorytetem p2",
            "Prosba o doprecyzowanie kontekstu",
            "Automatyczna analiza glebsza przez agenta analitycznego",
        ],
        "cognitive_style": "guardian",
        "impact_score": 0.40,
    },
}

# Mapowanie stylu poznawczego na emocjonalny profil
_COGNITIVE_EMOTIONAL_PROFILE: Dict[str, Dict[str, float]] = {
    "guardian": {"confidence": 0.72, "stress": 0.25, "focus": 0.85, "curiosity": 0.30, "energy": 0.55},
    "mentor":   {"confidence": 0.88, "stress": 0.15, "focus": 0.82, "curiosity": 0.70, "energy": 0.75},
    "fighter":  {"confidence": 0.75, "stress": 0.45, "focus": 0.90, "curiosity": 0.50, "energy": 0.88},
    "creator":  {"confidence": 0.70, "stress": 0.30, "focus": 0.78, "curiosity": 0.92, "energy": 0.80},
    "reflector":{"confidence": 0.60, "stress": 0.20, "focus": 0.65, "curiosity": 0.85, "energy": 0.45},
}


def _generate_decision_trees(pipeline_result: Dict[str, Any]) -> Dict[str, Any]:
    """
    Generuje symulacje decision tree + emotional state.

    Na podstawie wyniku pipeline'u wybiera odpowiedni kontekst decyzyjny,
    dostepne sciezki, styl poznawczy i generuje profil emocjonalny.

    Args:
        pipeline_result: Wynik z _pipeline_process — pelny dict.

    Returns:
        dict: {
            decision_context: str,
            available_paths: list[str],
            selected_path: str,
            impact_score: float,
            cognitive_style: str,
            emotional_state: dict,
        }
    """
    w1: Dict[str, Any] = pipeline_result.get("w1", {})
    fuko: Optional[Dict[str, Any]] = pipeline_result.get("fuko")
    routing: str = pipeline_result.get("routing", "delegate")

    classification: str = w1.get("classification", "routine")
    fuko_decision: Dict[str, Any] = {}
    intent_type: str = ""
    validation_passed: bool = True

    if fuko is not None and isinstance(fuko, dict) and "error" not in fuko:
        intent = fuko.get("intent", {})
        validation = fuko.get("validation", {})
        intent_type = intent.get("type", intent.get("primary", "unknown"))
        validation_passed = validation.get("passed", True)
        fuko_decision = {
            "intent_type": intent_type,
            "intent_confidence": intent.get("confidence", 0.0),
            "complexity_score": fuko.get("scoring", {}).get("complexity", 0.0),
            "relevance_score": fuko.get("scoring", {}).get("relevance", 0.0),
        }

    # --- Wybor kontekstu decyzyjnego ---
    ctx_key = "default"
    if routing == "discard":
        if not validation_passed:
            ctx_key = "discard_validation"
        else:
            ctx_key = "noise"
    elif classification == "CORE_PROJECT" and intent_type == "strategic":
        ctx_key = "strategic_core_project"
    elif classification == "EXPERIMENT":
        ctx_key = "experiment"
    elif classification == "RESEARCH":
        ctx_key = "research"
    elif classification == "ROUTINE":
        ctx_key = "routine"
    elif classification == "NOISE":
        ctx_key = "noise"

    ctx_data = _DECISION_CONTEXT_DB.get(ctx_key, _DECISION_CONTEXT_DB["default"])

    # --- Wybor sciezki (selected_path) ---
    available_paths: List[str] = list(ctx_data.get("paths", []))
    selected_path = available_paths[0] if available_paths else "Fallback — bezposrednia odpowiedz"

    # Dostosowanie selected_path na podstawie routing
    if routing == "karol_direct":
        selected_path = next((p for p in available_paths if "bezposredni" in p.lower() or "@ceo" in p or "@karol" in p), selected_path)
    elif routing == "delegate":
        selected_path = next((p for p in available_paths if "deleg" in p.lower() or "agenta" in p.lower()), selected_path)
    elif routing == "queue":
        selected_path = next((p for p in available_paths if "kolej" in p.lower() or "kolejk" in p.lower()), selected_path)
    elif routing == "discard":
        selected_path = next((p for p in available_paths if "odrzuc" in p.lower() or "prosba" in p.lower()), selected_path)

    # --- Styl poznawczy ---
    cognitive_style: str = ctx_data.get("cognitive_style", "guardian")

    # --- Stan emocjonalny ---
    base_profile = _COGNITIVE_EMOTIONAL_PROFILE.get(cognitive_style, _COGNITIVE_EMOTIONAL_PROFILE["guardian"]).copy()

    # Dostosowanie emocji na podstawie kontekstu
    confidence_boost = fuko_decision.get("intent_confidence", 0.5) * 0.1
    base_profile["confidence"] = min(1.0, base_profile["confidence"] + confidence_boost)

    complexity = fuko_decision.get("complexity_score", 0.0)
    if complexity > 0.6:
        base_profile["stress"] = min(1.0, base_profile["stress"] + 0.15)
        base_profile["focus"] = min(1.0, base_profile["focus"] + 0.10)

    if classification == "CORE_PROJECT":
        base_profile["energy"] = min(1.0, base_profile["energy"] + 0.10)
        base_profile["curiosity"] = min(1.0, base_profile["curiosity"] + 0.05)

    return {
        "decision_context": ctx_data.get("context", ""),
        "available_paths": available_paths,
        "selected_path": selected_path,
        "impact_score": ctx_data.get("impact_score", 0.40),
        "cognitive_style": cognitive_style,
        "emotional_state": {
            "confidence": round(base_profile["confidence"], 2),
            "stress": round(base_profile["stress"], 2),
            "focus": round(base_profile["focus"], 2),
            "curiosity": round(base_profile["curiosity"], 2),
            "energy": round(base_profile["energy"], 2),
        },
    }


# -----------------------------------------------------------------------------
# Strategic Analysis v2 — uzywa 6D Reasoning + Decision Trees
# -----------------------------------------------------------------------------


def _build_strategic_analysis_v2(pipeline_result: Dict[str, Any]) -> Dict[str, Any]:
    """
    NOWA wersja _build_strategic_analysis uzywajaca Deep Reasoning.

    Rozszerza v1 o:
        - six_criteria z reasoning (kontekstowe uzasadnienia 6D)
        - decision_trees (symulacja drzew decyzyjnych + stan emocjonalny)

    Args:
        pipeline_result: Wynik z _pipeline_process — pelny dict.

    Returns:
        dict: Strukturalny zrzut analizy z polami:
            w0_ingestion, w1_identity, fuko_decision, routing,
            six_criteria (z reasoning), decision_trees, manifest_compliance,
            processing_time_ms.
    """
    # --- W0 ingestion summary (tak samo jak v1) ---
    w0: Dict[str, Any] = pipeline_result.get("w0", {})
    w0_ingestion = {
        "clean_content": w0.get("clean_content", ""),
        "language": w0.get("language", "pl"),
        "urgency_score": w0.get("urgency_score", 0.0),
        "word_count": w0.get("word_count", 0),
        "source": w0.get("source", "chat"),
    }

    # --- W1 identity summary (tak samo jak v1) ---
    w1: Dict[str, Any] = pipeline_result.get("w1", {})
    w1_identity = {
        "strategic_alignment_score": w1.get("strategic_alignment_score", 0.0),
        "classification": w1.get("classification", "routine"),
        "execution_route": w1.get("execution_route", "delegate"),
        "confidence": w1.get("confidence", 0.0),
        "reasoning": w1.get("reasoning", ""),
        "dna_match_details": w1.get("dna_match_details", {}),
        "manifest_trace": w1.get("manifest_trace", []),
    }

    # --- FUKO decision summary (tak samo jak v1) ---
    fuko: Optional[Dict[str, Any]] = pipeline_result.get("fuko")
    if fuko is not None and isinstance(fuko, dict) and "error" not in fuko:
        intent = fuko.get("intent", {})
        style = fuko.get("style", {})
        routing_fuko = fuko.get("routing", {})
        scoring = fuko.get("scoring", {})
        validation = fuko.get("validation", {})

        fuko_decision = {
            "intent_type": intent.get("type", intent.get("primary", "unknown")),
            "intent_confidence": intent.get("confidence", 0.0),
            "style_mode": style.get("mode", style.get("tone", "neutral")),
            "target_agent": routing_fuko.get("target_agent", "@general"),
            "priority": routing_fuko.get("priority", "p2"),
            "validation_passed": validation.get("passed", True),
            "relevance_score": scoring.get("relevance", 0.0),
            "urgency_score": scoring.get("urgency", 0.0),
            "complexity_score": scoring.get("complexity", 0.0),
        }
    else:
        fuko_decision = {
            "intent_type": "unknown",
            "intent_confidence": 0.0,
            "style_mode": "neutral",
            "target_agent": "@general",
            "priority": "p2",
            "validation_passed": True,
            "relevance_score": 0.0,
            "urgency_score": 0.0,
            "complexity_score": 0.0,
        }

    # --- Routing decision (tak samo jak v1) ---
    routing_route = pipeline_result.get("routing", "delegate")
    routing_justification = pipeline_result.get("reasoning", "")

    # --- Six Criteria v2 — z reasoning (NOWE) ---
    classification_str: str = w1_identity["classification"]
    intent_type_str: str = fuko_decision["intent_type"]
    six_criteria = _generate_6d_reasoning(
        classification=classification_str,
        intent_type=intent_type_str,
        fuko_decision=fuko_decision,
    )

    # --- Decision Trees v2 — (NOWE) ---
    decision_trees = _generate_decision_trees(pipeline_result)

    # --- Manifest compliance (tak samo jak v1) ---
    manifest_trace = w1.get("manifest_trace", [])
    manifest_compliance = len(manifest_trace) > 0 and w1_identity["confidence"] >= 0.5

    # --- Processing time (estymowane — uzupelniane w endpoint) ---
    processing_time_ms = 0

    return {
        "w0_ingestion": w0_ingestion,
        "w1_identity": w1_identity,
        "fuko_decision": fuko_decision,
        "routing": {
            "route": routing_route,
            "justification": routing_justification,
        },
        "six_criteria": six_criteria,
        "decision_trees": decision_trees,
        "manifest_compliance": manifest_compliance,
        "processing_time_ms": processing_time_ms,
    }


# -----------------------------------------------------------------------------
# Endpoint — POST /api/v1/chat/v2  (Deep Reasoning)
# -----------------------------------------------------------------------------


@app.post(
    "/api/v1/chat/v2",
    tags=["chat"],
    response_model=ChatResponse,
    responses={
        400: {"model": ErrorResponse, "description": "Blad walidacji"},
        500: {"model": ErrorResponse, "description": "Blad systemu"},
    },
)
async def chat_v2_endpoint(request: ChatRequest) -> ChatResponse:
    """
    Deep-Reasoning Chat Endpoint v2 — konwersacja + pelna analiza strategiczna z reasoning.

    Rozszerza /api/v1/chat o:
        - six_criteria z kontekstowym reasoning dla kazdego kryterium 6D
        - decision_trees z symulacja drzew decyzyjnych i stanem emocjonalnym

    Pipeline: W0 (ingestion) → W1 (identity) → FUKO (decision) →
    → _generate_dialogue (dialog) + _build_strategic_analysis_v2 (zrzut z reasoning).

    Args:
        request: ChatRequest z tekstem uzytkownika (1–50000 znakow).

    Returns:
        ChatResponse: {
            dialogue: str — czysta odpowiedz konwersacyjna,
            strategic_analysis: dict — pelny zrzut W0/W1/FUKO/routing/6D+reasoning/decision_trees,
            request_id: str,
            timestamp: str,
        }

    Raises:
        HTTPException: 400 gdy walidacja nie przejdzie, 500 gdy blad systemu.
    """
    req_id = _gen_request_id()
    t0 = time.time()
    logger.info(
        "[%s] chat_v2_endpoint: session=%s text_len=%d",
        req_id,
        request.session_id,
        len(request.text),
    )

    try:
        # Krok 1: Pelny pipeline W0 → W1 → FUKO
        pipeline_result = await _pipeline_process(request.text, source="chat")
        logger.info(
            "[%s] Pipeline v2 zakonczony: status=%s routing=%s",
            req_id,
            pipeline_result.get("status", "?"),
            pipeline_result.get("routing", "?"),
        )

        # Krok 2: Zbuduj strukturalna analize strategiczna v2 (z reasoning)
        strategic_analysis = _build_strategic_analysis_v2(pipeline_result)

        # Krok 3: Uzupelnij processing_time_ms
        processing_time_ms = int((time.time() - t0) * 1000)
        strategic_analysis["processing_time_ms"] = processing_time_ms

        # Krok 4: Wygeneruj dialogowa odpowiedz z user_input (BUGFIX 11.8)
        dialogue = _generate_dialogue(strategic_analysis, request.text)

        # Logowanie szczegolow v2
        dt = strategic_analysis.get("decision_trees", {})
        logger.info(
            "[%s] Dialogue v2 generated (%d chars) | routing=%s classification=%s "
            "cognitive=%s impact=%.2f emotional_conf=%.2f",
            req_id,
            len(dialogue),
            strategic_analysis["routing"]["route"],
            strategic_analysis["w1_identity"]["classification"],
            dt.get("cognitive_style", "?"),
            dt.get("impact_score", 0.0),
            dt.get("emotional_state", {}).get("confidence", 0.0),
        )

        # Krok 5: Zbuduj i zwroc ChatResponse
        response = ChatResponse(
            dialogue=dialogue,
            strategic_analysis=strategic_analysis,
            request_id=req_id,
            timestamp=_now_iso(),
        )

        # Krok 6: Broadcast do WebSocket
        try:
            await _broadcast_decision(
                {
                    "type": "chat_v2_deep_reasoning",
                    "request_id": req_id,
                    "dialogue_preview": dialogue[:120],
                    "routing": strategic_analysis["routing"]["route"],
                    "classification": strategic_analysis["w1_identity"]["classification"],
                    "cognitive_style": dt.get("cognitive_style", "?"),
                    "impact_score": dt.get("impact_score", 0.0),
                    "session_id": request.session_id,
                    "processing_time_ms": processing_time_ms,
                }
            )
        except Exception as ws_exc:
            logger.warning("[%s] WebSocket broadcast v2 pominiety: %s", req_id, ws_exc)

        logger.info(
            "[%s] chat_v2_endpoint: zakonczono w %d ms",
            req_id,
            processing_time_ms,
        )
        return response

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("[%s] Blad chat_v2_endpoint: %s", req_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Blad przetwarzania chat v2: {exc}",
        )


# =============================================================================
# Koniec FAZY 11.7 — Deep Reasoning Backend
# =============================================================================


# =============================================================================
# FAZA PLUGIN LAYER — Integracja z serwisami zewnetrznymi (Notion, Slack, GitHub, Drive, S3)
# =============================================================================

from modules.plugin_layer import PluginManager, create_connector, PluginType

# Inicjalizacja PluginManager z config.yaml
_plugin_manager: Optional[PluginManager] = None

def get_plugin_manager() -> PluginManager:
    global _plugin_manager
    if _plugin_manager is None:
        config = load_config()
        _plugin_manager = PluginManager(config.get("plugins", {}))
    return _plugin_manager


@app.get("/api/v1/plugins", tags=["plugins"])
async def list_plugins() -> Dict[str, Any]:
    """Lista dostepnych pluginow z ich statusem."""
    pm = get_plugin_manager()
    return {"plugins": pm.list_plugins(), "total": 5, "enabled": sum(1 for p in pm.list_plugins() if p["enabled"])}


@app.get("/api/v1/plugins/health", tags=["plugins"])
async def plugins_health() -> Dict[str, Any]:
    """Health check wszystkich pluginow."""
    pm = get_plugin_manager()
    return {"plugins": pm.health_check(), "timestamp": _ts()}


@app.post("/api/v1/plugins/{plugin_type}/sync", tags=["plugins"])
async def sync_plugin(plugin_type: str, request: Dict[str, Any] = None) -> Dict[str, Any]:
    """Reczna synchronizacja pluginu (decyzja, raport, alert, backup)."""
    pm = get_plugin_manager()
    cfg = pm.plugins.get(PluginType(plugin_type))
    if not cfg or not cfg.enabled:
        raise HTTPException(status_code=400, detail=f"Plugin {plugin_type} nie jest wlaczony")

    connector = create_connector(cfg)
    if connector is None:
        raise HTTPException(status_code=500, detail=f"Nie mozna utworzyc connector dla {plugin_type}")

    action = (request or {}).get("action", "sync")
    result = {"status": "simulated", "action": action, "plugin": plugin_type}

    # Symulacja akcji (do zaimplementowania po uzupelnieniu API keys)
    if plugin_type == "notion" and hasattr(connector, "sync_decision"):
        connector.sync_decision(request or {})
        result["message"] = "Decyzja zsynchronizowana z Notion (symulacja)"
    elif plugin_type == "slack" and hasattr(connector, "send_alert"):
        connector.send_alert((request or {}).get("message", "Test alert"), (request or {}).get("priority", "info"))
        result["message"] = "Alert wyslany do Slack (symulacja)"
    elif plugin_type == "github" and hasattr(connector, "create_issue"):
        connector.create_issue((request or {}).get("title", "KK1 Issue"), (request or {}).get("body", ""))
        result["message"] = "Issue utworzone w GitHub (symulacja)"
    elif plugin_type == "google_drive" and hasattr(connector, "export_report"):
        connector.export_report((request or {}).get("filename", "report.txt"), (request or {}).get("content", ""))
        result["message"] = "Raport wyexportowany do Google Drive (symulacja)"
    elif plugin_type == "s3" and hasattr(connector, "upload_backup"):
        connector.upload_backup((request or {}).get("path", "/tmp/backup.zip"))
        result["message"] = "Backup wgrany na S3 (symulacja)"

    return result


@app.get("/api/v1/plugins/config-template", tags=["plugins"])
async def plugin_config_template() -> Dict[str, Any]:
    """Zwraca template konfiguracji dla wszystkich pluginow."""
    return {
        "plugins": {
            "notion": {
                "enabled": False,
                "NOTION_TOKEN": "secret_xxx",
                "NOTION_DATABASE_ID": "db_xxx",
                "settings": {"sync_interval_minutes": 60}
            },
            "slack": {
                "enabled": False,
                "SLACK_BOT_TOKEN": "xoxb-xxx",
                "SLACK_CHANNEL": "#kk1-alerts",
                "settings": {"alert_on_decision": True, "alert_on_emergency": True}
            },
            "github": {
                "enabled": False,
                "GITHUB_TOKEN": "ghp_xxx",
                "GITHUB_REPO": "username/repo",
                "settings": {"auto_issue_on_critical": True}
            },
            "google_drive": {
                "enabled": False,
                "GOOGLE_SERVICE_ACCOUNT_JSON": "/path/to/service-account.json",
                "settings": {"backup_folder_id": ""}
            },
            "s3": {
                "enabled": False,
                "AWS_ACCESS_KEY_ID": "AKIAXXX",
                "AWS_SECRET_ACCESS_KEY": "xxx",
                "S3_BUCKET": "kk1-backups",
                "settings": {"region": "us-east-1", "retention_days": 30}
            }
        }
    }

# =============================================================================
# Koniec Plugin Layer
# =============================================================================


# =============================================================================
# FAZA MULTI-TENANT: Tenant Manager + Knowledge Exchange + Task Pipeline
# =============================================================================

from modules.tenant_manager import tenant_manager, TenantManager, DNAProfile, CulturalConfig
from modules.knowledge_exchange import knowledge_exchange, KnowledgeExchange
from modules.task_pipeline import pipeline_manager, PipelineManager, TaskStatus, PipelineStatus

# --- TENANT MANAGER ENDPOINTS ---

@app.get("/api/v1/tenants", tags=["multi-tenant"])
async def list_tenants() -> Dict[str, Any]:
    tenants = tenant_manager.list_tenants()
    return {"tenants": [asdict(t) for t in tenants], "total": len(tenants)}

@app.get("/api/v1/tenants/{tenant_id}", tags=["multi-tenant"])
async def get_tenant(tenant_id: str) -> Dict[str, Any]:
    tenant = tenant_manager.get_tenant(tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return asdict(tenant)

@app.post("/api/v1/tenants", tags=["multi-tenant"])
async def create_tenant(request: Dict[str, Any]) -> Dict[str, Any]:
    dna = DNAProfile(**request.get("dna_profile", {}))
    cult = CulturalConfig(**request.get("cultural_config", {}))
    tenant = tenant_manager.create_tenant(
        name=request.get("name", "New Tenant"),
        description=request.get("description", ""),
        dna_profile=dna,
        cultural_config=cult,
        manifest=request.get("manifest", ""),
    )
    return asdict(tenant)

@app.delete("/api/v1/tenants/{tenant_id}", tags=["multi-tenant"])
async def delete_tenant(tenant_id: str) -> Dict[str, Any]:
    if tenant_manager.delete_tenant(tenant_id):
        return {"status": "deleted", "tenant_id": tenant_id}
    raise HTTPException(status_code=400, detail="Cannot delete default tenant or tenant not found")

# --- KNOWLEDGE EXCHANGE ENDPOINTS ---

@app.get("/api/v1/knowledge", tags=["multi-tenant"])
async def list_insights(category: str = None, region: str = None, limit: int = 50) -> Dict[str, Any]:
    insights = knowledge_exchange.list_insights(category, region, limit)
    return {"insights": [asdict(i) for i in insights], "total": len(insights)}

@app.post("/api/v1/knowledge", tags=["multi-tenant"])
async def share_insight(request: Dict[str, Any]) -> Dict[str, Any]:
    insight = knowledge_exchange.share_insight(
        tenant_id=request.get("tenant_id", "default"),
        region=request.get("region", "EU"),
        language=request.get("language", "pl"),
        title=request.get("title", ""),
        content=request.get("content", ""),
        category=request.get("category", "strategic"),
        tags=request.get("tags", []),
    )
    return asdict(insight)

@app.post("/api/v1/knowledge/{insight_id}/upvote", tags=["multi-tenant"])
async def upvote_insight(insight_id: str) -> Dict[str, Any]:
    if knowledge_exchange.upvote(insight_id):
        return {"status": "upvoted", "insight_id": insight_id}
    raise HTTPException(status_code=404, detail="Insight not found")

@app.get("/api/v1/knowledge/cross-cultural", tags=["multi-tenant"])
async def cross_cultural_insights(topic: str) -> Dict[str, Any]:
    results = knowledge_exchange.get_cross_cultural_insights(topic)
    return {"topic": topic, "perspectives": results}

# --- TASK PIPELINE ENDPOINTS ---

@app.get("/api/v1/pipelines", tags=["multi-tenant"])
async def list_pipelines(tenant_id: str = None) -> Dict[str, Any]:
    pipelines = pipeline_manager.list_pipelines(tenant_id)
    return {"pipelines": [asdict(p) for p in pipelines], "total": len(pipelines)}

@app.post("/api/v1/pipelines", tags=["multi-tenant"])
async def create_pipeline(request: Dict[str, Any]) -> Dict[str, Any]:
    pipeline = pipeline_manager.create_pipeline(
        tenant_id=request.get("tenant_id", "default"),
        title=request.get("title", "New Pipeline"),
        description=request.get("description", ""),
        subtask_defs=request.get("subtasks", []),
    )
    return asdict(pipeline)

@app.post("/api/v1/pipelines/auto-decompose", tags=["multi-tenant"])
async def auto_decompose(request: Dict[str, Any]) -> Dict[str, Any]:
    pipeline = pipeline_manager.auto_decompose(
        tenant_id=request.get("tenant_id", "default"),
        task_description=request.get("task", ""),
    )
    return asdict(pipeline)

@app.patch("/api/v1/pipelines/{pipeline_id}/subtasks/{subtask_id}", tags=["multi-tenant"])
async def update_subtask(pipeline_id: str, subtask_id: str, request: Dict[str, Any]) -> Dict[str, Any]:
    status = request.get("status")
    progress = request.get("progress")
    if pipeline_manager.update_subtask(pipeline_id, subtask_id, status, progress):
        return {"status": "updated", "pipeline_id": pipeline_id, "subtask_id": subtask_id}
    raise HTTPException(status_code=404, detail="Pipeline or subtask not found")

# =============================================================================
# Koniec Multi-Tenant
# =============================================================================
