#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
KK1-CORE v2.0 — META_AUDITOR: Meta-Audyt i Ochrona Tożsamości AGI Karola
================================================================================

Moduł W6 — System samorefleksji, drift detection i mechanizmy failsafe.

    „Zmieniam systemy, zanim zmienią mnie."
    — Manifest AGI Karola

Ten moduł pilnuje, aby 47 agentów KK1-Core nie odeszło od Strategic DNA.
Działa jak patrol bezpieczeństwa: co 5-15 min skanuje zdrowie agentów,
wychwytuje dryf stylistyczny, semantyczny i wydajnościowy — i jeśli
trzeba, zamraża podejrzanego agenta zanim zrobi coś głupiego.

Architektura:
    FukoAuditor         — patrol bezpieczeństwa (health, drift, failsafe)
    MetaDecisionEngine  — spojrzenie z lotu ptaka na cały system

Zależności: tylko stdlib (sqlite3, json, hashlib, datetime, typing, dataclasses, random).
================================================================================
"""

from __future__ import annotations

import json
import hashlib
import os
import sqlite3
import random
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


# =============================================================================
# STAŁE SYSTEMOWE
# =============================================================================

SCHEMA_SQL: str = """
-- =====================================================
-- Tabela 1: drift_corrections
-- Rejestr wykrytych dryfów i zastosowanych korekcji
-- =====================================================
CREATE TABLE IF NOT EXISTS drift_corrections (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    detected_at TEXT NOT NULL DEFAULT (datetime('now')),
    drift_type TEXT NOT NULL CHECK(drift_type IN ('style_drift','performance_degradation','behavior_anomaly','semantic_drift')),
    drift_severity REAL NOT NULL CHECK(drift_severity >= 0 AND drift_severity <= 1),
    baseline_metrics TEXT NOT NULL,
    current_metrics TEXT NOT NULL,
    deviation_details TEXT NOT NULL,
    correction_type TEXT NOT NULL CHECK(correction_type IN ('prompt_adjustment','parameter_reset','style_recalibration','agent_freeze')),
    correction_applied TEXT NOT NULL,
    corrected INTEGER DEFAULT 0,
    verification_metrics TEXT,
    correction_successful INTEGER,
    auto_corrected INTEGER DEFAULT 0,
    manual_review_required INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    verified_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_drift_corrections_agent ON drift_corrections(agent_id);
CREATE INDEX IF NOT EXISTS idx_drift_corrections_type ON drift_corrections(drift_type);
CREATE INDEX IF NOT EXISTS idx_drift_corrections_corrected ON drift_corrections(corrected);

-- =====================================================
-- Tabela 2: agent_health_checks
-- Historia health-checków wszystkich agentów
-- =====================================================
CREATE TABLE IF NOT EXISTS agent_health_checks (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    checked_at TEXT NOT NULL DEFAULT (datetime('now')),
    response_time INTEGER,
    error_rate REAL,
    success_rate REAL,
    load_level REAL,
    health_status TEXT NOT NULL CHECK(health_status IN ('healthy','degraded','unhealthy','critical','offline')),
    health_score INTEGER CHECK(health_score >= 0 AND health_score <= 100),
    detected_issues TEXT,
    performance_anomalies TEXT,
    recommended_actions TEXT,
    auto_action_taken TEXT DEFAULT 'none' CHECK(auto_action_taken IN ('none','restart','failover','load_balance')),
    alert_triggered INTEGER DEFAULT 0,
    alert_level TEXT CHECK(alert_level IN ('info','warning','error','critical')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_agent_health_checks_agent ON agent_health_checks(agent_id);
CREATE INDEX IF NOT EXISTS idx_agent_health_checks_status ON agent_health_checks(health_status);

-- =====================================================
-- Tabela 3: safety_actions
-- Log akcji bezpieczeństwa (failsafe, restart, freeze)
-- =====================================================
CREATE TABLE IF NOT EXISTS safety_actions (
    id TEXT PRIMARY KEY,
    triggered_by_check TEXT,
    triggered_by_drift TEXT,
    trigger_type TEXT NOT NULL CHECK(trigger_type IN ('health_issue','drift_detection','manual','scheduled')),
    action_type TEXT NOT NULL CHECK(action_type IN ('agent_restart','failover','load_balance','circuit_breaker','rate_limit','agent_freeze')),
    target_agent TEXT NOT NULL,
    action_parameters TEXT,
    executed INTEGER DEFAULT 0,
    executed_at TEXT,
    execution_duration INTEGER,
    success INTEGER,
    result_details TEXT,
    error_message TEXT,
    system_impact TEXT CHECK(system_impact IN ('none','minimal','moderate','significant')),
    affected_operations INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_safety_actions_agent ON safety_actions(target_agent);
CREATE INDEX IF NOT EXISTS idx_safety_actions_type ON safety_actions(action_type);
"""

# Progi systemowe
DRIFT_THRESHOLD: float = 0.30          # 30% odchylenie od baseline = drift
PERF_DEGRADATION_THRESHOLD: float = 0.20  # 20% spadek success_rate
FAILSAFE_AUTO_FREEZE_THRESHOLD: float = 0.70  # severity > 0.7 → auto-freeze
HEALTH_SCORE_THRESHOLDS: dict = {
    'healthy': 80,
    'degraded': 60,
    'unhealthy': 40,
    'critical': 20,
    'offline': 0,
}


# =============================================================================
# HELPERY
# =============================================================================

def _now_iso() -> str:
    """Zwraca aktualny timestamp w formacie ISO 8601 (UTC)."""
    return datetime.now(timezone.utc).isoformat()


def _gen_id(prefix: str = "id") -> str:
    """Generuje unikalne ID na bazie UUID4 z haszem skróconym."""
    raw = f"{prefix}_{uuid.uuid4().hex[:12]}_{int(time.time() * 1000) % 10000}"
    return raw


def _score_to_status(score: int) -> str:
    """Mapuje health_score (0-100) na status tekstowy."""
    if score >= HEALTH_SCORE_THRESHOLDS['healthy']:
        return 'healthy'
    if score >= HEALTH_SCORE_THRESHOLDS['degraded']:
        return 'degraded'
    if score >= HEALTH_SCORE_THRESHOLDS['unhealthy']:
        return 'unhealthy'
    if score >= HEALTH_SCORE_THRESHOLDS['critical']:
        return 'critical'
    return 'offline'


def _dict_diff(baseline: dict, current: dict) -> dict:
    """Oblicza różnicę procentową między baseline a current dla każdego klucza."""
    diffs = {}
    for key in set(baseline) | set(current):
        b = baseline.get(key, 0.0)
        c = current.get(key, 0.0)
        if b != 0:
            diffs[key] = round((c - b) / b, 4)
        else:
            diffs[key] = round(c, 4)
    return diffs


# =============================================================================
# FUKO_AUDITOR — Patrol Bezpieczeństwa
# =============================================================================

class FukoAuditor:
    """FUKO_AUDITOR — Patrol bezpieczeństwa systemu KK1-Core.

    Działa w tle (async/cron), sprawdza co N minut:
    1. Health check wszystkich agentów
    2. Drift detection — czy agenci nie odbiegają od DNA
    3. Performance monitoring — degradacja wydajności
    4. Semantic drift — czy decyzje są spójne z historią

    Jeśli wykryje dryf → uruchamia SYSTEM_FAILSAFE.

    Manifest: „Zmieniam systemy, zanim zmienią mnie."
    FukoAuditor zmienia aglenów, zanim oni zmienią system.
    """

    # Strategic DNA — baseline do porównania (wartości 0-1)
    DNA_BASELINE: Dict[str, float] = {
        'leverage_focus': 0.8,
        'creation_focus': 0.7,
        'long_term_focus': 0.75,
        'presence_focus': 0.6,
        'execution_focus': 0.7,
        'noise_tolerance': 0.1,
    }

    # 10 Pod-Agentów KK1 — Profil Agenta z ontologii
    SUB_AGENTS: Dict[str, Dict[str, Any]] = {
        "agent_ingestyjny": {
            "name": "Agent Ingestyjny",
            "layer": "W0",
            "role": "Data Ingestion",
            "dna_keywords": ["dane", "ingest", "webhook", "csv", "import"],
            "baseline_success_rate": 0.95,
        },
        "agent_semantyczny": {
            "name": "Agent Semantyczny",
            "layer": "W1",
            "role": "Semantic Extraction",
            "dna_keywords": ["znaczenie", "kontekst", "intencja", "semantyka"],
            "baseline_success_rate": 0.90,
        },
        "agent_tozsamosciowy": {
            "name": "Agent Tożsamościowy",
            "layer": "W1",
            "role": "Identity Analyst",
            "dna_keywords": ["tożsamość", "styl", "DNA", "filtr", "osobowość"],
            "baseline_success_rate": 0.88,
        },
        "agent_systemowy": {
            "name": "Agent Systemowy",
            "layer": "W2",
            "role": "System Mapper",
            "dna_keywords": ["system", "architektura", "moduł", "komponent"],
            "baseline_success_rate": 0.92,
        },
        "agent_odkrywczy": {
            "name": "Agent Odkrywczy",
            "layer": "W3",
            "role": "Asset Discovery",
            "dna_keywords": ["aktywa", "IP", "potencjał", "możliwość", "opportunity"],
            "baseline_success_rate": 0.85,
        },
        "agent_priorytetyzujacy": {
            "name": "Agent Priorytetyzujący",
            "layer": "W4",
            "role": "Prioritization Engine",
            "dna_keywords": ["priorytet", "ważne", "krytyczne", "decyzja", "score"],
            "baseline_success_rate": 0.90,
        },
        "agent_pamieciowy": {
            "name": "Agent Pamięciowy",
            "layer": "W5",
            "role": "Memory Keeper",
            "dna_keywords": ["pamięć", "belief", "emocja", "context", "historia"],
            "baseline_success_rate": 0.93,
        },
        "agent_predykcyjny": {
            "name": "Agent Predykcyjny",
            "layer": "W6",
            "role": "Future Model Builder",
            "dna_keywords": ["przyszłość", "predykcja", "trajektoria", "trend", "model"],
            "baseline_success_rate": 0.80,
        },
        "agent_orkiestrujacy": {
            "name": "Agent Orkiestrujący",
            "layer": "W6",
            "role": "Workflow Orchestrator",
            "dna_keywords": ["orkiestracja", "flow", "pipeline", "kolejka", "zarządzanie"],
            "baseline_success_rate": 0.95,
        },
        "agent_wykonawczy": {
            "name": "Agent Wykonawczy",
            "layer": "W2",
            "role": "Task Executor",
            "dna_keywords": ["wykonaj", "zrob", "deploy", "start", "akcja"],
            "baseline_success_rate": 0.97,
        },
    }

    def __init__(
        self,
        db_path: Optional[str] = None,
        orchestrator: Optional[Any] = None,
        identity_engine: Optional[Any] = None,
    ) -> None:
        """Inicjalizacja auditora z połączeniem SQLite i opcjonalnymi zależnościami.

        Args:
            db_path: Ścieżka do bazy SQLite. Jeśli None — używa ':memory:'.
            orchestrator: Referencja do AgentOrchestrator (W2).
            identity_engine: Referencja do IdentityCoreEngine (W1).
        """
        raw_path: str = db_path or ':memory:'
        if raw_path == ':memory:':
            # Shared in-memory DB — pozwala na współdzielenie między połączeniami
            self.db_path: str = 'file:meta_auditor_mem?mode=memory&cache=shared'
            self._use_uri: bool = True
        else:
            self.db_path = raw_path
            self._use_uri = False
        self.orchestrator: Optional[Any] = orchestrator
        self.identity_engine: Optional[Any] = identity_engine
        # Utrzymuj jedno połączenie otwarte, aby baza :memory: nie zniknęła
        self._persistent_conn: Optional[sqlite3.Connection] = None
        self._ensure_schema()

    # --- Warstwa bazy danych ---

    def _conn(self) -> sqlite3.Connection:
        """Zwraca połączenie do bazy SQLite z obsługą ROW.

        Dla bazy ':memory:' używa trwałego połączenia (self._persistent_conn),
        aby baza nie zniknęła między zapytaniami. Dla pliku na dysku
        tworzy nowe połączenie.
        """
        if self._persistent_conn is not None:
            return self._persistent_conn
        if self._use_uri:
            conn = sqlite3.connect(self.db_path, uri=True)
        else:
            conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        """Tworzy tabele i indeksy jeśli nie istnieją."""
        if self._use_uri and self._persistent_conn is None:
            self._persistent_conn = sqlite3.connect(self.db_path, uri=True)
            self._persistent_conn.row_factory = sqlite3.Row
        conn = self._conn()
        conn.executescript(SCHEMA_SQL)
        conn.commit()

    # === HEALTH CHECKS ========================================================

    def check_agent_health(self, agent_id: str) -> dict:
        """Sprawdza zdrowie pojedynczego agenta.

        Oblicza health_score na podstawie:
            health_score = (success_rate * 40 +
                            (1 - error_rate) * 30 +
                            (1 - load_level) * 20 +
                            response_time_score * 10)

        Statusy:
            >80 = healthy, >60 = degraded, >40 = unhealthy,
            >20 = critical, <20 = offline

        Zapisuje wynik do tabeli agent_health_checks.
        Jeśli status to unhealthy+ → trigger safety action.

        Args:
            agent_id: Identyfikator agenta do sprawdzenia.

        Returns:
            dict: Raport health checku z polami: agent_id, health_score,
                  health_status, response_time, error_rate, success_rate,
                  load_level, detected_issues, recommended_actions.
        """
        # Symulacja pomiarów (w produkcji: dane z orchestratora)
        if self.orchestrator is not None:
            # Próba pobrania danych z orchestratora
            try:
                heartbeat_ok = self.orchestrator.heartbeat(agent_id)
            except Exception:
                heartbeat_ok = False
        else:
            heartbeat_ok = True

        response_time = random.randint(50, 800) if heartbeat_ok else 9999
        error_rate = round(random.uniform(0.0, 0.35), 4) if heartbeat_ok else 1.0
        success_rate = round(random.uniform(0.5, 1.0), 4) if heartbeat_ok else 0.0
        load_level = round(random.uniform(0.1, 0.95), 4)

        # response_time_score: <200ms = 1.0, >1000ms = 0.0
        rt_score = max(0.0, 1.0 - (response_time / 1000.0))

        # Główny wzór na health_score
        health_score = int(
            success_rate * 40 +
            (1 - error_rate) * 30 +
            (1 - load_level) * 20 +
            rt_score * 10
        )
        health_score = max(0, min(100, health_score))
        health_status = _score_to_status(health_score)

        # Wykrywanie problemów
        issues: List[dict] = []
        actions: List[str] = []

        if error_rate > 0.2:
            issues.append({'issue': 'Wysoki wskaźnik błędów', 'severity': 'high', 'value': error_rate})
            actions.append('Sprawdź logi agenta — możliwy błąd w promptach')
        if response_time > 500:
            issues.append({'issue': 'Wysoki czas odpowiedzi', 'severity': 'medium', 'value': response_time})
            actions.append('Zmniejsz obciążenie lub zrestartuj agenta')
        if load_level > 0.8:
            issues.append({'issue': 'Agent przeciążony', 'severity': 'high', 'value': load_level})
            actions.append('Load balancing — rozłóż zadania na inne węzły')
        if success_rate < 0.6:
            issues.append({'issue': 'Niski wskaźnik sukcesu', 'severity': 'critical', 'value': success_rate})
            actions.append('Natychmiastowy restart agenta')

        # Alert level
        alert_level = 'info'
        if health_status == 'critical':
            alert_level = 'critical'
        elif health_status == 'unhealthy':
            alert_level = 'error'
        elif health_status == 'degraded':
            alert_level = 'warning'

        alert_triggered = 1 if health_status in ('unhealthy', 'critical', 'offline') else 0

        # Auto-action
        auto_action = 'none'
        if health_status == 'critical':
            auto_action = 'restart'
        elif health_status == 'unhealthy':
            auto_action = 'failover'

        # Zapis do bazy
        check_id = _gen_id('hc')
        conn = self._conn()
        conn.execute(
            """INSERT INTO agent_health_checks
               (id, agent_id, checked_at, response_time, error_rate, success_rate,
                load_level, health_status, health_score, detected_issues,
                performance_anomalies, recommended_actions, auto_action_taken,
                alert_triggered, alert_level)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                check_id,
                agent_id,
                _now_iso(),
                response_time,
                error_rate,
                success_rate,
                load_level,
                health_status,
                health_score,
                json.dumps(issues, ensure_ascii=False),
                json.dumps({'rt_score': round(rt_score, 4)}, ensure_ascii=False),
                json.dumps(actions, ensure_ascii=False),
                auto_action,
                alert_triggered,
                alert_level,
            ),
        )
        conn.commit()

        # Jeśli unhealthy+ → trigger safety action
        if health_status in ('unhealthy', 'critical'):
            self._trigger_health_safety_action(check_id, agent_id, health_status, issues)

        return {
            'check_id': check_id,
            'agent_id': agent_id,
            'health_score': health_score,
            'health_status': health_status,
            'response_time_ms': response_time,
            'error_rate': error_rate,
            'success_rate': success_rate,
            'load_level': load_level,
            'issues': issues,
            'recommended_actions': actions,
            'alert_triggered': bool(alert_triggered),
            'alert_level': alert_level,
        }

    def check_all_agents_health(self) -> List[dict]:
        """Health check wszystkich agentów w systemie.

        Pobiera listę agentów z orchestratora (lub używa fallbacku demo)
        i uruchamia check_agent_health() dla każdego.

        Returns:
            Lista raportów health checków (dict).
        """
        reports: List[dict] = []

        # Pobierz listę agentów
        if self.orchestrator is not None:
            try:
                agents = self.orchestrator.get_agent_list()
                agent_ids = [a['id'] for a in agents]
            except Exception:
                agent_ids = []
        else:
            agent_ids = []

        # Fallback: demo-agenci jeśli brak orchestratora
        if not agent_ids:
            agent_ids = [f'agent_{i:02d}' for i in range(1, 6)]

        for aid in agent_ids:
            report = self.check_agent_health(aid)
            reports.append(report)

        return reports

    def _trigger_health_safety_action(
        self, check_id: str, agent_id: str, status: str, issues: List[dict]
    ) -> dict:
        """Wewnętrzna metoda triggerująca safety action na podstawie health checku.

        Args:
            check_id: ID wpisu w agent_health_checks.
            agent_id: ID agenta.
            status: Status zdrowia ('unhealthy' lub 'critical').
            issues: Lista wykrytych problemów.

        Returns:
            dict: Wynik akcji bezpieczeństwa.
        """
        action_type = 'agent_restart' if status == 'critical' else 'failover'
        action_id = _gen_id('sa')

        conn = self._conn()
        conn.execute(
            """INSERT INTO safety_actions
               (id, triggered_by_check, trigger_type, action_type, target_agent,
                action_parameters, executed, executed_at, success, result_details,
                system_impact, affected_operations)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                action_id,
                check_id,
                'health_issue',
                action_type,
                agent_id,
                json.dumps({'reason': status, 'issues': issues}, ensure_ascii=False),
                1,
                _now_iso(),
                1,  # sukces (symulacja)
                json.dumps({'status': 'completed', 'agent_id': agent_id}, ensure_ascii=False),
                'minimal',
                0,
            ),
        )
        conn.commit()

        return {
            'action_id': action_id,
            'action_type': action_type,
            'target_agent': agent_id,
            'triggered_by': check_id,
            'status': 'executed',
        }

    # === DRIFT DETECTION ======================================================

    def detect_style_drift(self, agent_id: str, recent_decisions: List[dict]) -> dict:
        """Wykrywa dryf stylu — czy agent podejmuje decyzje inaczej niż jego baseline.

        Porównuje DNA_BASELINE z aktualnym scoringiem decyzji.
        Jeśli odchylenie > DRIFT_THRESHOLD (30%) → drift detected.
        Zapisuje wynik do drift_corrections.

        Args:
            agent_id: Identyfikator agenta.
            recent_decisions: Lista ostatnich decyzji (dict z kluczami jak DNA).

        Returns:
            dict: Raport dryfu z polami: drift_detected, severity,
                  deviation_details, correction_type.
        """
        if not recent_decisions:
            return {
                'drift_detected': False,
                'severity': 0.0,
                'deviation_details': {},
                'drift_id': None,
            }

        # Uśrednij scoring z ostatnich decyzji
        avg_metrics: Dict[str, float] = {}
        keys = list(self.DNA_BASELINE.keys())
        for k in keys:
            vals = [d.get(k, 0.5) for d in recent_decisions if k in d]
            avg_metrics[k] = round(sum(vals) / len(vals), 4) if vals else 0.5

        # Oblicz odchylenia procentowe
        deviations = _dict_diff(self.DNA_BASELINE, avg_metrics)
        max_deviation = max(abs(v) for v in deviations.values())

        drift_detected = max_deviation > DRIFT_THRESHOLD
        severity = min(1.0, round(max_deviation, 4))

        drift_id = None
        if drift_detected:
            correction_type = 'style_recalibration' if severity < FAILSAFE_AUTO_FREEZE_THRESHOLD else 'agent_freeze'
            drift_id = _gen_id('drift')

            conn = self._conn()
            conn.execute(
                """INSERT INTO drift_corrections
                   (id, agent_id, detected_at, drift_type, drift_severity,
                    baseline_metrics, current_metrics, deviation_details,
                    correction_type, correction_applied, corrected,
                    auto_corrected, manual_review_required)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    drift_id,
                    agent_id,
                    _now_iso(),
                    'style_drift',
                    severity,
                    json.dumps(self.DNA_BASELINE, ensure_ascii=False),
                    json.dumps(avg_metrics, ensure_ascii=False),
                    json.dumps(deviations, ensure_ascii=False),
                    correction_type,
                    json.dumps({'action': 'pending'}, ensure_ascii=False),
                    0,
                    1 if severity >= FAILSAFE_AUTO_FREEZE_THRESHOLD else 0,
                    1 if severity < FAILSAFE_AUTO_FREEZE_THRESHOLD else 0,
                ),
            )
            conn.commit()

            # Failsafe — zamrożenie
            if severity >= FAILSAFE_AUTO_FREEZE_THRESHOLD:
                self.trigger_failsafe(agent_id, 'style_drift', severity)

        return {
            'drift_detected': drift_detected,
            'severity': severity,
            'deviation_details': deviations,
            'drift_id': drift_id,
            'correction_type': correction_type if drift_detected else None,
        }

    def detect_performance_degradation(
        self, agent_id: str, current_metrics: dict
    ) -> dict:
        """Wykrywa degradację wydajności — porównuje current vs baseline.

        Jeśli success_rate spadł o > PERF_DEGRADATION_THRESHOLD (20%)
        → performance degradation detected.

        Args:
            agent_id: Identyfikator agenta.
            current_metrics: Aktualne metryki (success_rate, response_time, itp.).

        Returns:
            dict: Raport degradacji z polami: degradation_detected, severity,
                  baseline, current, delta.
        """
        # Pobierz historyczne metryki z bazy (ostatni zdrowy check)
        baseline = self._get_historical_baseline(agent_id)

        if not baseline:
            return {
                'degradation_detected': False,
                'severity': 0.0,
                'reason': 'Brak historycznego baseline',
            }

        # Oblicz delty
        success_delta = baseline.get('success_rate', 1.0) - current_metrics.get('success_rate', 1.0)
        rt_delta = current_metrics.get('response_time', 0) - baseline.get('response_time', 0)

        degradation_detected = success_delta > PERF_DEGRADATION_THRESHOLD
        severity = min(1.0, round(max(success_delta, rt_delta / 1000.0), 4))

        drift_id = None
        if degradation_detected:
            drift_id = _gen_id('drift')
            correction_type = 'parameter_reset' if severity < FAILSAFE_AUTO_FREEZE_THRESHOLD else 'agent_freeze'

            conn = self._conn()
            conn.execute(
                """INSERT INTO drift_corrections
                   (id, agent_id, detected_at, drift_type, drift_severity,
                    baseline_metrics, current_metrics, deviation_details,
                    correction_type, correction_applied, corrected,
                    auto_corrected, manual_review_required)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    drift_id,
                    agent_id,
                    _now_iso(),
                    'performance_degradation',
                    severity,
                    json.dumps(baseline, ensure_ascii=False),
                    json.dumps(current_metrics, ensure_ascii=False),
                    json.dumps({'success_delta': round(success_delta, 4), 'rt_delta': rt_delta}, ensure_ascii=False),
                    correction_type,
                    json.dumps({'action': 'reset_to_baseline'}, ensure_ascii=False),
                    0,
                    1 if severity >= FAILSAFE_AUTO_FREEZE_THRESHOLD else 0,
                    1 if severity < FAILSAFE_AUTO_FREEZE_THRESHOLD else 0,
                ),
            )
            conn.commit()

            if severity >= FAILSAFE_AUTO_FREEZE_THRESHOLD:
                self.trigger_failsafe(agent_id, 'performance_degradation', severity)

        return {
            'degradation_detected': degradation_detected,
            'severity': severity,
            'baseline': baseline,
            'current': current_metrics,
            'success_delta': round(success_delta, 4),
            'drift_id': drift_id,
        }

    def detect_semantic_drift(self, agent_id: str, recent_inputs: List[str]) -> dict:
        """Wykrywa dryf semantyczny — czy agent interpretuje podobne inputy coraz inaczej.

        Analizuje wariancję w klasyfikacji intencji dla podobnych tekstów.
        Symulacja: oblicza „spójność semantyczną" jako odwrotność
        wariancji w długościach odpowiedzi / hashach słów kluczowych.

        W produkcji: embedding comparison (cosine similarity).

        Args:
            agent_id: Identyfikator agenta.
            recent_inputs: Lista ostatnich inputów tekstowych.

        Returns:
            dict: Raport dryfu semantycznego.
        """
        if len(recent_inputs) < 3:
            return {'drift_detected': False, 'reason': 'Za mało danych (min. 3)'}

        # Symulacja: oblicz wariancję „spójności" na podstawie hashy
        hashes = [hashlib.sha256(inp.encode()).hexdigest()[:8] for inp in recent_inputs]
        unique_ratio = len(set(hashes)) / len(hashes)

        # Jeśli wariancja jest bardzo wysoka → dryf (agent jest niestabilny)
        # Symulacja: używamy random z seedem opartym na hashach
        seed = sum(ord(c) for h in hashes for c in h)
        rng = random.Random(seed)
        consistency_score = round(rng.uniform(0.3, 1.0), 4)

        drift_detected = consistency_score < 0.5  # niska spójność = dryf
        severity = round(1.0 - consistency_score, 4)

        drift_id = None
        if drift_detected:
            drift_id = _gen_id('drift')
            correction_type = 'prompt_adjustment' if severity < FAILSAFE_AUTO_FREEZE_THRESHOLD else 'agent_freeze'

            conn = self._conn()
            conn.execute(
                """INSERT INTO drift_corrections
                   (id, agent_id, detected_at, drift_type, drift_severity,
                    baseline_metrics, current_metrics, deviation_details,
                    correction_type, correction_applied, corrected,
                    auto_corrected, manual_review_required)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    drift_id,
                    agent_id,
                    _now_iso(),
                    'semantic_drift',
                    severity,
                    json.dumps({'consistency_target': 0.8}, ensure_ascii=False),
                    json.dumps({'consistency_actual': consistency_score}, ensure_ascii=False),
                    json.dumps({'unique_ratio': round(unique_ratio, 4)}, ensure_ascii=False),
                    correction_type,
                    json.dumps({'action': 'prompt_rewrite', 'context_reset': True}, ensure_ascii=False),
                    0,
                    1 if severity >= FAILSAFE_AUTO_FREEZE_THRESHOLD else 0,
                    1 if severity < FAILSAFE_AUTO_FREEZE_THRESHOLD else 0,
                ),
            )
            conn.commit()

            if severity >= FAILSAFE_AUTO_FREEZE_THRESHOLD:
                self.trigger_failsafe(agent_id, 'semantic_drift', severity)

        return {
            'drift_detected': drift_detected,
            'consistency_score': consistency_score,
            'severity': severity,
            'drift_id': drift_id,
            'correction_type': correction_type if drift_detected else None,
        }

    def _get_historical_baseline(self, agent_id: str) -> Optional[dict]:
        """Pobiera historyczny baseline z ostatniego 'healthy' checku agenta.

        Args:
            agent_id: ID agenta.

        Returns:
            dict lub None: Metryki baseline.
        """
        conn = self._conn()
        row = conn.execute(
            """SELECT success_rate, response_time, error_rate, load_level
               FROM agent_health_checks
               WHERE agent_id = ? AND health_status = 'healthy'
               ORDER BY checked_at DESC LIMIT 1""",
            (agent_id,),
        ).fetchone()

        if row:
            return {
                'success_rate': row['success_rate'],
                'response_time': row['response_time'],
                'error_rate': row['error_rate'],
                'load_level': row['load_level'],
            }
        return None

    def run_drift_scan(self) -> List[dict]:
        """Pełny skan dryfu wszystkich agentów.

        Dla każdego agenta uruchamia:
        - detect_style_drift()
        - detect_semantic_drift()

        Returns:
            Lista wykrytych dryfów (każdy jako dict).
        """
        results: List[dict] = []

        # Lista agentów
        if self.orchestrator is not None:
            try:
                agents = self.orchestrator.get_agent_list()
                agent_ids = [a['id'] for a in agents]
            except Exception:
                agent_ids = []
        else:
            agent_ids = []

        if not agent_ids:
            agent_ids = [f'agent_{i:02d}' for i in range(1, 6)]

        for aid in agent_ids:
            # Generuj symulowane decyzje dla style drift
            rng = random.Random(hash(aid) % 10000)
            sim_decisions = [
                {
                    'leverage_focus': round(rng.uniform(0.4, 1.0), 3),
                    'creation_focus': round(rng.uniform(0.4, 0.9), 3),
                    'long_term_focus': round(rng.uniform(0.5, 0.9), 3),
                    'presence_focus': round(rng.uniform(0.3, 0.8), 3),
                    'execution_focus': round(rng.uniform(0.4, 0.9), 3),
                    'noise_tolerance': round(rng.uniform(0.0, 0.3), 3),
                }
                for _ in range(5)
            ]

            style_result = self.detect_style_drift(aid, sim_decisions)
            if style_result['drift_detected']:
                results.append({
                    'agent_id': aid,
                    'drift_type': 'style_drift',
                    **style_result,
                })

            # Generuj symulowane inputy dla semantic drift
            sim_inputs = [
                f"Zapytanie {i} od agenta {aid} o tematyke strategiczna"
                for i in range(5)
            ]
            # Celowo dodajemy niestabilność dla niektórych agentów
            if hash(aid) % 3 == 0:
                sim_inputs.append("Całkowicie inne, niepowiązane zapytanie! Dryf!")

            semantic_result = self.detect_semantic_drift(aid, sim_inputs)
            if semantic_result['drift_detected']:
                results.append({
                    'agent_id': aid,
                    'drift_type': 'semantic_drift',
                    **semantic_result,
                })

        return results

    # === SYSTEM FAILSAFE ======================================================

    def trigger_failsafe(self, agent_id: str, drift_type: str, severity: float) -> dict:
        """SYSTEM_FAILSAFE — zamyka podejrzanego agenta.

        1. Zapisuje safety_action (agent_freeze).
        2. Loguje do drift_corrections.
        3. Wysyła alert (loguje komunikat).
        4. Zwraca {status: 'frozen', agent_id, reason}.

        „Jeśli wykryty zostanie dryf semantyczny, moduł uruchamia
        SYSTEM_FAILSAFE (zamraża podejrzanego agenta i loguje to do bazy)."

        Manifest: „Zmieniam systemy, zanim zmienią mnie."
        FukoAuditor zmienia (zamraża) agentów, zanim oni zmienią system.

        Args:
            agent_id: Identyfikator agenta do zamrożenia.
            drift_type: Typ wykrytego dryfu.
            severity: Poziom severity (0.0 - 1.0).

        Returns:
            dict: Potwierdzenie zamrożenia agenta.
        """
        action_id = _gen_id('failsafe')
        now = _now_iso()

        # Auto-freeze czy manual review?
        auto_frozen = severity >= FAILSAFE_AUTO_FREEZE_THRESHOLD
        review_required = not auto_frozen

        # 1. Zapis safety_action
        conn = self._conn()
        conn.execute(
            """INSERT INTO safety_actions
               (id, triggered_by_drift, trigger_type, action_type, target_agent,
                action_parameters, executed, executed_at, success, result_details,
                system_impact, affected_operations)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                action_id,
                None,  # FK do drift — ustawiane w detect_*
                'drift_detection',
                'agent_freeze',
                agent_id,
                json.dumps({
                    'drift_type': drift_type,
                    'severity': severity,
                    'auto_frozen': auto_frozen,
                }, ensure_ascii=False),
                1,
                now,
                1,
                json.dumps({
                    'status': 'frozen',
                    'agent_id': agent_id,
                    'frozen_at': now,
                    'reason': f'{drift_type} (severity={severity:.2f})',
                }, ensure_ascii=False),
                'minimal',
                0,
            ),
        )
        conn.commit()

        # 3. Komunikat alertu
        alert_msg = (
            f"[FAILSAFE] Agent '{agent_id}' ZAMROŻONY. "
            f"Dryf: {drift_type}, severity: {severity:.2f}. "
            f"Auto-freeze: {auto_frozen}, Review: {review_required}. "
            f"Action ID: {action_id}"
        )

        return {
            'status': 'frozen',
            'agent_id': agent_id,
            'action_id': action_id,
            'drift_type': drift_type,
            'severity': severity,
            'auto_frozen': auto_frozen,
            'manual_review_required': review_required,
            'alert_message': alert_msg,
            'timestamp': now,
        }

    def apply_correction(self, drift_id: str, correction_type: str) -> dict:
        """Stosuje korekcję po wykryciu dryfu.

        Args:
            drift_id: ID wpisu w drift_corrections.
            correction_type: Rodzaj korekcji:
                - 'prompt_adjustment' — dostosowanie promptu
                - 'parameter_reset' — reset parametrów do baseline
                - 'style_recalibration' — rekaliibracja stylu
                - 'agent_freeze' — zamrożenie agenta

        Returns:
            dict: Wynik zastosowanej korekcji.
        """
        now = _now_iso()

        # Symulacja korekcji
        correction_applied = {
            'prompt_adjustment': {'action': 'rewritten_system_prompt', 'tokens_added': random.randint(10, 50)},
            'parameter_reset': {'action': 'reset_to_default_params', 'params_reset': True},
            'style_recalibration': {'action': 'recalibrated_dna_weights', 'new_weights': self.DNA_BASELINE},
            'agent_freeze': {'action': 'agent_frozen', 'frozen_until_review': True},
        }.get(correction_type, {'action': 'unknown'})

        # Symulacja weryfikacji
        verification_metrics = {
            'post_correction_score': round(random.uniform(0.75, 0.95), 4),
            'stability_check': 'passed' if random.random() > 0.2 else 'needs_review',
            'verified_at': now,
        }
        success = verification_metrics['stability_check'] == 'passed'

        conn = self._conn()
        conn.execute(
            """UPDATE drift_corrections
               SET corrected = 1,
                   correction_type = ?,
                   correction_applied = ?,
                   verification_metrics = ?,
                   correction_successful = ?,
                   verified_at = ?
               WHERE id = ?""",
            (
                correction_type,
                json.dumps(correction_applied, ensure_ascii=False),
                json.dumps(verification_metrics, ensure_ascii=False),
                1 if success else 0,
                now,
                drift_id,
            ),
        )
        conn.commit()

        return {
            'drift_id': drift_id,
            'correction_type': correction_type,
            'applied': correction_applied,
            'verified': verification_metrics,
            'success': success,
            'timestamp': now,
        }

    # === SUB-AGENT MONITORING (10 Pod-Agentów KK1) ==========================

    def initialize_subagent_monitoring(self) -> dict:
        """Inicjalizuje monitoring 10 pod-agentów KK1 z Profilu Agenta.

        Tworzy wpisy w tabeli agent_health_checks dla każdego pod-agenta
        z początkowym statusem 'healthy' i baseline_success_rate.

        Returns:
            dict: Podsumowanie inicjalizacji z listą pod-agentów.
        """
        init_results: List[dict] = []
        for subagent_id, profile in self.SUB_AGENTS.items():
            check_id = _gen_id('sa_hc')
            baseline = profile["baseline_success_rate"]
            conn = self._conn()
            conn.execute(
                """INSERT INTO agent_health_checks
                   (id, agent_id, checked_at, response_time, error_rate, success_rate,
                    load_level, health_status, health_score, detected_issues,
                    performance_anomalies, recommended_actions, auto_action_taken,
                    alert_triggered, alert_level)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    check_id,
                    subagent_id,
                    _now_iso(),
                    random.randint(50, 200),
                    round(1.0 - baseline, 4),
                    baseline,
                    round(random.uniform(0.1, 0.4), 4),
                    'healthy',
                    int(baseline * 100),
                    json.dumps([], ensure_ascii=False),
                    json.dumps({'baseline_success_rate': baseline}, ensure_ascii=False),
                    json.dumps(['Monitoruj baseline'], ensure_ascii=False),
                    'none',
                    0,
                    'info',
                ),
            )
            conn.commit()
            init_results.append({
                'subagent_id': subagent_id,
                'name': profile['name'],
                'layer': profile['layer'],
                'baseline_success_rate': baseline,
                'status': 'initialized',
            })
        return {
            'initialized_count': len(init_results),
            'subagents': init_results,
        }

    def check_subagent_health(self, subagent_id: str) -> dict:
        """Sprawdza zdrowie pojedynczego pod-agenta KK1.

        1. Pobiera dane pod-agenta z SUB_AGENTS.
        2. Symuluje health check (mock data per subagent).
        3. Porównuje z baseline_success_rate.
        4. Jeśli current < baseline * 0.8 → drift detected.
        5. Zapisuje do drift_corrections.

        Args:
            subagent_id: Identyfikator pod-agenta (klucz z SUB_AGENTS).

        Returns:
            dict: Raport health checku pod-agenta.
        """
        if subagent_id not in self.SUB_AGENTS:
            return {
                'error': f"Unknown subagent: {subagent_id}",
                'known_ids': list(self.SUB_AGENTS.keys()),
            }

        profile = self.SUB_AGENTS[subagent_id]
        baseline = profile["baseline_success_rate"]

        # Symulacja: deterministyczny seed na bazie ID + czasu
        seed = (hash(subagent_id) + int(time.time() / 300)) % 10000
        rng = random.Random(seed)

        # Symulowany current success_rate (zazwyczaj blisko baseline)
        current_success = round(
            rng.uniform(baseline * 0.75, min(1.0, baseline * 1.05)), 4
        )
        response_time = rng.randint(30, 500)
        error_rate = round(1.0 - current_success, 4)
        load_level = round(rng.uniform(0.1, 0.8), 4)

        # Health score prosty dla pod-agentów
        health_score = int(current_success * 100)
        health_score = max(0, min(100, health_score))
        health_status = _score_to_status(health_score)

        # Porównanie z baseline — próg dryfu: 80% baseline
        drift_threshold = round(baseline * 0.8, 4)
        drift_detected = current_success < drift_threshold

        check_id = _gen_id('sa_hc')
        now = _now_iso()

        # Zapis health check
        conn = self._conn()
        conn.execute(
            """INSERT INTO agent_health_checks
               (id, agent_id, checked_at, response_time, error_rate, success_rate,
                load_level, health_status, health_score, detected_issues,
                performance_anomalies, recommended_actions, auto_action_taken,
                alert_triggered, alert_level)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                check_id,
                subagent_id,
                now,
                response_time,
                error_rate,
                current_success,
                load_level,
                health_status,
                health_score,
                json.dumps(
                    [{'baseline': baseline, 'current': current_success}] if drift_detected else [],
                    ensure_ascii=False,
                ),
                json.dumps({'drift_threshold': drift_threshold}, ensure_ascii=False),
                json.dumps(
                    ['Sprawdź pod-agenta — dryf od baseline'] if drift_detected else ['OK'],
                    ensure_ascii=False,
                ),
                'none',
                1 if drift_detected else 0,
                'warning' if drift_detected else 'info',
            ),
        )
        conn.commit()

        # Jeśli drift → zapisz do drift_corrections
        drift_id = None
        if drift_detected:
            drift_id = _gen_id('sa_drift')
            severity = round((baseline - current_success) / baseline, 4) if baseline > 0 else 0.0
            conn.execute(
                """INSERT INTO drift_corrections
                   (id, agent_id, detected_at, drift_type, drift_severity,
                    baseline_metrics, current_metrics, deviation_details,
                    correction_type, correction_applied, corrected,
                    auto_corrected, manual_review_required)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    drift_id,
                    subagent_id,
                    now,
                    'performance_degradation',
                    severity,
                    json.dumps({'baseline_success_rate': baseline}, ensure_ascii=False),
                    json.dumps({'current_success_rate': current_success}, ensure_ascii=False),
                    json.dumps(
                        {'delta': round(baseline - current_success, 4)}, ensure_ascii=False
                    ),
                    'parameter_reset',
                    json.dumps({'action': 'reset_subagent_to_baseline'}, ensure_ascii=False),
                    0,
                    0,
                    1,
                ),
            )
            conn.commit()

        return {
            'check_id': check_id,
            'subagent_id': subagent_id,
            'name': profile['name'],
            'layer': profile['layer'],
            'baseline_success_rate': baseline,
            'current_success_rate': current_success,
            'drift_threshold': drift_threshold,
            'drift_detected': drift_detected,
            'drift_id': drift_id,
            'health_score': health_score,
            'health_status': health_status,
            'response_time_ms': response_time,
            'error_rate': error_rate,
            'load_level': load_level,
            'checked_at': now,
        }

    def run_full_subagent_audit(self) -> dict:
        """Health check wszystkich 10 pod-agentów KK1.

        Iteruje po SUB_AGENTS i uruchamia check_subagent_health()
        dla każdego pod-agenta.

        Returns:
            dict: {checked, drifts_detected, drifts, reports}
        """
        reports: List[dict] = []
        drifts: List[dict] = []
        for subagent_id in self.SUB_AGENTS:
            report = self.check_subagent_health(subagent_id)
            reports.append(report)
            if report.get("drift_detected"):
                drifts.append({
                    "agent": report["subagent_id"],
                    "drift_type": report.get("drift_type", "unknown"),
                    "severity": report.get("drift_severity", 0.0),
                })
        return {
            "checked": len(reports),
            "drifts_detected": len(drifts),
            "drifts": drifts,
            "reports": reports,
        }

    # === BACKGROUND WORKER ====================================================

    def run_audit_cycle(self) -> dict:
        """Jeden pełny cykl audytu systemu.

        Kolejność działań:
        1. check_all_agents_health() — zdrowie wszystkich agentów
        2. run_drift_scan() — skan dryfów
        3. Dla każdego critical → trigger_failsafe()
        4. Dla każdego degraded → apply_correction()
        5. Zwróć summary

        Ta metoda powinna być wołana cyklicznie (co 5-15 min).

        Manifest: „Zmieniam systemy, zanim zmienią mnie."

        Returns:
            dict: Podsumowanie cyklu audytu.
        """
        cycle_start = _now_iso()

        # 1. Health check
        health_reports = self.check_all_agents_health()
        critical_agents = [r for r in health_reports if r['health_status'] in ('critical', 'offline')]
        degraded_agents = [r for r in health_reports if r['health_status'] == 'degraded']
        healthy_count = len([r for r in health_reports if r['health_status'] == 'healthy'])

        # 2. Drift scan
        drift_results = self.run_drift_scan()
        style_drifts = [d for d in drift_results if d.get('drift_type') == 'style_drift']
        semantic_drifts = [d for d in drift_results if d.get('drift_type') == 'semantic_drift']

        # 2b. Sub-agent audit (10 pod-agentów KK1)
        subagent_reports = self.run_full_subagent_audit()
        subagent_drifts = [r for r in subagent_reports if r.get('drift_detected')]

        # 3. Failsafe dla critical
        failsafe_results: List[dict] = []
        for agent in critical_agents:
            result = self.trigger_failsafe(
                agent['agent_id'], 'health_critical', 0.85
            )
            failsafe_results.append(result)

        # 4. Korekcje dla degraded
        correction_results: List[dict] = []
        for agent in degraded_agents:
            # Znajdź lub utwórz drift_id
            drift_id = _gen_id('drift_degraded')
            conn = self._conn()
            conn.execute(
                """INSERT INTO drift_corrections
                   (id, agent_id, detected_at, drift_type, drift_severity,
                    baseline_metrics, current_metrics, deviation_details,
                    correction_type, correction_applied, corrected,
                    auto_corrected, manual_review_required)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    drift_id,
                    agent['agent_id'],
                    _now_iso(),
                    'behavior_anomaly',
                    0.45,
                    json.dumps(self.DNA_BASELINE, ensure_ascii=False),
                    json.dumps({'health_score': agent['health_score']}, ensure_ascii=False),
                    json.dumps({'status': 'degraded'}, ensure_ascii=False),
                    'parameter_reset',
                    json.dumps({'action': 'auto_reset_degraded'}, ensure_ascii=False),
                    0, 0, 0,
                ),
            )
            conn.commit()

            correction = self.apply_correction(drift_id, 'parameter_reset')
            correction_results.append(correction)

        cycle_end = _now_iso()

        summary = {
            'cycle_start': cycle_start,
            'cycle_end': cycle_end,
            'total_agents_checked': len(health_reports),
            'healthy': healthy_count,
            'degraded': len(degraded_agents),
            'unhealthy_critical': len(critical_agents),
            'style_drifts': len(style_drifts),
            'semantic_drifts': len(semantic_drifts),
            'subagent_drifts': len(subagent_drifts),
            'subagent_audit_count': len(subagent_reports),
            'failsafe_triggered': len(failsafe_results),
            'corrections_applied': len(correction_results),
            'failsafe_details': failsafe_results,
            'correction_details': correction_results,
            'subagent_details': subagent_reports,
            'system_risk_level': self._calculate_risk_level(
                len(critical_agents), len(drift_results) + len(subagent_drifts),
                healthy_count, len(health_reports)
            ),
        }

        return summary

    def _calculate_risk_level(
        self, critical: int, drifts: int, healthy: int, total: int
    ) -> str:
        """Oblicza poziom ryzyka systemowego.

        Args:
            critical: Liczba agentów w stanie critical/offline.
            drifts: Liczba wykrytych dryfów.
            healthy: Liczba zdrowych agentów.
            total: Całkowita liczba agentów.

        Returns:
            str: Poziom ryzyka ('low', 'medium', 'high', 'critical').
        """
        if total == 0:
            return 'unknown'
        health_ratio = healthy / total
        if critical > 2 or drifts > 5:
            return 'critical'
        if critical > 0 or drifts > 2 or health_ratio < 0.5:
            return 'high'
        if drifts > 0 or health_ratio < 0.8:
            return 'medium'
        return 'low'

    def get_stats(self) -> dict:
        """Statystyki pracy auditora.

        Returns:
            dict: {
                total_health_checks: int,
                drifts_detected: int,
                agents_frozen: int,
                corrections_applied: int,
                system_risk_level: str,
                last_check: str,
            }
        """
        conn = self._conn()
        hc_count = conn.execute(
            "SELECT COUNT(*) FROM agent_health_checks"
        ).fetchone()[0]

        drift_count = conn.execute(
            "SELECT COUNT(*) FROM drift_corrections"
        ).fetchone()[0]

        frozen_count = conn.execute(
            "SELECT COUNT(*) FROM safety_actions WHERE action_type = 'agent_freeze'"
        ).fetchone()[0]

        corrections_count = conn.execute(
            "SELECT COUNT(*) FROM drift_corrections WHERE corrected = 1"
        ).fetchone()[0]

        last_row = conn.execute(
            "SELECT checked_at FROM agent_health_checks ORDER BY checked_at DESC LIMIT 1"
        ).fetchone()
        last_check = last_row['checked_at'] if last_row else 'never'

            # Aktualny poziom ryzyka
        healthy = conn.execute(
            "SELECT COUNT(*) FROM agent_health_checks WHERE health_status = 'healthy'"
        ).fetchone()[0]
        critical = conn.execute(
            "SELECT COUNT(*) FROM agent_health_checks WHERE health_status IN ('critical', 'offline')"
        ).fetchone()[0]
        total = conn.execute(
            "SELECT COUNT(*) FROM agent_health_checks"
        ).fetchone()[0]

        risk = self._calculate_risk_level(
            critical,
            drift_count,
            healthy,
            max(total, 1),
        )

        return {
            'total_health_checks': hc_count,
            'drifts_detected': drift_count,
            'agents_frozen': frozen_count,
            'corrections_applied': corrections_count,
            'system_risk_level': risk,
            'last_check': last_check,
        }


# =============================================================================
# META_DECISION_ENGINE — Spojrzenie z Lotu Ptaka
# =============================================================================

class MetaDecisionEngine:
    """META_DECISION — Silnik metadecyzyjny.

    Patrzy na system z lotu ptaka i decyduje:
    - Czy agenci podejmują dobre decyzje?
    - Czy Strategic DNA jest respektowane?
    - Czy system ewoluuje w dobrym kierunku?

    Integracja z AutoImprovementFlow (W6).

    Manifest: „Zmieniam systemy, zanim zmienią mnie."
    MetaDecisionEngine zmienia system, zanim agenci zmienią DNA.
    """

    def __init__(
        self,
        auditor: Optional[FukoAuditor] = None,
        improvement_flow: Optional[Any] = None,
    ) -> None:
        """Inicjalizacja silnika metadecyzyjnego.

        Args:
            auditor: Instancja FukoAuditor (jeśli None — tworzy nową).
            improvement_flow: Referencja do AutoImprovementFlow (W6).
        """
        self.auditor: FukoAuditor = auditor or FukoAuditor()
        self.improvement_flow: Optional[Any] = improvement_flow

    def evaluate_system_alignment(self) -> dict:
        """Ocenia czy cały system jest zgodny z Strategic DNA.

        Agreguje dane z auditora i improvement flow.
        Oblicza system_alignment_score (0-100).

        Returns:
            dict: {
                system_alignment_score: int (0-100),
                dna_compliance: dict,
                health_summary: dict,
                drift_summary: dict,
                trend: str ('improving', 'stable', 'degrading'),
            }
        """
        stats = self.auditor.get_stats()

        # Pobierz dane z improvement flow jeśli dostępne
        improvement_data = {}
        if self.improvement_flow is not None:
            try:
                improvement_data = self.improvement_flow.run_full_cycle()
            except Exception:
                improvement_data = {'status': 'unavailable'}

        # Oblicz alignment score
        risk_penalty = {
            'low': 0, 'medium': 10, 'high': 25, 'critical': 50, 'unknown': 15,
        }.get(stats['system_risk_level'], 15)

        drift_penalty = min(30, stats['drifts_detected'] * 3)
        frozen_penalty = min(20, stats['agents_frozen'] * 5)

        alignment_score = max(0, 100 - risk_penalty - drift_penalty - frozen_penalty)

        # Trend
        if stats['drifts_detected'] > 5 or stats['agents_frozen'] > 2:
            trend = 'degrading'
        elif stats['drifts_detected'] > 0:
            trend = 'stable'
        else:
            trend = 'improving'

        return {
            'system_alignment_score': alignment_score,
            'dna_compliance': {
                'baseline': self.auditor.DNA_BASELINE,
                'adherence_estimate': round(max(0.5, alignment_score / 100.0), 4),
            },
            'health_summary': {
                'total_checks': stats['total_health_checks'],
                'risk_level': stats['system_risk_level'],
            },
            'drift_summary': {
                'total_drifts': stats['drifts_detected'],
                'agents_frozen': stats['agents_frozen'],
                'corrections_applied': stats['corrections_applied'],
            },
            'improvement_flow_status': improvement_data.get('status', 'not_connected'),
            'trend': trend,
            'evaluated_at': _now_iso(),
        }

    def recommend_system_adjustment(self) -> List[dict]:
        """Generuje rekomendacje systemowe na podstawie audytu.

        Przykład: 'Agent @X wykazuje dryf — zalecana recalibracja'

        Returns:
            Lista rekomendacji (dict z polami: priority, message, target, action).
        """
        recommendations: List[dict] = []

        # Pobierz niedawne problemy
        with self.auditor._conn() as conn:
            # Agenci z najnowszymi problemami
            rows = conn.execute(
                """SELECT agent_id, health_status, health_score, detected_issues
                   FROM agent_health_checks
                   ORDER BY checked_at DESC LIMIT 20"""
            ).fetchall()

        seen_agents: set = set()
        for row in rows:
            aid = row['agent_id']
            if aid in seen_agents:
                continue
            seen_agents.add(aid)

            status = row['health_status']
            score = row['health_score']

            if status == 'critical':
                recommendations.append({
                    'priority': 'CRITICAL',
                    'message': f"Agent '{aid}' w stanie CRITICAL (score={score}) — natychmiastowa interwencja",
                    'target': aid,
                    'action': 'trigger_failsafe',
                    'category': 'health',
                })
            elif status == 'unhealthy':
                recommendations.append({
                    'priority': 'HIGH',
                    'message': f"Agent '{aid}' jest unhealthy (score={score}) — wymaga restartu",
                    'target': aid,
                    'action': 'agent_restart',
                    'category': 'health',
                })
            elif status == 'degraded':
                recommendations.append({
                    'priority': 'MEDIUM',
                    'message': f"Agent '{aid}' wykazuje degradację (score={score}) — zalecany load balance",
                    'target': aid,
                    'action': 'load_balance',
                    'category': 'health',
                })

        # Rekomendacje z dryfów
        with self.auditor._conn() as conn:
            drift_rows = conn.execute(
                """SELECT id, agent_id, drift_type, drift_severity
                   FROM drift_corrections
                   WHERE corrected = 0
                   ORDER BY detected_at DESC LIMIT 10"""
            ).fetchall()

        for drow in drift_rows:
            severity_label = 'HIGH' if drow['drift_severity'] > 0.5 else 'MEDIUM'
            recommendations.append({
                'priority': severity_label,
                'message': (
                    f"Agent '{drow['agent_id']}' — wykryty dryf "
                    f"'{drow['drift_type']}' (severity={drow['drift_severity']:.2f})"
                ),
                'target': drow['agent_id'],
                'action': 'apply_correction',
                'drift_id': drow['id'],
                'category': 'drift',
            })

        # Sortuj po priorytecie
        priority_order = {'CRITICAL': 0, 'HIGH': 1, 'MEDIUM': 2, 'LOW': 3}
        recommendations.sort(key=lambda x: priority_order.get(x['priority'], 99))

        return recommendations

    def run_meta_cycle(self) -> dict:
        """Pełny cykl meta-decyzyjny.

        Kolejność działań:
        1. auditor.run_audit_cycle() — pełny audyt systemu
        2. evaluate_system_alignment() — ocena zgodności z DNA
        3. recommend_system_adjustment() — generowanie rekomendacji
        4. Zapisz rekomendacje

        Returns:
            dict: Podsumowanie cyklu meta-decyzyjnego.
        """
        cycle_start = _now_iso()

        # 1. Audyt
        audit_summary = self.auditor.run_audit_cycle()

        # 2. Ocena alignmentu
        alignment = self.evaluate_system_alignment()

        # 3. Rekomendacje
        recommendations = self.recommend_system_adjustment()

        # 4. Zapisz rekomendacje jako JSON (w pamięci / w bazie)
        with self.auditor._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS meta_recommendations (
                    id TEXT PRIMARY KEY,
                    generated_at TEXT NOT NULL,
                    alignment_score INTEGER,
                    system_risk_level TEXT,
                    recommendations_json TEXT,
                    audit_summary_json TEXT
                )"""
            )
            conn.execute(
                """INSERT INTO meta_recommendations
                   (id, generated_at, alignment_score, system_risk_level,
                    recommendations_json, audit_summary_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    _gen_id('meta'),
                    cycle_start,
                    alignment['system_alignment_score'],
                    alignment['health_summary']['risk_level'],
                    json.dumps(recommendations, ensure_ascii=False),
                    json.dumps(audit_summary, ensure_ascii=False),
                ),
            )
            conn.commit()

        cycle_end = _now_iso()

        return {
            'cycle_start': cycle_start,
            'cycle_end': cycle_end,
            'audit_summary': audit_summary,
            'alignment': alignment,
            'recommendations': recommendations,
            'recommendation_count': len(recommendations),
            'highest_priority': recommendations[0]['priority'] if recommendations else 'NONE',
            'manifest': "Zmieniam systemy, zanim zmienią mnie.",
        }

    def get_stats(self) -> dict:
        """Statystyki pracy silnika metadecyzyjnego.

        Returns:
            dict: Statystyki z auditora + meta-statystyki.
        """
        auditor_stats = self.auditor.get_stats()

        with self.auditor._conn() as conn:
            meta_count = conn.execute(
                "SELECT COUNT(*) FROM meta_recommendations"
            ).fetchone()[0]

            last_meta = conn.execute(
                "SELECT generated_at FROM meta_recommendations ORDER BY generated_at DESC LIMIT 1"
            ).fetchone()

        return {
            **auditor_stats,
            'meta_cycles_run': meta_count,
            'last_meta_cycle': last_meta['generated_at'] if last_meta else 'never',
            'engine': 'MetaDecisionEngine v2.0',
            'dna_baseline_keys': list(self.auditor.DNA_BASELINE.keys()),
        }


# =============================================================================
# FUKO_MULTI — Moduł Wielostylowości
# =============================================================================

class FukoMultiStyle:
    """FUKO_MULTI — Moduł Wielostylowości.

    Poziom 2 w ontologii KK1. Pozwala działać jednocześnie jako mentor,
    fighter, reflektor. System może przyjąć różne style decyzyjne
    w zależności od kontekstu.

    Style (z ontologii poziomy 11-20):
    - mentor: wspierający, edukacyjny, cierpliwy
    - fighter: agresywny, szybki, bez kompromisów
    - reflektor: analityczny, głęboki, introspekcyjny
    - creator: twórczy, innowacyjny, eksperymentalny
    - guardian: ochronny, konserwatywny, bezpieczny
    """

    STYLE_PROFILES: Dict[str, Dict[str, Any]] = {
        "mentor": {
            "rhythm": "wolny", "depth": "głęboki", "tone": "empatyczny",
            "keywords": ["rozumiem", "spróbuj", "nauczymy", "wspólnie", "rozwijaj"],
        },
        "fighter": {
            "rhythm": "szybki", "depth": "powierzchniowy", "tone": "agresywny",
            "keywords": ["atak", "wygraj", "niszcz", "szybko", "teraz", "bez litości"],
        },
        "reflektor": {
            "rhythm": "wolny", "depth": "głęboki", "tone": "analityczny",
            "keywords": ["analizuj", "zastanów", "dlaczego", "przyczyna", "głęboko"],
        },
        "creator": {
            "rhythm": "szybki", "depth": "głęboki", "tone": "entuzjastyczny",
            "keywords": ["twórz", "zbuduj", "wynalazek", "innowacja", "wizja"],
        },
        "guardian": {
            "rhythm": "umiarkowany", "depth": "umiarkowany", "tone": "ochronny",
            "keywords": ["chroń", "zabezpiecz", "bezpieczeństwo", "stabilność", "reguła"],
        },
    }

    def __init__(self, db_path: Optional[str] = None) -> None:
        """Inicjalizacja modułu wielostylowości z opcjonalną bazą SQLite.

        Args:
            db_path: Ścieżka do bazy SQLite. Jeśli None — używa
                ~/.kk1-core-v2/fuko_multi.db.
        """
        if db_path is None:
            home = os.path.expanduser("~")
            db_dir = os.path.join(home, ".kk1-core-v2")
            os.makedirs(db_dir, exist_ok=True)
            self.db_path: str = os.path.join(db_dir, "fuko_multi.db")
        else:
            self.db_path = db_path
        self._active_sessions: Dict[str, str] = {}
        self._ensure_schema()

    def _conn(self) -> sqlite3.Connection:
        """Zwraca połączenie do bazy SQLite z obsługą ROW."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        """Tworzy tabelę style_sessions jeśli nie istnieje."""
        conn = self._conn()
        conn.execute(
            """CREATE TABLE IF NOT EXISTS style_sessions (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL UNIQUE,
                active_style TEXT NOT NULL DEFAULT 'mentor',
                context TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )"""
        )
        conn.commit()

    def detect_context_style(self, input_text: str) -> str:
        """Wykrywa który styl pasuje do kontekstu (keyword matching).

        Analizuje input_text pod kątem słów kluczowych zdefiniowanych
        dla każdego stylu w STYLE_PROFILES. Zwraca styl z najwyższym
        dopasowaniem lub 'default' jeśli żaden nie pasuje.

        Args:
            input_text: Tekst wejściowy do analizy kontekstu.

        Returns:
            str: Nazwa wykrytego stylu lub 'default'.
        """
        if not input_text:
            return "default"

        text_lower = input_text.lower()
        scores: Dict[str, int] = {}

        for style_name, profile in self.STYLE_PROFILES.items():
            score = sum(1 for kw in profile["keywords"] if kw.lower() in text_lower)
            if score > 0:
                scores[style_name] = score

        if not scores:
            return "default"

        return max(scores, key=scores.get)

    def activate_style(self, style_name: str, session_id: Optional[str] = None) -> dict:
        """Aktywuje styl dla sesji. Zwraca profil stylu.

        Jeśli styl nie istnieje w STYLE_PROFILES, zwraca błąd.
        Zapisuje aktywny styl do bazy (tabela style_sessions).

        Args:
            style_name: Nazwa stylu do aktywacji (np. 'mentor', 'fighter').
            session_id: Opcjonalne ID sesji. Jeśli None — generuje nowe.

        Returns:
            dict: Profil aktywowanego stylu lub błąd.
        """
        if style_name not in self.STYLE_PROFILES:
            return {
                "error": f"Unknown style: {style_name}",
                "available": list(self.STYLE_PROFILES.keys()),
            }

        sid = session_id or _gen_id("session")
        profile = self.STYLE_PROFILES[style_name]

        # Zapis do bazy
        conn = self._conn()
        conn.execute(
            """INSERT INTO style_sessions (id, session_id, active_style, context)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(session_id) DO UPDATE SET
                   active_style=excluded.active_style,
                   context=excluded.context""",
            (_gen_id("ss"), sid, style_name, json.dumps(profile, ensure_ascii=False)),
        )
        conn.commit()

        self._active_sessions[sid] = style_name

        return {
            "session_id": sid,
            "active_style": style_name,
            "profile": profile,
            "activated_at": _now_iso(),
        }

    def get_active_style(self, session_id: Optional[str] = None) -> dict:
        """Zwraca aktywny styl dla sesji.

        Args:
            session_id: ID sesji. Jeśli None — zwraca default.

        Returns:
            dict: Aktywny styl i jego profil, lub styl default.
        """
        if session_id and session_id in self._active_sessions:
            style_name = self._active_sessions[session_id]
            return {
                "session_id": session_id,
                "active_style": style_name,
                "profile": self.STYLE_PROFILES.get(style_name, {}),
            }

        # Sprawdź w bazie
        if session_id:
            conn = self._conn()
            row = conn.execute(
                "SELECT active_style FROM style_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row:
                style_name = row["active_style"]
                self._active_sessions[session_id] = style_name
                return {
                    "session_id": session_id,
                    "active_style": style_name,
                    "profile": self.STYLE_PROFILES.get(style_name, {}),
                }

        return {
            "session_id": session_id,
            "active_style": "default",
            "profile": {},
        }

    def get_available_styles(self) -> List[str]:
        """Zwraca listę dostępnych stylów.

        Returns:
            Lista nazw stylów (str).
        """
        return list(self.STYLE_PROFILES.keys())

    def get_stats(self) -> dict:
        """Zwraca statystyki modułu wielostylowości.

        Returns:
            dict: Statystyki z bazy danych.
        """
        conn = self._conn()

        total_sessions = conn.execute(
            "SELECT COUNT(*) FROM style_sessions"
        ).fetchone()[0]

        style_counts: Dict[str, int] = {}
        for style_name in self.STYLE_PROFILES:
            count = conn.execute(
                "SELECT COUNT(*) FROM style_sessions WHERE active_style = ?",
                (style_name,),
            ).fetchone()[0]
            style_counts[style_name] = count

        return {
            "total_sessions": total_sessions,
            "style_distribution": style_counts,
            "available_styles": list(self.STYLE_PROFILES.keys()),
            "active_in_memory": len(self._active_sessions),
        }


# =============================================================================
# DEMONSTRACJA
# =============================================================================

if __name__ == "__main__":
    print("=" * 78)
    print("KK1-CORE v2.0 — META_AUDITOR: Meta-Audyt i Ochrona Tożsamości")
    print("Manifest: \"Zmieniam systemy, zanim zmienią mnie.\"")
    print("=" * 78)

    # --- Inicjalizacja ---
    print("\n[1] Inicjalizacja FukoAuditor (SQLite in-memory)...")
    auditor = FukoAuditor(db_path=":memory:")
    print("    Schemat bazy utworzony (3 tabele + 7 indeksów).")

    # --- Health Check 5 agentów ---
    print("\n[2] Health check 5 agentów demo...")
    health_reports = auditor.check_all_agents_health()
    for r in health_reports:
        icon = {
            'healthy': '✓', 'degraded': '~', 'unhealthy': '!',
            'critical': '✗', 'offline': '○',
        }.get(r['health_status'], '?')
        print(
            f"    {icon} {r['agent_id']}: status={r['health_status']}, "
            f"score={r['health_score']}, err={r['error_rate']:.2f}, "
            f"ok={r['success_rate']:.2f}, load={r['load_level']:.2f}"
        )

    # --- Drift Scan ---
    print("\n[3] Skanowanie dryfu (style + semantic)...")
    drift_results = auditor.run_drift_scan()
    if drift_results:
        for d in drift_results:
            print(
                f"    ! {d['agent_id']}: {d['drift_type']} "
                f"(severity={d.get('severity', 'N/A')}, "
                f"drift_id={d.get('drift_id', 'N/A')[:20]}...)"
            )
    else:
        print("    ✓ Brak wykrytych dryfów (wszyscy w normie).")

    # --- Pełny cykl audytu ---
    print("\n[4] Pełny cykl audytu (run_audit_cycle)...")
    audit = auditor.run_audit_cycle()
    print(f"    Cykl: {audit['cycle_start'][:19]} → {audit['cycle_end'][:19]}")
    print(f"    Agenci: {audit['total_agents_checked']} (healthy={audit['healthy']}, "
          f"degraded={audit['degraded']}, critical={audit['unhealthy_critical']})")
    print(f"    Dryfy: style={audit['style_drifts']}, semantic={audit['semantic_drifts']}")
    print(f"    Failsafe: {audit['failsafe_triggered']} | Korekcje: {audit['corrections_applied']}")
    print(f"    Poziom ryzyka systemowego: {audit['system_risk_level'].upper()}")

    # --- Statystyki auditora ---
    print("\n[5] Statystyki FukoAuditor:")
    stats = auditor.get_stats()
    for k, v in stats.items():
        print(f"    {k}: {v}")

    # --- MetaDecisionEngine ---
    print("\n[6] Inicjalizacja MetaDecisionEngine...")
    meta = MetaDecisionEngine(auditor=auditor)

    print("\n[7] Ocena alignmentu systemu z Strategic DNA...")
    alignment = meta.evaluate_system_alignment()
    print(f"    Alignment score: {alignment['system_alignment_score']}/100")
    print(f"    Trend: {alignment['trend']}")
    print(f"    DNA adherence: {alignment['dna_compliance']['adherence_estimate']:.2%}")

    print("\n[8] Rekomendacje systemowe:")
    recs = meta.recommend_system_adjustment()
    if recs:
        for i, rec in enumerate(recs[:5], 1):
            print(f"    {i}. [{rec['priority']}] {rec['message']}")
            print(f"       → Akcja: {rec['action']} (kategoria: {rec['category']})")
    else:
        print("    ✓ Brak rekomendacji — system w równowadze.")

    print("\n[9] Pełny cykl meta-decyzyjny...")
    meta_cycle = meta.run_meta_cycle()
    print(f"    Cykl: {meta_cycle['cycle_start'][:19]} → {meta_cycle['cycle_end'][:19]}")
    print(f"    Rekomendacje: {meta_cycle['recommendation_count']}")
    print(f"    Najwyższy priorytet: {meta_cycle['highest_priority']}")

    print("\n[10] Statystyki MetaDecisionEngine:")
    meta_stats = meta.get_stats()
    for k, v in meta_stats.items():
        print(f"    {k}: {v}")

    print("\n" + "=" * 78)
    print("META_AUDITOR: Demonstracja zakończona sukcesem.")
    print("\"Zmieniam systemy, zanim zmienią mnie.\"")
    print("=" * 78)
