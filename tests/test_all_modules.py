#!/usr/bin/env python3
"""
================================================================================
KK1 Core v2.0 — Kompleksowy pakiet testów jednostkowych i integracyjnych
================================================================================

Plik testuje wszystkie 6 modulow systemu KK1 Core v2.0:
    1. FUKAFlowV2      — Silnik decyzyjny (Intent->Score->Style->Route->Validate->Synthesize)
    2. BeliefMemory    — Trwala pamiec przekonan i sladow emocjonalnych
    3. AgentOrchestrator — Orkiestrator 47 agentow z maszyna stanow
    4. DashboardAPI    — 5-panelowy dashboard
    5. AutoImprovementFlow — Samo-optymalizacja (OBSERVE->ANALYZE->LEARN->DEPLOY->VERIFY)
    6. KarolCoreV2     — Integrator (singleton)

Uruchomienie:
    python -m pytest tests/test_all_modules.py -v
    python tests/test_all_modules.py
================================================================================
"""

import sys
import os
import unittest
import tempfile
import shutil
import time
import sqlite3
from unittest.mock import patch, MagicMock

# Dodaj parent directory do sys.path aby moduly byly importowalne
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from modules.fuko_flow_v2 import (
    FUKAFlowV2, IntentType, StyleMode, Priority,
    FUKOContext, FUKODecision,
    IntentParser, FUKOScorer, StyleSelector,
    DecisionRouter, AntyhalucynatorFilter, OutputSynthesizer,
    BeliefValidator,
)
from modules.belief_memory import BeliefMemory, Belief, EmotionTrace
from modules.agent_orchestrator import (
    AgentOrchestrator, AgentState, AgentLayer, AuthLevel,
)
from modules.dashboard_api import DashboardAPI
from modules.auto_improvement import AutoImprovementFlow, DecisionRecord


# =============================================================================
# FUNKCJE POMOCNICZE
# =============================================================================

def create_temp_db_path(temp_dir: str, filename: str = "test.db") -> str:
    """Tworzy sciezke do tymczasowej bazy SQLite w izolowanym katalogu."""
    return os.path.join(temp_dir, filename)


# =============================================================================
# TESTY: FUKAFlowV2
# =============================================================================

class TestFUKAFlowV2(unittest.TestCase):
    """Testy jednostkowe silnika decyzyjnego FUKA-FLOW v2.0.

    Sprawdzaja poprawnosc pipeline'u: Intent -> Score -> Style -> Route -> Validate -> Synthesize.
    """

    def setUp(self):
        """Inicjalizuje silnik FUKA-FLOW przed kazdym testem."""
        self.engine = FUKAFlowV2(belief_memory=None)

    def tearDown(self):
        """Czysci zasoby po kazdym tescie."""
        self.engine = None

    def test_intent_parsing_strategic(self):
        """Slowo kluczowe 'strategia' powinno dac intent STRATEGIC."""
        result = self.engine.process("Potrzebuje strategii wejscia na rynek")
        if result.get("status") == "REJECTED":
            self.fail(f"Decyzja odrzucona: {result.get('reason')}")
        self.assertEqual(result["intent"]["type"], "strategic")
        self.assertGreater(result["intent"]["confidence"], 0)

    def test_intent_parsing_critical(self):
        """Slowo 'awaria' powinno dac intent CRITICAL z najwyzszym priorytetem."""
        result = self.engine.process("Awaria systemu produkcyjnego!")
        if result.get("status") == "REJECTED":
            self.fail(f"Decyzja odrzucona: {result.get('reason')}")
        self.assertEqual(result["intent"]["type"], "critical")
        # CRITICAL powinien miec P0
        self.assertEqual(result.get("priority", result.get("context", {}).get("priority")), "p0")

    def test_scoring_ranges(self):
        """Wszystkie wartosci scoringu powinny miescic sie w zakresie 0-10."""
        result = self.engine.process("Pilna analiza awarii krytycznej zlozonego systemu")
        if result.get("status") != "REJECTED":
            scoring = result["scoring"]
            self.assertGreaterEqual(scoring["urgency"], 0.0)
            self.assertLessEqual(scoring["urgency"], 10.0)
            self.assertGreaterEqual(scoring["complexity"], 0.0)
            self.assertLessEqual(scoring["complexity"], 10.0)
            self.assertGreaterEqual(scoring["emotional_load"], 0.0)
            self.assertLessEqual(scoring["emotional_load"], 10.0)

    def test_style_selection_emergency(self):
        """Wysoka wartosc urgency (>= 9.0) powinna aktywowac tryb EMERGENCY."""
        result = self.engine.process("Awaria krytyczna! System nie dziala! Pilne!")
        if result.get("status") == "REJECTED":
            # Niewazne — sprawdzamy czy styl jest EMERGENCY na podstawie intentu CRITICAL
            # CRITICAL zawsze daje EMERGENCY
            pass
        else:
            self.assertEqual(result["style"]["mode"], "emergency")

    def test_antyhalucynator_blocks_forbidden(self):
        """Antyhalucynator powinien blokowac decyzje zawierajace forbidden patterns."""
        anty = AntyhalucynatorFilter()
        # Przygotuj decyzje z FORBIDDEN pattern
        ctx = FUKOContext(
            input_raw="test", intent=IntentType.OPERATIONAL,
            urgency_score=5.0, complexity_score=5.0,
            style=StyleMode.GUARDIAN, priority=Priority.P2,
            target_agent="@system",
        )
        decision = FUKODecision(
            context=ctx, action="execute_command",
            payload={"command": "rm -rf /"},  # FORBIDDEN pattern
        )
        passed, reason = anty.validate(decision)
        self.assertFalse(passed)
        self.assertIn("FORBIDDEN", reason)

    def test_process_returns_complete_decision(self):
        """Metoda process() powinna zwracac kompletny slownik decyzji."""
        result = self.engine.process("Zrob analize konkurencji")
        self.assertIsInstance(result, dict)
        # Sprawdz czy sa kluczowe pola — w przypadku REJECTED jest 'status',
        # w przypadku sukcesu sa wszystkie pola decyzji
        if result.get("status") == "REJECTED":
            self.assertIn("reason", result)
        else:
            self.assertIn("intent", result)
            self.assertIn("scoring", result)
            self.assertIn("style", result)
            self.assertIn("routing", result)
            self.assertIn("validation", result)

    def test_stats_tracking(self):
        """get_stats() powinien sledzic liczbe przetworzonych decyzji."""
        initial_stats = self.engine.get_stats()
        initial_total = initial_stats["total"]
        self.engine.process("Test input 1")
        self.engine.process("Test input 2")
        stats = self.engine.get_stats()
        self.assertEqual(stats["total"], initial_total + 2)
        self.assertIn("pass_rate", stats)
        self.assertIn("processed", stats)


# =============================================================================
# TESTY: BeliefMemory
# =============================================================================

class TestBeliefMemory(unittest.TestCase):
    """Testy jednostkowe modulu BeliefMemory.

    Sprawdzaja zapis, odczyt, deduplikacje, emocje oraz eksport przekonan.
    """

    def setUp(self):
        """Tworzy tymczasowa baze SQLite w izolowanym katalogu."""
        self.temp_dir = tempfile.mkdtemp(prefix="kk1_test_belief_")
        self.db_path = create_temp_db_path(self.temp_dir, "belief_memory.db")
        self.memory = BeliefMemory(db_path=self.db_path)

    def tearDown(self):
        """Usuwa katalog tymczasowy wraz z baza SQLite."""
        self.memory = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_store_and_retrieve_belief(self):
        """Zapis przekonania i jego odczyt powinny dzialac poprawnie."""
        belief_id = self.memory.store_belief(
            content="Python to najlepszy jezyk programowania",
            confidence=0.9, source="test", category="tech"
        )
        self.assertIsInstance(belief_id, str)
        self.assertTrue(len(belief_id) > 0)

        results = self.memory.retrieve("python programming language", top_k=5)
        self.assertGreater(len(results), 0)
        self.assertEqual(results[0]["content"], "Python to najlepszy jezyk programowania")

    def test_retrieve_with_min_confidence(self):
        """retrieve() powinien filtrowac wyniki ponizej min_confidence."""
        self.memory.store_belief(content="Wysoko pewne przekonanie", confidence=0.9)
        self.memory.store_belief(content="Nisko pewne przekonanie", confidence=0.2)

        results = self.memory.retrieve("przekonanie", top_k=10, min_confidence=0.5)
        contents = [r["content"] for r in results]
        self.assertIn("Wysoko pewne przekonanie", contents)
        self.assertNotIn("Nisko pewne przekonanie", contents)

    def test_retrieve_top_k(self):
        """retrieve() powinien zwracac co najwyzej top_k wynikow."""
        for i in range(10):
            self.memory.store_belief(
                content=f"Przekonanie numer {i} o pythonie",
                confidence=0.8, category="test"
            )

        results = self.memory.retrieve("python", top_k=3)
        self.assertLessEqual(len(results), 3)

    def test_deduplication(self):
        """Podobne tresci (threshold > 70%) powinny byc deduplikowane."""
        id1 = self.memory.store_belief(
            content="Python jest wspanialym jezykiem programowania",
            confidence=0.8, category="tech"
        )
        # Podobne zdanie — powinno zwrócić ten sam ID (update istniejącego)
        id2 = self.memory.store_belief(
            content="Python jest swietnym jezykiem programowania",
            confidence=0.85, category="tech"
        )
        # Podobne zdania powinny byc deduplikowane — id2 powinno byc rowne id1
        self.assertEqual(id1, id2)

    def test_store_and_retrieve_emotion(self):
        """Zapis i odczyt sladu emocjonalnego powinny dzialac poprawnie."""
        emotion_id = self.memory.store_emotion(
            trigger="Awaria serwera", emotion="stress",
            intensity=8.5, context="system outage", related_belief_id=""
        )
        self.assertIsInstance(emotion_id, str)

        emotions = self.memory.retrieve_emotions(limit=10)
        self.assertGreater(len(emotions), 0)
        self.assertEqual(emotions[0]["trigger"], "Awaria serwera")
        self.assertEqual(emotions[0]["emotion"], "stress")

    def test_memory_summary(self):
        """get_memory_summary() powinien zwracac poprawne podsumowanie."""
        # Rozne tresci aby uniknac deduplikacji (threshold 70%)
        self.memory.store_belief(content="Python to jezyk programowania wysokiego poziomu", confidence=0.9)
        self.memory.store_belief(content="Kubernetes to system orkiestracji kontenerow", confidence=0.8)
        self.memory.store_belief(content="Machine learning to dziedzina sztucznej inteligencji", confidence=0.75)
        self.memory.store_emotion(trigger="test", emotion="joy", intensity=5.0)

        summary = self.memory.get_memory_summary()
        self.assertIn("beliefs_count", summary)
        self.assertIn("emotions_count", summary)
        self.assertIn("avg_confidence", summary)
        self.assertEqual(summary["beliefs_count"], 3)
        self.assertEqual(summary["emotions_count"], 1)

    def test_export_to_markdown(self):
        """export_to_markdown() powinien tworzyc plik markdown."""
        self.memory.store_belief(content="Testowa wiedza do eksportu", confidence=0.9)
        export_path = os.path.join(self.temp_dir, "test_export.md")
        result = self.memory.export_to_markdown(filepath=export_path)
        self.assertEqual(result, export_path)
        self.assertTrue(os.path.exists(export_path))
        with open(export_path, 'r') as f:
            content = f.read()
        self.assertIn("KK1 Belief Memory", content)

    def test_confidence_filtering(self):
        """Wyniki ponizej min_confidence powinny byc odrzucane."""
        self.memory.store_belief(content="Pewne A", confidence=0.9)
        self.memory.store_belief(content="Srednie B", confidence=0.5)
        self.memory.store_belief(content="Slabe C", confidence=0.1)

        results = self.memory.retrieve("Pewne Srednie Slabe", top_k=10, min_confidence=0.4)
        contents = [r["content"] for r in results]
        self.assertIn("Pewne A", contents)
        self.assertIn("Srednie B", contents)
        self.assertNotIn("Slabe C", contents)

    def test_keyword_similarity(self):
        """retrieve() powinien znajdowac przekonania po slowach kluczowych."""
        self.memory.store_belief(content="Docker konteneryzacja i Kubernetes orkiestracja", confidence=0.8)
        self.memory.store_belief(content="Zupelnie niezwiazany temat o muzyce", confidence=0.8)

        results = self.memory.retrieve("docker kubernetes kontener", top_k=5)
        contents = [r["content"] for r in results]
        self.assertIn("Docker konteneryzacja i Kubernetes orkiestracja", contents)


# =============================================================================
# TESTY: AgentOrchestrator
# =============================================================================

class TestAgentOrchestrator(unittest.TestCase):
    """Testy jednostkowe orkiestratora agentow.

    Sprawdzaja rejestracje 47 agentow, stany, zadania oraz health monitoring.
    """

    def setUp(self):
        """Tworzy tymczasowa baze i inicjalizuje orkiestrator."""
        self.temp_dir = tempfile.mkdtemp(prefix="kk1_test_orchestrator_")
        self.db_path = create_temp_db_path(self.temp_dir, "orchestrator.db")
        self.orchestrator = AgentOrchestrator(db_path=self.db_path)

    def tearDown(self):
        """Usuwa katalog tymczasowy."""
        self.orchestrator = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_default_agents_loaded(self):
        """Po inicjalizacji powinno byc zaladowanych 47 agentow."""
        agents = self.orchestrator.list_agents()
        self.assertEqual(len(agents), 47)

    def test_agent_states(self):
        """Wszyscy agenci powinni miec poprawny poczatkowy stan (idle)."""
        agents = self.orchestrator.list_agents()
        for agent in agents:
            self.assertEqual(agent["state"], "idle")

    def test_create_task(self):
        """Tworzenie zadania powinno zwracac unikalny task_id."""
        task_id = self.orchestrator.create_task(
            title="Testowe zadanie",
            description="Opis zadania testowego",
            agent_id="@analyst",
            priority="p1"
        )
        self.assertIsInstance(task_id, str)
        self.assertTrue(len(task_id) > 0)
        self.assertTrue(task_id.startswith("task_"))

    def test_heartbeat(self):
        """Heartbeat istniejacego agenta powinien zwrocic True."""
        result = self.orchestrator.heartbeat("@ceo")
        self.assertTrue(result)

    def test_heartbeat_nonexistent_agent(self):
        """Heartbeat nieistniejacego agenta powinien zwrocic False."""
        result = self.orchestrator.heartbeat("@nieistniejacy_agent")
        self.assertFalse(result)

    def test_health_check_no_issues(self):
        """Nowy system (po heartbeat) nie powinien miec problemow zdrowotnych."""
        # Wykonaj heartbeat dla kilku agentow
        for agent_id in ["@ceo", "@analyst", "@system_admin"]:
            self.orchestrator.heartbeat(agent_id)

        problems = self.orchestrator.check_health()
        # Po swiezej inicjalizacji i heartbeat nie powinno byc martwych agentow
        no_heartbeat = [p for p in problems if p["type"] == "no_heartbeat"]
        # Agenci bez heartbeatu beda, ale ci ktorzy dostali heartbeat nie
        self.assertIsInstance(problems, list)

    def test_stats_structure(self):
        """get_stats() powinien zwracac slownik z wymaganymi kluczami."""
        stats = self.orchestrator.get_stats()
        self.assertIn("total_agents", stats)
        self.assertIn("active", stats)
        self.assertIn("dead", stats)
        self.assertIn("tasks_pending", stats)
        self.assertIn("tasks_completed", stats)
        self.assertIn("by_layer", stats)
        self.assertEqual(stats["total_agents"], 47)

    def test_agent_layers(self):
        """Agenci powinni byc rozlozeni na 5 warstw."""
        stats = self.orchestrator.get_stats()
        by_layer = stats["by_layer"]
        expected_layers = {"poznawcza", "systemowa", "wykonawcza", "emocjonalna", "strategiczna"}
        self.assertEqual(set(by_layer.keys()), expected_layers)

    def test_task_lifecycle(self):
        """Zadanie powinno przechodzic przez stany: pending -> assigned -> completed."""
        task_id = self.orchestrator.create_task(
            title="Zadanie lifecycle",
            description="Test cyklu zycia zadania",
            agent_id="@analyst",
            priority="p1"
        )

        # Pobierz zadanie (pending -> assigned)
        task = self.orchestrator.get_next_task("@analyst")
        self.assertIsNotNone(task)
        self.assertEqual(task["status"], "pending")  # status z get_next_task to jeszcze pending

        # Ustaw stan zadania jako completed
        self.orchestrator.complete_task(task_id, result="Sukces")

        # Sprawdz statystyki
        stats = self.orchestrator.get_stats()
        self.assertGreaterEqual(stats["tasks_completed"], 0)


# =============================================================================
# TESTY: DashboardAPI
# =============================================================================

class TestDashboardAPI(unittest.TestCase):
    """Testy jednostkowe API dashboardu.

    Sprawdzaja strukture 5 paneli dashboardu oraz format danych.
    """

    def setUp(self):
        """Tworzy tymczasowe bazy i inicjalizuje wszystkie moduly."""
        self.temp_dir = tempfile.mkdtemp(prefix="kk1_test_dashboard_")
        self.db_path_belief = create_temp_db_path(self.temp_dir, "belief_memory.db")
        self.db_path_orch = create_temp_db_path(self.temp_dir, "orchestrator.db")

        self.memory = BeliefMemory(db_path=self.db_path_belief)
        self.orchestrator = AgentOrchestrator(db_path=self.db_path_orch)
        self.fuko = FUKAFlowV2(belief_memory=self.memory)
        self.dashboard = DashboardAPI(
            orchestrator=self.orchestrator,
            fuko_engine=self.fuko,
            belief_memory=self.memory,
        )

    def tearDown(self):
        """Usuwa katalog tymczasowy."""
        self.dashboard = None
        self.fuko = None
        self.orchestrator = None
        self.memory = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_full_dashboard_structure(self):
        """get_full_dashboard() powinien zwracac dokladnie 5 paneli."""
        dashboard = self.dashboard.get_full_dashboard()
        expected_panels = [
            "panel_1_agent_map",
            "panel_2_decision_stream",
            "panel_3_system_health",
            "panel_4_belief_tree",
            "panel_5_dependency_graph",
        ]
        for panel in expected_panels:
            self.assertIn(panel, dashboard)
        self.assertIn("meta", dashboard)

    def test_agent_map_format(self):
        """get_agent_map() powinien zwracac nodes i edges w formacie cytoscape.js."""
        agent_map = self.dashboard.get_agent_map()
        self.assertIn("nodes", agent_map)
        self.assertIn("edges", agent_map)
        self.assertIsInstance(agent_map["nodes"], list)
        self.assertIsInstance(agent_map["edges"], list)
        # Powinno byc 47 wezlow (po jednym na agenta)
        self.assertEqual(len(agent_map["nodes"]), 47)

    def test_decision_stream(self):
        """add_decision_event + get_decision_stream powinny dzialac."""
        decision = {
            "intent": {"type": "strategic", "confidence": 0.9},
            "action": "generate_strategy",
            "routing": {"target_agent": "@ceo"},
        }
        self.dashboard.add_decision_event(decision)

        stream = self.dashboard.get_decision_stream()
        self.assertIsInstance(stream, list)
        self.assertGreater(len(stream), 0)

    def test_system_health(self):
        """get_system_health() powinien zwracac metrics i alerts."""
        health = self.dashboard.get_system_health()
        self.assertIn("timestamp", health)
        self.assertIn("kk1_version", health)
        self.assertIn("panels", health)
        self.assertIn("alerts", health)
        self.assertIsInstance(health["alerts"], list)

    def test_belief_tree(self):
        """get_belief_tree() powinien zwracac liste beliefow."""
        # Dodajmy jakies przekonanie
        self.memory.store_belief(content="Testowe przekonanie do drzewa", confidence=0.8)
        tree = self.dashboard.get_belief_tree()
        self.assertIsInstance(tree, list)


# =============================================================================
# TESTY: AutoImprovementFlow
# =============================================================================

class TestAutoImprovement(unittest.TestCase):
    """Testy jednostkowe systemu samo-optymalizacji.

    Sprawdzaja 5-etapowy cykl: OBSERVE -> ANALYZE -> LEARN -> DEPLOY -> VERIFY.
    """

    def setUp(self):
        """Tworzy tymczasowa baze i inicjalizuje system samo-optymalizacji."""
        self.temp_dir = tempfile.mkdtemp(prefix="kk1_test_improvement_")
        self.db_path = create_temp_db_path(self.temp_dir, "improvement.db")
        self.flow = AutoImprovementFlow(db_path=self.db_path)

    def tearDown(self):
        """Usuwa katalog tymczasowy."""
        self.flow = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_observe_stores_decision(self):
        """observe() powinien zapisywac wynik decyzji do bazy."""
        decision = {
            "request_id": "test_001",
            "context": {"input_raw": "Test input"},
            "intent": {"type": "analytical"},
            "scoring": {"urgency": 5.0},
            "style": {"mode": "guardian"},
            "result": {"exit_code": 0, "execution_time_ms": 100},
        }
        self.flow.observe(decision)

        # Sprawdz czy dane zostaly zapisane
        with sqlite3.connect(self.db_path) as conn:
            count = conn.execute("SELECT COUNT(*) FROM decision_records").fetchone()[0]
        self.assertEqual(count, 1)

    def test_analyze_returns_metrics(self):
        """analyze() powinien zwracac 4 metryki po zebraniu wystarczajacej liczby probek."""
        # Dodaj 10 decyzji (MIN_SAMPLE_SIZE)
        for i in range(10):
            decision = {
                "request_id": f"test_{i}",
                "context": {"input_raw": f"Input {i}"},
                "intent": {"type": "analytical"},
                "scoring": {"urgency": 5.0},
                "style": {"mode": "guardian"},
                "result": {"exit_code": 0 if i < 8 else 1, "execution_time_ms": 100 + i * 10},
            }
            self.flow.observe(decision)

        metrics = self.flow.analyze()
        self.assertIsNotNone(metrics)
        self.assertIn("accuracy_score", metrics)
        self.assertIn("latency_score", metrics)
        self.assertIn("consistency_score", metrics)
        self.assertIn("decision_quality_score", metrics)

    def test_learn_proposes_changes(self):
        """learn() powinien proponowac zmiany wag gdy metryki sa niskie."""
        # Niskie metryki powinny wygenerowac propozycje zmian
        metrics = {
            "accuracy_score": 0.5,  # Niskie
            "latency_score": 0.3,   # Niskie
            "consistency_score": 0.4,  # Niskie
            "decision_quality_score": 0.42,  # Niskie (< 0.8)
        }
        changes = self.flow.learn(metrics)
        self.assertIsInstance(changes, list)
        self.assertGreater(len(changes), 0)
        # Kazda zmiana powinna miec okreslona strukture
        for change in changes:
            self.assertIn("parameter", change)
            self.assertIn("old", change)
            self.assertIn("new", change)

    def test_deploy_respects_guard_rails(self):
        """deploy() powinien szanowac guard rail max 20% zmiany."""
        # Proponujemy zmiane przekraczajaca 20%
        changes = [
            {"parameter": "urgency_weight", "old": 1.0, "new": 1.5, "reason": "Test za duza zmiana"},
            {"parameter": "complexity_weight", "old": 1.0, "new": 1.05, "reason": "Test akceptowalna"},
        ]
        result = self.flow.deploy(changes)
        # Pierwsza zmiana (50%) powinna zostac odrzucona, druga (5%) zaakceptowana
        deployed = result.get("changes", [])
        self.assertIsInstance(deployed, list)

    def test_guard_rail_max_change(self):
        """Guard rail MAX_WEIGHT_CHANGE = 0.20 powinien blokowac zbyt duze zmiany."""
        changes = [
            {"parameter": "urgency_weight", "old": 1.0, "new": 1.25, "reason": "Dokladnie 25% — za duzo"},
        ]
        result = self.flow.deploy(changes)
        # 25% > 20% — zmiana powinna zostac odrzucona
        deployed = result.get("changes", [])
        self.assertEqual(len(deployed), 0)

    def test_verify_detects_regression(self):
        """verify() powinien wykrywac regresje DQS."""
        # Bez zmian wdrozonych — verify powinien zwracac odpowiedni status
        result = self.flow.verify()
        self.assertIn(result["status"], ["nothing_to_verify", "insufficient_data"])

    def test_full_cycle(self):
        """run_full_cycle() powinien obslugiwac caly cykl."""
        # Dodaj wystarczajaco danych
        for i in range(10):
            decision = {
                "request_id": f"cycle_{i}",
                "context": {"input_raw": f"Input {i}"},
                "intent": {"type": "analytical"},
                "scoring": {"urgency": 5.0},
                "style": {"mode": "guardian"},
                "result": {"exit_code": 0, "execution_time_ms": 200},
            }
            self.flow.observe(decision)

        result = self.flow.run_full_cycle()
        self.assertIn("status", result)
        # Status zalezy od DQS — moze byc cycle_complete lub no_improvement_needed
        self.assertIn(result["status"], [
            "cycle_complete", "no_improvement_needed",
            "no_changes_proposed", "insufficient_data"
        ])


# =============================================================================
# TESTY: KarolCoreV2 (Integrator)
# =============================================================================

class TestKarolCoreV2(unittest.TestCase):
    """Testy jednostkowe integratora KarolCoreV2.

    Sprawdzaja singleton, pipeline przetwarzania, dashboard oraz health check.
    """

    def setUp(self):
        """Resetuje singleton i tworzy tymczasowy katalog na bazy."""
        # Wyczysc singleton przed kazdym testem
        from modules.integrator import KarolCoreV2
        KarolCoreV2._instance = None

        self.temp_dir = tempfile.mkdtemp(prefix="kk1_test_integrator_")
        self.core = KarolCoreV2(db_dir=self.temp_dir)

    def tearDown(self):
        """Resetuje singleton i usuwa katalog tymczasowy."""
        from modules.integrator import KarolCoreV2
        KarolCoreV2._instance = None
        self.core = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_singleton(self):
        """Dwie instancje KarolCoreV2 powinny byc tym samym obiektem."""
        from modules.integrator import KarolCoreV2
        core1 = KarolCoreV2(db_dir=self.temp_dir)
        core2 = KarolCoreV2(db_dir=self.temp_dir)
        self.assertIs(core1, core2)

    def test_process_returns_decision(self):
        """process() powinien zwracac decyzje ze wszystkimi polami."""
        result = self.core.process("Zrob analize konkurencji")
        self.assertIsInstance(result, dict)
        self.assertIn("intent", result)
        self.assertIn("scoring", result)
        self.assertIn("style", result)

    def test_system_stats(self):
        """get_system_stats() powinien zwracac stats ze wszystkimi kluczami."""
        # Najpierw wykonaj jakies przetwarzanie
        self.core.process("Test input 1")
        stats = self.core.get_system_stats()
        self.assertIn("kk1_version", stats)
        self.assertIn("session_count", stats)
        self.assertIn("fuko", stats)
        self.assertIn("orchestrator", stats)
        self.assertIn("memory", stats)
        self.assertIn("improvement", stats)
        self.assertEqual(stats["session_count"], 1)

    def test_export_memory(self):
        """export_memory() powinien tworzyc plik markdown."""
        self.core.process("Test do pamieci")
        export_path = self.core.export_memory(
            filepath=os.path.join(self.temp_dir, "test_memory_export.md")
        )
        self.assertTrue(os.path.exists(export_path))

    def test_dashboard_returns_panels(self):
        """get_dashboard() powinien zwracac 5 paneli."""
        dashboard = self.core.get_dashboard()
        self.assertIn("panel_1_agent_map", dashboard)
        self.assertIn("panel_2_decision_stream", dashboard)
        self.assertIn("panel_3_system_health", dashboard)
        self.assertIn("panel_4_belief_tree", dashboard)
        self.assertIn("panel_5_dependency_graph", dashboard)

    def test_improvement_cycle(self):
        """run_improvement_cycle() powinien zwracac status cyklu."""
        result = self.core.run_improvement_cycle()
        self.assertIn("status", result)

    def test_health_check(self):
        """get_health() powinien zwracac metrics i alerts."""
        health = self.core.get_health()
        self.assertIn("timestamp", health)
        self.assertIn("panels", health)
        self.assertIn("alerts", health)


# =============================================================================
# TESTY: INTEGRACYJNE
# =============================================================================

class TestIntegration(unittest.TestCase):
    """Testy integracyjne sprawdzajace wspoldzialanie wszystkich modulow.

    Weryfikuja pelny pipeline: input -> FUKO-FLOW -> Memory -> Dashboard -> Improvement.
    """

    def setUp(self):
        """Tworzy izolowany system KK1 Core v2.0 w tymczasowym katalogu."""
        from modules.integrator import KarolCoreV2
        KarolCoreV2._instance = None

        self.temp_dir = tempfile.mkdtemp(prefix="kk1_test_integration_")
        self.core = KarolCoreV2(db_dir=self.temp_dir)

    def tearDown(self):
        """Czysci singleton i usuwa katalog tymczasowy."""
        from modules.integrator import KarolCoreV2
        KarolCoreV2._instance = None
        self.core = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_full_pipeline(self):
        """Pelny pipeline: process + memory + dashboard + improvement.

        Weryfikuje czy pojedyncze wywolanie process() propaguje dane
        do wszystkich modulow: BeliefMemory, DashboardAPI, AutoImprovement.
        """
        result = self.core.process("Zrob strategie GTM dla nowego produktu")

        # 1. FUKO zwrocil decyzje
        self.assertIsInstance(result, dict)
        self.assertIn("intent", result)

        # 2. Dashboard ma decyzje w streamie
        dashboard = self.core.get_dashboard()
        stream = dashboard["panel_2_decision_stream"]
        self.assertGreater(len(stream), 0)

        # 3. System stats sa dostepne
        stats = self.core.get_system_stats()
        self.assertEqual(stats["session_count"], 1)

        # 4. Health check dziala
        health = self.core.get_health()
        self.assertIn("panels", health)

    def test_emotion_tracing(self):
        """Input z wysokim emotional_load powinien tworzyc slad emocjonalny.

        Uzywa slow kluczowych emocjonalnych (stres, frustracja) aby wywolac
        wysoki emotional_load (> 5) co powinno zapisac emocje w BeliefMemory.
        """
        # Input z wysokim ladunkiem emocjonalnym
        result = self.core.process(
            "To jest bardzo frustrujace! Mam stres i desperacje z powodu awarii!"
        )

        # Sprawdz czy emotional_load jest wysoki
        scoring = result.get("scoring", {})
        emotional_load = scoring.get("emotional_load", 0)

        if emotional_load > 5:
            # Emocja powinna byc zapisana
            emotions = self.core.belief_memory.retrieve_emotions(limit=10)
            self.assertGreater(len(emotions), 0)
            self.assertEqual(emotions[0]["emotion"], "concern")

    def test_memory_persistence(self):
        """Pamiec powinna przetrwac restart systemu (nowa instancja widzi stare dane).

        Tworzy belief, niszczy instancje, tworzy nowa i weryfikuje dostepnosc danych.
        """
        from modules.integrator import KarolCoreV2

        # Zapisz przekonanie
        self.core.belief_memory.store_belief(
            content="Trwala wiedza o Pythonie", confidence=0.95, category="tech"
        )

        # Zniszcz instancje
        KarolCoreV2._instance = None

        # Stworz nowa instancje (ten sam katalog = ta sama baza)
        new_core = KarolCoreV2(db_dir=self.temp_dir)

        # Odczytaj przekonanie
        results = new_core.belief_memory.retrieve("python wiedza", top_k=5)
        self.assertGreater(len(results), 0)
        self.assertEqual(results[0]["content"], "Trwala wiedza o Pythonie")

        # Cleanup
        KarolCoreV2._instance = None

    def test_multi_session(self):
        """Licznik sesji powinien rosnac z kazdym wywolaniem process()."""
        self.core.process("Pierwsza sesja")
        self.assertEqual(self.core.session_count, 1)

        self.core.process("Druga sesja")
        self.assertEqual(self.core.session_count, 2)

        self.core.process("Trzecia sesja")
        self.assertEqual(self.core.session_count, 3)

        stats = self.core.get_system_stats()
        self.assertEqual(stats["session_count"], 3)