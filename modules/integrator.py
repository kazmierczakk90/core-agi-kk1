#!/usr/bin/env python3
"""
KK1 Core v2.0 — Integrator
Laczy wszystkie moduly: FUKO-FLOW v2, Belief Memory, Agent Orchestrator,
Dashboard API, Auto-Improvement w jeden spojny system.
"""

import os, sys
from typing import Dict, Any, Optional

# Lazy imports — moduly laduja sie gdy potrzebne
from .fuko_flow_v2 import FUKAFlowV2
from .belief_memory import BeliefMemory
from .agent_orchestrator import AgentOrchestrator
from .dashboard_api import DashboardAPI
from .auto_improvement import AutoImprovementFlow


class KarolCoreV2:
    """
    Glowna klasa integrujaca KK1 Core v2.0.
    Singleton — jedna instancja per proces.
    
    Usage:
        core = KarolCoreV2()
        result = core.process("Zrob analize konkurencji")
        dashboard = core.get_dashboard()
    """

    _instance = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, db_dir: str = None):
        if self._initialized:
            return

        if db_dir is None:
            db_dir = os.path.join(os.path.expanduser("~"), ".kk1-core-v2")
        os.makedirs(db_dir, exist_ok=True)
        self.db_dir = db_dir

        # Inicjalizacja modulow
        self.belief_memory = BeliefMemory(db_path=os.path.join(db_dir, "belief_memory.db"))
        self.fuko = FUKAFlowV2(belief_memory=self.belief_memory)
        self.orchestrator = AgentOrchestrator(db_path=os.path.join(db_dir, "orchestrator.db"))
        self.improvement = AutoImprovementFlow(db_path=os.path.join(db_dir, "improvement.db"))
        self.dashboard = DashboardAPI(
            orchestrator=self.orchestrator,
            fuko_engine=self.fuko,
            belief_memory=self.belief_memory,
        )

        self._initialized = True
        self.session_count = 0

    def process(self, user_input: str) -> Dict[str, Any]:
        """
        Glowna metoda — przetwarza input uzytkownika przez caly system.
        Pipeline: FUKO-FLOW -> Agent Routing -> Execution -> Memory -> Improvement
        """
        self.session_count += 1

        # 1. FUKO-FLOW v2.0: Decyzja
        decision = self.fuko.process(user_input)

        # 2. Zapisz do pamieci (belief z decyzji)
        if "reasoning" in decision:
            self.belief_memory.store_belief(
                content=f"Decision: {decision.get('action', 'unknown')} for input '{user_input[:50]}' -> {decision.get('reasoning', '')}",
                confidence=decision.get("intent", {}).get("confidence", 0.5),
                source="fuko_v2",
                category=decision.get("intent", {}).get("type", "general"),
            )

        # 3. Dashboard event
        self.dashboard.add_decision_event(decision)

        # 4. Auto-improvement observe
        self.improvement.observe(decision)

        # 5. Emotion trace (jesli emotional load > 5)
        scoring = decision.get("scoring", {})
        if scoring.get("emotional_load", 0) > 5:
            self.belief_memory.store_emotion(
                trigger=user_input[:50],
                emotion="concern",
                intensity=scoring["emotional_load"],
                context=f"Intent: {decision.get('intent', {}).get('type', 'unknown')}",
            )

        return decision

    def get_dashboard(self) -> Dict[str, Any]:
        """Zwraca pelny dashboard (5 paneli)."""
        return self.dashboard.get_full_dashboard()

    def get_agent_map(self) -> Dict[str, Any]:
        return self.dashboard.get_agent_map()

    def get_health(self) -> Dict[str, Any]:
        return self.dashboard.get_system_health()

    def run_improvement_cycle(self) -> Dict[str, Any]:
        """Uruchamia cykl auto-optymalizacji."""
        return self.improvement.run_full_cycle()

    def get_system_stats(self) -> Dict[str, Any]:
        """Podsumowanie calego systemu."""
        return {
            "kk1_version": "2.0",
            "session_count": self.session_count,
            "fuko": self.fuko.get_stats(),
            "orchestrator": self.orchestrator.get_stats(),
            "memory": self.belief_memory.get_memory_summary(),
            "improvement": self.improvement.get_stats(),
        }

    def export_memory(self, filepath: str = None) -> str:
        """Eksportuje pamiec do .md (dla KIMI long context)."""
        if filepath is None:
            filepath = os.path.join(self.db_dir, "kk1_memory_export.md")
        return self.belief_memory.export_to_markdown(filepath)
