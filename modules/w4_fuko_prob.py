#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
w4_fuko_prob.py — FUKO_PROB: Silnik Prawdopodobieństwa i Złożoności Decyzyjnej.

Warstwa probabilistyczna systemu KK1 Core v2.0 (AGI Karola).
Wykonuje scoring ryzyka i generuje ścieżki decyzyjne PRZED pipeline FUKO-FLOW v2.0.

Architektura:
    W1 Identity Core (DNA) → W4 FUKO_PROB (scoring + ścieżki) → W5 FUKO_RAM (pamięć)

Funkcjonalności:
    - Budowa drzew decyzyjnych z 3-5 ścieżek
    - Symulacje Monte Carlo (100-10000 iteracji)
    - Ocena Expected Value (EV) i risk-adjusted value
    - Compound Effect scoring dla CORE_PROJECT
    - Confidence score 0-100% + rekomendacje

Zależności: tylko stdlib (sqlite3, json, random, hashlib, datetime, typing, dataclasses)
"""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
import statistics
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

# ---------------------------------------------------------------------------
# STAŁE KONFIGURACYJNE
# ---------------------------------------------------------------------------

DEFAULT_DB_DIR = Path.home() / ".kk1-core-v2"
DEFAULT_DB_PATH = DEFAULT_DB_DIR / "fuko_prob.db"
DEFAULT_ITERATIONS = 1000
MAX_ITERATIONS = 10000
MIN_ITERATIONS = 100

# Szablony ścieżek decyzyjnych
PATH_TEMPLATES = {
    "AGGRESSIVE": {
        "name": "AGGRESSIVE",
        "description": "Szybka implementacja, wysokie ryzyko, maksymalne tempo",
        "base_prob": 0.72,
        "prob_decay": 0.04,
        "cost_factor": 0.6,
        "time_factor": 0.4,
        "compound_bonus": 0.05,
    },
    "BALANCED": {
        "name": "BALANCED",
        "description": "Standardowy flow, umiarkowane ryzyko, zbalansowane tempo",
        "base_prob": 0.82,
        "prob_decay": 0.02,
        "cost_factor": 1.0,
        "time_factor": 1.0,
        "compound_bonus": 0.15,
    },
    "CAUTIOUS": {
        "name": "CAUTIOUS",
        "description": "Dokładna analiza, niskie ryzyko, powolne tempo",
        "base_prob": 0.92,
        "prob_decay": 0.015,
        "cost_factor": 1.6,
        "time_factor": 2.0,
        "compound_bonus": 0.10,
    },
    "ITERATIVE": {
        "name": "ITERATIVE",
        "description": "MVP + iteracje, learning loop, najwyższy compound effect",
        "base_prob": 0.78,
        "prob_decay": 0.025,
        "cost_factor": 1.2,
        "time_factor": 1.5,
        "compound_bonus": 0.35,
    },
    "DELEGATED": {
        "name": "DELEGATED",
        "description": "Pełna delegacja do agentów, rozproszone ryzyko",
        "base_prob": 0.75,
        "prob_decay": 0.035,
        "cost_factor": 1.3,
        "time_factor": 1.3,
        "compound_bonus": 0.25,
    },
}

# Kategorie złożoności wraz z progami
COMPLEXITY_THRESHOLDS = [
    (30, "low"),
    (60, "medium"),
    (85, "high"),
    (float("inf"), "very_high"),
]

# Wagi dla evaluation_score
EVAL_WEIGHTS = {
    "success_rate": 0.30,
    "ev": 0.30,
    "risk_adj": 0.20,
    "compound": 0.20,
}


# ---------------------------------------------------------------------------
# STRUKTURY DANYCH (dataclasses)
# ---------------------------------------------------------------------------

@dataclass
class DecisionStep:
    """Pojedynczy krok w ścieżce decyzyjnej."""

    step: int
    action: str
    estimated_prob: float  # 0.0-1.0
    cost: float  # koszt w abstrakcyjnych jednostkach

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> DecisionStep:
        return cls(**d)


@dataclass
class PathDefinition:
    """Definicja ścieżki decyzyjnej."""

    path_id: str
    path_type: str  # AGGRESSIVE / BALANCED / CAUTIOUS / ITERATIVE / DELEGATED
    steps: List[DecisionStep]
    description: str = ""

    def to_dict(self) -> dict:
        return {
            "path_id": self.path_id,
            "path_type": self.path_type,
            "description": self.description,
            "steps": [s.to_dict() for s in self.steps],
        }

    @classmethod
    def from_dict(cls, d: dict) -> PathDefinition:
        steps = [DecisionStep.from_dict(s) for s in d.get("steps", [])]
        return cls(
            path_id=d["path_id"],
            path_type=d["path_type"],
            description=d.get("description", ""),
            steps=steps,
        )


@dataclass
class MonteCarloResult:
    """Wynik symulacji Monte Carlo dla pojedynczej ścieżki."""

    simulation_id: str
    tree_id: str
    path_id: str
    iterations: int
    success_rate: float  # 0-100%
    average_outcome: float
    variance: float
    risk_score: float  # 0-100
    simulation_data: dict
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PathEvaluation:
    """Ocena pojedynczej ścieżki po symulacji."""

    evaluation_id: str
    tree_id: str
    path_id: str
    path_type: str
    path_sequence: List[dict]
    expected_value: float
    risk_adjusted_value: float
    execution_complexity: str  # low/medium/high/very_high
    resource_requirements: dict
    estimated_duration: int  # minuty
    dependencies: List[str]
    constraints: dict
    evaluation_score: int  # 0-100
    recommendation: str
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DecisionResult:
    """Finalny wynik analizy probabilistycznej decyzji."""

    tree_id: str
    confidence_score: int  # 0-100
    recommended_path: dict
    all_paths: List[dict]
    risk_assessment: dict
    compound_effect: float
    six_criteria_scores: dict = field(default_factory=dict)
    timestamp: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# GŁÓWNA KLASA SILNIKA
# ---------------------------------------------------------------------------

class FukoProbEngine:
    """FUKO_PROB — Silnik Prawdopodobieństwa i Złożoności Decyzyjnej.

    Przed FUKO-FLOW wykonuje:
        1. Buduje drzewo decyzyjne z dostępnych ścieżek (3-5).
        2. Symuluje Monte Carlo (1000 iteracji per ścieżka).
        3. Ocenia EV (Expected Value) i risk-adjusted value.
        4. Zwraca confidence_score 0-100% + rekomendację.

    Dla CORE_PROJECT: generuje ścieżki i ocenia Compound Effect.

    Attributes:
        db_path: Ścieżka do pliku SQLite.
        fuko_ram: Opcjonalna instancja FukoRamEngine (W5).
        conn: Połączenie z bazą SQLite.
    """

    # --- 6 KRYTERIÓW PRIORYTETYZACJI (Profil Agenta KK1) ----------------
    SIX_CRITERIA: dict = {
        "leverage": {
            "weight": 0.25,
            "keywords": [
                "dzwignia", "skalowanie", "automatyzacja", "maszyna",
                "multiplikacja", "pipeline", "lewar",
            ],
            "description": "Dźwignia — czy decyzja tworzy efekt multiplikacyjny?",
        },
        "monopol_wiedzy": {
            "weight": 0.20,
            "keywords": [
                "wiedza", "know-how", "unikalny", "tajemnica",
                "IP", "knowhow", "monopol", "exclusive",
            ],
            "description": "Monopol Wiedzy — czy budujemy unikalną przewagę informacyjną?",
        },
        "compound_effect": {
            "weight": 0.20,
            "keywords": [
                "compound", "kumulacja", "narastanie", "inwestycja",
                "aktywa", "dlugoterminowy", "fundament",
            ],
            "description": "Efekt Złożony — czy decyzja narasta z czasem?",
        },
        "ecosystem": {
            "weight": 0.15,
            "keywords": [
                "ekosystem", "sieć", "relacja", "partner",
                "integracja", "sieciowy", "współpraca",
            ],
            "description": "Wzmacnianie Ekosystemu — czy wzmacnia relacje i sieć?",
        },
        "data_generation": {
            "weight": 0.10,
            "keywords": [
                "dane", "data", "metryki", "pomiar",
                "feedback", "analityka", "insight",
            ],
            "description": "Generowanie Danych — czy produkuje dane do przyszłych decyzji?",
        },
        "asset_building": {
            "weight": 0.10,
            "keywords": [
                "aktywa", "asset", "baza", "biblioteka",
                "repozytorium", "złoto", "zasób",
            ],
            "description": "Budowa Aktywa — czy tworzy trwałe zasoby?",
        },
    }

    def __init__(
        self,
        db_path: Optional[str] = None,
        fuko_ram: Any = None,
    ) -> None:
        """Inicjalizacja silnika probabilistycznego.

        Args:
            db_path: Ścieżka do bazy SQLite (domyślnie ~/.kk1-core-v2/fuko_prob.db).
            fuko_ram: Instancja FukoRamEngine do zapisywania śladów decyzyjnych.
        """
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.fuko_ram = fuko_ram
        self.conn: Optional[sqlite3.Connection] = None

        # Upewnij się, że katalog istnieje
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        # Inicjalizacja bazy danych
        self._init_database()

    # ------------------------------------------------------------------
    # INICJALIZACJA BAZY DANYCH
    # ------------------------------------------------------------------

    def _init_database(self) -> None:
        """Tworzy tabele SQLite jeśli nie istnieją."""
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS decision_trees (
                id TEXT PRIMARY KEY,
                root_decision_id TEXT,
                decision_context TEXT NOT NULL,
                available_paths INTEGER NOT NULL DEFAULT 0,
                explored_paths INTEGER NOT NULL DEFAULT 0,
                optimal_path_id TEXT,
                confidence_score INTEGER CHECK(confidence_score >= 0 AND confidence_score <= 100),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                completed_at TEXT
            );

            CREATE TABLE IF NOT EXISTS monte_carlo_simulations (
                id TEXT PRIMARY KEY,
                decision_tree_id TEXT NOT NULL,
                path_id TEXT NOT NULL,
                iterations INTEGER NOT NULL DEFAULT 1000,
                success_rate REAL NOT NULL CHECK(success_rate >= 0 AND success_rate <= 100),
                average_outcome REAL NOT NULL,
                variance REAL NOT NULL,
                risk_score INTEGER CHECK(risk_score >= 0 AND risk_score <= 100),
                simulation_data TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS path_evaluations (
                id TEXT PRIMARY KEY,
                decision_tree_id TEXT NOT NULL,
                path_id TEXT NOT NULL,
                path_type TEXT NOT NULL DEFAULT 'BALANCED',
                path_sequence TEXT NOT NULL,
                expected_value REAL NOT NULL,
                risk_adjusted_value REAL NOT NULL,
                execution_complexity TEXT NOT NULL CHECK(execution_complexity IN ('low','medium','high','very_high')),
                resource_requirements TEXT NOT NULL,
                estimated_duration INTEGER,
                dependencies TEXT,
                constraints TEXT,
                evaluation_score INTEGER NOT NULL CHECK(evaluation_score >= 0 AND evaluation_score <= 100),
                recommendation TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_mcs_tree ON monte_carlo_simulations(decision_tree_id);
            CREATE INDEX IF NOT EXISTS idx_mcs_path ON monte_carlo_simulations(path_id);
            CREATE INDEX IF NOT EXISTS idx_path_evaluations_tree ON path_evaluations(decision_tree_id);
            CREATE INDEX IF NOT EXISTS idx_path_evaluations_score ON path_evaluations(evaluation_score DESC);
            """
        )
        self.conn.commit()

    def _now(self) -> str:
        """Zwraca aktualny timestamp ISO 8601 w UTC."""
        return datetime.now(timezone.utc).isoformat()

    def _generate_id(self, prefix: str) -> str:
        """Generuje unikalny identyfikator z prefiksem."""
        raw = f"{prefix}-{self._now()}-{random.randint(1000, 999999)}"
        return f"{prefix}_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"

    # ------------------------------------------------------------------
    # DRZEWA DECYZYJNE
    # ------------------------------------------------------------------

    def build_decision_tree(self, context: dict) -> dict:
        """Buduje drzewo decyzyjne na podstawie kontekstu z W1.

        Generuje 3-5 ścieżek decyzyjnych w zależności od klasyfikacji:
            - CORE_PROJECT → 5 ścieżek (wszystkie)
            - experiment / research → 4 ścieżki (bez DELEGATED)
            - routine → 3 ścieżki (AGGRESSIVE, BALANCED, CAUTIOUS)
            - noise → 2 ścieżki (BALANCED, CAUTIOUS)

        Args:
            context: Słownik z danymi z W1 Identity Core, np.:
                {
                    'input': 'Zbuduj system automatyzacji',
                    'classification': 'core_project',
                    'alignment_score': 0.92,
                    'dna_match': {'leverage': 0.9, 'creation': 0.8},
                    'urgency': 7.5,
                    'complexity': 8.0,
                }

        Returns:
            {
                'tree_id': str,
                'paths': List[PathDefinition],
                'classification': str,
                'context': dict,
            }
        """
        tree_id = self._generate_id("tree")
        classification = context.get("classification", "routine")

        # Wybierz szablony ścieżek w zależności od klasyfikacji
        templates = self._select_templates(classification)

        # Wygeneruj ścieżki
        paths = self._generate_paths(context, templates, tree_id)

        # Zapisz drzewo w SQLite
        decision_context = json.dumps(
            {
                "input": context.get("input", ""),
                "intent": context.get("intent", {}),
                "classification": classification,
                "dna_score": context.get("alignment_score", 0.0),
                "urgency": context.get("urgency", 5.0),
                "complexity": context.get("complexity", 5.0),
                "dna_match": context.get("dna_match", {}),
            },
            ensure_ascii=False,
        )

        self.conn.execute(
            """
            INSERT INTO decision_trees (id, root_decision_id, decision_context,
                                        available_paths, explored_paths,
                                        created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                tree_id,
                context.get("root_decision_id"),
                decision_context,
                len(paths),
                0,
                self._now(),
            ),
        )
        self.conn.commit()

        return {
            "tree_id": tree_id,
            "paths": paths,
            "classification": classification,
            "context": context,
        }

    def _select_templates(self, classification: str) -> List[str]:
        """Wybiera szablony ścieżek na podstawie klasyfikacji.

        Args:
            classification: Klasyfikacja z W1 (core_project/experiment/research/routine/noise).

        Returns:
            Lista kluczy z PATH_TEMPLATES.
        """
        mapping = {
            "core_project": ["AGGRESSIVE", "BALANCED", "CAUTIOUS", "ITERATIVE", "DELEGATED"],
            "experiment": ["AGGRESSIVE", "BALANCED", "CAUTIOUS", "ITERATIVE"],
            "research": ["AGGRESSIVE", "BALANCED", "CAUTIOUS", "ITERATIVE"],
            "routine": ["AGGRESSIVE", "BALANCED", "CAUTIOUS"],
            "noise": ["BALANCED", "CAUTIOUS"],
        }
        return mapping.get(classification, ["BALANCED", "CAUTIOUS"])

    def _generate_paths(
        self,
        context: dict,
        template_keys: List[str],
        tree_id: str,
    ) -> List[PathDefinition]:
        """Generuje ścieżki decyzyjne na podstawie kontekstu i szablonów.

        Każda ścieżka to lista kroków: [{step, action, estimated_prob, cost}, ...].
        Liczba kroków zależy od złożoności (context['complexity']).

        Args:
            context: Kontekst decyzji z W1.
            template_keys: Lista wybranych szablonów ścieżek.
            tree_id: ID drzewa decyzyjnego.

        Returns:
            Lista zdefiniowanych ścieżek (PathDefinition).
        """
        paths: List[PathDefinition] = []
        complexity = float(context.get("complexity", 5.0))
        urgency = float(context.get("urgency", 5.0))
        alignment = float(context.get("alignment_score", 0.5))

        # Liczba kroków: 3-8 w zależności od złożoności
        num_steps = max(3, min(6, int(complexity / 2.0) + 1))

        for idx, template_key in enumerate(template_keys):
            template = PATH_TEMPLATES[template_key]
            path_id = f"{tree_id}_path_{idx}_{template_key.lower()}"

            steps: List[DecisionStep] = []
            base_prob = template["base_prob"]

            # Modyfikacja base_prob na podstawie kontekstu
            # Wyższy alignment = wyższe prawdopodobieństwo sukcesu
            alignment_boost = (alignment - 0.5) * 0.15
            # Wyższa pilność = szybciej, ale ryzykowniej
            urgency_penalty = (urgency - 5.0) * 0.01

            current_prob = min(0.98, max(0.10, base_prob + alignment_boost - urgency_penalty))

            for step_num in range(1, num_steps + 1):
                # Prawdopodobieństwo maleje z każdym krokiem (decay)
                step_prob = current_prob * (1 - template["prob_decay"]) ** (step_num - 1)
                step_prob = min(0.98, max(0.05, step_prob))

                # Koszt kroku
                base_cost = 10.0 * template["cost_factor"]
                cost = base_cost * (1 + (step_num - 1) * 0.2)

                # Nazwa akcji
                action = self._generate_action_name(template_key, step_num, num_steps)

                steps.append(
                    DecisionStep(
                        step=step_num,
                        action=action,
                        estimated_prob=round(step_prob, 4),
                        cost=round(cost, 2),
                    )
                )

            paths.append(
                PathDefinition(
                    path_id=path_id,
                    path_type=template_key,
                    steps=steps,
                    description=template["description"],
                )
            )

        return paths

    def _generate_action_name(self, path_type: str, step: int, total: int) -> str:
        """Generuje nazwę akcji dla kroku ścieżki.

        Args:
            path_type: Typ ścieżki (AGGRESSIVE/BALANCED/CAUTIOUS/ITERATIVE/DELEGATED).
            step: Numer kroku (1-based).
            total: Całkowita liczba kroków.

        Returns:
            Opis akcji jako string.
        """
        phase = "init"
        if step == 1:
            phase = "init"
        elif step <= total // 3:
            phase = "early"
        elif step <= 2 * total // 3:
            phase = "mid"
        else:
            phase = "late"

        actions = {
            "AGGRESSIVE": {
                "init": "Szybki start — maksymalne zaangażowanie zasobów",
                "early": "Równoległe wykonanie zadań priorytetowych",
                "mid": "Intensywna implementacja bez pełnej walidacji",
                "late": "Deploy + natychmiastowe monitorowanie",
            },
            "BALANCED": {
                "init": "Analiza wymagań i planowanie zasobów",
                "early": "Implementacja modułów z podstawowymi testami",
                "mid": "Integracja komponentów i walidacja",
                "late": "Finalizacja, testy akceptacyjne i wdrożenie",
            },
            "CAUTIOUS": {
                "init": "Głęboka analiza i research rozwiązań",
                "early": "Prototypowanie i proof-of-concept",
                "mid": "Szczegółowa implementacja z pełnymi testami",
                "late": "Ekspertyza, audyt i stopniowe wdrożenie",
            },
            "ITERATIVE": {
                "init": "Budowa MVP z minimalnym zakresem",
                "early": "Pierwsza iteracja + feedback loop",
                "mid": "Kolejne iteracje z uczeniem się z metryk",
                "late": "Optymalizacja na podstawie zebranych danych",
            },
            "DELEGATED": {
                "init": "Dekompozycja zadania i przydział agentów",
                "early": "Równoległa praca agentów specjalistycznych",
                "mid": "Synchronizacja wyników i rozwiązywanie konfliktów",
                "late": "Agregacja wyników i finalna weryfikacja",
            },
        }

        path_actions = actions.get(path_type, actions["BALANCED"])
        return path_actions.get(phase, f"Krok {step} wykonania")

    # ------------------------------------------------------------------
    # SYMULACJE MONTE CARLO
    # ------------------------------------------------------------------

    def run_monte_carlo(
        self,
        tree_id: str,
        path_id: str,
        path_definition: List[DecisionStep],
        iterations: int = DEFAULT_ITERATIONS,
    ) -> MonteCarloResult:
        """Symulacja Monte Carlo dla danej ścieżki.

        Dla każdej iteracji:
            1. Symuluje wykonanie każdego kroku ścieżki.
            2. Każdy krok ma estimated_prob — losuje czy się udał.
            3. Jeśli wszystkie kroki udane → sukces (outcome = suma wartości).
            4. Jeśli którykolwiek krok nieudany → porażka (outcome = 0 lub koszt).

        Args:
            tree_id: ID drzewa decyzyjnego.
            path_id: ID ścieżki.
            path_definition: Lista kroków (DecisionStep).
            iterations: Liczba iteracji (domyślnie 1000, min 100, max 10000).

        Returns:
            MonteCarloResult z pełnymi wynikami symulacji.
        """
        iterations = max(MIN_ITERATIONS, min(MAX_ITERATIONS, iterations))

        outcomes: List[float] = []
        success_count = 0
        partial_successes: Dict[int, int] = {i: 0 for i in range(len(path_definition) + 1)}

        for _ in range(iterations):
            success, outcome, completed_steps = self._simulate_path(path_definition)
            outcomes.append(outcome)
            partial_successes[completed_steps] = partial_successes.get(completed_steps, 0) + 1
            if success:
                success_count += 1

        success_rate = (success_count / iterations) * 100.0
        average_outcome = statistics.mean(outcomes) if outcomes else 0.0
        variance = statistics.pvariance(outcomes) if len(outcomes) > 1 else 0.0
        risk_score = max(0.0, min(100.0, 100.0 - success_rate))

        # Dystrybucja wyników (histogram)
        distribution = self._build_distribution(outcomes)

        simulation_data = {
            "outcomes": outcomes[:200],  # Przechowuj próbkę dla oszczędności
            "distribution": distribution,
            "partial_successes": partial_successes,
            "median_outcome": statistics.median(outcomes) if outcomes else 0.0,
            "min_outcome": min(outcomes) if outcomes else 0.0,
            "max_outcome": max(outcomes) if outcomes else 0.0,
        }

        result = MonteCarloResult(
            simulation_id=self._generate_id("mcs"),
            tree_id=tree_id,
            path_id=path_id,
            iterations=iterations,
            success_rate=round(success_rate, 4),
            average_outcome=round(average_outcome, 4),
            variance=round(variance, 4),
            risk_score=round(risk_score, 2),
            simulation_data=simulation_data,
            created_at=self._now(),
        )

        # Zapisz do SQLite
        self._save_monte_carlo_result(result)

        return result

    def _simulate_path(
        self,
        path_definition: List[DecisionStep],
    ) -> Tuple[bool, float, int]:
        """Jedna iteracja symulacji.

        Dla każdego kroku losuje z estimated_prob.
        Zwraca (success, outcome, completed_steps).

        Args:
            path_definition: Lista kroków do symulacji.

        Returns:
            (czy_wszystkie_udane, wynik_końcowy, liczba_ukończonych_kroków).
        """
        total_value = 0.0
        completed_steps = 0

        for step in path_definition:
            # Losowanie: czy krok się udał
            if random.random() < step.estimated_prob:
                total_value += step.cost * 1.5  # Sukces = wartość dodana
                completed_steps += 1
            else:
                # Porażka — zwróć częściowy wynik lub 0
                total_value *= 0.3  # 30% resztkowej wartości
                return False, round(total_value, 4), completed_steps

        return True, round(total_value, 4), completed_steps

    def _build_distribution(self, outcomes: List[float]) -> dict:
        """Buduje histogram dystrybucji wyników.

        Args:
            outcomes: Lista wyników z symulacji.

        Returns:
            Słownik z zakresami wartości i ich częstotliwościami.
        """
        if not outcomes:
            return {}

        min_val = min(outcomes)
        max_val = max(outcomes)
        if max_val == min_val:
            return {"single": len(outcomes)}

        num_bins = min(10, len(set(outcomes)))
        bin_width = (max_val - min_val) / num_bins
        distribution: Dict[str, int] = {}

        for i in range(num_bins):
            low = min_val + i * bin_width
            high = min_val + (i + 1) * bin_width
            count = sum(1 for o in outcomes if low <= o <= high)
            label = f"{low:.1f}-{high:.1f}"
            distribution[label] = count

        return distribution

    def _save_monte_carlo_result(self, result: MonteCarloResult) -> None:
        """Zapisuje wynik symulacji Monte Carlo do SQLite.

        Args:
            result: Obiekt MonteCarloResult do zapisania.
        """
        self.conn.execute(
            """
            INSERT INTO monte_carlo_simulations
                (id, decision_tree_id, path_id, iterations, success_rate,
                 average_outcome, variance, risk_score, simulation_data, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result.simulation_id,
                result.tree_id,
                result.path_id,
                result.iterations,
                result.success_rate,
                result.average_outcome,
                result.variance,
                int(result.risk_score),
                json.dumps(result.simulation_data, ensure_ascii=False),
                result.created_at,
            ),
        )
        self.conn.commit()

    # ------------------------------------------------------------------
    # OCENA ŚCIEŻEK
    # ------------------------------------------------------------------

    def evaluate_paths(self, tree_id: str) -> List[PathEvaluation]:
        """Ocenia wszystkie ścieżki drzewa i wybiera optymalną.

        Dla każdej ścieżki:
            1. Pobiera wyniki Monte Carlo.
            2. Oblicza EV = success_rate * average_outcome.
            3. Oblicza risk_adjusted_value = EV * (1 - risk_score/100).
            4. Ocenia complexity (low/medium/high/very_high).
            5. evaluation_score = weighted sum (success*0.3 + EV*0.3 + risk_adj*0.2 + compound*0.2).
            6. Generuje recommendation.

        Args:
            tree_id: ID drzewa decyzyjnego.

        Returns:
            Lista ocen posortowana malejąco po evaluation_score.
        """
        # Pobierz wszystkie symulacje dla tego drzewa
        cursor = self.conn.execute(
            """
            SELECT * FROM monte_carlo_simulations
            WHERE decision_tree_id = ?
            ORDER BY path_id
            """,
            (tree_id,),
        )
        simulations = cursor.fetchall()

        if not simulations:
            return []

        evaluations: List[PathEvaluation] = []

        for sim_row in simulations:
            sim = dict(sim_row)
            path_id = sim["path_id"]

            # Parsuj dane ścieżki z path_id
            path_type = path_id.split("_")[-1].upper() if "_" in path_id else "BALANCED"

            # Pobierz definicję ścieżki (steps z tree context)
            tree_cursor = self.conn.execute(
                "SELECT decision_context FROM decision_trees WHERE id = ?",
                (tree_id,),
            )
            tree_row = tree_cursor.fetchone()
            path_sequence = []  # Wypełnimy później z wewnętrznego cache

            # Oblicz EV i risk-adjusted value
            ev = (sim["success_rate"] / 100.0) * sim["average_outcome"]
            risk_adj = ev * (1 - sim["risk_score"] / 100.0)

            # Oblicz compound effect
            compound = self._calculate_compound_effect(
                {"path_type": path_type, "success_rate": sim["success_rate"]}
            )

            # Ocena complexity
            complexity_score = sim["success_rate"] * 0.4 + (100 - sim["risk_score"]) * 0.3 + compound * 30
            execution_complexity = self._classify_complexity(complexity_score)

            # Oblicz estimated_duration
            duration = self._estimate_duration(path_type, sim["iterations"])

            # Resource requirements
            resources = self._estimate_resources(path_type, sim["average_outcome"])

            # evaluation_score (0-100)
            raw_score = (
                (sim["success_rate"] / 100.0) * EVAL_WEIGHTS["success_rate"] * 100
                + min(ev / 50.0, 1.0) * EVAL_WEIGHTS["ev"] * 100
                + min(risk_adj / 30.0, 1.0) * EVAL_WEIGHTS["risk_adj"] * 100
                + compound * EVAL_WEIGHTS["compound"] * 100
            )
            evaluation_score = int(max(0, min(100, raw_score)))

            # Rekomendacja
            recommendation = self._generate_recommendation(
                path_type, sim["success_rate"], sim["risk_score"], evaluation_score
            )

            eval_obj = PathEvaluation(
                evaluation_id=self._generate_id("eval"),
                tree_id=tree_id,
                path_id=path_id,
                path_type=path_type,
                path_sequence=path_sequence,
                expected_value=round(ev, 4),
                risk_adjusted_value=round(risk_adj, 4),
                execution_complexity=execution_complexity,
                resource_requirements=resources,
                estimated_duration=duration,
                dependencies=self._estimate_dependencies(path_type),
                constraints=self._estimate_constraints(path_type),
                evaluation_score=evaluation_score,
                recommendation=recommendation,
                created_at=self._now(),
            )

            evaluations.append(eval_obj)

        # Sortuj malejąco po evaluation_score
        evaluations.sort(key=lambda e: e.evaluation_score, reverse=True)

        # Zapisz wszystkie oceny do SQLite
        for eval_obj in evaluations:
            self._save_path_evaluation(eval_obj)

        # Zaktualizuj drzewo — optimal_path i confidence_score
        if evaluations:
            best = evaluations[0]
            self.conn.execute(
                """
                UPDATE decision_trees
                SET optimal_path_id = ?,
                    confidence_score = ?,
                    explored_paths = ?,
                    completed_at = ?
                WHERE id = ?
                """,
                (
                    best.path_id,
                    best.evaluation_score,
                    len(evaluations),
                    self._now(),
                    tree_id,
                ),
            )
            self.conn.commit()

        return evaluations

    def _calculate_compound_effect(self, path: dict) -> float:
        """Oblicza przewidywany Compound Effect dla ścieżki.

        Iterative paths mają wyższy compound (iteracje = learning).
        Zwraca score 0.0-1.0.

        Args:
            path: Słownik z danymi ścieżki (path_type, success_rate, ...).

        Returns:
            Wartość compound effect w zakresie 0.0-1.0.
        """
        path_type = path.get("path_type", "BALANCED")
        base_bonus = PATH_TEMPLATES.get(path_type, PATH_TEMPLATES["BALANCED"])["compound_bonus"]

        # Sukces zwiększa compound (feedback loop)
        success_rate = path.get("success_rate", 50.0)
        success_boost = (success_rate / 100.0) * 0.15

        # Iterative i Delegated mają najwyższy potencjał compound
        type_multiplier = {
            "ITERATIVE": 1.5,
            "DELEGATED": 1.2,
            "BALANCED": 1.0,
            "CAUTIOUS": 0.8,
            "AGGRESSIVE": 0.6,
        }.get(path_type, 1.0)

        compound = min(1.0, (base_bonus + success_boost) * type_multiplier)
        return round(compound, 4)

    def _classify_complexity(self, score: float) -> str:
        """Klasyfikuje złożoność na podstawie wyniku.

        Args:
            score: Wartość numeryczna do sklasyfikowania.

        Returns:
            'low', 'medium', 'high' lub 'very_high'.
        """
        for threshold, label in COMPLEXITY_THRESHOLDS:
            if score <= threshold:
                return label
        return "very_high"

    def _estimate_duration(self, path_type: str, iterations: int) -> int:
        """Szacuje czas trwania ścieżki w minutach.

        Args:
            path_type: Typ ścieżki.
            iterations: Liczba iteracji (wpływa na czas symulacji).

        Returns:
            Szacowany czas w minutach.
        """
        base = {
            "AGGRESSIVE": 30,
            "BALANCED": 60,
            "CAUTIOUS": 120,
            "ITERATIVE": 90,
            "DELEGATED": 100,
        }.get(path_type, 60)

        # Dodaj czas na analizę (zależny od iteracji)
        analysis_time = iterations // 50
        return base + analysis_time

    def _estimate_resources(self, path_type: str, avg_outcome: float) -> dict:
        """Szacuje wymagania zasobowe.

        Args:
            path_type: Typ ścieżki.
            avg_outcome: Średni wynik z symulacji.

        Returns:
            Słownik z wymaganiami (time, agents, compute).
        """
        return {
            "time": f"{self._estimate_duration(path_type, 1000)} min",
            "agents": {
                "AGGRESSIVE": 2,
                "BALANCED": 3,
                "CAUTIOUS": 4,
                "ITERATIVE": 3,
                "DELEGATED": 5,
            }.get(path_type, 3),
            "compute": "high" if avg_outcome > 100 else "medium" if avg_outcome > 50 else "low",
        }

    def _estimate_dependencies(self, path_type: str) -> List[str]:
        """Zwraca zależności modułowe dla ścieżki.

        Args:
            path_type: Typ ścieżki.

        Returns:
            Lista nazw modułów zależnych.
        """
        deps = {
            "AGGRESSIVE": ["w1_identity", "w5_fuko_ram"],
            "BALANCED": ["w1_identity", "w3_fuko_flow", "w5_fuko_ram"],
            "CAUTIOUS": ["w1_identity", "w2_fuko_state", "w3_fuko_flow", "w5_fuko_ram"],
            "ITERATIVE": ["w1_identity", "w3_fuko_flow", "w5_fuko_ram", "w6_fuko_learn"],
            "DELEGATED": ["w1_identity", "w3_fuko_flow", "w5_fuko_ram", "w7_fuko_orchestrate"],
        }
        return deps.get(path_type, ["w1_identity"])

    def _estimate_constraints(self, path_type: str) -> dict:
        """Zwraca ograniczenia dla ścieżki.

        Args:
            path_type: Typ ścieżki.

        Returns:
            Słownik z ograniczeniami.
        """
        return {
            "AGGRESSIVE": {"max_time": "krótki", "quality": "dostateczna", "budget": "niski"},
            "BALANCED": {"max_time": "standardowy", "quality": "dobra", "budget": "standardowy"},
            "CAUTIOUS": {"max_time": "elastyczny", "quality": "wysoka", "budget": "wysoki"},
            "ITERATIVE": {"max_time": "iteracyjny", "quality": "rośnie", "budget": "rozsądny"},
            "DELEGATED": {"max_time": "zależny od agentów", "quality": "zmienna", "budget": "rozproszony"},
        }.get(path_type, {})

    def _generate_recommendation(
        self,
        path_type: str,
        success_rate: float,
        risk_score: float,
        eval_score: int,
    ) -> str:
        """Generuje tekstową rekomendację na podstawie wyników.

        Args:
            path_type: Typ ścieżki.
            success_rate: Wskaźnik sukcesu (%).
            risk_score: Wskaźnik ryzyka (0-100).
            eval_score: Ocena końcowa (0-100).

        Returns:
            Tekst rekomendacji po polsku.
        """
        parts = [f"Ścieżka {path_type}:"]

        if eval_score >= 80:
            parts.append("SILNIE ZALECANA — wysoka przewidywalność sukcesu")
        elif eval_score >= 60:
            parts.append("ZALECANA — dobra równowaga ryzyko/zysk")
        elif eval_score >= 40:
            parts.append("AKCEPTOWALNA — rozważ alternatywy")
        else:
            parts.append("NIEZALECANA — wysokie ryzyko porażki")

        parts.append(f"Prawdopodobieństwo sukcesu: {success_rate:.1f}%, Ryzyko: {risk_score:.1f}/100")

        if path_type == "ITERATIVE" and eval_score >= 60:
            parts.append("Potencjał Compound Effect — warto rozważyć mimo wyższego początkowego kosztu.")

        return " ".join(parts)

    def _save_path_evaluation(self, evaluation: PathEvaluation) -> None:
        """Zapisuje ocenę ścieżki do SQLite.

        Args:
            evaluation: Obiekt PathEvaluation do zapisania.
        """
        self.conn.execute(
            """
            INSERT INTO path_evaluations
                (id, decision_tree_id, path_id, path_type, path_sequence, expected_value,
                 risk_adjusted_value, execution_complexity, resource_requirements,
                 estimated_duration, dependencies, constraints,
                 evaluation_score, recommendation, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                evaluation.evaluation_id,
                evaluation.tree_id,
                evaluation.path_id,
                evaluation.path_type,
                json.dumps(evaluation.path_sequence, ensure_ascii=False),
                evaluation.expected_value,
                evaluation.risk_adjusted_value,
                evaluation.execution_complexity,
                json.dumps(evaluation.resource_requirements, ensure_ascii=False),
                evaluation.estimated_duration,
                json.dumps(evaluation.dependencies, ensure_ascii=False),
                json.dumps(evaluation.constraints, ensure_ascii=False),
                evaluation.evaluation_score,
                evaluation.recommendation,
                evaluation.created_at,
            ),
        )
        self.conn.commit()

    # ------------------------------------------------------------------
    # 6 KRYTERIÓW PRIORYTETYZACJI
    # ------------------------------------------------------------------

    def evaluate_six_criteria(self, input_text: str, classification: str) -> dict:
        """Ocenia wejście pod kątem 6 kryteriów priorytetyzacji KK1.

        Dla każdego kryterium:
            1. Liczy dopasowania słów kluczowych w tekście.
            2. Oblicza score = (matches / total_keywords) * weight.
            3. Jeśli classification == 'CORE_PROJECT' → bonus +0.1 per kryterium.
            4. Zwraca szczegółowy dict z wynikami i total_score 0.0-1.0.

        Args:
            input_text: Tekst wejściowy do analizy.
            classification: Klasyfikacja z W1 (np. 'core_project').

        Returns:
            Słownik {criterion_name: {score, weight, raw_matches, description}, total_score}.
        """
        if not input_text:
            return {"total_score": 0.0}

        text_lower = input_text.lower()
        results: dict = {}
        total_weighted_score = 0.0
        total_weights = 0.0

        core_project_bonus = 0.1 if classification.upper() == "CORE_PROJECT" else 0.0

        for criterion_name, criterion_data in self.SIX_CRITERIA.items():
            keywords = criterion_data["keywords"]
            weight = criterion_data["weight"]
            description = criterion_data["description"]

            # Licz dopasowania
            raw_matches = 0
            for kw in keywords:
                if kw.lower() in text_lower:
                    raw_matches += 1

            # Score bazowy
            total_keywords = len(keywords)
            if total_keywords > 0:
                base_score = (raw_matches / total_keywords) * weight
            else:
                base_score = 0.0

            # Bonus dla CORE_PROJECT
            adjusted_score = min(1.0, base_score + core_project_bonus)

            results[criterion_name] = {
                "score": round(adjusted_score, 4),
                "weight": weight,
                "raw_matches": raw_matches,
                "description": description,
            }

            total_weighted_score += adjusted_score * weight
            total_weights += weight

        # total_score = sum(score * weight) / sum(weights) → 0.0-1.0
        total_score = (
            total_weighted_score / total_weights if total_weights > 0 else 0.0
        )
        results["total_score"] = round(min(1.0, max(0.0, total_score)), 4)

        return results

    # ------------------------------------------------------------------
    # GŁÓWNA METODA
    # ------------------------------------------------------------------

    def evaluate_decision(self, w1_context: dict) -> DecisionResult:
        """Główna metoda — pełna analiza probabilistyczna decyzji.

        Pipeline:
            1. build_decision_tree(w1_context) → tree_id + paths.
            2. Dla każdej ścieżki: run_monte_carlo(tree_id, path_id, path).
            3. evaluate_paths(tree_id) → ranked paths.
            4. confidence_score = top_path.evaluation_score.
            5. Zapisz wynik do decision_trees.
            6. Zwróć DecisionResult.

        Jeśli classification != 'core_project' → uproszczona analiza (1-2 ścieżki).

        Args:
            w1_context: Kontekst z W1 Identity Core.

        Returns:
            DecisionResult z confidence_score, rekomendacją i wszystkimi ścieżkami.
        """
        # Krok 1: Zbuduj drzewo
        tree_result = self.build_decision_tree(w1_context)
        tree_id = tree_result["tree_id"]
        paths = tree_result["paths"]

        # Krok 2: Uruchom Monte Carlo dla każdej ścieżki
        mc_results: List[MonteCarloResult] = []
        for path_def in paths:
            mc_result = self.run_monte_carlo(
                tree_id=tree_id,
                path_id=path_def.path_id,
                path_definition=path_def.steps,
                iterations=w1_context.get("mc_iterations", DEFAULT_ITERATIONS),
            )
            mc_results.append(mc_result)

        # Krok 3: Oceń ścieżki
        evaluations = self.evaluate_paths(tree_id)

        # Krok 3a: Oceń 6 kryteriów priorytetyzacji
        input_text = w1_context.get("input", "")
        classification = w1_context.get("classification", "routine")
        six_criteria_scores = self.evaluate_six_criteria(input_text, classification)

        # Krok 4: Zbuduj DecisionResult
        if evaluations:
            best = evaluations[0]
            confidence_score = best.evaluation_score
            recommended_path = {
                "path_id": best.path_id,
                "path_type": best.path_type,
                "evaluation_score": best.evaluation_score,
                "recommendation": best.recommendation,
                "expected_value": best.expected_value,
                "risk_adjusted_value": best.risk_adjusted_value,
                "execution_complexity": best.execution_complexity,
                "estimated_duration": best.estimated_duration,
            }
        else:
            confidence_score = 0
            recommended_path = {"error": "Brak ocenionych ścieżek"}

        # Oblicz compound_effect z najlepszej ścieżki
        compound_effect = self._calculate_compound_effect(
            {"path_type": recommended_path.get("path_type", "BALANCED"), "success_rate": confidence_score}
        )

        # Risk assessment
        risk_assessment = {
            "overall_risk": mc_results[0].risk_score if mc_results else 50.0,
            "path_risks": [
                {
                    "path_id": mc.path_id,
                    "risk_score": mc.risk_score,
                    "success_rate": mc.success_rate,
                }
                for mc in mc_results
            ],
            "risk_level": "low" if (mc_results and mc_results[0].risk_score < 30)
            else "medium" if (mc_results and mc_results[0].risk_score < 60)
            else "high",
        }

        all_paths = [
            {
                "path_id": e.path_id,
                "path_type": e.path_type,
                "evaluation_score": e.evaluation_score,
                "expected_value": e.expected_value,
                "risk_adjusted_value": e.risk_adjusted_value,
                "execution_complexity": e.execution_complexity,
                "recommendation": e.recommendation,
            }
            for e in evaluations
        ]

        result = DecisionResult(
            tree_id=tree_id,
            confidence_score=confidence_score,
            recommended_path=recommended_path,
            all_paths=all_paths,
            risk_assessment=risk_assessment,
            compound_effect=compound_effect,
            six_criteria_scores=six_criteria_scores,
            timestamp=self._now(),
        )

        # Opcjonalnie: zapisz ślad w FukoRamEngine
        if self.fuko_ram is not None:
            try:
                self.fuko_ram.record_decision_trace(
                    agent_id="fuko_prob",
                    decision_result={
                        "tree_id": tree_id,
                        "confidence_score": confidence_score,
                        "recommended_path_type": recommended_path.get("path_type", "unknown"),
                        "compound_effect": compound_effect,
                    },
                )
            except Exception:
                pass  # FukoRam jest opcjonalny

        return result

    # ------------------------------------------------------------------
    # INTEGRACJA Z PIPELINE FUKO-FLOW
    # ------------------------------------------------------------------

    def patch_fuko_flow(self, fuko_engine: Any) -> Any:
        """Łata FUKAFlowV2.process() o warstwę probabilistyczną.

        Przed routingiem:
            1. Jeśli intent.confidence < 0.7 → uruchom evaluate_decision().
            2. Dodaj confidence_score do outputu.
            3. Jeśli CORE_PROJECT → dodaj paths i compound_effect.

        Args:
            fuko_engine: Instancja FUKAFlowV2.

        Returns:
            Spatchowany fuko_engine.
        """
        original_process = getattr(fuko_engine, "process", None)

        if original_process is None:
            raise ValueError("fuko_engine musi mieć metodę process()")

        # Zachowaj referencję do self
        prob_engine = self

        def patched_process(user_input: str) -> dict:
            """Spatchowana wersja process() z warstwą probabilistyczną."""
            # Wywołaj oryginalny process
            result = original_process(user_input)

            # Pobierz confidence intencji
            intent_confidence = result.get("intent", {}).get("confidence", 1.0)

            # Jeśli niskie confidence — uruchom analizę probabilistyczną
            if intent_confidence < 0.7:
                # Zbuduj kontekst z wyniku FUKO-FLOW
                w1_context = {
                    "input": user_input,
                    "classification": result.get("routing", {}).get("target_agent", "routine"),
                    "alignment_score": result.get("scoring", {}).get("urgency", 5.0) / 10.0,
                    "urgency": result.get("scoring", {}).get("urgency", 5.0),
                    "complexity": result.get("scoring", {}).get("complexity", 5.0),
                    "intent": result.get("intent", {}),
                    "mc_iterations": DEFAULT_ITERATIONS,
                }

                prob_result = prob_engine.evaluate_decision(w1_context)

                # Wzbogać wynik FUKO-FLOW
                result["probabilistic_layer"] = {
                    "confidence_score": prob_result.confidence_score,
                    "tree_id": prob_result.tree_id,
                    "recommended_path": prob_result.recommended_path,
                    "compound_effect": prob_result.compound_effect,
                    "risk_assessment": prob_result.risk_assessment,
                }

                # Jeśli CORE_PROJECT — dodaj pełne ścieżki
                if w1_context["classification"] == "core_project":
                    result["probabilistic_layer"]["all_paths"] = prob_result.all_paths
                    result["probabilistic_layer"]["compound_effect"] = (
                        prob_result.compound_effect
                    )

            else:
                # Wysokie confidence — dodaj tylko score
                result["probabilistic_layer"] = {
                    "confidence_score": int(intent_confidence * 100),
                    "note": "Wysokie confidence intencji — analiza probabilistyczna opcjonalna",
                }

            return result

        # Zamień metodę
        fuko_engine.process = patched_process

        # Oznacz jako spatchowany
        fuko_engine._fuko_prob_patched = True
        fuko_engine._fuko_prob_engine = self

        return fuko_engine

    # ------------------------------------------------------------------
    # RETRIEVAL — POBIERANIE DANYCH
    # ------------------------------------------------------------------

    def get_decision_history(self, limit: int = 20) -> List[dict]:
        """Zwraca historię decyzji z drzewami i ich wynikami.

        Args:
            limit: Maksymalna liczba rekordów.

        Returns:
            Lista słowników z danymi drzew decyzyjnych.
        """
        cursor = self.conn.execute(
            """
            SELECT * FROM decision_trees
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cursor.fetchall()

        history = []
        for row in rows:
            tree = dict(row)
            # Parsuj JSON context
            try:
                tree["decision_context_parsed"] = json.loads(tree["decision_context"])
            except (json.JSONDecodeError, KeyError):
                tree["decision_context_parsed"] = {}
            history.append(tree)

        return history

    def get_tree_details(self, tree_id: str) -> dict:
        """Zwraca pełne szczegóły drzewa + wszystkie ścieżki + symulacje.

        Args:
            tree_id: ID drzewa decyzyjnego.

        Returns:
            Słownik z drzewem, symulacjami i ocenami.
        """
        # Drzewo
        tree_cursor = self.conn.execute(
            "SELECT * FROM decision_trees WHERE id = ?",
            (tree_id,),
        )
        tree_row = tree_cursor.fetchone()

        if not tree_row:
            return {"error": f"Drzewo {tree_id} nie istnieje"}

        tree = dict(tree_row)
        try:
            tree["decision_context_parsed"] = json.loads(tree["decision_context"])
        except (json.JSONDecodeError, KeyError):
            tree["decision_context_parsed"] = {}

        # Symulacje Monte Carlo
        mc_cursor = self.conn.execute(
            "SELECT * FROM monte_carlo_simulations WHERE decision_tree_id = ? ORDER BY path_id",
            (tree_id,),
        )
        simulations = [dict(r) for r in mc_cursor.fetchall()]
        for sim in simulations:
            try:
                sim["simulation_data_parsed"] = json.loads(sim["simulation_data"])
            except (json.JSONDecodeError, KeyError):
                sim["simulation_data_parsed"] = {}

        # Oceny ścieżek
        eval_cursor = self.conn.execute(
            "SELECT * FROM path_evaluations WHERE decision_tree_id = ? ORDER BY evaluation_score DESC",
            (tree_id,),
        )
        evaluations = [dict(r) for r in eval_cursor.fetchall()]

        return {
            "tree": tree,
            "simulations": simulations,
            "evaluations": evaluations,
        }

    def get_stats(self) -> dict:
        """Zwraca statystyki systemu probabilistycznego.

        Returns:
            Słownik ze statystykami: total_trees, avg_confidence, avg_risk, top_paths.
        """
        # Liczba drzew
        cursor = self.conn.execute("SELECT COUNT(*) as count FROM decision_trees")
        total_trees = cursor.fetchone()["count"]

        # Średnie confidence
        cursor = self.conn.execute(
            "SELECT AVG(confidence_score) as avg_conf FROM decision_trees WHERE confidence_score IS NOT NULL"
        )
        avg_confidence = cursor.fetchone()["avg_conf"] or 0.0

        # Średnie ryzyko
        cursor = self.conn.execute(
            "SELECT AVG(risk_score) as avg_risk FROM monte_carlo_simulations"
        )
        avg_risk = cursor.fetchone()["avg_risk"] or 0.0

        # Top ścieżki (najwyższe evaluation_score)
        cursor = self.conn.execute(
            """
            SELECT * FROM path_evaluations
            ORDER BY evaluation_score DESC
            LIMIT 5
            """
        )
        top_paths = [dict(r) for r in cursor.fetchall()]

        # Rozkład klasyfikacji
        cursor = self.conn.execute(
            """
            SELECT decision_context FROM decision_trees
            """
        )
        classifications: Dict[str, int] = {}
        for row in cursor.fetchall():
            try:
                ctx = json.loads(row["decision_context"])
                cls = ctx.get("classification", "unknown")
                classifications[cls] = classifications.get(cls, 0) + 1
            except (json.JSONDecodeError, KeyError):
                pass

        return {
            "total_trees": total_trees,
            "avg_confidence": round(avg_confidence, 2),
            "avg_risk": round(avg_risk, 2),
            "top_paths": top_paths,
            "classification_distribution": classifications,
            "db_path": str(self.db_path),
            "timestamp": self._now(),
        }

    def close(self) -> None:
        """Zamyka połączenie z bazą danych."""
        if self.conn:
            self.conn.close()
            self.conn = None

    def __enter__(self) -> FukoProbEngine:
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Context manager exit — zamyka połączenie."""
        self.close()


# ---------------------------------------------------------------------------
# FUKO_OSINT — System Zewnętrznego Rozpoznania
# ---------------------------------------------------------------------------

class FukoOSINT:
    """FUKO_OSINT — System Zewnętrznego Rozpoznania.

    Poziom 2 w ontologii KK1. Monitoruje trendy kulturowe, zmiany modeli AI
    i globalne emocje, które mogą wpłynąć na styl decyzyjny.

    Filozofia: "Styl jako dziedzictwo — otoczenie kształtuje decyzje."
    """

    OSINT_SIGNALS: dict = {
        "market_trends": ["AI boom", "recession", "bull market", "regulation"],
        "tech_shifts": ["LLM evolution", "agentic AI", "multimodal", "edge computing"],
        "cultural_mood": ["optimistic", "pessimistic", "anxious", "euphoric", "cautious"],
        "competitive_landscape": ["new entrant", "consolidation", "disruption", "maturity"],
    }

    def __init__(self, db_path: Optional[str] = None) -> None:
        """Inicjalizacja systemu OSINT.

        Args:
            db_path: Ścieżka do bazy SQLite (domyślnie ~/.kk1-core-v2/fuko_osint.db).
        """
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_DIR / "fuko_osint.db"
        self.conn: Optional[sqlite3.Connection] = None

        # Upewnij się, że katalog istnieje
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        # Inicjalizacja bazy danych
        self._init_database()

    # ------------------------------------------------------------------
    # INICJALIZACJA BAZY DANYCH
    # ------------------------------------------------------------------

    def _init_database(self) -> None:
        """Tworzy tabelę osint_signals jeśli nie istnieje."""
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS osint_signals (
                id TEXT PRIMARY KEY,
                signal_type TEXT NOT NULL,
                signal_name TEXT NOT NULL,
                intensity REAL NOT NULL CHECK(intensity >= 0.0 AND intensity <= 1.0),
                relevance REAL NOT NULL CHECK(relevance >= 0.0 AND relevance <= 1.0),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_osint_type ON osint_signals(signal_type);
            CREATE INDEX IF NOT EXISTS idx_osint_name ON osint_signals(signal_name);
            CREATE INDEX IF NOT EXISTS idx_osint_created ON osint_signals(created_at DESC);
            """
        )
        self.conn.commit()

    def _now(self) -> str:
        """Zwraca aktualny timestamp ISO 8601 w UTC."""
        return datetime.now(timezone.utc).isoformat()

    def _generate_id(self, prefix: str) -> str:
        """Generuje unikalny identyfikator z prefiksem."""
        raw = f"{prefix}-{self._now()}-{random.randint(1000, 999999)}"
        return f"{prefix}_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"

    # ------------------------------------------------------------------
    # GŁÓWNE METODY
    # ------------------------------------------------------------------

    def record_signal(
        self,
        signal_type: str,
        signal_name: str,
        intensity: float,
        relevance: float,
    ) -> str:
        """Zapisuje sygnał zewnętrzny do bazy danych.

        Args:
            signal_type: Kategoria sygnału (np. 'market_trends', 'tech_shifts').
            signal_name: Nazwa sygnału (np. 'AI boom').
            intensity: Siła sygnału 0.0-1.0.
            relevance: Relewancja sygnału 0.0-1.0.

        Returns:
            ID zapisanego sygnału.
        """
        signal_id = self._generate_id("osint")
        intensity = max(0.0, min(1.0, float(intensity)))
        relevance = max(0.0, min(1.0, float(relevance)))

        self.conn.execute(
            """
            INSERT INTO osint_signals (id, signal_type, signal_name, intensity, relevance, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (signal_id, signal_type, signal_name, intensity, relevance, self._now()),
        )
        self.conn.commit()
        return signal_id

    def get_relevant_signals(self, context_keywords: list, top_k: int = 5) -> list:
        """Zwraca sygnały relevantne dla podanych słów kluczowych.

        Dopasowanie po nazwie sygnału (case-insensitive) lub po typie.

        Args:
            context_keywords: Lista słów kluczowych do dopasowania.
            top_k: Maksymalna liczba zwracanych sygnałów.

        Returns:
            Lista słowników z dopasowanymi sygnałami.
        """
        if not context_keywords:
            return []

        top_k = max(1, top_k)

        # Pobierz wszystkie sygnały, posortuj po relevance DESC
        cursor = self.conn.execute(
            """
            SELECT * FROM osint_signals
            ORDER BY relevance DESC, created_at DESC
            LIMIT 1000
            """
        )
        rows = cursor.fetchall()

        matched: list = []
        keywords_lower = [kw.lower() for kw in context_keywords]

        for row in rows:
            signal = dict(row)
            signal_name_lower = signal.get("signal_name", "").lower()
            signal_type_lower = signal.get("signal_type", "").lower()

            for kw in keywords_lower:
                if kw in signal_name_lower or kw in signal_type_lower:
                    matched.append(signal)
                    break

        # Posortuj po relevance * intensity (composite score) DESC
        matched.sort(
            key=lambda s: s.get("relevance", 0) * s.get("intensity", 0),
            reverse=True,
        )

        return matched[:top_k]

    def assess_environmental_risk(self, decision_context: dict) -> dict:
        """Ocenia ryzyko otoczeniowe dla decyzji.

        Analizuje sygnały OSINT i ocenia ich wpływ na kontekst decyzyjny.

        Args:
            decision_context: Kontekst decyzji, np.:
                {
                    'input': 'Zbuduj system AI',
                    'classification': 'core_project',
                    'keywords': ['AI', 'system', 'budowa'],
                }

        Returns:
            Słownik z environmental_risk_score, relevant_signals i recommendation.
        """
        keywords = decision_context.get("keywords", [])
        input_text = decision_context.get("input", "")

        # Jeśli brak keywords — wyciągnij z input_text
        if not keywords and input_text:
            keywords = input_text.lower().split()

        relevant = self.get_relevant_signals(keywords, top_k=10)

        # Oblicz environmental_risk_score
        if relevant:
            total_intensity = sum(s.get("intensity", 0) for s in relevant)
            total_relevance = sum(s.get("relevance", 0) for s in relevant)
            # Score: średnia ważona intensity * relevance, skalowana do 0-100
            weighted_sum = sum(
                s.get("intensity", 0) * s.get("relevance", 0) for s in relevant
            )
            environmental_risk_score = min(
                100.0, (weighted_sum / len(relevant)) * 100.0
            )
        else:
            total_intensity = 0.0
            total_relevance = 0.0
            environmental_risk_score = 0.0

        # Generuj rekomendację
        if environmental_risk_score >= 70:
            recommendation = (
                "WYSOKIE ryzyko otoczeniowe — rozważ opóźnienie decyzji "
                "lub przygotowanie planu awaryjnego."
            )
        elif environmental_risk_score >= 40:
            recommendation = (
                "UMIARKOWANE ryzyko otoczeniowe — monitoruj sygnały "
                "i miej plan B gotowy."
            )
        elif environmental_risk_score > 0:
            recommendation = (
                "NISKIE ryzyko otoczeniowe — otoczenie sprzyja decyzji."
            )
        else:
            recommendation = (
                "BRAK danych OSINT — brak zidentyfikowanych zagrożeń "
                "otoczeniowych."
            )

        return {
            "environmental_risk_score": round(environmental_risk_score, 2),
            "relevant_signals": relevant,
            "recommendation": recommendation,
            "timestamp": self._now(),
        }

    def get_stats(self) -> dict:
        """Zwraca statystyki systemu OSINT.

        Returns:
            Słownik ze statystykami: total_signals, signal_type_distribution,
            avg_intensity, avg_relevance.
        """
        # Całkowita liczba sygnałów
        cursor = self.conn.execute("SELECT COUNT(*) as count FROM osint_signals")
        total_signals = cursor.fetchone()["count"]

        # Średnia intensywność
        cursor = self.conn.execute(
            "SELECT AVG(intensity) as avg_intensity FROM osint_signals"
        )
        avg_intensity = cursor.fetchone()["avg_intensity"] or 0.0

        # Średnia relewancja
        cursor = self.conn.execute(
            "SELECT AVG(relevance) as avg_relevance FROM osint_signals"
        )
        avg_relevance = cursor.fetchone()["avg_relevance"] or 0.0

        # Rozkład typów sygnałów
        cursor = self.conn.execute(
            "SELECT signal_type, COUNT(*) as count FROM osint_signals GROUP BY signal_type"
        )
        type_distribution = {row["signal_type"]: row["count"] for row in cursor.fetchall()}

        # Rozkład nazw sygnałów
        cursor = self.conn.execute(
            "SELECT signal_name, COUNT(*) as count FROM osint_signals GROUP BY signal_name"
        )
        name_distribution = {row["signal_name"]: row["count"] for row in cursor.fetchall()}

        return {
            "total_signals": total_signals,
            "avg_intensity": round(avg_intensity, 4),
            "avg_relevance": round(avg_relevance, 4),
            "signal_type_distribution": type_distribution,
            "signal_name_distribution": name_distribution,
            "db_path": str(self.db_path),
            "timestamp": self._now(),
        }

    def close(self) -> None:
        """Zamyka połączenie z bazą danych."""
        if self.conn:
            self.conn.close()
            self.conn = None

    def __enter__(self) -> FukoOSINT:
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Context manager exit — zamyka połączenie."""
        self.close()


# ---------------------------------------------------------------------------
# DEMO / TEST
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 80)
    print("FUKO_PROB v2.0 — Silnik Prawdopodobieństwa i Złożoności Decyzyjnej")
    print("KK1 Core v2.0 — AGI Karola — Warstwa Probabilistyczna (W4)")
    print("=" * 80)
    print()

    # Użyj tymczasowej bazy dla dema
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "fuko_prob_demo.db"

        engine = FukoProbEngine(db_path=str(db_path))
        print(f"[INIT] Baza danych: {db_path}")
        print()

        # === DEMO 1: Decyzja CORE_PROJECT ===
        print("-" * 60)
        print("DEMO 1: Analiza decyzji CORE_PROJECT")
        print("-" * 60)

        w1_context = {
            "input": "Zbuduj system automatyzacji pipeline'u ML z monitoringiem i auto-skalowaniem",
            "classification": "core_project",
            "alignment_score": 0.92,
            "dna_match": {"leverage": 0.9, "creation": 0.85, "automation": 0.95},
            "urgency": 8.5,
            "complexity": 9.0,
            "intent": {"type": "build_system", "confidence": 0.88},
            "mc_iterations": 1000,
        }

        print(f"Input: {w1_context['input']}")
        print(f"Classification: {w1_context['classification']}")
        print(f"Alignment Score: {w1_context['alignment_score']:.2f}")
        print(f"Urgency: {w1_context['urgency']}/10 | Complexity: {w1_context['complexity']}/10")
        print()

        result = engine.evaluate_decision(w1_context)

        print(f"[TREE] ID: {result.tree_id}")
        print(f"[CONFIDENCE] Score: {result.confidence_score}/100")
        print(f"[COMPOUND] Effect: {result.compound_effect:.4f}")
        print()

        # Szczegóły drzewa
        details = engine.get_tree_details(result.tree_id)

        print("--- SYMULACJE MONTE CARLO ---")
        for sim in details["simulations"]:
            path_type = sim["path_id"].split("_")[-1].upper()
            print(
                f"  {path_type:12} | "
                f"Success: {sim['success_rate']:6.2f}% | "
                f"Avg Outcome: {sim['average_outcome']:8.2f} | "
                f"Risk: {sim['risk_score']:5.1f}/100 | "
                f"Variance: {sim['variance']:10.4f}"
            )
        print()

        print("--- RANKING ŚCIEŻEK ---")
        for rank, ev in enumerate(details["evaluations"], 1):
            marker = " ★ BEST" if rank == 1 else ""
            print(
                f"  #{rank} {ev['path_type']:12} | "
                f"Score: {ev['evaluation_score']:3d}/100 | "
                f"EV: {ev['expected_value']:8.2f} | "
                f"Risk-Adj: {ev['risk_adjusted_value']:8.2f} | "
                f"Complexity: {ev['execution_complexity']:10s}{marker}"
            )
        print()

        # Rekomendacja
        best = details["evaluations"][0] if details["evaluations"] else None
        if best:
            print("--- REKOMENDACJA ---")
            print(f"  {best['recommendation']}")
            print()

        # === DEMO 2: Uproszczona analiza (routine) ===
        print("-" * 60)
        print("DEMO 2: Analiza decyzji ROUTINE (uproszczona)")
        print("-" * 60)

        routine_context = {
            "input": "Wyślij raport tygodniowy",
            "classification": "routine",
            "alignment_score": 0.45,
            "urgency": 4.0,
            "complexity": 2.0,
            "mc_iterations": 500,
        }

        result2 = engine.evaluate_decision(routine_context)
        print(f"Input: {routine_context['input']}")
        print(f"Classification: {routine_context['classification']}")
        print(f"Confidence Score: {result2.confidence_score}/100")
        print(f"Liczba ścieżek: {len(result2.all_paths)}")
        for p in result2.all_paths:
            print(f"  - {p['path_type']:12} | Score: {p['evaluation_score']:3d}/100")
        print()

        # === DEMO 3: Statystyki ===
        print("-" * 60)
        print("DEMO 3: Statystyki systemu")
        print("-" * 60)

        stats = engine.get_stats()
        print(f"Total Trees:    {stats['total_trees']}")
        print(f"Avg Confidence: {stats['avg_confidence']:.2f}%")
        print(f"Avg Risk:       {stats['avg_risk']:.2f}/100")
        print(f"Class Dist:     {stats['classification_distribution']}")
        print()

        # === DEMO 4: Historia ===
        print("-" * 60)
        print("DEMO 4: Historia decyzji")
        print("-" * 60)

        history = engine.get_decision_history(limit=10)
        for h in history:
            ctx = h.get("decision_context_parsed", {})
            print(
                f"  {h['id'][:20]:20} | "
                f"Class: {ctx.get('classification', '?'):12} | "
                f"Score: {h.get('confidence_score', '?'):4} | "
                f"Paths: {h['available_paths']}/{h['explored_paths']}"
            )
        print()

        # Zamknij
        engine.close()

    print("=" * 80)
    print("FUKO_PROB: Demo zakończone pomyślnie.")
    print("=" * 80)
