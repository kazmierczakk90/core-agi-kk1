"""
W2_Routing — Universal SDA Generator
=====================================
Generator i router macierzy decyzyjnej SDA (Strategic Decision Architecture).
Przy kazdym /api/v1/process najpierw sprawdza macierz decyzyjna,
a potem kieruje zadanie do odpowiedniego agenta.

Manifest: "Decyzja = wpływ. Routing = architektura wpływu."
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from dataclasses import dataclass, asdict, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# KONFIGURACJA ŚCIEŻEK
# ---------------------------------------------------------------------------
def _default_db_dir() -> str:
    return os.path.join(os.path.expanduser("~"), ".kk1-core-v2")


# ---------------------------------------------------------------------------
# MODELE DANYCH
# ---------------------------------------------------------------------------

@dataclass
class SDA_Rule:
    """Pojedyncza regula w macierzy decyzyjnej SDA."""
    domain: str          # Kategoria (Ingestion, Decisions, Execution, etc.)
    actor: str           # Agent docelowy (@ceo, @strateg, @voice-core, etc.)
    impact_area: str     # Warstwa systemu (W0-W6)
    priority: int        # 1-10
    strategy: str        # leverage | monopol | compound | ecosystem | data | asset
    description: str     # Opis reguly
    keywords: List[str] = field(default_factory=list)  # Slowa kluczowe do matchingu
    rule_id: str = ""    # Auto-generowany hash
    created_at: str = "" # ISO timestamp
    active: bool = True  # Czy regula jest aktywna

    def __post_init__(self) -> None:
        if not self.rule_id:
            raw = f"{self.domain}:{self.actor}:{self.impact_area}:{self.priority}:{self.strategy}"
            self.rule_id = f"sda_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"
        if not self.created_at:
            self.created_at = datetime.utcnow().isoformat()

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SDA_Rule":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class SDARoutingDecision:
    """Wynik routingu SDA — co system zdecydowal o zadaniu."""
    input: str
    matched_rule: Optional[SDA_Rule]
    target_agent: str
    confidence: float          # 0.0-1.0 jak dobre bylo dopasowanie
    routing_type: str          # 'sda_exact' | 'sda_keyword' | 'fuko_fallback'
    reasoning: str             # Dlaczego takie routing
    estimated_latency: str     # Szacowany czas wykonania
    sda_matrix_version: str    # Wersja macierzy uzyta do routing


# ---------------------------------------------------------------------------
# UNIVERSAL SDA GENERATOR
# ---------------------------------------------------------------------------

class SDAGenerator:
    """
    Generator macierzy decyzyjnej SDA dla dowolnego projektu.

    Uzycie:
        generator = SDAGenerator("MojProjekt", domain_map)
        matrix = generator.generate_matrix()
    """

    # Domyslna struktura dla KK1 Core v2.0
    DEFAULT_KK1_STRUCTURE: Dict[str, Dict[str, Dict[str, Any]]] = {
        "Ingestion": {
            "DataIngestor": {"layer": "W0", "priority": 9, "strategy": "data", "goal": "Zero-latency ingest"},
            "SemanticParser": {"layer": "W1", "priority": 8, "strategy": "leverage", "goal": "Normalizacja idei"},
            "VoiceHandler": {"layer": "W0", "priority": 7, "strategy": "data", "goal": "Obsluga glosu"},
        },
        "Decisions": {
            "StrategicEngine": {"layer": "W4", "priority": 10, "strategy": "monopol", "goal": "Dominacja decyzyjna"},
            "ProbabilisticEngine": {"layer": "W4", "priority": 9, "strategy": "compound", "goal": "Optymalizacja ryzyka"},
            "IdentityFilter": {"layer": "W1", "priority": 9, "strategy": "leverage", "goal": "Filtr DNA"},
            "AuditorEngine": {"layer": "W6", "priority": 8, "strategy": "asset", "goal": "Ochrona tozsamosci"},
        },
        "Execution": {
            "AgentRouter": {"layer": "W2", "priority": 10, "strategy": "ecosystem", "goal": "Dystrybucja zadan"},
            "Orchestrator": {"layer": "W2", "priority": 9, "strategy": "ecosystem", "goal": "Koordynacja 47 agentow"},
            "EmergencyHandler": {"layer": "W6", "priority": 10, "strategy": "asset", "goal": "Awaryjny stop"},
        },
        "Memory": {
            "BeliefArchivist": {"layer": "W5", "priority": 7, "strategy": "data", "goal": "Pamiec przekonan"},
            "EmotionalRAM": {"layer": "W5", "priority": 8, "strategy": "compound", "goal": "Pamiec emocjonalna"},
            "CheckpointManager": {"layer": "W6", "priority": 7, "strategy": "asset", "goal": "Snapshot/restore"},
        },
        "Optimization": {
            "ImprovementEngine": {"layer": "W6", "priority": 6, "strategy": "compound", "goal": "Auto-optymalizacja"},
            "MetaDecisionEngine": {"layer": "W6", "priority": 8, "strategy": "monopol", "goal": "Meta-decyzje"},
        },
    }

    # Slowa kluczowe per domena (do keyword matchingu)
    DOMAIN_KEYWORDS: Dict[str, List[str]] = {
        "Ingestion": ["ingest", "webhook", "dane", "csv", "audio", "glos", "transkrypcja", "plik", "import", "wgraj", "przeslij"],
        "Decisions": ["decyzja", "strategia", "analiza", "ocena", "wybierz", "decyduj", "routing", "priorytet", "co robic", "jak"],
        "Execution": ["wykonaj", "zrob", "stworz", "deploy", "uruchom", "wyślij", "wykonaj", "egzekucja", "akcja", "start"],
        "Memory": ["pamiec", "historia", "belief", "emocja", "checkpoint", "backup", "zapisz", "przypomnij", "context"],
        "Optimization": ["optymalizuj", "ulepsz", "tuning", "parametr", "kalibracja", "dostroj", "lepszy", "wydajnosc"],
    }

    def __init__(self, project_name: str = "KK1_Core", domain_map: Optional[Dict] = None):
        self.project_name = project_name
        self.domain_map = domain_map or self.DEFAULT_KK1_STRUCTURE.copy()
        self.matrix_version = f"{project_name}_v{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"

    def generate_matrix(self) -> List[SDA_Rule]:
        """Generuje kompletna macierz SDA z domain_map."""
        matrix: List[SDA_Rule] = []
        for domain, actors in self.domain_map.items():
            domain_keywords = self.DOMAIN_KEYWORDS.get(domain, [])
            for actor, meta in actors.items():
                # Slowa kluczowe = domena + actor + strategy
                actor_kw = actor.lower().replace(" ", "_").split("_")
                strategy_kw = [meta.get("strategy", ""), meta.get("goal", "")]
                all_keywords = list(set(domain_keywords + actor_kw + strategy_kw))

                rule = SDA_Rule(
                    domain=domain,
                    actor=actor,
                    impact_area=meta.get("layer", "W2"),
                    priority=meta.get("priority", 5),
                    strategy=meta.get("strategy", "leverage"),
                    description=f"{actor} w domenie {domain} – cel: {meta.get('goal', 'execution')}",
                    keywords=all_keywords,
                )
                matrix.append(rule)
        return matrix

    def add_domain(self, domain: str, actors: Dict[str, Dict[str, Any]]) -> None:
        """Dodaje nowa domena do macierzy (dynamiczna ekspansja)."""
        self.domain_map[domain] = actors

    def export_matrix(self, matrix: Optional[List[SDA_Rule]] = None) -> Dict[str, Any]:
        """Eksportuje macierz jako dict (dla API)."""
        rules = matrix or self.generate_matrix()
        return {
            "project": self.project_name,
            "version": self.matrix_version,
            "total_rules": len(rules),
            "domains": list(set(r.domain for r in rules)),
            "strategies": list(set(r.strategy for r in rules)),
            "rules": [r.to_dict() for r in rules],
        }


# ---------------------------------------------------------------------------
# SDA ROUTER — dopasowanie inputu do macierzy
# ---------------------------------------------------------------------------

class SDARouter:
    """
    Router SDA — dopasowuje input do najlepszej reguly w macierzy.

    Logika dopasowania:
    1. EXACT: input zawiera actor name (np. "@ceo") → routing do tego agenta
    2. KEYWORD: input zawiera slowa kluczowe reguly → scoring per regula
    3. FALLBACK: brak dopasowania → routing do FUKO-FLOW
    """

    def __init__(self, matrix: List[SDA_Rule], db_path: Optional[str] = None):
        self.matrix = matrix
        self.db_path = db_path or os.path.join(_default_db_dir(), "sda_routing.db")
        self._init_db()
        self._load_persistent_matrix()

    def _init_db(self) -> None:
        """Inicjalizuje SQLite z tabela sda_rules."""
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sda_rules (
                    rule_id TEXT PRIMARY KEY,
                    domain TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    impact_area TEXT NOT NULL,
                    priority INTEGER NOT NULL,
                    strategy TEXT NOT NULL,
                    description TEXT NOT NULL,
                    keywords TEXT NOT NULL,
                    active INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL,
                    usage_count INTEGER DEFAULT 0,
                    avg_confidence REAL DEFAULT 0.0
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sda_routing_log (
                    log_id TEXT PRIMARY KEY,
                    input TEXT NOT NULL,
                    matched_rule_id TEXT,
                    target_agent TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    routing_type TEXT NOT NULL,
                    reasoning TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def _load_persistent_matrix(self) -> None:
        """Laduje reguly z SQLite i laczy z pamieciowa macierza."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM sda_rules WHERE active = 1 ORDER BY priority DESC"
            ).fetchall()
            db_rules = []
            for row in rows:
                d = dict(row)
                d["keywords"] = json.loads(d["keywords"])
                d["active"] = bool(d["active"])
                db_rules.append(SDA_Rule.from_dict(d))
            # Merge: db_rules + matrix (unikalne po rule_id)
            existing_ids = {r.rule_id for r in db_rules}
            for r in self.matrix:
                if r.rule_id not in existing_ids:
                    db_rules.append(r)
            self.matrix = sorted(db_rules, key=lambda r: r.priority, reverse=True)

    def save_matrix(self) -> int:
        """Zapisuje aktualna macierz do SQLite. Zwraca liczbe zapisanych regul."""
        with sqlite3.connect(self.db_path) as conn:
            count = 0
            for rule in self.matrix:
                conn.execute("""
                    INSERT OR REPLACE INTO sda_rules
                    (rule_id, domain, actor, impact_area, priority, strategy,
                     description, keywords, active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    rule.rule_id, rule.domain, rule.actor, rule.impact_area,
                    rule.priority, rule.strategy, rule.description,
                    json.dumps(rule.keywords), int(rule.active), rule.created_at,
                ))
                count += 1
            conn.commit()
        return count

    # ------------------------------------------------------------------
    # GLOWNE METODY ROUTINGU
    # ------------------------------------------------------------------

    def route(self, user_input: str) -> SDARoutingDecision:
        """
        Glowna metoda routing — dopasowuje input do macierzy SDA.

        Pipeline:
        1. Sprawdz exact match (np. '@ceo' w tekscie)
        2. Keyword scoring — ktora regula ma najwiecej slow kluczowych
        3. Jesli confidence > 0.3 → SDA routing
        4. Jesli nie → fallback do FUKO-FLOW (@system-admin)
        """
        clean_input = user_input.lower().strip()

        # Krok 1: Exact match (wzmianek agentow)
        exact = self._exact_match(clean_input)
        if exact:
            return self._build_decision(user_input, exact, "sda_exact", 0.95)

        # Krok 2: Keyword scoring
        best_rule, confidence = self._keyword_match(clean_input)
        if best_rule and confidence >= 0.3:
            return self._build_decision(user_input, best_rule, "sda_keyword", confidence)

        # Krok 3: Fallback do FUKO-FLOW
        return self._build_decision(
            user_input, None, "fuko_fallback", 0.0,
            target_agent="@system-admin",
            reasoning="Brak dopasowania w macierzy SDA. Routing do FUKO-FLOW."
        )

    def _exact_match(self, clean_input: str) -> Optional[SDA_Rule]:
        """Szuka wzmianek agentow (@nazwa) w input."""
        for rule in self.matrix:
            if rule.actor.lower() in clean_input:
                return rule
        # Sprawdz tez domeny
        for rule in self.matrix:
            if rule.domain.lower() in clean_input:
                return rule
        return None

    def _keyword_match(self, clean_input: str) -> Tuple[Optional[SDA_Rule], float]:
        """Keyword scoring — zwraca najlepsza regule + confidence."""
        words = set(re.findall(r'[a-ząćęłńóśźż]+', clean_input))
        best_rule: Optional[SDA_Rule] = None
        best_score = 0.0

        for rule in self.matrix:
            rule_kw = set(k.lower() for k in rule.keywords)
            matches = words & rule_kw
            if matches:
                # Score = matches / total_words * priority_weight
                score = (len(matches) / max(len(words), 1)) * (rule.priority / 10.0)
                if score > best_score:
                    best_score = score
                    best_rule = rule

        # Normalizuj confidence do 0.0-1.0 (przy 3+ matches i priorytet 10 → ~1.0)
        confidence = min(best_score * 2.0, 1.0) if best_rule else 0.0
        return best_rule, confidence

    def _build_decision(self, user_input: str, rule: Optional[SDA_Rule],
                        routing_type: str, confidence: float,
                        target_agent: Optional[str] = None,
                        reasoning: Optional[str] = None) -> SDARoutingDecision:
        """Buduje obiekt SDARoutingDecision + loguje do SQLite."""
        agent = target_agent or (rule.actor if rule else "@system-admin")
        reason = reasoning or (
            f"SDA routing: {rule.domain}/{rule.actor} (priorytet {rule.priority}) "
            f"– strategia {rule.strategy}"
            if rule else "FUKO-FLOW fallback"
        )

        decision = SDARoutingDecision(
            input=user_input,
            matched_rule=rule,
            target_agent=agent,
            confidence=confidence,
            routing_type=routing_type,
            reasoning=reason,
            estimated_latency=f"~{5 - (rule.priority if rule else 5) // 3}s",
            sda_matrix_version="v1",
        )

        # Logowanie
        self._log_routing(decision)

        # Update usage stats
        if rule:
            self._update_rule_stats(rule.rule_id, confidence)

        return decision

    def _log_routing(self, decision: SDARoutingDecision) -> None:
        """Zapisuje log routingu do SQLite."""
        log_id = f"log_{hashlib.sha256(f'{decision.input}{datetime.utcnow().isoformat()}'.encode()).hexdigest()[:12]}"
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT INTO sda_routing_log (log_id, input, matched_rule_id,
                    target_agent, confidence, routing_type, reasoning, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                log_id, decision.input,
                decision.matched_rule.rule_id if decision.matched_rule else None,
                decision.target_agent, decision.confidence,
                decision.routing_type, decision.reasoning,
                datetime.utcnow().isoformat(),
            ))
            conn.commit()

    def _update_rule_stats(self, rule_id: str, confidence: float) -> None:
        """Aktualizuje statystyki uzycia reguly."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                UPDATE sda_rules SET
                    usage_count = usage_count + 1,
                    avg_confidence = (avg_confidence * usage_count + ?) / (usage_count + 1)
                WHERE rule_id = ?
            """, (confidence, rule_id))
            conn.commit()

    # ------------------------------------------------------------------
    # RETRIEVAL
    # ------------------------------------------------------------------

    def get_matrix(self) -> List[SDA_Rule]:
        """Zwraca aktualna macierz SDA."""
        return self.matrix

    def get_routing_log(self, limit: int = 50) -> List[Dict]:
        """Zwraca historie routingow."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM sda_routing_log ORDER BY created_at DESC LIMIT ?",
                (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_stats(self) -> Dict[str, Any]:
        """Statystyki routingu SDA."""
        with sqlite3.connect(self.db_path) as conn:
            total_rules = conn.execute(
                "SELECT COUNT(*) FROM sda_rules WHERE active = 1"
            ).fetchone()[0]
            total_routings = conn.execute(
                "SELECT COUNT(*) FROM sda_routing_log"
            ).fetchone()[0]
            sda_routings = conn.execute(
                "SELECT COUNT(*) FROM sda_routing_log WHERE routing_type LIKE 'sda_%'"
            ).fetchone()[0]
            fallback_routings = conn.execute(
                "SELECT COUNT(*) FROM sda_routing_log WHERE routing_type = 'fuko_fallback'"
            ).fetchone()[0]
            top_rules = conn.execute(
                """SELECT actor, usage_count, avg_confidence FROM sda_rules
                   WHERE active = 1 ORDER BY usage_count DESC LIMIT 5"""
            ).fetchall()

        return {
            "total_rules": total_rules,
            "total_routings": total_routings,
            "sda_routings": sda_routings,
            "fallback_routings": fallback_routings,
            "sda_hit_rate": round(sda_routings / max(total_routings, 1), 3),
            "top_agents": [{"actor": r[0], "usage": r[1], "avg_conf": round(r[2], 2)} for r in top_rules],
            "matrix_domains": list(set(r.domain for r in self.matrix)),
        }


# ---------------------------------------------------------------------------
# DEMO
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 60)
    print("Universal SDA Generator — W2_Routing")
    print("\"Decyzja = wpływ. Routing = architektura wpływu.\"")
    print("=" * 60)

    # Generuj macierz SDA dla KK1 Core
    generator = SDAGenerator("KK1_Core_v2")
    matrix = generator.generate_matrix()

    print(f"\n📊 Wygenerowano {len(matrix)} regul SDA:")
    for rule in matrix[:5]:
        print(f"  [{rule.priority}] {rule.actor:20s} | {rule.domain:12s} | {rule.impact_area} | {rule.strategy}")
    print(f"  ... i {len(matrix) - 5} wiecej")

    # Router
    router = SDARouter(matrix)
    router.save_matrix()

    # Test routingu
    test_inputs = [
        "Zrob analize konkurencji i strategie wejscia na rynek",
        "@ceo zbuduj system automatyzacji",
        "ingestuj dane z webhooka slack",
        "optymalizuj parametry fuko flow",
        "hej co slychac",
    ]

    print("\n🧭 Test routingu SDA:")
    for inp in test_inputs:
        dec = router.route(inp)
        icon = "🎯" if dec.routing_type == "sda_exact" else "🔍" if dec.routing_type == "sda_keyword" else "🔀"
        print(f"\n  {icon} Input: \"{inp[:50]}...\"")
        print(f"     → Agent: {dec.target_agent} | Type: {dec.routing_type} | Conf: {dec.confidence:.2f}")
        print(f"     → Reason: {dec.reasoning[:70]}")

    # Stats
    stats = router.get_stats()
    print(f"\n📈 Stats: {stats['total_rules']} rules, {stats['total_routings']} routings, "
          f"hit rate: {stats['sda_hit_rate']*100:.1f}%")

    print("\n✅ W2_Routing ready.")
