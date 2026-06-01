#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
w5_fuko_ram.py — FUKO_RAM: Pamięć Emocjonalna i Zapis Wpływu.

Moduł 6-wymiarowej pamięci emocjonalnej per agent dla systemu KK1 Core v2.0.

Filozofia:
    "Każda decyzja niesie wpływ. Styl to pamięć mojego istnienia."

FUKO_RAM rejestruje "napięcie emocjonalne" agenta po każdej decyzji,
tworząc ślad decyzyjny składający się z:
    - 6-wymiarowego stanu emocjonalnego (confidence, creativity, focus,
      empathy, curiosity, energy_level)
    - poziomu stresu (stress_level) — wymiar negatywny
    - pamięci emocjonalnej (emotional_memories) — opisy zdarzeń z natężeniem
    - kontekstu emocjonalnego wiadomości (sentiment, tone)

Integracje:
    - BeliefMemory (opcjonalna): synchronizacja śladów emocjonalnych
      z systemem przekonań przez dependency injection.
    - FUKAFlowV2: mapowanie scoringu {urgency, complexity, emotional_load}
      na 6 wymiarów emocji.

Schema:
    - emotional_states    — stany emocjonalne agentów (timestamped)
    - emotional_memories  — ślady decyzyjne z natężeniem
    - message_emotional_context — analiza sentymentu wiadomości

Użycie:
    >>> engine = FukoRamEngine()
    >>> engine.record_emotional_state("@ceo", confidence=85, creativity=70)
    >>> engine.record_decision_trace("@ceo", decision_result={...})
    >>> engine.query_similar_emotional_context("@ceo", "kryzys budżetowy")

Zależności:
    Tylko stdlib: sqlite3, json, hashlib, datetime, typing, dataclasses,
    os, random, re, pathlib, contextlib.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Stałe modułu
# ---------------------------------------------------------------------------

DEFAULT_DB_DIR = Path.home() / ".kk1-core-v2"
DEFAULT_DB_PATH = DEFAULT_DB_DIR / "fuko_ram.db"

SCHEMA_SQL: str = """
-- ============================================================
-- FUKO_RAM Schema v2.0 — SQLite
-- "Każda decyzja niesie wpływ. Styl to pamięć mojego istnienia."
-- ============================================================

-- Tabela 1: Stany emocjonalne agentów (6 wymiarów + stres)
CREATE TABLE IF NOT EXISTS emotional_states (
    id              TEXT PRIMARY KEY,
    agent_id        TEXT NOT NULL,
    confidence      INTEGER NOT NULL DEFAULT 50
                    CHECK(confidence >= 0 AND confidence <= 100),
    creativity      INTEGER NOT NULL DEFAULT 50
                    CHECK(creativity >= 0 AND creativity <= 100),
    focus           INTEGER NOT NULL DEFAULT 50
                    CHECK(focus >= 0 AND focus <= 100),
    empathy         INTEGER NOT NULL DEFAULT 50
                    CHECK(empathy >= 0 AND empathy <= 100),
    curiosity       INTEGER NOT NULL DEFAULT 50
                    CHECK(curiosity >= 0 AND curiosity <= 100),
    energy_level    INTEGER NOT NULL DEFAULT 50
                    CHECK(energy_level >= 0 AND energy_level <= 100),
    stress_level    INTEGER NOT NULL DEFAULT 0
                    CHECK(stress_level >= 0 AND stress_level <= 100),
    context         TEXT DEFAULT '{}',
    created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_emotional_states_agent
    ON emotional_states(agent_id);
CREATE INDEX IF NOT EXISTS idx_emotional_states_created
    ON emotional_states(created_at DESC);

-- Tabela 2: Pamięć emocjonalna — ślady decyzyjne
CREATE TABLE IF NOT EXISTS emotional_memories (
    id                  TEXT PRIMARY KEY,
    agent_id            TEXT NOT NULL,
    event_description   TEXT NOT NULL,
    intensity           INTEGER NOT NULL
                        CHECK(intensity >= 0 AND intensity <= 100),
    emotional_context   TEXT NOT NULL,
    impact_score        INTEGER DEFAULT 0
                        CHECK(impact_score >= 0 AND impact_score <= 100),
    created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_emotional_memories_agent
    ON emotional_memories(agent_id);
CREATE INDEX IF NOT EXISTS idx_emotional_memories_created
    ON emotional_memories(created_at DESC);

-- Tabela 3: Kontekst emocjonalny wiadomości
CREATE TABLE IF NOT EXISTS message_emotional_context (
    id                      TEXT PRIMARY KEY,
    message_id              TEXT,
    session_id              TEXT,
    detected_sentiment      TEXT NOT NULL,
    sentiment_score         REAL NOT NULL
                            CHECK(sentiment_score >= -1 AND sentiment_score <= 1),
    emotional_adjustments   TEXT DEFAULT '{}',
    response_tone           TEXT,
    created_at              TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_message_emotional_session
    ON message_emotional_context(session_id);
"""

# Prosta lista polskich stopwords do ekstrakcji słów kluczowych
_POLISH_STOPWORDS: set = {
    "w", "we", "na", "z", "za", "do", "od", "o", "po", "przez", "przy",
    "i", "a", "ale", "lub", "albo", "bo", "że", "jak", "co", "to", "tego",
    "się", "sie", "nie", "tak", "też", "tez", "już", "juz", "bardzo",
    "być", "jest", "są", "był", "była", "było", "dla", "który", "ktora",
    "które", "tej", "tym", "ten", "ta", "ci", "go", "mu", "jej", "im",
    "aby", "by", "gdy", "gdyż", "ponieważ", "więc", "jeszcze", "może",
    "ma", "mam", "masz", "mają", "mamy", "te", "tych", "tymi", "tych",
    "oraz", "ani", "nad", "pod", "przed", "za", "między", "u", "k",
    "swoje", "jego", "jej", "nasze", "wasze", "ich", "moje", "twoje",
    "tylko", "wszystko", "każdy", "wszyscy", "nikt", "nic", "ktoś",
    "cos", "coś", "gdzie", "kiedy", "dlaczego", "jakie", "jaki",
}

# Słownik sentymentu — prosta heurystyka
_SENTIMENT_POSITIVE: set = {
    "dobry", "dobra", "dobre", "świetny", "swietny", "świetna", "swietna",
    "sukces", "sukcesem", "wygrana", "zwycięstwo", "zwyciestwo", "idealny",
    "idealnie", "doskonały", "doskonale", "fantastyczny", "wspaniały",
    "wspaniale", "najlepszy", "lepszy", "poprawa", "poprawić", "poprawic",
    "udało", "udalo", "uda się", "mozliwe", "możliwe", "łatwy", "latwy",
    "prosty", "przewaga", "korzyść", "korzysc", "zysk", "polepszenie",
    "wzrost", "rozwój", "rozwój", "postęp", "postep", "cel", "osiągnięty",
    "osiagniety", "gotowe", "ukończone", "ukonczone", "promień", "radosc",
    "radość", "szczęście", "szczescie", "miło", "milo", "pozytyw",
    "zachwyt", "entuzjazm", "motywacja", "inspiracja", "spokój", "spokoj",
    "harmonia", "zadowolenie", "zadowolony", "polecam", "rekomeduje",
}

_SENTIMENT_NEGATIVE: set = {
    "zły", "zla", "zła", "ze", "problem", "problemy", "problemów", "problemow",
    "awaria", "awarie", "błąd", "blad", "błędy", "bledy", "nieudany",
    "porażka", "porazka", "porażki", "klęska", "kleska", "kryzys", "zagrożenie",
    "zagrozenie", "ryzyko", "wypadek", "kolizja", "usterka", "defekt",
    "błąd krytyczny", "blad krytyczny", "awaria systemu", "awaria krytyczna",
    "nie działa", "nie dziala", "pusto", "brak", "brakuje", "zaginął",
    "zaginal", "utrata", "utracił", "utracil", "spadek", "regres",
    "opóźnienie", "opoznienie", "przerwa", "zatrzymanie", "blokada",
    "konflikt", "spór", "spor", "trudny", "trudna", "ciężki", "ciezki",
    "złożony", "zlozony", "skomplikowany", "przeciążenie", "przeciazenie",
    "niewydolność", "niewydolnosc", "błąd", "wyjątek", "wyjatek", "crash",
    "niepowodzenie", "porażka", "porażenie", "oszustwo", " strata",
    "stracił", "stracil", "piekło", "pieklo", "stres", "nerwy", "lęk",
    "lek", "panika", "rozpacz", "smutek", "żal", "zal", "gniew", "wściekłość",
    "wscieklosc", "irytacja", "złość", "zlosc", "chaos", "zamieszanie",
    "dezorganizacja", "niepewność", "niepewnosc", "obawa", "strach",
}


# ---------------------------------------------------------------------------
# Dataclass: EmotionalState — reprezentacja stanu emocjonalnego
# ---------------------------------------------------------------------------

@dataclass
class EmotionalState:
    """Reprezentacja 6-wymiarowego stanu emocjonalnego agenta.

    Attributes:
        confidence: Pewność siebie (0-100).
        creativity: Kreatywność (0-100).
        focus: Skupienie (0-100).
        empathy: Empatia (0-100).
        curiosity: Ciekawość (0-100).
        energy_level: Poziom energii (0-100).
        stress_level: Poziom stresu (0-100) — wymiar negatywny.
    """

    confidence: int = 50
    creativity: int = 50
    focus: int = 50
    empathy: int = 50
    curiosity: int = 50
    energy_level: int = 50
    stress_level: int = 0

    def to_dict(self) -> Dict[str, int]:
        """Serializuje stan do słownika."""
        return {
            "confidence": self.confidence,
            "creativity": self.creativity,
            "focus": self.focus,
            "empathy": self.empathy,
            "curiosity": self.curiosity,
            "energy_level": self.energy_level,
            "stress_level": self.stress_level,
        }

    @classmethod
    def from_scoring(cls, scoring: Dict[str, float], confidence: float) -> "EmotionalState":
        """Tworzy stan emocjonalny z mapowania FUKO scoringu.

        Args:
            scoring: Słownik z kluczami 'urgency', 'complexity', 'emotional_load'.
            confidence: Pewność siebie z zakresu 0.0-1.0.
        """
        urgency = scoring.get("urgency", 5.0)
        complexity = scoring.get("complexity", 5.0)
        emotional_load = scoring.get("emotional_load", 5.0)

        stress = min(100, max(0, int(urgency * 10)))
        focus = min(100, max(0, int(100 - (complexity * 5))))
        empathy = min(100, max(0, int(emotional_load * 10)))
        conf = min(100, max(0, int(confidence * 100)))
        creat = min(100, max(0, 60 + random.randint(-10, 15)))
        energy = min(100, max(0, int(70 + (confidence * 30) - (stress * 0.3))))

        return cls(
            confidence=conf,
            creativity=creat,
            focus=focus,
            empathy=empathy,
            curiosity=50,
            energy_level=energy,
            stress_level=stress,
        )


# ---------------------------------------------------------------------------
# Klasa: FukoRamEngine — główny silnik pamięci emocjonalnej
# ---------------------------------------------------------------------------

class FukoRamEngine:
    """FUKO_RAM — Pamięć Emocjonalna i Zapis Wpływu.

    Silnik 6-wymiarowej pamięci emocjonalnej per agent. Rejestruje
    "napięcie emocjonalne" po każdej decyzji, tworząc ślad decyzyjny
    składający się ze stanów, pamięci i kontekstu sentymentu.

    Filozofia:
        "Każda decyzja niesie wpływ. Styl to pamięć mojego istnienia."

    6 wymiarów emocji + stres:
        - confidence (0-100): pewność siebie
        - creativity (0-100): kreatywność
        - focus (0-100): skupienie
        - empathy (0-100): empatia
        - curiosity (0-100): ciekawość
        - energy_level (0-100): poziom energii
        - stress_level (0-100): poziom stresu (negatywny)

    Args:
        db_path: Ścieżka do pliku SQLite. Domyślnie ~/.kk1-core-v2/fuko_ram.db
        belief_memory: Opcjonalna instancja BeliefMemory do synchronizacji.

    Example:
        >>> engine = FukoRamEngine()
        >>> sid = engine.record_emotional_state("@ceo", confidence=85)
        >>> results = engine.query_similar_emotional_context("@ceo", "kryzys")
    """

    def __init__(
        self,
        db_path: str = "",
        belief_memory: Any = None,
    ) -> None:
        self.belief_memory = belief_memory

        if db_path:
            self.db_path = Path(db_path)
        else:
            self.db_path = DEFAULT_DB_PATH

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    # ------------------------------------------------------------------
    # Prywatne: inicjalizacja i narzędzia
    # ------------------------------------------------------------------

    def _init_schema(self) -> None:
        """Inicjalizuje schemat SQLite — 3 tabele + indeksy."""
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            conn.commit()

    @contextmanager
    def _connect(self):
        """Kontekst manager dla połączeń SQLite (autocommit)."""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _hash_id(*parts: str) -> str:
        """Generuje deterministyczny hash_id na podstawie podanych fragmentów.

        Używa SHA-256 zamiast UUID — zgodnie z wymaganiami systemu KK1.
        """
        content = "|".join(parts)
        return hashlib.sha256(content.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _clamp(value: int, low: int = 0, high: int = 100) -> int:
        """Ogranicza wartość do zakresu [low, high]."""
        return max(low, min(high, value))

    @staticmethod
    def _now_iso() -> str:
        """Zwraca aktualny timestamp w formacie ISO 8601."""
        return datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    @staticmethod
    def _extract_keywords(text: str) -> List[str]:
        """Ekstrahuje słowa kluczowe z tekstu — lowercase, bez stopwords.

        Args:
            text: Tekst wejściowy do analizy.

        Returns:
            Lista słów kluczowych (unikalnych, posortowanych).
        """
        if not text:
            return []
        words = re.findall(r"[a-ząćęłńóśźżA-ZĄĆĘŁŃÓŚŹŻ]+", text.lower())
        keywords = [w for w in words if w not in _POLISH_STOPWORDS and len(w) > 2]
        return sorted(set(keywords))

    @staticmethod
    def _calculate_sentiment_heuristic(text: str) -> Tuple[str, float]:
        """Oblicza sentyment tekstu prostą heurystyką słownikową.

        Policzenie słów pozytywnych (+1) i negatywnych (-1),
        normalizacja do zakresu [-1.0, 1.0].

        Args:
            text: Tekst do analizy.

        Returns:
            Krotka (detected_sentiment, sentiment_score).
        """
        if not text:
            return "neutral", 0.0

        words = re.findall(r"[a-ząćęłńóśźżA-ZĄĆĘŁŃÓŚŹŻ]+", text.lower())
        pos_count = sum(1 for w in words if w in _SENTIMENT_POSITIVE)
        neg_count = sum(1 for w in words if w in _SENTIMENT_NEGATIVE)
        total = pos_count + neg_count

        if total == 0:
            return "neutral", 0.0

        score = (pos_count - neg_count) / max(total, 3)
        score = max(-1.0, min(1.0, score))

        if score > 0.1:
            sentiment = "positive"
        elif score < -0.1:
            sentiment = "negative"
        else:
            sentiment = "neutral"

        return sentiment, score

    # ------------------------------------------------------------------
    # ZAPIS EMOCJONALNY
    # ------------------------------------------------------------------

    def record_emotional_state(
        self,
        agent_id: str,
        confidence: int = 50,
        creativity: int = 50,
        focus: int = 50,
        empathy: int = 50,
        curiosity: int = 50,
        energy_level: int = 50,
        stress_level: int = 0,
        context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Zapisuje 6-wymiarowy stan emocjonalny agenta.

        Używane po każdej decyzji — rejestruje "napięcie emocjonalne"
        agenta w danym momencie. Każdy stan to snapshot 7 wymiarów
        (6 emocji + stres) z timestampem.

        Args:
            agent_id: Identyfikator agenta (np. '@ceo', '@analyst').
            confidence: Pewność siebie (0-100).
            creativity: Kreatywność (0-100).
            focus: Skupienie (0-100).
            empathy: Empatia (0-100).
            curiosity: Ciekawość (0-100).
            energy_level: Poziom energii (0-100).
            stress_level: Poziom stresu (0-100, negatywny).
            context: Opcjonalny słownik kontekstowy (serializowany do JSON).

        Returns:
            state_id — hash identyfikator zapisanego stanu.

        Raises:
            ValueError: Gdy wartości poza zakresem 0-100.
        """
        state_id = self._hash_id(agent_id, self._now_iso(), "state")
        now = self._now_iso()
        ctx_json = json.dumps(context or {}, ensure_ascii=False)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO emotional_states
                    (id, agent_id, confidence, creativity, focus, empathy,
                     curiosity, energy_level, stress_level, context,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    state_id, agent_id,
                    self._clamp(confidence), self._clamp(creativity),
                    self._clamp(focus), self._clamp(empathy),
                    self._clamp(curiosity), self._clamp(energy_level),
                    self._clamp(stress_level), ctx_json,
                    now, now,
                ),
            )
            conn.commit()

        return state_id

    def record_emotional_memory(
        self,
        agent_id: str,
        event_description: str,
        intensity: int,
        emotional_context: Dict[str, Any],
        impact_score: int = 0,
    ) -> str:
        """Zapisuje pamięć emocjonalną — ślad decyzyjny.

        Każda decyzja agenta zostawia ślad: opis zdarzenia,
        natężenie emocjonalne (0-100) oraz kontekst decyzyjny.

        Args:
            agent_id: Identyfikator agenta.
            event_description: Opis decyzji lub zdarzenia.
            intensity: Natężenie emocjonalne (0-100).
            emotional_context: Słownik z kluczami takimi jak
                decision_id, emotion_type, trigger, outcome.
            impact_score: Wpływ na system (0-100).

        Returns:
            memory_id — hash identyfikator zapisanej pamięci.
        """
        memory_id = self._hash_id(agent_id, event_description[:80], self._now_iso())
        ctx_json = json.dumps(emotional_context, ensure_ascii=False)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO emotional_memories
                    (id, agent_id, event_description, intensity,
                     emotional_context, impact_score, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_id, agent_id, event_description,
                    self._clamp(intensity), ctx_json,
                    self._clamp(impact_score), self._now_iso(),
                ),
            )
            conn.commit()

        return memory_id

    def record_message_context(
        self,
        message_id: str,
        session_id: str,
        text: str,
        sentiment_score: Optional[float] = None,
        emotional_adjustments: Optional[Dict[str, int]] = None,
        response_tone: Optional[str] = None,
    ) -> str:
        """Analizuje sentyment tekstu i zapisuje kontekst emocjonalny wiadomości.

        Jeśli ``sentiment_score`` nie jest podany — oblicza prostą heurystykę:
        liczy słowa pozytywne (+1) i negatywne (-1), normalizuje do [-1, 1].

        Args:
            message_id: Identyfikator wiadomości.
            session_id: Identyfikator sesji.
            text: Treść wiadomości do analizy.
            sentiment_score: Opcjonalny wynik sentymentu (-1.0 do 1.0).
            emotional_adjustments: Opcjonalne delty emocji
                (np. {"confidence_delta": 5, "stress_delta": -3}).
            response_tone: Ton odpowiedzi: 'assertive', 'empathetic',
                'analytical', 'urgent'.

        Returns:
            context_id — hash identyfikator zapisanego kontekstu.
        """
        if sentiment_score is None:
            detected_sentiment, sentiment_score = self._calculate_sentiment_heuristic(text)
        else:
            if sentiment_score > 0.1:
                detected_sentiment = "positive"
            elif sentiment_score < -0.1:
                detected_sentiment = "negative"
            else:
                detected_sentiment = "neutral"

        context_id = self._hash_id(message_id, session_id, "ctx")
        adj_json = json.dumps(emotional_adjustments or {}, ensure_ascii=False)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO message_emotional_context
                    (id, message_id, session_id, detected_sentiment,
                     sentiment_score, emotional_adjustments, response_tone,
                     created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    context_id, message_id, session_id,
                    detected_sentiment, sentiment_score, adj_json,
                    response_tone, self._now_iso(),
                ),
            )
            conn.commit()

        return context_id

    def record_decision_trace(
        self,
        agent_id: str,
        decision_result: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Główna metoda — zapisuje kompletny ślad decyzyjny.

        Łączy wszystkie warstwy pamięci emocjonalnej w jeden atomowy zapis:
        mapuje scoring decyzyjny na 6 wymiarów emocji, zapisuje stan,
        pamięć oraz opcjonalnie synchronizuje z BeliefMemory.

        Filozofia:
            "Każda decyzja niesie wpływ. Styl to pamięć mojego istnienia."

        Args:
            agent_id: Identyfikator agenta podejmującego decyzję.
            decision_result: Słownik z kluczami:
                - input (str): Tekst wejściowy.
                - intent (str): Intencja (np. 'strategic').
                - scoring (dict): {urgency, complexity, emotional_load}.
                - style (str): Styl decyzji (np. 'guardian').
                - agent (str): Nazwa agenta.
                - confidence (float): Pewność siebie 0.0-1.0.

        Returns:
            Słownik summary zawierający state_id, memory_id, emotion_id
            (z BeliefMemory), emotional_dimensions oraz timestamp.
        """
        scoring = decision_result.get("scoring", {})
        confidence = decision_result.get("confidence", 0.5)
        text_input = decision_result.get("input", "")
        intent = decision_result.get("intent", "unknown")
        style = decision_result.get("style", "default")

        # 1. Mapowanie scoring → 6 wymiarów emocji
        emotions = self._scoring_to_emotions(scoring, confidence)

        # 2. Zapis stanu emocjonalnego
        state_id = self.record_emotional_state(
            agent_id=agent_id,
            confidence=emotions["confidence"],
            creativity=emotions["creativity"],
            focus=emotions["focus"],
            empathy=emotions["empathy"],
            curiosity=emotions["curiosity"],
            energy_level=emotions["energy_level"],
            stress_level=emotions["stress_level"],
            context={
                "intent": intent,
                "style": style,
                "scoring": scoring,
                "input_preview": text_input[:200] if text_input else "",
            },
        )

        # 3. Zapis pamięci emocjonalnej (ślad decyzyjny)
        intensity = int(
            (emotions["stress_level"] + (100 - emotions["confidence"]) + emotions["empathy"]) / 3
        )
        memory_id = self.record_emotional_memory(
            agent_id=agent_id,
            event_description=f"[{intent}] {text_input[:150]}",
            intensity=self._clamp(intensity),
            emotional_context={
                "decision_id": state_id,
                "emotion_type": intent,
                "trigger": text_input[:100],
                "outcome": style,
                "scoring": scoring,
            },
            impact_score=int(scoring.get("urgency", 5) * 10),
        )

        # 4. Integracja z BeliefMemory (opcjonalna)
        belief_emotion_id: Optional[str] = None
        if self.belief_memory is not None:
            try:
                belief_emotion_id = self.belief_memory.store_emotion(
                    trigger=text_input[:200],
                    emotion=intent,
                    intensity=self._clamp(intensity),
                    context={
                        "agent": agent_id,
                        "style": style,
                        "emotions": emotions,
                        "fuko_ram_state_id": state_id,
                        "fuko_ram_memory_id": memory_id,
                    },
                    related_belief_id=None,
                )
            except Exception:
                # BeliefMemory nie jest krytyczne — FUKO_RAM działa autonomicznie
                belief_emotion_id = None

        summary = {
            "state_id": state_id,
            "memory_id": memory_id,
            "belief_emotion_id": belief_emotion_id,
            "agent_id": agent_id,
            "emotional_dimensions": emotions,
            "intensity": intensity,
            "intent": intent,
            "style": style,
            "timestamp": self._now_iso(),
        }

        return summary

    # ------------------------------------------------------------------
    # MAPOWANIE SCORING -> EMOCJE
    # ------------------------------------------------------------------

    def _scoring_to_emotions(
        self,
        scoring: Dict[str, float],
        confidence: float,
    ) -> Dict[str, int]:
        """Mapuje FUKO scoring na 6 wymiarów emocji + stres.

        Formuły mapowania:
            - urgency (0-10)       → stress_level (0-100): stress = urgency * 10
            - complexity (0-10)    → focus (0-100): focus = 100 - complexity * 5
            - emotional_load (0-10) → empathy (0-100): empathy = emotional_load * 10
            - confidence (0-1)     → confidence (0-100): confidence * 100
            - creativity           → 60 + losowa korekta (-10..+15)
            - energy_level         → 70 + confidence*30 - stress*0.3
            - curiosity            → bazowo 50, korekta od energy

        Args:
            scoring: Słownik z kluczami 'urgency', 'complexity', 'emotional_load'.
            confidence: Pewność siebie z zakresu 0.0-1.0.

        Returns:
            Słownik z 7 kluczami: confidence, creativity, focus, empathy,
            curiosity, energy_level, stress_level — wszystkie int 0-100.
        """
        urgency = scoring.get("urgency", 5.0)
        complexity = scoring.get("complexity", 5.0)
        emotional_load = scoring.get("emotional_load", 5.0)

        stress = min(100, max(0, int(urgency * 10)))
        focus = min(100, max(0, int(100 - (complexity * 5))))
        empathy = min(100, max(0, int(emotional_load * 10)))
        conf = min(100, max(0, int(confidence * 100)))
        creat = min(100, max(0, 60 + random.randint(-10, 15)))
        energy = min(100, max(0, int(70 + (confidence * 30) - (stress * 0.3))))
        curiosity = min(100, max(0, 50 + int((energy - 50) * 0.2)))

        return {
            "confidence": conf,
            "creativity": creat,
            "focus": focus,
            "empathy": empathy,
            "curiosity": curiosity,
            "energy_level": energy,
            "stress_level": stress,
        }

    # ------------------------------------------------------------------
    # RETRIEVAL
    # ------------------------------------------------------------------

    def query_similar_emotional_context(
        self,
        agent_id: str,
        text: str,
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        """Odpowiada na pytanie: "Z jakim natężeniem emocjonalnym
        podejmowałem podobne decyzje w przeszłości?"

        Algorytm:
            1. Ekstrahuje słowa kluczowe z ``text`` (lowercase, bez stopwords).
            2. Szuka w ``emotional_memories`` WHERE event_description LIKE %keyword%.
            3. Zwraca ``top_k`` wyników posortowanych po intensity DESC.
            4. Dla każdego oblicza emotional_signature — średnią 6 wymiarów
               z najbliższego stanu emocjonalnego sprzed zapisu pamięci.

        Args:
            agent_id: Identyfikator agenta.
            text: Tekst zapytania (opis sytuacji/decyzji).
            top_k: Maksymalna liczba wyników.

        Returns:
            Lista słowników z kluczami: memory_id, event_description,
            intensity, impact_score, emotional_signature, created_at.
        """
        keywords = self._extract_keywords(text)
        if not keywords:
            # Fallback: szukaj po fragmencie tekstu
            keywords = [text.lower()[:30]]

        with self._connect() as conn:
            # Buduj zapytanie z wieloma LIKE — UNION dla każdego słowa kluczowego
            conditions = " OR ".join(["event_description LIKE ?"] * len(keywords))
            params = [f"%{kw}%" for kw in keywords]

            sql = f"""
                SELECT id, event_description, intensity, emotional_context,
                       impact_score, created_at
                FROM emotional_memories
                WHERE agent_id = ? AND ({conditions})
                ORDER BY intensity DESC, created_at DESC
                LIMIT ?
            """
            rows = conn.execute(sql, (agent_id, *params, top_k)).fetchall()

            results: List[Dict[str, Any]] = []
            for row in rows:
                mem_time = row["created_at"]
                # Pobierz najbliższy stan emocjonalny sprzed zapisu pamięci
                signature = self._get_emotional_signature(
                    conn, agent_id, mem_time
                )

                results.append(
                    {
                        "memory_id": row["id"],
                        "event_description": row["event_description"],
                        "intensity": row["intensity"],
                        "impact_score": row["impact_score"],
                        "emotional_signature": signature,
                        "created_at": mem_time,
                    }
                )

            return results

    def _get_emotional_signature(
        self,
        conn: sqlite3.Connection,
        agent_id: str,
        timestamp: str,
    ) -> Dict[str, float]:
        """Pobiera średni stan emocjonalny agenta z najbliższego czasu."""
        row = conn.execute(
            """
            SELECT confidence, creativity, focus, empathy,
                   curiosity, energy_level, stress_level
            FROM emotional_states
            WHERE agent_id = ? AND created_at <= ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (agent_id, timestamp),
        ).fetchone()

        if row is None:
            return {
                "confidence": 50.0,
                "creativity": 50.0,
                "focus": 50.0,
                "empathy": 50.0,
                "curiosity": 50.0,
                "energy_level": 50.0,
                "stress_level": 0.0,
            }

        return {
            "confidence": float(row["confidence"]),
            "creativity": float(row["creativity"]),
            "focus": float(row["focus"]),
            "empathy": float(row["empathy"]),
            "curiosity": float(row["curiosity"]),
            "energy_level": float(row["energy_level"]),
            "stress_level": float(row["stress_level"]),
        }

    def get_emotional_timeline(
        self,
        agent_id: str,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Timeline emocjonalna agenta — wszystkie stany w zakresie dat.

        Args:
            agent_id: Identyfikator agenta.
            from_date: Data początkowa (ISO 8601). Domyślnie 30 dni wstecz.
            to_date: Data końcowa (ISO 8601). Domyślnie teraz.

        Returns:
            Lista dictów z 7 wymiarami + timestamp, posortowana chronologicznie.
        """
        if from_date is None:
            from_dt = datetime.now() - timedelta(days=30)
            from_date = from_dt.strftime("%Y-%m-%dT%H:%M:%S") + "Z"
        if to_date is None:
            to_date = self._now_iso()

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT confidence, creativity, focus, empathy,
                       curiosity, energy_level, stress_level,
                       context, created_at
                FROM emotional_states
                WHERE agent_id = ? AND created_at >= ? AND created_at <= ?
                ORDER BY created_at ASC
                """,
                (agent_id, from_date, to_date),
            ).fetchall()

            return [
                {
                    "confidence": row["confidence"],
                    "creativity": row["creativity"],
                    "focus": row["focus"],
                    "empathy": row["empathy"],
                    "curiosity": row["curiosity"],
                    "energy_level": row["energy_level"],
                    "stress_level": row["stress_level"],
                    "context": json.loads(row["context"] or "{}"),
                    "timestamp": row["created_at"],
                }
                for row in rows
            ]

    def get_agent_emotional_profile(
        self,
        agent_id: str,
    ) -> Dict[str, Any]:
        """Profil emocjonalny agenta — średnie z ostatnich 30 dni.

        Oblicza średnie wartości 7 wymiarów emocji oraz liczbę próbek.
        Używane do oceny "charakteru" agenta w dłuższym okresie.

        Args:
            agent_id: Identyfikator agenta.

        Returns:
            Słownik z kluczami:
                avg_confidence, avg_creativity, avg_focus, avg_empathy,
                avg_curiosity, avg_energy, avg_stress, sample_count.
        """
        cutoff = (datetime.now() - timedelta(days=30)).strftime(
            "%Y-%m-%dT%H:%M:%S"
        ) + "Z"

        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    AVG(confidence)   AS avg_confidence,
                    AVG(creativity)   AS avg_creativity,
                    AVG(focus)        AS avg_focus,
                    AVG(empathy)      AS avg_empathy,
                    AVG(curiosity)    AS avg_curiosity,
                    AVG(energy_level) AS avg_energy,
                    AVG(stress_level) AS avg_stress,
                    COUNT(*)          AS sample_count
                FROM emotional_states
                WHERE agent_id = ? AND created_at >= ?
                """,
                (agent_id, cutoff),
            ).fetchone()

        if row is None or row["sample_count"] == 0:
            return {
                "avg_confidence": 50.0,
                "avg_creativity": 50.0,
                "avg_focus": 50.0,
                "avg_empathy": 50.0,
                "avg_curiosity": 50.0,
                "avg_energy": 50.0,
                "avg_stress": 0.0,
                "sample_count": 0,
            }

        return {
            "avg_confidence": round(row["avg_confidence"] or 50.0, 2),
            "avg_creativity": round(row["avg_creativity"] or 50.0, 2),
            "avg_focus": round(row["avg_focus"] or 50.0, 2),
            "avg_empathy": round(row["avg_empathy"] or 50.0, 2),
            "avg_curiosity": round(row["avg_curiosity"] or 50.0, 2),
            "avg_energy": round(row["avg_energy"] or 50.0, 2),
            "avg_stress": round(row["avg_stress"] or 0.0, 2),
            "sample_count": row["sample_count"],
        }

    # ------------------------------------------------------------------
    # STATYSTYKI
    # ------------------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        """Zbiorcze statystyki modułu FUKO_RAM.

        Returns:
            Słownik zawierający:
                - total_states: liczba zapisanych stanów emocjonalnych.
                - total_memories: liczba zapisanych pamięci.
                - total_contexts: liczba analiz sentymentu.
                - avg_stress_by_agent: średni stres per agent.
                - top_intense_memories: top 5 najbardziej intensywnych pamięci.
        """
        with self._connect() as conn:
            total_states = conn.execute(
                "SELECT COUNT(*) AS c FROM emotional_states"
            ).fetchone()["c"]
            total_memories = conn.execute(
                "SELECT COUNT(*) AS c FROM emotional_memories"
            ).fetchone()["c"]
            total_contexts = conn.execute(
                "SELECT COUNT(*) AS c FROM message_emotional_context"
            ).fetchone()["c"]

            avg_stress_rows = conn.execute(
                """
                SELECT agent_id, AVG(stress_level) AS avg_stress
                FROM emotional_states
                GROUP BY agent_id
                ORDER BY avg_stress DESC
                """
            ).fetchall()

            top_memories = conn.execute(
                """
                SELECT agent_id, event_description, intensity, impact_score, created_at
                FROM emotional_memories
                ORDER BY intensity DESC, created_at DESC
                LIMIT 5
                """
            ).fetchall()

        return {
            "total_states": total_states,
            "total_memories": total_memories,
            "total_contexts": total_contexts,
            "avg_stress_by_agent": [
                {"agent": r["agent_id"], "avg_stress": round(r["avg_stress"], 2)}
                for r in avg_stress_rows
            ],
            "top_intense_memories": [
                {
                    "agent": r["agent_id"],
                    "event": r["event_description"],
                    "intensity": r["intensity"],
                    "impact": r["impact_score"],
                    "date": r["created_at"],
                }
                for r in top_memories
            ],
        }

    def close(self) -> None:
        """Zamyka zasoby silnika (obecnie no-op — połączenia są krótkoterminowe)."""
        pass

    def __enter__(self):
        """Wsparcie dla kontekstu ``with``."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Zamyka zasoby przy wyjściu z kontekstu."""
        self.close()


# ---------------------------------------------------------------------------
# Klasa: EvolvingStrategicMemory — 4 Typy Pamięci
# ---------------------------------------------------------------------------

class EvolvingStrategicMemory:
    """EvolvingStrategicMemory — 4 Typy Pamięci systemu KK1.

    Zgodnie z Profilem Agenta KK1, system posiada 4 typy pamięci:
    1. Pamięć Semantyczna — znaczenia i definicje
    2. Pamięć Strategiczna — wzorce sukcesu/porażki
    3. Pamięć Operacyjna — stan agentów
    4. Pamięć Emocjonalna — napięcie decyzyjne (już istnieje w FukoRamEngine)

    Filozofia: "Pamięć to serce systemu. Bez pamięci nie ma tożsamości."

    Args:
        db_path: Ścieżka do pliku SQLite. Domyślnie ~/.kk1-core-v2/evolving_strategic_memory.db

    Example:
        >>> esm = EvolvingStrategicMemory()
        >>> sid = esm.store_semantic("dźwignia", "mechanizm mnożenia wpływu")
        >>> esm.store_strategic("szybkie iteracje", "success", "Krótkie cykle dają lepsze wyniki")
        >>> ops = esm.store_operational("@ceo", "decyzje strategiczne", 92.0, 0.95)
    """

    # Schemat 3 nowych tabel pamięci (4. typ — emotional — jest w FukoRamEngine)
    SCHEMA_SQL: str = """
    -- ============================================================
    -- EvolvingStrategicMemory Schema v2.0 — SQLite
    -- "Pamięć to serce systemu. Bez pamięci nie ma tożsamości."
    -- ============================================================

    -- Tabela 1: Pamięć Semantyczna — znaczenia i definicje
    CREATE TABLE IF NOT EXISTS semantic_memory (
        id              TEXT PRIMARY KEY,
        concept         TEXT NOT NULL,
        definition      TEXT NOT NULL,
        synonyms        TEXT,
        source          TEXT,
        confidence      REAL DEFAULT 0.8
                        CHECK(confidence >= 0 AND confidence <= 1),
        usage_count     INTEGER DEFAULT 0
                        CHECK(usage_count >= 0),
        created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE INDEX IF NOT EXISTS idx_semantic_concept
        ON semantic_memory(concept);

    -- Tabela 2: Pamięć Strategiczna — wzorce sukcesu/porażki
    CREATE TABLE IF NOT EXISTS strategic_memory (
        id                  TEXT PRIMARY KEY,
        pattern_name        TEXT NOT NULL,
        pattern_type        TEXT NOT NULL
                            CHECK(pattern_type IN ('success', 'failure', 'neutral')),
        description         TEXT NOT NULL,
        trigger_conditions  TEXT,
        outcome_description TEXT,
        lessons_learned     TEXT,
        confidence          REAL DEFAULT 0.7
                            CHECK(confidence >= 0 AND confidence <= 1),
        recurrence_count    INTEGER DEFAULT 1
                            CHECK(recurrence_count >= 1),
        created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE INDEX IF NOT EXISTS idx_strategic_type
        ON strategic_memory(pattern_type);
    CREATE INDEX IF NOT EXISTS idx_strategic_name
        ON strategic_memory(pattern_name);

    -- Tabela 3: Pamięć Operacyjna — stan agentów
    CREATE TABLE IF NOT EXISTS operational_memory (
        id                  TEXT PRIMARY KEY,
        agent_id            TEXT NOT NULL,
        capability          TEXT NOT NULL,
        performance_score   REAL
                            CHECK(performance_score >= 0 AND performance_score <= 100),
        reliability_score   REAL
                            CHECK(reliability_score >= 0 AND reliability_score <= 1),
        last_used           TEXT,
        total_invocations   INTEGER DEFAULT 0
                            CHECK(total_invocations >= 0),
        success_rate        REAL DEFAULT 1.0
                            CHECK(success_rate >= 0 AND success_rate <= 1),
        created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE INDEX IF NOT EXISTS idx_operational_agent
        ON operational_memory(agent_id);
    """

    def __init__(self, db_path: str = "") -> None:
        if db_path:
            self.db_path = Path(db_path)
        else:
            self.db_path = DEFAULT_DB_DIR / "evolving_strategic_memory.db"

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    # ------------------------------------------------------------------
    # Prywatne: inicjalizacja i narzędzia
    # ------------------------------------------------------------------

    def _init_schema(self) -> None:
        """Inicjalizuje schemat SQLite — 3 tabele + indeksy."""
        with self._connect() as conn:
            conn.executescript(self.SCHEMA_SQL)
            conn.commit()

    @contextmanager
    def _connect(self):
        """Kontekst manager dla połączeń SQLite (autocommit)."""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _hash_id(*parts: str) -> str:
        """Generuje deterministyczny hash_id na podstawie podanych fragmentów."""
        content = "|".join(parts)
        return hashlib.sha256(content.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _now_iso() -> str:
        """Zwraca aktualny timestamp w formacie ISO 8601."""
        return datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    # ------------------------------------------------------------------
    # ZAPIS: Pamięć Semantyczna
    # ------------------------------------------------------------------

    def store_semantic(
        self,
        concept: str,
        definition: str,
        synonyms: Optional[List[str]] = None,
        confidence: float = 0.8,
        source: str = "",
    ) -> str:
        """Zapisuje koncept w pamięci semantycznej.

        Pamięć semantyczna przechowuje znaczenia, definicje i synonimy
        konceptów używanych przez system KK1. Każdy koncept to budulec
        ontologii agenta.

        Args:
            concept: Nazwa konceptu (np. "dźwignia", "chaos", "system").
            definition: Definicja konceptu.
            synonyms: Opcjonalna lista synonimów.
            confidence: Pewność definicji (0.0-1.0).
            source: Źródło wiedzy (np. "manifest_kk1", "user_input").

        Returns:
            semantic_id — hash identyfikator zapisanego konceptu.
        """
        semantic_id = self._hash_id(concept, self._now_iso())
        synonyms_json = json.dumps(synonyms or [], ensure_ascii=False)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO semantic_memory
                    (id, concept, definition, synonyms, source, confidence, usage_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(id) DO UPDATE SET
                    definition = excluded.definition,
                    synonyms = excluded.synonyms,
                    confidence = excluded.confidence,
                    usage_count = semantic_memory.usage_count + 1
                """,
                (
                    semantic_id,
                    concept.strip().lower(),
                    definition,
                    synonyms_json,
                    source,
                    max(0.0, min(1.0, confidence)),
                    self._now_iso(),
                ),
            )
            conn.commit()

        return semantic_id

    # ------------------------------------------------------------------
    # ZAPIS: Pamięć Strategiczna
    # ------------------------------------------------------------------

    def store_strategic(
        self,
        pattern_name: str,
        pattern_type: str,
        description: str,
        trigger_conditions: Optional[List[str]] = None,
        outcome: str = "",
        lessons: str = "",
        confidence: float = 0.7,
    ) -> str:
        """Zapisuje wzorzec strategiczny w pamięci.

        Pamięć strategiczna przechowuje wzorce sukcesu, porażki i neutralne
        obserwacje. Uczy system co działa, a co nie.

        Args:
            pattern_name: Nazwa wzorca (np. "szybkie iteracje").
            pattern_type: Typ: 'success', 'failure' lub 'neutral'.
            description: Opis wzorca.
            trigger_conditions: Lista warunków uruchamiających.
            outcome: Co się stało po zastosowaniu wzorca.
            lessons: Wnioski do przyszłości.
            confidence: Pewność wzorca (0.0-1.0).

        Returns:
            strategic_id — hash identyfikator zapisanego wzorca.

        Raises:
            ValueError: Gdy pattern_type nie jest 'success', 'failure' lub 'neutral'.
        """
        if pattern_type not in ("success", "failure", "neutral"):
            raise ValueError(
                f"pattern_type musi być 'success', 'failure' lub 'neutral', "
                f"otrzymano: {pattern_type}"
            )

        strategic_id = self._hash_id(pattern_name, pattern_type, self._now_iso())
        triggers_json = json.dumps(trigger_conditions or [], ensure_ascii=False)

        with self._connect() as conn:
            # Sprawdź czy wzorzec już istnieje — jeśli tak, zwiększ recurrence_count
            existing = conn.execute(
                "SELECT id, recurrence_count FROM strategic_memory WHERE pattern_name = ? AND pattern_type = ?",
                (pattern_name, pattern_type),
            ).fetchone()

            if existing:
                conn.execute(
                    """
                    UPDATE strategic_memory
                    SET recurrence_count = recurrence_count + 1,
                        outcome_description = ?,
                        lessons_learned = ?,
                        confidence = ?,
                        created_at = ?
                    WHERE id = ?
                    """,
                    (outcome, lessons, max(0.0, min(1.0, confidence)), self._now_iso(), existing["id"]),
                )
                conn.commit()
                return existing["id"]

            conn.execute(
                """
                INSERT INTO strategic_memory
                    (id, pattern_name, pattern_type, description, trigger_conditions,
                     outcome_description, lessons_learned, confidence, recurrence_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    strategic_id,
                    pattern_name,
                    pattern_type,
                    description,
                    triggers_json,
                    outcome,
                    lessons,
                    max(0.0, min(1.0, confidence)),
                    self._now_iso(),
                ),
            )
            conn.commit()

        return strategic_id

    # ------------------------------------------------------------------
    # ZAPIS: Pamięć Operacyjna
    # ------------------------------------------------------------------

    def store_operational(
        self,
        agent_id: str,
        capability: str,
        performance: Optional[float] = None,
        reliability: Optional[float] = None,
    ) -> str:
        """Zapisuje lub aktualizuje zdolność operacyjną agenta.

        Pamięć operacyjna przechowuje informacje o tym, co dany agent
        potrafi, jak dobrze to robi i jak często jest wykorzystywany.

        Args:
            agent_id: Identyfikator agenta (np. '@ceo', '@analyst').
            capability: Nazwa zdolności (np. "decyzje strategiczne").
            performance: Wynik wydajności 0-100.
            reliability: Niezawodność 0.0-1.0.

        Returns:
            operational_id — hash identyfikator zapisanej zdolności.
        """
        # Sprawdź czy wpis już istnieje
        existing_id = self._hash_id(agent_id, capability)

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id, total_invocations, performance_score, reliability_score FROM operational_memory WHERE agent_id = ? AND capability = ?",
                (agent_id, capability),
            ).fetchone()

            now = self._now_iso()

            if existing:
                # Aktualizacja — zwiększ licznik wywołań, uśrednij wyniki
                new_total = existing["total_invocations"] + 1
                new_perf = performance if performance is not None else existing["performance_score"]
                new_rel = reliability if reliability is not None else existing["reliability_score"]

                conn.execute(
                    """
                    UPDATE operational_memory
                    SET total_invocations = ?,
                        performance_score = ?,
                        reliability_score = ?,
                        last_used = ?
                    WHERE id = ?
                    """,
                    (new_total, new_perf, new_rel, now, existing["id"]),
                )
                conn.commit()
                return existing["id"]

            conn.execute(
                """
                INSERT INTO operational_memory
                    (id, agent_id, capability, performance_score, reliability_score,
                     last_used, total_invocations, success_rate, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, 1.0, ?)
                """,
                (
                    existing_id,
                    agent_id,
                    capability,
                    performance,
                    reliability,
                    now,
                    now,
                ),
            )
            conn.commit()

        return existing_id

    # ------------------------------------------------------------------
    # RETRIEVAL: Pamięć Semantyczna
    # ------------------------------------------------------------------

    def retrieve_semantic(
        self,
        query: str,
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        """Wyszukuje koncepty semantyczne pasujące do zapytania.

        Args:
            query: Fragment nazwy konceptu (wyszukiwanie LIKE %%).
            top_k: Maksymalna liczba wyników.

        Returns:
            Lista słowników z kluczami: id, concept, definition, synonyms,
            source, confidence, usage_count, created_at.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, concept, definition, synonyms, source,
                       confidence, usage_count, created_at
                FROM semantic_memory
                WHERE concept LIKE ?
                ORDER BY usage_count DESC, confidence DESC
                LIMIT ?
                """,
                (f"%{query.lower()}%", top_k),
            ).fetchall()

            return [
                {
                    "id": row["id"],
                    "concept": row["concept"],
                    "definition": row["definition"],
                    "synonyms": json.loads(row["synonyms"] or "[]"),
                    "source": row["source"],
                    "confidence": row["confidence"],
                    "usage_count": row["usage_count"],
                    "created_at": row["created_at"],
                }
                for row in rows
            ]

    # ------------------------------------------------------------------
    # RETRIEVAL: Pamięć Strategiczna
    # ------------------------------------------------------------------

    def retrieve_strategic(
        self,
        pattern_type: Optional[str] = None,
        top_k: int = 10,
    ) -> List[Dict[str, Any]]:
        """Wyszukuje wzorce strategiczne.

        Args:
            pattern_type: Opcjonalny filtr 'success', 'failure' lub 'neutral'.
            top_k: Maksymalna liczba wyników.

        Returns:
            Lista słowników z kluczami: id, pattern_name, pattern_type,
            description, trigger_conditions, outcome_description,
            lessons_learned, confidence, recurrence_count, created_at.
        """
        with self._connect() as conn:
            if pattern_type:
                rows = conn.execute(
                    """
                    SELECT id, pattern_name, pattern_type, description,
                           trigger_conditions, outcome_description, lessons_learned,
                           confidence, recurrence_count, created_at
                    FROM strategic_memory
                    WHERE pattern_type = ?
                    ORDER BY recurrence_count DESC, confidence DESC
                    LIMIT ?
                    """,
                    (pattern_type, top_k),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, pattern_name, pattern_type, description,
                           trigger_conditions, outcome_description, lessons_learned,
                           confidence, recurrence_count, created_at
                    FROM strategic_memory
                    ORDER BY recurrence_count DESC, confidence DESC
                    LIMIT ?
                    """,
                    (top_k,),
                ).fetchall()

            return [
                {
                    "id": row["id"],
                    "pattern_name": row["pattern_name"],
                    "pattern_type": row["pattern_type"],
                    "description": row["description"],
                    "trigger_conditions": json.loads(row["trigger_conditions"] or "[]"),
                    "outcome_description": row["outcome_description"],
                    "lessons_learned": row["lessons_learned"],
                    "confidence": row["confidence"],
                    "recurrence_count": row["recurrence_count"],
                    "created_at": row["created_at"],
                }
                for row in rows
            ]

    # ------------------------------------------------------------------
    # RETRIEVAL: Pamięć Operacyjna
    # ------------------------------------------------------------------

    def retrieve_operational(
        self,
        agent_id: str,
    ) -> List[Dict[str, Any]]:
        """Pobiera zdolności operacyjne agenta.

        Args:
            agent_id: Identyfikator agenta.

        Returns:
            Lista słowników z kluczami: id, agent_id, capability,
            performance_score, reliability_score, last_used,
            total_invocations, success_rate, created_at.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, agent_id, capability, performance_score,
                       reliability_score, last_used, total_invocations,
                       success_rate, created_at
                FROM operational_memory
                WHERE agent_id = ?
                ORDER BY last_used DESC
                """,
                (agent_id,),
            ).fetchall()

            return [
                {
                    "id": row["id"],
                    "agent_id": row["agent_id"],
                    "capability": row["capability"],
                    "performance_score": row["performance_score"],
                    "reliability_score": row["reliability_score"],
                    "last_used": row["last_used"],
                    "total_invocations": row["total_invocations"],
                    "success_rate": row["success_rate"],
                    "created_at": row["created_at"],
                }
                for row in rows
            ]

    # ------------------------------------------------------------------
    # STATYSTYKI
    # ------------------------------------------------------------------

    def get_memory_summary(self) -> Dict[str, Any]:
        """Zwraca podsumowanie 4 typów pamięci.

        Returns:
            Słownik z kluczami:
                - semantic_count: liczba konceptów semantycznych.
                - strategic_count: liczba wzorców strategicznych.
                - operational_count: liczba wpisów operacyjnych.
                - total_entries: suma wszystkich wpisów.
                - breakdown: szczegóły per typ pamięci.
        """
        with self._connect() as conn:
            semantic_count = conn.execute(
                "SELECT COUNT(*) AS c FROM semantic_memory"
            ).fetchone()["c"]
            strategic_count = conn.execute(
                "SELECT COUNT(*) AS c FROM strategic_memory"
            ).fetchone()["c"]
            operational_count = conn.execute(
                "SELECT COUNT(*) AS c FROM operational_memory"
            ).fetchone()["c"]

            # Podział wzorców strategicznych na typy
            strategic_breakdown = conn.execute(
                """
                SELECT pattern_type, COUNT(*) AS c
                FROM strategic_memory
                GROUP BY pattern_type
                """
            ).fetchall()

            # Top koncepty semantyczne
            top_concepts = conn.execute(
                """
                SELECT concept, usage_count, confidence
                FROM semantic_memory
                ORDER BY usage_count DESC
                LIMIT 5
                """
            ).fetchall()

            # Agenci z największą liczbą zdolności
            top_agents = conn.execute(
                """
                SELECT agent_id, COUNT(*) AS capability_count,
                       AVG(performance_score) AS avg_performance
                FROM operational_memory
                GROUP BY agent_id
                ORDER BY capability_count DESC
                LIMIT 5
                """
            ).fetchall()

        return {
            "semantic_count": semantic_count,
            "strategic_count": strategic_count,
            "operational_count": operational_count,
            "emotional_note": "Pamięć emocjonalna zarządzana przez FukoRamEngine",
            "total_entries": semantic_count + strategic_count + operational_count,
            "breakdown": {
                "strategic_by_type": [
                    {"type": r["pattern_type"], "count": r["c"]}
                    for r in strategic_breakdown
                ],
                "top_semantic_concepts": [
                    {"concept": r["concept"], "usage": r["usage_count"], "confidence": r["confidence"]}
                    for r in top_concepts
                ],
                "top_operational_agents": [
                    {"agent": r["agent_id"], "capabilities": r["capability_count"], "avg_performance": round(r["avg_performance"] or 0.0, 2)}
                    for r in top_agents
                ],
            },
        }


# ---------------------------------------------------------------------------
# Klasa: FukoIdentity — Weryfikator i Sygnatura Stylu
# ---------------------------------------------------------------------------

class FukoIdentity:
    """FUKO_ID — Weryfikator i Sygnatura Stylu.

    Poziom 2 w ontologii KK1. Chroni tożsamość agenta, zapisuje odcisk wpływu
    i źródło każdej decyzji.

    FukoIdentity weryfikuje czy decyzje agenta są zgodne z zadeklarowanym
    stylem (z Manifestu Karol-Core) i generuje kryptograficzne odciski
    (fingerprints) decyzji do audytu.

    Filozofia: "Styl to pamięć mojego istnienia. Decyzja = wpływ."

    Bazowe sygnatury stylu:
        - rhythm: decyzyjny — szybkie, stanowcze decyzje
        - depth: gleboki — strategiczne myślenie
        - tone: surowy — bez wahania, bez 'może'
        - presence: systemowy — działanie jako system
        - leverage_focus: True — szuka dźwigni w każdej sytuacji
        - chaos_intolerance: True — eliminuje chaos

    Args:
        db_path: Ścieżka do pliku SQLite. Domyślnie ~/.kk1-core-v2/fuko_identity.db

    Example:
        >>> f_id = FukoIdentity()
        >>> result = f_id.verify_style_consistency("Zbudujemy system od podstaw", "@ceo")
        >>> print(result["is_consistent"], result["consistency_score"])
    """

    # Bazowe sygnatury stylu (z Manifestu Karol-Core)
    STYLE_SIGNATURE: Dict[str, Any] = {
        "rhythm": "decyzyjny",      # rytm: decyzyjny, analityczny, intuicyjny
        "depth": "gleboki",          # glebia: gleboki, powierzchniowy, strategiczny
        "tone": "surowy",            # ton: surowy, empatyczny, neutralny
        "presence": "systemowy",     # obecność: systemowy, osobowy, instytucjonalny
        "leverage_focus": True,      # czy szuka dźwigni
        "chaos_intolerance": True,   # czy eliminuje chaos
    }

    # Słowa kluczowe do weryfikacji stylu
    _DECISIVE_WORDS: set = {
        "zbuduj", "stwórz", "stworz", "zdecyduj", "wdroż", "wdroz",
        "zaimplementuj", "wykonaj", "działaj", "dzialaj", "przeprowadź",
        "przeprowadz", "uruchom", "wdróż", "rozwiąż", "rozwiaz",
        "zrealizuj", "osiągnij", "osiagnij", "wygraj", "zdobądź",
        "zdobadz", "przejmij", "kontroluj", " zarządzaj", "zapanuj",
    }

    _STRATEGIC_WORDS: set = {
        "strategia", "system", "architektura", "struktura", "framework",
        "proces", "procedura", "protokół", "protokol", "standard",
        "optymalizacja", "automatyzacja", "dźwignia", "dzwignia",
        "lewar", "efekt", "skalowanie", "skaluj", "moduł", "modul",
        "komponent", "integracja", "synchronizacja", "pipeline",
    }

    _HESITATION_WORDS: set = {
        "może", "moze", "chyba", "wydaje mi się", "wydaje mi sie",
        "prawdopodobnie", "być może", "byc moze", "niewiele", "trochę",
        "troche", "nie wiem", "trudno powiedzieć", "trudno powiedziec",
        "chyba że", "ewentualnie", "o ile", "jeśli", "jesli",
    }

    SCHEMA_SQL: str = """
    -- ============================================================
    -- FukoIdentity Schema v2.0 — SQLite
    -- "Styl to pamięć mojego istnienia. Decyzja = wpływ."
    -- ============================================================

    -- Tabela 1: Sygnatury stylu agentów
    CREATE TABLE IF NOT EXISTS style_signatures (
        id                  TEXT PRIMARY KEY,
        agent_id            TEXT NOT NULL UNIQUE,
        rhythm              TEXT NOT NULL DEFAULT 'decyzyjny',
        depth               TEXT NOT NULL DEFAULT 'gleboki',
        tone                TEXT NOT NULL DEFAULT 'surowy',
        presence            TEXT NOT NULL DEFAULT 'systemowy',
        leverage_focus      INTEGER NOT NULL DEFAULT 1,
        chaos_intolerance   INTEGER NOT NULL DEFAULT 1,
        fingerprint         TEXT,
        created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE INDEX IF NOT EXISTS idx_style_agent
        ON style_signatures(agent_id);

    -- Tabela 2: Odciski palców decyzji
    CREATE TABLE IF NOT EXISTS decision_fingerprints (
        id                  TEXT PRIMARY KEY,
        decision_id         TEXT NOT NULL,
        agent_id            TEXT NOT NULL,
        style_match_score   REAL NOT NULL
                            CHECK(style_match_score >= 0 AND style_match_score <= 1),
        fingerprint_hash    TEXT NOT NULL,
        decision_text       TEXT,
        deviations          TEXT,
        created_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE INDEX IF NOT EXISTS idx_fingerprint_decision
        ON decision_fingerprints(decision_id);
    CREATE INDEX IF NOT EXISTS idx_fingerprint_agent
        ON decision_fingerprints(agent_id);
    """

    def __init__(self, db_path: str = "") -> None:
        if db_path:
            self.db_path = Path(db_path)
        else:
            self.db_path = DEFAULT_DB_DIR / "fuko_identity.db"

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    # ------------------------------------------------------------------
    # Prywatne: inicjalizacja i narzędzia
    # ------------------------------------------------------------------

    def _init_schema(self) -> None:
        """Inicjalizuje schemat SQLite — 2 tabele + indeksy."""
        with self._connect() as conn:
            conn.executescript(self.SCHEMA_SQL)
            conn.commit()

    @contextmanager
    def _connect(self):
        """Kontekst manager dla połączeń SQLite (autocommit)."""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _hash_id(*parts: str) -> str:
        """Generuje deterministyczny hash_id na podstawie podanych fragmentów."""
        content = "|".join(parts)
        return hashlib.sha256(content.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _now_iso() -> str:
        """Zwraca aktualny timestamp w formacie ISO 8601."""
        return datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    # ------------------------------------------------------------------
    # WERYFIKACJA STYLU
    # ------------------------------------------------------------------

    def verify_style_consistency(
        self,
        decision_text: str,
        agent_id: str,
    ) -> Dict[str, Any]:
        """Sprawdza czy decyzja jest zgodna z sygnaturą stylu.

        Analizuje tekst decyzji pod kątem 3 wymiarów stylu KK1:
        1. Rytm decyzyjny — czy zawiera słowa akcji (zbuduj, stwórz, zdecyduj).
        2. Głębia strategiczna — czy zawiera słowa systemowe (strategia, architektura).
        3. Ton surowy — czy NIE zawiera słów wahania (może, chyba, wydaje mi się).

        Args:
            decision_text: Tekst decyzji do analizy.
            agent_id: Identyfikator agenta.

        Returns:
            Słownik z kluczami:
                - is_consistent: bool — czy decyzja przeszła próg stylu.
                - consistency_score: float — wynik 0.0-1.0.
                - deviations: list — lista odchyleń od stylu.
                - recommendation: str — rekomendacja korekty.
                - checks: dict — szczegóły poszczególnych wymiarów.
        """
        if not decision_text:
            return {
                "is_consistent": False,
                "consistency_score": 0.0,
                "deviations": ["Pusty tekst decyzji"],
                "recommendation": "Brak treści do analizy. Podaj tekst decyzji.",
                "checks": {},
            }

        text_lower = decision_text.lower()
        words = re.findall(r"[a-ząćęłńóśźżA-ZĄĆĘŁŃÓŚŹŻ]+", text_lower)

        # 1. Rytm decyzyjny
        decisive_hits = sum(1 for w in words if w in self._DECISIVE_WORDS)
        decisive_score = min(1.0, decisive_hits / 2)  # 2+ słowa = max

        # 2. Głębia strategiczna
        strategic_hits = sum(1 for w in words if w in self._STRATEGIC_WORDS)
        strategic_score = min(1.0, strategic_hits / 2)

        # 3. Ton surowy (brak wahania)
        hesitation_hits = sum(1 for phrase in self._HESITATION_WORDS if phrase in text_lower)
        tone_score = max(0.0, 1.0 - (hesitation_hits * 0.3))

        # Oblicz wynik końcowy (ważony)
        consistency_score = (
            decisive_score * 0.35 +
            strategic_score * 0.35 +
            tone_score * 0.30
        )

        # Zbierz odchylenia
        deviations: List[str] = []
        if decisive_score < 0.5:
            deviations.append("Brak decyzyjnego rytmu — użyj słów akcji (zbuduj, stwórz, wdroż)")
        if strategic_score < 0.5:
            deviations.append("Brak głębi strategicznej — użyj słów systemowych (architektura, strategia)")
        if tone_score < 0.7:
            deviations.append("Ton niesurowy — unikaj 'może', 'chyba', 'wydaje mi się'")

        # Generuj rekomendację
        if consistency_score >= 0.8:
            recommendation = "Decyzja zgodna ze stylem KK1. Można wdrożyć."
        elif consistency_score >= 0.5:
            recommendation = (
                "Decyzja częściowo zgodna. "
                "Rozważ dodanie słów kluczowych stylu przed finalizacją."
            )
        else:
            recommendation = (
                "Decyzja NIEzgodna ze stylem KK1. "
                "Wymaga przeformułowania zgodnie z sygnaturą stylu."
            )

        return {
            "is_consistent": consistency_score >= 0.7,
            "consistency_score": round(consistency_score, 3),
            "deviations": deviations,
            "recommendation": recommendation,
            "checks": {
                "decisive_rhythm": {
                    "score": round(decisive_score, 3),
                    "hits": decisive_hits,
                    "expected": ">= 2 słowa decyzyjne",
                },
                "strategic_depth": {
                    "score": round(strategic_score, 3),
                    "hits": strategic_hits,
                    "expected": ">= 2 słowa strategiczne",
                },
                "strict_tone": {
                    "score": round(tone_score, 3),
                    "hesitation_hits": hesitation_hits,
                    "expected": "0 słów wahania",
                },
            },
        }

    # ------------------------------------------------------------------
    # FINGERPRINT
    # ------------------------------------------------------------------

    def generate_fingerprint(
        self,
        decision_text: str,
        agent_id: str,
    ) -> str:
        """Generuje odcisk palca decyzji (hash stylu).

        Fingerprint to SHA-256 złożony z:
        - tekstu decyzji (przetworzonego),
        - agent_id,
        - timestamp,
        - wyniku weryfikacji stylu.

        Args:
            decision_text: Tekst decyzji.
            agent_id: Identyfikator agenta.

        Returns:
            fingerprint_hash — hex hash odcisku decyzji.
        """
        # Wyczyść tekst decyzji (lowercase, tylko litery i spacje)
        cleaned = re.sub(r"[^a-ząćęłńóśźż\s]", "", decision_text.lower()).strip()
        # Usuń nadmiarowe spacje
        cleaned = re.sub(r"\s+", " ", cleaned)

        # Wynik weryfikacji wpływa na fingerprint
        verification = self.verify_style_consistency(decision_text, agent_id)
        score_str = f"{verification['consistency_score']:.3f}"

        content = f"{agent_id}|{cleaned}|{score_str}|{self._now_iso()}"
        fingerprint = hashlib.sha256(content.encode("utf-8")).hexdigest()

        return fingerprint

    # ------------------------------------------------------------------
    # ZAPIS FINGERPRINTU
    # ------------------------------------------------------------------

    def record_decision_fingerprint(
        self,
        decision_id: str,
        agent_id: str,
        decision_text: str,
    ) -> Dict[str, Any]:
        """Zapisuje fingerprint decyzji + ocena zgodności ze stylem.

        Atomowy zapis: generuje fingerprint, weryfikuje styl
        i zapisuje wszystko do bazy.

        Args:
            decision_id: Identyfikator decyzji (np. z FukoRamEngine.state_id).
            agent_id: Identyfikator agenta.
            decision_text: Tekst decyzji.

        Returns:
            Słownik z kluczami: fingerprint_id, fingerprint_hash,
            style_match_score, is_consistent, deviations, recommendation.
        """
        fingerprint_hash = self.generate_fingerprint(decision_text, agent_id)
        verification = self.verify_style_consistency(decision_text, agent_id)

        fp_id = self._hash_id(decision_id, agent_id, self._now_iso())
        deviations_json = json.dumps(verification["deviations"], ensure_ascii=False)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO decision_fingerprints
                    (id, decision_id, agent_id, style_match_score,
                     fingerprint_hash, decision_text, deviations, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fp_id,
                    decision_id,
                    agent_id,
                    verification["consistency_score"],
                    fingerprint_hash,
                    decision_text[:500],  # Ogranicz długość
                    deviations_json,
                    self._now_iso(),
                ),
            )
            conn.commit()

        return {
            "fingerprint_id": fp_id,
            "fingerprint_hash": fingerprint_hash,
            "style_match_score": verification["consistency_score"],
            "is_consistent": verification["is_consistent"],
            "deviations": verification["deviations"],
            "recommendation": verification["recommendation"],
            "checks": verification["checks"],
        }

    # ------------------------------------------------------------------
    # STATYSTYKI TOŻSAMOŚCI
    # ------------------------------------------------------------------

    def get_identity_stats(self) -> Dict[str, Any]:
        """Zwraca statystyki tożsamości stylu.

        Returns:
            Słownik z kluczami:
                - total_fingerprints: liczba zapisanych fingerprintów.
                - avg_consistency_score: średni wynik zgodności ze stylem.
                - consistent_decisions: liczba decyzji zgodnych ze stylem.
                - inconsistent_decisions: liczba decyzji niezgodnych.
                - consistency_rate: współczynnik zgodności (0-1).
                - agents: lista agentów z fingerprintami.
                - style_signature: bazowa sygnatura stylu KK1.
        """
        with self._connect() as conn:
            total_fp = conn.execute(
                "SELECT COUNT(*) AS c FROM decision_fingerprints"
            ).fetchone()["c"]

            avg_score = conn.execute(
                "SELECT AVG(style_match_score) AS avg FROM decision_fingerprints"
            ).fetchone()["avg"] or 0.0

            consistent = conn.execute(
                "SELECT COUNT(*) AS c FROM decision_fingerprints WHERE style_match_score >= 0.7"
            ).fetchone()["c"]

            inconsistent = conn.execute(
                "SELECT COUNT(*) AS c FROM decision_fingerprints WHERE style_match_score < 0.7"
            ).fetchone()["c"]

            agents = conn.execute(
                """
                SELECT agent_id,
                       COUNT(*) AS fp_count,
                       AVG(style_match_score) AS avg_score,
                       MAX(created_at) AS last_decision
                FROM decision_fingerprints
                GROUP BY agent_id
                ORDER BY fp_count DESC
                """
            ).fetchall()

            # Top decyzje wg zgodności
            top_consistent = conn.execute(
                """
                SELECT decision_id, agent_id, style_match_score, created_at
                FROM decision_fingerprints
                ORDER BY style_match_score DESC
                LIMIT 5
                """
            ).fetchall()

            # Decyzje najbardziej niezgodne
            worst_deviants = conn.execute(
                """
                SELECT decision_id, agent_id, style_match_score, deviations, created_at
                FROM decision_fingerprints
                ORDER BY style_match_score ASC
                LIMIT 5
                """
            ).fetchall()

        total_consistent_inconsistent = consistent + inconsistent
        consistency_rate = (
            consistent / total_consistent_inconsistent
            if total_consistent_inconsistent > 0
            else 0.0
        )

        return {
            "total_fingerprints": total_fp,
            "avg_consistency_score": round(avg_score, 3),
            "consistent_decisions": consistent,
            "inconsistent_decisions": inconsistent,
            "consistency_rate": round(consistency_rate, 3),
            "agents": [
                {
                    "agent_id": r["agent_id"],
                    "fingerprint_count": r["fp_count"],
                    "avg_consistency": round(r["avg_score"] or 0.0, 3),
                    "last_decision": r["last_decision"],
                }
                for r in agents
            ],
            "style_signature": self.STYLE_SIGNATURE.copy(),
            "top_consistent": [
                {
                    "decision_id": r["decision_id"][:16] + "...",
                    "agent": r["agent_id"],
                    "score": round(r["style_match_score"], 3),
                }
                for r in top_consistent
            ],
            "worst_deviants": [
                {
                    "decision_id": r["decision_id"][:16] + "...",
                    "agent": r["agent_id"],
                    "score": round(r["style_match_score"], 3),
                    "deviations": json.loads(r["deviations"] or "[]"),
                }
                for r in worst_deviants
            ],
        }


# ---------------------------------------------------------------------------
# Demo: 3 agenci, 5 decyzji, query_similar
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 70)
    print("FUKO_RAM — Pamięć Emocjonalna i Zapis Wpływu")
    print('"Każda decyzja niesie wpływ. Styl to pamięć mojego istnienia."')
    print("=" * 70)

    # Użyj tymczasowej bazy w /tmp dla dema
    demo_db = "/tmp/fuko_ram_demo.db"
    if os.path.exists(demo_db):
        os.remove(demo_db)

    engine = FukoRamEngine(db_path=demo_db)

    # --- 5 decyzji 3 agentów ---
    decisions = [
        {
            "agent_id": "@ceo",
            "input": "Kryzys budżetowy w Q3 — musimy ciąć koszty o 30%",
            "intent": "strategic",
            "scoring": {"urgency": 9.5, "complexity": 8.0, "emotional_load": 7.5},
            "style": "guardian",
            "agent": "@ceo",
            "confidence": 0.72,
        },
        {
            "agent_id": "@analyst",
            "input": "Analiza danych rynkowych wskazuje spadek trendu o 15%",
            "intent": "analytical",
            "scoring": {"urgency": 6.0, "complexity": 9.0, "emotional_load": 4.0},
            "style": "analyst",
            "agent": "@analyst",
            "confidence": 0.88,
        },
        {
            "agent_id": "@creative",
            "input": "Nowa kampania marketingowa — pomysł na viralowy content",
            "intent": "creative",
            "scoring": {"urgency": 4.0, "complexity": 5.5, "emotional_load": 8.0},
            "style": "visionary",
            "agent": "@creative",
            "confidence": 0.91,
        },
        {
            "agent_id": "@ceo",
            "input": "Negocjacje z inwestorem — ostateczna runda",
            "intent": "strategic",
            "scoring": {"urgency": 8.5, "complexity": 7.0, "emotional_load": 9.0},
            "style": "warrior",
            "agent": "@ceo",
            "confidence": 0.65,
        },
        {
            "agent_id": "@analyst",
            "input": "Awaria systemu raportowania — brak dostępu do danych",
            "intent": "analytical",
            "scoring": {"urgency": 9.0, "complexity": 6.5, "emotional_load": 5.5},
            "style": "guardian",
            "agent": "@analyst",
            "confidence": 0.55,
        },
    ]

    print("\n--- Zapis 5 decyzji ---")
    for i, dec in enumerate(decisions, 1):
        summary = engine.record_decision_trace(dec["agent_id"], dec)
        dims = summary["emotional_dimensions"]
        print(
            f"\n[{i}] Agent: {dec['agent_id']} | Intent: {dec['intent']} | "
            f"Style: {dec['style']}"
        )
        print(
            f"    Wymiary: CONF={dims['confidence']:3d} CRE={dims['creativity']:3d} "
            f"FOC={dims['focus']:3d} EMP={dims['empathy']:3d} "
            f"CUR={dims['curiosity']:3d} ENG={dims['energy_level']:3d} "
            f"STR={dims['stress_level']:3d}"
        )
        print(f"    Intensity: {summary['intensity']} | State: {summary['state_id'][:12]}...")

    # --- Analiza sentymentu wiadomości ---
    print("\n--- Analiza sentymentu wiadomości ---")
    messages = [
        ("msg_001", "ses_001", "Świetny wynik! Sukces projektu przewyższył oczekiwania."),
        ("msg_002", "ses_001", "Problem z serwerem produkcyjnym — awaria krytyczna."),
        ("msg_003", "ses_002", "Dzień dobry, przesyłam raport miesięczny."),
    ]
    for msg_id, ses_id, text in messages:
        ctx_id = engine.record_message_context(msg_id, ses_id, text)
        sentiment, score = engine._calculate_sentiment_heuristic(text)
        print(f"  [{msg_id}] {sentiment:10s} ({score:+.2f}) | {text[:50]}...")

    # --- Query: podobne konteksty emocjonalne ---
    print("\n--- Query: 'kryzys budżetowy' dla @ceo ---")
    similar = engine.query_similar_emotional_context("@ceo", "kryzys budżetowy", top_k=3)
    for r in similar:
        sig = r["emotional_signature"]
        print(f"  [{r['intensity']:3d}] {r['event_description'][:60]}")
        print(
            f"       Signature: CONF={sig['confidence']:5.1f} STR={sig['stress_level']:5.1f} "
            f"EMP={sig['empathy']:5.1f} FOC={sig['focus']:5.1f}"
        )

    print("\n--- Query: 'awaria systemu' dla @analyst ---")
    similar2 = engine.query_similar_emotional_context("@analyst", "awaria systemu", top_k=3)
    for r in similar2:
        print(f"  [{r['intensity']:3d}] {r['event_description'][:60]}")

    # --- Profile emocjonalne ---
    print("\n--- Profile emocjonalne agentów (ostatnie 30 dni) ---")
    for agent in ("@ceo", "@analyst", "@creative"):
        profile = engine.get_agent_emotional_profile(agent)
        print(f"\n  Agent: {agent}")
        print(
            f"    CONF={profile['avg_confidence']:6.2f} "
            f"CRE={profile['avg_creativity']:6.2f} "
            f"FOC={profile['avg_focus']:6.2f} EMP={profile['avg_empathy']:6.2f} "
            f"CUR={profile['avg_curiosity']:6.2f} ENG={profile['avg_energy']:6.2f} "
            f"STR={profile['avg_stress']:6.2f}"
        )
        print(f"    Samples: {profile['sample_count']}")

    # --- Timeline ---
    print("\n--- Timeline emocjonalna @ceo ---")
    timeline = engine.get_emotional_timeline("@ceo")
    for entry in timeline:
        print(
            f"  {entry['timestamp'][:19]} | "
            f"CONF={entry['confidence']:3d} STR={entry['stress_level']:3d} "
            f"ENG={entry['energy_level']:3d} | {entry['context'].get('intent', '?')}"
        )

    # --- Statystyki ---
    print("\n--- Statystyki FUKO_RAM ---")
    stats = engine.get_stats()
    print(f"  Total states:   {stats['total_states']}")
    print(f"  Total memories: {stats['total_memories']}")
    print(f"  Total contexts: {stats['total_contexts']}")
    print(f"\n  Avg stress by agent:")
    for s in stats["avg_stress_by_agent"]:
        print(f"    {s['agent']:12s}: {s['avg_stress']:.2f}")
    print(f"\n  Top intense memories:")
    for m in stats["top_intense_memories"]:
        print(f"    [{m['intensity']:3d}] {m['event'][:55]}")

    # --- Podsumowanie ---
    print("\n" + "=" * 70)
    print("DEMO zakończone. FUKO_RAM działa.")
    print(f"Baza danych: {demo_db}")
    print("=" * 70)

    # Sprzątanie
    engine.close()
