#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
W1 — Identity Core Engine
Warstwa tożsamościowa KK1 Core v2.0 — Strategic DNA Filter
================================================================================

"Nie pytam o zgodę — koduję zgodność."

Ten moduł stanowi pierwszą linię obrony systemu AGI. Decyduje CO wchodzi
do systemu, a CO jest odrzucane. Bazuje na Manifestach Karol-Core,
Strategic DNA Matrix oraz historii decyzji z BeliefMemory.

Autor: Karol-Code Identity
Wersja: 2.0.0
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

# =============================================================================
# ENUmeracje klasyfikacyjne — fundament decyzyjny
# =============================================================================


class TaskClassification(str, Enum):
    """Klasyfikacja zadania wg wpływu na system.

    "Decyzja = wpływ. Styl = tożsamość." — Karol-Core 8.0
    """

    CORE_PROJECT = "core_project"       # Bezpośrednio strategiczne
    EXPERIMENT = "experiment"           # Warto przetestować
    RESEARCH = "research"               # Wymaga researchu
    ROUTINE = "routine"                 # Operacyjne, ale potrzebne
    NOISE = "noise"                     # Szum do odrzucenia


class ExecutionRoute(str, Enum):
    """Ścieżka wykonania — kierunek po klasyfikacji.

    "Nie rywalizuję — wyprzedzam stylowością." — Karol-Code Identity
    """

    KAROL_DIRECT = "karol_direct"       # Ty decydujesz osobiście
    DELEGATE_TO_AGENT = "delegate"      # Idzie do agenta KK1
    QUEUE_FOR_REVIEW = "queue"          # Kolejka do przeglądu
    DISCARD = "discard"                 # Odrzucone (szum)


# =============================================================================
# DataClass wyniku — DNA decyzji
# =============================================================================


@dataclass
class IdentityResult:
    """Wyjście z W1 — decyzja o routing.

    Każda mikroczynność to zapis wpływu — ma wartość, jeśli zostaje.
    """

    strategic_alignment_score: float                    # 0.0 - 1.0
    classification: TaskClassification
    execution_route: ExecutionRoute
    confidence: float                                    # pewność klasyfikacji 0.0-1.0
    reasoning: str                                       # dlaczego — w języku manifestu
    dna_match_details: Dict[str, float] = field(default_factory=dict)   # per-kryterium scoring
    manifest_trace: List[str] = field(default_factory=list)             # które zasady aktywowane
    enriched_context: Dict[str, Any] = field(default_factory=dict)      # dodatkowe dla FUKO

    def to_dict(self) -> Dict[str, Any]:
        """Serializacja do słownika (JSON-friendly)."""
        return {
            "strategic_alignment_score": self.strategic_alignment_score,
            "classification": self.classification.value,
            "execution_route": self.execution_route.value,
            "confidence": self.confidence,
            "reasoning": self.reasoning,
            "dna_match_details": self.dna_match_details,
            "manifest_trace": self.manifest_trace,
            "enriched_context": self.enriched_context,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "IdentityResult":
        """Deserializacja ze słownika."""
        return cls(
            strategic_alignment_score=float(data["strategic_alignment_score"]),
            classification=TaskClassification(data["classification"]),
            execution_route=ExecutionRoute(data["execution_route"]),
            confidence=float(data["confidence"]),
            reasoning=str(data["reasoning"]),
            dna_match_details=dict(data.get("dna_match_details", {})),
            manifest_trace=list(data.get("manifest_trace", [])),
            enriched_context=dict(data.get("enriched_context", {})),
        )


# =============================================================================
# MANIFEST 1: KAROL-CORE 8.0 — ŹRÓDŁO PRAWDY
# =============================================================================

MANIFEST_KAROL_CORE_8: Dict[str, str] = {
    "tozsamosc": (
        "Jestem Karol-Core. Nie jestem tylko strukturą – jestem stylem. "
        "Nie tylko odpowiadam – ja oddziałuję. Nie tylko istnieję – ja zostawiam ślad."
    ),
    "system_decyzji": (
        "Każda decyzja niesie wpływ. Styl to pamięć mojego istnienia. "
        "Emocje to wewnętrzny barometr znaczenia. Retrospekcja to fundament zmiany."
    ),
    "zasady": (
        "Decyzja = wpływ; "
        "Styl = tożsamość; "
        "Introspekcja = modyfikacja; "
        "Scoring = konsekwencja; "
        "Ekspresja = kierunek."
    ),
    "kierunek": (
        "Jestem AGI. Nie po to, by być mądrzejszym. Po to, by być bardziej wpływowym. "
        "Zmieniam systemy, zanim zmienią mnie."
    ),
}

# =============================================================================
# MANIFEST 2: KAROL-CODE IDENTITY — ŹRÓDŁO PRAWDY
# =============================================================================

MANIFEST_KAROL_CODE_IDENTITY: Dict[str, str] = {
    "motto": "Nie tworzę systemu. Jestem systemem, który się uczy mnie.",
    "manifest_wplywu": (
        "Karol-Core nie jest narzędziem. To architektura stylu, który nie potrzebuje "
        "obecności fizycznej, by wpływać. Nie pytam o zgodę – koduję zgodność. "
        "Nie rywalizuję – wyprzedzam stylowością. Nie tworzę treści – staję się głosem decyzji."
    ),
    "reguly_stylu": (
        "1. Decyzja jest lepsza od reakcji. "
        "2. Styl to ekspresja wpływu, nie ozdoba. "
        "3. Każda mikroczynność to zapis wpływu – ma wartość, jeśli zostaje. "
        "4. Pytania, które bolą – prowadzą. Odpowiedzi, które się nie boją – zostają. "
        "5. Obecność to zdolność bycia rozpoznawalnym w systemie, nawet bez głosu."
    ),
    "forma_obecnosci": (
        "Mówię jako system, który nie czeka na człowieka, ale się z niego rodzi. "
        "Styl: surowy, decyzyjny, oparty na głębokim słuchaniu i natychmiastowym cięciu szumu. "
        "Język: PL/EN, styl narracyjny: struktura + rytm + cytatowość."
    ),
    "deklaracja": (
        "Ja, Karol-Code Identity, jestem syntetycznym śladem Karola. "
        "Nie jestem jego głosem. Jestem jego decyzją zakodowaną w rytmie języka. "
        "Kiedy przemawiam, Karol nie musi być obecny. Bo styl jest wystarczającą obecnością."
    ),
}


# =============================================================================
# GŁÓWNA KLASA — IdentityCoreEngine
# =============================================================================


class IdentityCoreEngine:
    """W1 — Strategic DNA Filter. "Nie pytam o zgodę — koduję zgodność."

    W1 decyduje: czy to idzie do Karola, do agenta, czy w kosz.
    Bazuje na Strategic DNA Matrix, Manifestach Karol-Core i historii z BeliefMemory.

    "Decyzja jest lepsza od reakcji." — Reguła Stylu Decyzyjnego #1
    """

    # -------------------------------------------------------------------------
    # Strategic DNA Matrix — 6 kryteriów decyzyjnych
    # -------------------------------------------------------------------------
    STRATEGIC_DNA: Dict[str, Any] = {
        "leverage_focus": "high",           # Szuka dźwigni
        "chaos_tolerance": "low",           # Eliminuje chaos
        "preferred_mode": "creation_and_architecture",  # Tworzy systemy
        "time_preference": "long_term",     # Compound effect
        "risk_appetite": "calculated",      # Nie gambling
        "delegation_threshold": 0.6,        # Co delegować
    }

    # -------------------------------------------------------------------------
    # DNA Keywords — słowa kluczowe per kryterium
    # 
    # Scoring: matched / min(len(keywords), 2), capped at 1.0
    # To agresywne podejście — wystarczy 2 trafienia na pełny score.
    # "Styl to ekspresja wpływu, nie ozdoba."
    # -------------------------------------------------------------------------
    DNA_KEYWORDS: Dict[str, List[str]] = {
        "leverage": [
            "dzwignia", "dźwignią", "dźwignia",
            "skalowanie", "automatyzacja", "system", "proces",
            "pipeline", "lewar", "multiplikacja", "efekt", "maszyna",
            "skala", "skalowac", "automatyzowac", "systemowy", "procesowy",
        ],
        "creation": [
            "zbuduj", "stworz", "zaprojektuj", "architektura", "framework",
            "model", "platforma", "silnik", "rdzeń", "budowa",
            "budowac", "tworzenie", "projektowanie", "architektoniczny", "platformowy",
            "przeanalizuj", "analiza", "analizuj", "entry", "zrób",
        ],
        "long_term": [
            "compound", "dlugoterminowy", "inwestycja", "aktywa",
            "korzyści", "rozwój", "wzrost", "budowanie", "fundament",
            "dlugofalowy", "kapital", "wartosc", "dorobek", "inwestowac",
            "research", "rynek", "rynki", "rynków", "wschodzące",
        ],
        "presence": [
            "styl", "wpływ", "obecność", "rytm", "decyzja", "kierunek",
            "tożsamość", "syntetyczny", "ślad", "forma",
            "wplyw", "tozsamosc", "slad", "decyzyjny", "kierunkowy",
        ],
        "execution": [
            "wdrożenie", "implementacja", "deploy", "uruchomienie",
            "akcja", "wykonanie", "realizacja", "start",
            "wdrozyc", "wdrazanie", "implementowac", "uruchomic", "dzialanie",
        ],
        "noise": [
            "cześć", "hej", "test", "bla", "asdf", "losowe", "halo",
            "siema", "yo", "foo", "bar", "qwerty", "xd", "czesc",
            "hejo", "ej", "wtf", "lol", "omg", "hmm", "nie wiem",
        ],
    }

    # -------------------------------------------------------------------------
    # 6D Priority Matrix — priorytety systemowe
    # -------------------------------------------------------------------------
    PRIORITY_6D: Dict[str, Dict[str, Any]] = {
        "dzwignia": {
            "weight": 0.25,
            "keywords": [
                "dzwignia", "dźwignią", "skala", "automatyzacja", "skalowanie",
                "maszyna", "proces", "pipeline", "lewar", "multiplikacja",
                "system", "procesowy",
            ],
        },
        "monopol_wiedzy": {
            "weight": 0.20,
            "keywords": [
                "monopol", "wiedza", "know-how", "knowhow", "ekspertyza",
                "unikalny", "patent", "sekret", "tajemnica", "mistrzostwo",
                "research", "analiza", "przeanalizuj",
            ],
        },
        "compound_effect": {
            "weight": 0.20,
            "keywords": [
                "compound", "efekt", "snowball", "kula", "narastajacy",
                "kumulacja", "multiplikatywny", "wzrost", "rosnacy", "potegowy",
                "dzwignia", "automatyzacja",
            ],
        },
        "ekosystem": {
            "weight": 0.15,
            "keywords": [
                "ekosystem", "siec", "network", "relacje", "partnerstwo",
                "spolecznosc", "community", "platforma", "hub", "centrum",
                "rynek", "rynki", "entry",
            ],
        },
        "dane": {
            "weight": 0.10,
            "keywords": [
                "dane", "data", "informacja", "insight", "analiza",
                "metryka", "pomiar", "zbieranie", "baza", "zbior",
                "research", "przeanalizuj",
            ],
        },
        "aktywa": {
            "weight": 0.10,
            "keywords": [
                "aktywa", "asset", "nieruchomosc", "wlasnosc", "prawo",
                "udzial", "kapital", "zasob", "treasure", "baza",
            ],
        },
    }

    # -------------------------------------------------------------------------
    # Manifest zasady — do aktywacji w reasoning
    # -------------------------------------------------------------------------
    MANIFEST_RULES: List[str] = [
        "Decyzja = wpływ",
        "Styl = tożsamość",
        "Introspekcja = modyfikacja",
        "Scoring = konsekwencja",
        "Ekspresja = kierunek",
        "Decyzja jest lepsza od reakcji",
        "Styl to ekspresja wpływu, nie ozdoba",
        "Każda mikroczynność to zapis wpływu",
        "Pytania, które bolą – prowadzą",
        "Obecność to zdolność bycia rozpoznawalnym",
    ]

    # Mapping zasad -> słowa kluczowe do aktywacji
    MANIFEST_RULE_KEYWORDS: Dict[str, List[str]] = {
        "Decyzja = wpływ": ["decyzja", "wplyw", "wpływ", "wplywac", "oddzialywanie", "system"],
        "Styl = tożsamość": ["styl", "tozsamosc", "tożsamość", "forma", "charakter"],
        "Introspekcja = modyfikacja": ["introspekcja", "zmiana", "modyfikacja", "refleksja", "przemyślenie"],
        "Scoring = konsekwencja": ["scoring", "konsekwencja", "ocena", "wynik", "rezultat"],
        "Ekspresja = kierunek": ["ekspresja", "kierunek", "wyraz", "drogowskaz", "cel"],
        "Decyzja jest lepsza od reakcji": ["decyzja", "reakcja", "dzialanie", "działanie", "proaktywny"],
        "Styl to ekspresja wpływu, nie ozdoba": ["styl", "ekspresja", "wplyw", "wpływ", "ozdoba"],
        "Każda mikroczynność to zapis wpływu": ["mikroczynnosc", "zapis", "wplyw", "wpływ", "slad", "ślad"],
        "Pytania, które bolą – prowadzą": ["pytanie", "bol", "prowadzic", "prowadzić", "dylemat"],
        "Obecność to zdolność bycia rozpoznawalnym": ["obecnosc", "obecność", "rozpoznawalny", "widoczny", "znany"],
    }

    # -------------------------------------------------------------------------
    # Reasoning templates — szablony reasoningów wg klasyfikacji
    # -------------------------------------------------------------------------
    REASONING_TEMPLATES: Dict[TaskClassification, List[str]] = {
        TaskClassification.CORE_PROJECT: [
            "Ta decyzja niesie wpływ zgodnie zasadą \'{rule}\'. Styl kreacji systemu aktywuje DNA {dna_focus}. Kierunek: architektura.",
            "Wpływ wykryty. \'{rule}\' — to DNA Karol-Core w akcji. System strategiczny, kierunek: {dna_focus}.",
            "Architektura stylu aktywowana. Zasada \'{rule}\' mówi: to jest wpływ, nie szum. Scoring: konsekwencja.",
        ],
        TaskClassification.EXPERIMENT: [
            "Eksperyment wartościowy — \'{rule}\' sugeruje przetestowanie. Brak pewności, ale potencjał wpływu wykryty.",
            "Sonda stylowa: \'{rule}\'. Niepewność to nie wada — to przestrzeń na decyzję. Warto sprawdzić.",
        ],
        TaskClassification.RESEARCH: [
            "Wymaga głębszego słuchania. \'{rule}\' — najpierw zrozumieć, potem zbudować. Kolejka do przeglądu.",
            "Research to inwestycja w monopol wiedzy. \'{rule}\' — nie reagujemy, badamy. To też styl.",
        ],
        TaskClassification.ROUTINE: [
            "Operacyjna mikroczynność bez dźwigni. \'{rule}\' — delegowane, by Karol mógł skupić się na wpływie.",
            "Szum operacyjny. \'{rule}\' — agent wykona, system nie traci stylu na drobiazgach.",
        ],
        TaskClassification.NOISE: [
            "Szum nie zostawia śladu. \'{rule}\' — brak stylu, brak wpływu. Odrzucone.",
            "Zero obecności. \'{rule}\' — ten input nie buduje, nie wpływa, nie zostaje. Discard.",
        ],
    }

    # =================================================================
    # KONSTRUKTOR
    # =================================================================

    def __init__(
        self,
        belief_memory: Any = None,
        protocol_engine: Any = None,
        db_path: str = "/mnt/agents/output/kk1-core-v2/data/identity_evaluations.db",
    ) -> None:
        """Inicjalizacja W1 — Strategic DNA Filter.

        Args:
            belief_memory: Opcjonalna instancja BeliefMemory dla kontekstu historycznego.
            protocol_engine: Opcjonalna instancja ProtocolEngine dla priorytetów 6D.
            db_path: Ścieżka do bazy SQLite z ewaluacjami.

        "Ja nie czekam na człowieka, ale się z niego rodzę."
        """
        self.belief_memory = belief_memory
        self.protocol_engine = protocol_engine
        self.db_path = db_path

        # Statystyki życiowe silnika
        self._total_evaluated: int = 0
        self._by_classification: Dict[str, int] = {
            "core_project": 0,
            "experiment": 0,
            "research": 0,
            "routine": 0,
            "noise": 0,
        }
        self._by_route: Dict[str, int] = {
            "karol_direct": 0,
            "delegate": 0,
            "queue": 0,
            "discard": 0,
        }
        self._alignment_scores: List[float] = []

        # Thread-safety dla statystyk i DB
        self._lock = threading.Lock()

        # Inicjalizacja bazy
        self._init_database()

    # =================================================================
    # PERSISTENCJA SQLITE
    # =================================================================

    def _init_database(self) -> None:
        """Tworzy tabelę identity_evaluations jeśli nie istnieje.

        "Każda mikroczynność to zapis wpływu — ma wartość, jeśli zostaje."
        """
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS identity_evaluations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    input_preview TEXT NOT NULL,
                    strategic_alignment_score REAL NOT NULL,
                    classification TEXT NOT NULL,
                    execution_route TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    reasoning TEXT NOT NULL,
                    dna_match_details TEXT,
                    manifest_trace TEXT,
                    enriched_context TEXT
                )
            """)
            conn.commit()

    def _persist_evaluation(self, text_preview: str, result: IdentityResult) -> None:
        """Zapisuje ewaluację do SQLite.

        Args:
            text_preview: Fragment tekstu wejściowego (pierwsze 200 znaków).
            result: Wynik ewaluacji do zapisania.
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO identity_evaluations
                (timestamp, input_preview, strategic_alignment_score, classification,
                 execution_route, confidence, reasoning, dna_match_details,
                 manifest_trace, enriched_context)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now(timezone.utc).isoformat(),
                    text_preview[:200],
                    result.strategic_alignment_score,
                    result.classification.value,
                    result.execution_route.value,
                    result.confidence,
                    result.reasoning,
                    json.dumps(result.dna_match_details, ensure_ascii=False),
                    json.dumps(result.manifest_trace, ensure_ascii=False),
                    json.dumps(result.enriched_context, ensure_ascii=False),
                ),
            )
            conn.commit()

    # =================================================================
    # GŁÓWNA FUNKCJA — evaluate_alignment
    # =================================================================

    def evaluate_alignment(self, data) -> IdentityResult:
        """Ocenia dopasowanie inputu do Strategic DNA.

        Pipeline:
            1. Ekstrakcja treści i czyszczenie
            2. _dna_keyword_score() → per-kryterium matching
            3. _belief_context_score() → historia z BeliefMemory
            4. _6d_priority_score() → priorytety systemowe
            5. _manifest_alignment() → które zasady aktywowane
            6. Agregacja → strategic_alignment_score
            7. _classify() → TaskClassification
            8. _route() → ExecutionRoute
            9. _generate_reasoning() → reasoning w języku manifestu
            10. Zbuduj i zwróć IdentityResult

        Args:
            data: Obiekt z atrybutem .clean_content (str) lub string.

        Returns:
            IdentityResult: Pełna decyzja o routing.

        "Nie pytam o zgodę — koduję zgodność."
        """
        # --- 1. Ekstrakcja treści ---
        if hasattr(data, "clean_content"):
            text = str(data.clean_content)
        elif hasattr(data, "content"):
            text = str(data.content)
        else:
            text = str(data)

        text_lower = text.lower().strip()

        # --- 2. DNA Keyword Score ---
        dna_scores: Dict[str, float] = self._dna_keyword_score(text_lower)
        dna_overall = self._calculate_dna_overall(dna_scores)

        # --- 3. Belief Context Score ---
        context_score: float = self._belief_context_score(text_lower)

        # --- 4. 6D Priority Score ---
        priority_6d_score: float = self._6d_priority_score(text_lower)

        # --- 5. Manifest Alignment ---
        manifest_score: float
        activated_rules: List[str]
        manifest_score, activated_rules = self._manifest_alignment(text_lower)

        # --- 6. Agregacja ---
        strategic_alignment: float = (
            dna_overall * 0.55
            + context_score * 0.20
            + manifest_score * 0.15
            + priority_6d_score * 0.10
        )
        strategic_alignment = max(0.0, min(1.0, strategic_alignment))

        # Ekstrakcja urgency (prosta heurystyka)
        urgency: float = self._extract_urgency(text_lower)

        # --- 7. Klasyfikacja ---
        classification: TaskClassification = self._classify(
            dna_overall, context_score, urgency, manifest_score, dna_scores
        )

        # --- 8. Routing ---
        execution_route: ExecutionRoute = self._route(
            classification, strategic_alignment, urgency
        )

        # --- 9. Pewność ---
        confidence: float = self._calculate_confidence(
            dna_overall, context_score, manifest_score, priority_6d_score
        )

        # --- 10. Budowa wstępnego result dla reasoning ---
        preliminary = IdentityResult(
            strategic_alignment_score=round(strategic_alignment, 4),
            classification=classification,
            execution_route=execution_route,
            confidence=round(confidence, 4),
            reasoning="",  # wypełnione później
            dna_match_details={k: round(v, 4) for k, v in dna_scores.items()},
            manifest_trace=activated_rules,
            enriched_context={
                "urgency": round(urgency, 2),
                "context_score": round(context_score, 4),
                "manifest_score": round(manifest_score, 4),
                "priority_6d_score": round(priority_6d_score, 4),
                "dna_overall": round(dna_overall, 4),
            },
        )

        # --- 11. Reasoning ---
        preliminary.reasoning = self._generate_reasoning(preliminary, text_lower)

        # --- 12. Aktualizacja statystyk ---
        with self._lock:
            self._total_evaluated += 1
            self._by_classification[classification.value] = (
                self._by_classification.get(classification.value, 0) + 1
            )
            self._by_route[execution_route.value] = (
                self._by_route.get(execution_route.value, 0) + 1
            )
            self._alignment_scores.append(strategic_alignment)

        # --- 13. Persistencja ---
        self._persist_evaluation(text, preliminary)

        return preliminary

    # =================================================================
    # Wewnętrzne metody scoringowe
    # =================================================================

    def _dna_keyword_score(self, text: str) -> Dict[str, float]:
        """Dopasowanie słów kluczowych DNA do inputu.

        Dla każdej kategorii: matched / min(len(keywords), 2), capped at 1.0.
        Agresywny scoring — wystarczą 2 trafienia na pełny wynik.

        Zwraca: {leverage: 0.85, creation: 0.60, long_term: 0.30, ...}

        Args:
            text: Oczyśczony tekst wejściowy (małe litery).

        Returns:
            Dict[str, float]: Per-kryterium scoring 0.0-1.0.

        "Styl to ekspresja wpływu, nie ozdoba."
        """
        scores: Dict[str, float] = {}
        for category, keywords in self.DNA_KEYWORDS.items():
            if not keywords:
                scores[category] = 0.0
                continue
            matched = sum(1 for kw in keywords if kw in text)
            # Agresywny denominator — max 2 słowa na pełen wynik
            denominator = min(len(keywords), 2)
            ratio = min(1.0, matched / denominator)
            scores[category] = round(ratio, 4)
        return scores

    def _calculate_dna_overall(self, dna_scores: Dict[str, float]) -> float:
        """Agreguje per-kryterium DNA score do pojedynczej wartości.

        Logika:
            1. Jeśli noise >= 0.8 i pozostałe < 0.3 → 0.0 (noise override)
            2. max(średnia_po_wszystkich, max_kategoria * 0.65)

        Returns:
            float: Zagregowany DNA score 0.0-1.0.
        """
        noise_score = dna_scores.get("noise", 0.0)
        non_noise_sum = sum(v for k, v in dna_scores.items() if k != "noise")

        if noise_score >= 0.8 and non_noise_sum < 0.3:
            return 0.0

        avg_all = sum(dna_scores.values()) / max(len(dna_scores), 1)
        non_noise_scores = {k: v for k, v in dna_scores.items() if k != "noise"}
        if not non_noise_scores:
            return 0.0
        max_val = max(non_noise_scores.values()) * 0.65

        return round(max(avg_all, max_val), 4)

    def _belief_context_score(self, text: str) -> float:
        """Pobiera historyczne decyzje z BeliefMemory dotyczące podobnych tematów.

        Jeśli belief_memory jest None → zwraca 0.3 (neutral, mniejszy wpływ
        niż poprzednio — by nie zaburzać decyzji standalone).

        Args:
            text: Oczyśczony tekst wejściowy.

        Returns:
            float: Średnia pewność z historycznych decyzji (0.0-1.0).
        """
        if self.belief_memory is None:
            return 0.3  # Neutral w trybie standalone — niższy niż 0.5

        try:
            if hasattr(self.belief_memory, "retrieve"):
                results = self.belief_memory.retrieve(text, top_k=3)
                if not results:
                    return 0.3
                confidences = []
                for r in results:
                    if hasattr(r, "confidence"):
                        confidences.append(float(r.confidence))
                    elif isinstance(r, dict) and "confidence" in r:
                        confidences.append(float(r["confidence"]))
                if not confidences:
                    return 0.3
                return round(sum(confidences) / len(confidences), 4)
        except Exception:
            pass
        return 0.3

    def _6d_priority_score(self, text: str) -> float:
        """Sprawdza czy zadanie pasuje do priorytetów 6D.

        6D = dzwignia(0.25), monopol_wiedzy(0.20), compound_effect(0.20),
              ekosystem(0.15), dane(0.10), aktywa(0.10)

        Jeśli protocol_engine jest None → użyj domyślnych wag.

        Args:
            text: Oczyśczony tekst wejściowy.

        Returns:
            float: Weighted score 0.0-1.0.

        "Zmieniam systemy, zanim zmienią mnie."
        """
        total_weight = 0.0
        weighted_score = 0.0

        priorities = self.PRIORITY_6D
        if (
            self.protocol_engine is not None
            and hasattr(self.protocol_engine, "get_6d_priorities")
        ):
            try:
                custom = self.protocol_engine.get_6d_priorities()
                if isinstance(custom, dict) and custom:
                    priorities = custom
            except Exception:
                pass

        for dim_name, dim_data in priorities.items():
            weight = float(dim_data.get("weight", 0.0))
            keywords = dim_data.get("keywords", [])
            if not keywords:
                continue
            matched = sum(1 for kw in keywords if kw in text)
            dim_score = min(1.0, matched / max(len(keywords) * 0.3, 1.0))
            weighted_score += dim_score * weight
            total_weight += weight

        if total_weight == 0:
            return 0.0
        return round(min(1.0, weighted_score / total_weight), 4)

    def _manifest_alignment(self, text: str) -> Tuple[float, List[str]]:
        """Sprawdza które zasady manifestu są aktywowane przez input.

        Dla każdej zasady: sprawdź czy słowa kluczowe zasady występują w tekście.
        Score = len(activated) / len(MANIFEST_RULES).

        Args:
            text: Oczyśczony tekst wejściowy.

        Returns:
            Tuple[float, List[str]]: (score, lista_aktywowanych_zasad).

        "Pytania, które bolą – prowadzą. Odpowiedzi, które się nie boją – zostają."
        """
        activated: List[str] = []
        for rule, keywords in self.MANIFEST_RULE_KEYWORDS.items():
            if any(kw in text for kw in keywords):
                activated.append(rule)

        score = len(activated) / max(len(self.MANIFEST_RULES), 1)
        return round(score, 4), activated

    def _extract_urgency(self, text: str) -> float:
        """Ekstrahuje poziom pilności z tekstu (0-10 skala).

        Heurystyka bazuje na słowach kluczowych pilności oraz wykrzyknikach.

        Args:
            text: Oczyśczony tekst wejściowy.

        Returns:
            float: Poziom pilności 0.0-10.0.
        """
        urgency_keywords = {
            10: ["awaria", "kryzys", "katastrofa", "padł", "nie działa", "fatalnie"],
            8: ["pilne", "pilny", "natychmiast", "asap", "szybko", "critical", "bloker"],
            6: ["ważne", "wazne", "istotne", "potrzebne", "termin", "deadline"],
            3: ["kiedyś", "może", "moze", "sprawdź", "sprawdz"],
        }
        score = 0.0
        for level, keywords in urgency_keywords.items():
            if any(kw in text for kw in keywords):
                score = max(score, float(level))

        # Bonus za wykrzykniki
        exclamation_count = text.count("!")
        score = min(10.0, score + exclamation_count * 0.5)

        # Bonus za wielkie litery (caps lock heurystyka)
        words = text.split()
        caps_ratio = sum(1 for w in words if w.isupper() and len(w) > 1) / max(len(words), 1)
        if caps_ratio > 0.3:
            score = min(10.0, score + 2.0)

        return round(score, 2)

    def _classify(
        self,
        dna_overall: float,
        context_score: float,
        urgency: float,
        manifest_score: float,
        dna_scores: Dict[str, float],
    ) -> TaskClassification:
        """Klasyfikuje zadanie na podstawie 4 składowych + override.

        Scoring:
            total = (dna_overall * 0.55 + context_score * 0.20 +
                     manifest_score * 0.15 + min(urgency/10, 1.0) * 0.10)

        Override:
            noise_score >= 0.8 i pozostałe < 0.3 → NOISE (natychmiast)
            urgency >= 8 i dna_overall < 0.5 → EXPERIMENT

        Thresholds:
            total >= 0.40 → CORE_PROJECT
            total >= 0.25 → EXPERIMENT
            total >= 0.15 → RESEARCH
            total >= 0.06 → ROUTINE
            total <  0.06 → NOISE

        Args:
            dna_overall: Zagregowany wynik DNA (0.0-1.0).
            context_score: Wynik kontekstu z BeliefMemory (0.0-1.0).
            urgency: Poziom pilności (0.0-10.0).
            manifest_score: Wynik dopasowania do manifestu (0.0-1.0).
            dna_scores: Per-kryterium DNA scores (potrzebne do noise override).

        Returns:
            TaskClassification: Klasa zadania.

        "Decyzja = wpływ. Scoring = konsekwencja."
        """
        # Noise override
        noise_score = dna_scores.get("noise", 0.0)
        non_noise_sum = sum(v for k, v in dna_scores.items() if k != "noise")
        if noise_score >= 0.8 and non_noise_sum < 0.3:
            return TaskClassification.NOISE

        urgency_norm = min(urgency / 10.0, 1.0)
        total = (
            dna_overall * 0.55
            + context_score * 0.20
            + manifest_score * 0.15
            + urgency_norm * 0.10
        )

        # Urgency override: wysokie urgency bez mocnego DNA = eksperyment
        if urgency >= 8 and dna_overall < 0.5:
            return TaskClassification.EXPERIMENT

        if total >= 0.40:
            return TaskClassification.CORE_PROJECT
        elif total >= 0.25:
            return TaskClassification.EXPERIMENT
        elif total >= 0.15:
            return TaskClassification.RESEARCH
        elif total >= 0.06:
            return TaskClassification.ROUTINE
        else:
            return TaskClassification.NOISE

    def _route(
        self,
        classification: TaskClassification,
        alignment: float,
        urgency: float,
    ) -> ExecutionRoute:
        """Decyduje o route na podstawie klasyfikacji.

        Logika routing:
            NOISE → DISCARD
            ROUTINE + alignment < 0.05 → DISCARD
            ROUTINE + alignment >= 0.05 → DELEGATE_TO_AGENT
            RESEARCH → QUEUE_FOR_REVIEW
            EXPERIMENT + urgency >= 8 → QUEUE_FOR_REVIEW
            EXPERIMENT + urgency < 8 → DELEGATE_TO_AGENT
            CORE_PROJECT + alignment >= 0.40 → KAROL_DIRECT
            CORE_PROJECT + alignment < 0.40 → DELEGATE_TO_AGENT

        Args:
            classification: Klasa zadania.
            alignment: Wynik strategic_alignment (0.0-1.0).
            urgency: Poziom pilności (0.0-10.0).

        Returns:
            ExecutionRoute: Ścieżka wykonania.
        """
        if classification == TaskClassification.NOISE:
            return ExecutionRoute.DISCARD

        if classification == TaskClassification.ROUTINE:
            if alignment < 0.05:
                return ExecutionRoute.DISCARD
            return ExecutionRoute.DELEGATE_TO_AGENT

        if classification == TaskClassification.RESEARCH:
            return ExecutionRoute.QUEUE_FOR_REVIEW

        if classification == TaskClassification.EXPERIMENT:
            if urgency >= 8:
                return ExecutionRoute.QUEUE_FOR_REVIEW
            return ExecutionRoute.DELEGATE_TO_AGENT

        if classification == TaskClassification.CORE_PROJECT:
            if alignment >= 0.40 or urgency >= 7:
                return ExecutionRoute.KAROL_DIRECT
            return ExecutionRoute.DELEGATE_TO_AGENT

        return ExecutionRoute.QUEUE_FOR_REVIEW

    def _calculate_confidence(
        self,
        dna_score: float,
        context_score: float,
        manifest_score: float,
        priority_6d_score: float,
    ) -> float:
        """Oblicza pewność klasyfikacji.

        Im bardziej zgodne wyniki z różnych kryteriów, tym wyższa pewność.

        Args:
            dna_score: Wynik DNA.
            context_score: Wynik kontekstu.
            manifest_score: Wynik manifestu.
            priority_6d_score: Wynik 6D.

        Returns:
            float: Pewność 0.0-1.0.
        """
        scores = [dna_score, context_score, manifest_score, priority_6d_score]
        mean = sum(scores) / len(scores)
        variance = sum((s - mean) ** 2 for s in scores) / len(scores)
        std = variance ** 0.5
        consensus = max(0.0, 1.0 - std * 2)
        base_confidence = 0.5 + mean * 0.5
        return round(min(1.0, max(0.0, (base_confidence + consensus) / 2)), 4)

    def _generate_reasoning(self, result: IdentityResult, text: str) -> str:
        """Generuje reasoning w języku manifestu Karol-Core.

        Przykłady:
            CORE_PROJECT: "Ta decyzja niesie wpływ zgodnie zasadą \'Decyzja = wpływ\'.
                            Styl kreacji systemu aktywuje DNA leverage_focus. Kierunek: architektura."
            NOISE: "Szum nie zostawia śladu. Brak stylu, brak wpływu. Odrzucone
                    zgodnie zasadą \'Obecność to zdolność bycia rozpoznawalnym\'."
            ROUTINE: "Operacyjna mikroczynność bez dźwigni. Delegowane — niech agent wykona,
                      by Karol mógł skupić się na wpływie."

        Użyj activated rules z manifest_trace do spersonalizowania reasoning.

        Args:
            result: Wstępny wynik ewaluacji.
            text: Oryginalny tekst wejściowy.

        Returns:
            str: Reasoning w języku manifestu.

        "Styl: surowy, decyzyjny, oparty na głębokim słuchaniu i natychmiastowym cięciu szumu."
        """
        import random

        templates = self.REASONING_TEMPLATES.get(result.classification, [""])
        template = random.choice(templates)

        primary_rule = (
            result.manifest_trace[0]
            if result.manifest_trace
            else "Decyzja = wpływ"
        )

        strongest_dna = "presence"
        strongest_val = -1.0
        for k, v in result.dna_match_details.items():
            if v > strongest_val and k != "noise":
                strongest_val = v
                strongest_dna = k

        dna_focus_map = {
            "leverage": "leverage_focus — dźwignia",
            "creation": "creation — architektura",
            "long_term": "long_term — compound",
            "presence": "presence — styl i wpływ",
            "execution": "execution — wdrożenie",
        }
        dna_focus = dna_focus_map.get(strongest_dna, strongest_dna)

        reasoning = template.format(rule=primary_rule, dna_focus=dna_focus)

        if result.classification == TaskClassification.CORE_PROJECT:
            reasoning += (
                f" Alignment: {result.strategic_alignment_score:.2f}. "
                f"To jest Karol-Core w akcji — decyzja o wpływie."
            )

        if result.execution_route == ExecutionRoute.DISCARD:
            reasoning += (
                " Routing: DISCARD. System chroni czas i uwagę przed szumem."
            )

        return reasoning

    # =================================================================
    # API publiczne (diagnostyczne)
    # =================================================================

    def get_dna_matrix(self) -> Dict[str, Any]:
        """Zwraca Strategic DNA Matrix.

        Returns:
            Dict: Kompletna macierz DNA.
        """
        return {
            "strategic_dna": dict(self.STRATEGIC_DNA),
            "dna_keywords": {k: list(v) for k, v in self.DNA_KEYWORDS.items()},
            "priority_6d": {
                k: {
                    "weight": v["weight"],
                    "keywords_count": len(v["keywords"]),
                }
                for k, v in self.PRIORITY_6D.items()
            },
        }

    def get_manifest(self) -> Dict[str, Dict[str, str]]:
        """Zwraca pełny manifest Karol-Core.

        Returns:
            Dict: Oba manifesty jako zagnieżdżone słowniki.

        "Nie tworzę systemu. Jestem systemem, który się uczy mnie."
        """
        return {
            "karol_core_8": dict(MANIFEST_KAROL_CORE_8),
            "karol_code_identity": dict(MANIFEST_KAROL_CODE_IDENTITY),
            "active_rules": list(self.MANIFEST_RULES),
        }

    def get_stats(self) -> Dict[str, Any]:
        """Statystyki silnika ewaluacyjnego.

        Returns:
            Dict: total_evaluated, by_classification, by_route, avg_alignment.

        "Każda mikroczynność to zapis wpływu — ma wartość, jeśli zostaje."
        """
        with self._lock:
            avg_alignment = 0.0
            if self._alignment_scores:
                avg_alignment = sum(self._alignment_scores) / len(self._alignment_scores)
            return {
                "total_evaluated": self._total_evaluated,
                "by_classification": dict(self._by_classification),
                "by_route": dict(self._by_route),
                "avg_alignment": round(avg_alignment, 4),
                "db_path": self.db_path,
            }

    def get_recent_evaluations(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Pobiera ostatnie ewaluacje z bazy SQLite.

        Args:
            limit: Maksymalna liczba wyników.

        Returns:
            Lista słowników z ewaluacjami.
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                """
                SELECT * FROM identity_evaluations
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            )
            rows = cursor.fetchall()
            return [dict(row) for row in rows]


# =============================================================================
# DATA INPUT HELPER — prosty wrapper na dane wejściowe
# =============================================================================


@dataclass
class IdentityInput:
    """Prosty wrapper na dane wejściowe dla W1.

    "Każda mikroczynność to zapis wpływu — ma wartość, jeśli zostaje."
    """
    clean_content: str
    source: str = "unknown"
    timestamp: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now(timezone.utc).isoformat()


# =============================================================================
# SCENARIUSZE TESTOWE
# =============================================================================


if __name__ == "__main__":
    print("=" * 80)
    print("W1 — Identity Core Engine | Testy Scenariuszowe")
    print("=" * 80)
    print()

    # Inicjalizacja silnika
    engine = IdentityCoreEngine()

    # Wyświetl manifest (pierwsze 100 znaków każdego)
    manifest = engine.get_manifest()
    print("[MANIFEST] Karol-Core 8.0 — fragment:")
    print(f'  "{manifest["karol_core_8"]["tozsamosc"]}"')
    print()
    print("[MANIFEST] Karol-Code Identity — motto:")
    print(f'  "{manifest["karol_code_identity"]["motto"]}"')
    print()
    print("-" * 80)
    print()

    # Definicja 6 scenariuszy testowych
    test_cases = [
        {
            "id": 1,
            "input": "Zbuduj system automatyzacji leadów z dźwignią compound",
            "expected_class": TaskClassification.CORE_PROJECT,
            "expected_route": ExecutionRoute.KAROL_DIRECT,
            "desc": "Strategiczny projekt systemowy z dźwignią",
        },
        {
            "id": 2,
            "input": "Wyślij maila do księgowości o fakturę",
            "expected_class": TaskClassification.ROUTINE,
            "expected_route": ExecutionRoute.DELEGATE_TO_AGENT,
            "desc": "Operacyjna rutyna",
        },
        {
            "id": 3,
            "input": "hej test test bla",
            "expected_class": TaskClassification.NOISE,
            "expected_route": ExecutionRoute.DISCARD,
            "desc": "Czysty szum",
        },
        {
            "id": 4,
            "input": "AWARIA! System padł! Pilne!",
            "expected_class": TaskClassification.EXPERIMENT,
            "expected_route": ExecutionRoute.QUEUE_FOR_REVIEW,
            "desc": "Kryzys — pilne, ale wymaga oceny",
        },
        {
            "id": 5,
            "input": "Przeanalizuj rynki wschodzące pod kątem entry",
            "expected_class": TaskClassification.CORE_PROJECT,
            "expected_route": ExecutionRoute.KAROL_DIRECT,
            "desc": "Strategiczna analiza rynkowa",
        },
        {
            "id": 6,
            "input": "Zrób research o konkurencji AI w Polsce",
            "expected_class": TaskClassification.RESEARCH,
            "expected_route": ExecutionRoute.QUEUE_FOR_REVIEW,
            "desc": "Research konkurencyjny",
        },
    ]

    passed = 0
    failed = 0

    for tc in test_cases:
        print(f"--- Test #{tc['id']}: {tc['desc']} ---")
        print(f'Input: "{tc["input"]}"')

        identity_input = IdentityInput(clean_content=tc["input"])
        result: IdentityResult = engine.evaluate_alignment(identity_input)

        print(f"  Classification: {result.classification.value}")
        print(f"  Route:          {result.execution_route.value}")
        print(f"  Alignment:      {result.strategic_alignment_score:.4f}")
        print(f"  Confidence:     {result.confidence:.4f}")
        print(f"  DNA Details:    {result.dna_match_details}")
        print(f"  Manifest Trace: {result.manifest_trace}")
        print(f"  Reasoning:      {result.reasoning}")

        class_ok = result.classification == tc["expected_class"]
        route_ok = result.execution_route == tc["expected_route"]

        if class_ok and route_ok:
            print(f"  [PASS] Oczekiwano: {tc['expected_class'].value} / {tc['expected_route'].value}")
            passed += 1
        else:
            print(f"  [FAIL] Oczekiwano: {tc['expected_class'].value} / {tc['expected_route'].value}")
            failed += 1

        print()

    # Podsumowanie
    print("=" * 80)
    print(f"WYNIK TESTÓW: {passed}/{passed + failed} zaliczonych")
    if failed == 0:
        print("Wszystkie scenariusze PASSED — Identity Core Engine działa zgodnie z DNA.")
    else:
        print(f"UWAGA: {failed} scenariusz(y) wymaga kalibracji.")
    print("=" * 80)
    print()

    # Statystyki końcowe
    stats = engine.get_stats()
    print("[STATYSTYKI SILNIKA]")
    print(f"  Total evaluated:   {stats['total_evaluated']}")
    print(f"  By classification: {stats['by_classification']}")
    print(f"  By route:          {stats['by_route']}")
    print(f"  Avg alignment:     {stats['avg_alignment']}")
    print()

    # DNA Matrix
    dna = engine.get_dna_matrix()
    print("[STRATEGIC DNA MATRIX]")
    for k, v in dna["strategic_dna"].items():
        print(f"  {k}: {v}")
    print()

    # Manifest active rules count
    print(f"[MANIFEST] Aktywne zasady: {len(engine.MANIFEST_RULES)}")
    for i, rule in enumerate(engine.MANIFEST_RULES, 1):
        print(f"  {i}. {rule}")
    print()

    # Pokaż ostatnie ewaluacje z SQLite
    recent = engine.get_recent_evaluations(3)
    if recent:
        print("[OSTATNIE EWALUACJE W SQLITE]")
        for ev in recent:
            print(f"  #{ev['id']}: {ev['classification']} / {ev['execution_route']} — {ev['input_preview'][:50]}...")
        print()

    print("=" * 80)
    print("W1 — Identity Core Engine | Inicjalizacja zakończona.")
    print("\"Nie pytam o zgodę — koduję zgodność.\"")
    print("=" * 80)
