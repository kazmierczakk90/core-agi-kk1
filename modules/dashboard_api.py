#!/usr/bin/env python3
"""
KK1 — Dashboard API (Tauri-ready backend)
5 paneli: Agent Map, Decision Stream, System Health, Belief Explorer, Dependency Editor.
Flask-based REST API + WebSocket-ready events.
"""

import json, time, os
from typing import Dict, Any, List
from datetime import datetime


class DashboardAPI:
    """
    Backend API dla dashboardu Tauri.
    Zwraca dane w formacie JSON gotowe do konsumpcji przez frontend.
    """

    def __init__(self, orchestrator=None, fuko_engine=None, belief_memory=None):
        self.orchestrator = orchestrator
        self.fuko = fuko_engine
        self.memory = belief_memory
        self.event_log: List[Dict] = []
        self.max_events = 500

    def _add_event(self, event_type: str, data: Dict):
        self.event_log.append({"type": event_type, "data": data, "timestamp": time.time()})
        if len(self.event_log) > self.max_events:
            self.event_log = self.event_log[-self.max_events:]

    # === PANEL 1: AGENT MAP ===
    def get_agent_map(self) -> Dict[str, Any]:
        """Zwraca mape 47 agentow w 5 warstwach (dla cytoscape.js)."""
        if not self.orchestrator:
            return {"nodes": [], "edges": []}

        agents = self.orchestrator.list_agents()
        nodes = []
        edges = []

        layer_colors = {
            "poznawcza": "#8B5CF6", "systemowa": "#3B82F6",
            "wykonawcza": "#10B981", "emocjonalna": "#EC4899", "strategiczna": "#F59E0B",
        }

        for a in agents:
            nodes.append({
                "data": {
                    "id": a["id"],
                    "label": a["name"],
                    "layer": a["layer"],
                    "state": a["state"],
                    "auth": a["auth_level"],
                    "tasks": a.get("tasks_completed", 0),
                },
                "style": {
                    "background-color": layer_colors.get(a["layer"], "#666"),
                    "border-color": "#EF4444" if a["state"] == "error" else "#22C55E" if a["state"] == "idle" else "#F59E0B",
                }
            })

        # Edges zaleznosci
        for a in agents:
            deps = json.loads(a.get("depends_on", "[]") or "[]")
            for dep in deps:
                edges.append({"data": {"source": dep, "target": a["id"]}})

        return {"nodes": nodes, "edges": edges}

    # === PANEL 2: DECISION STREAM ===
    def get_decision_stream(self, limit: int = 50) -> List[Dict]:
        """Feed decyzji FUKO-FLOW w czasie rzeczywistym."""
        return [{"timestamp": e["timestamp"], **e["data"]} for e in self.event_log[-limit:] if e["type"] == "decision"]

    def add_decision_event(self, decision: Dict):
        self._add_event("decision", decision)

    # === PANEL 3: SYSTEM HEALTH ===
    def get_system_health(self) -> Dict[str, Any]:
        """Metryki systemowe + alerty."""
        health = {
            "timestamp": datetime.now().isoformat(),
            "kk1_version": "2.0",
            "panels": {},
            "alerts": [],
        }

        if self.orchestrator:
            stats = self.orchestrator.get_stats()
            health["panels"]["agents"] = stats
            problems = self.orchestrator.check_health()
            health["alerts"] = [{"type": p["type"], "agent": p["agent"]["id"]} for p in problems]

        if self.fuko:
            health["panels"]["fuko"] = self.fuko.get_stats()

        if self.memory:
            health["panels"]["memory"] = self.memory.get_memory_summary()

        return health

    # === PANEL 4: BELIEF EXPLORER ===
    def get_belief_tree(self, query: str = "*", limit: int = 20) -> List[Dict]:
        """Drzewo przekonan z emocjami (dla explorera)."""
        if not self.memory:
            return []
        beliefs = self.memory.retrieve(query, top_k=limit, min_confidence=0.2)
        for b in beliefs:
            b["emotions"] = self.memory.retrieve_emotions(belief_id=b.get("id", ""), limit=3)
        return beliefs

    # === PANEL 5: DEPENDENCY EDITOR ===
    def get_dependency_graph(self) -> Dict[str, Any]:
        """Graf zaleznosci operacji KK1 (dla drag-drop editor)."""
        if not self.orchestrator:
            return {"nodes": [], "edges": []}

        ops = [
            {"id": "op_ingest", "label": "Ingest", "layer": "W0", "status": "active"},
            {"id": "op_normalize", "label": "Normalize", "layer": "W0", "status": "active"},
            {"id": "op_identity", "label": "Identity Map", "layer": "W1", "status": "active"},
            {"id": "op_system", "label": "System Graph", "layer": "W2", "status": "active"},
            {"id": "op_opportunity", "label": "Opportunity Matrix", "layer": "W3", "status": "active"},
            {"id": "op_decision", "label": "Strategic Engine", "layer": "W4", "status": "active"},
            {"id": "op_memory", "label": "Evolving Memory", "layer": "W5", "status": "active"},
            {"id": "op_meta", "label": "Meta-Evolution", "layer": "W6", "status": "active"},
        ]

        nodes = [{"data": {"id": o["id"], "label": o["label"], "layer": o["layer"]},
                  "style": {"background-color": {"W0": "#3B82F6", "W1": "#8B5CF6", "W2": "#10B981",
                                                  "W3": "#F59E0B", "W4": "#EF4444", "W5": "#06B6D4", "W6": "#EC4899"}.get(o["layer"], "#666")}} for o in ops]

        edges = [
            {"data": {"source": "op_ingest", "target": "op_normalize"}},
            {"data": {"source": "op_normalize", "target": "op_identity"}},
            {"data": {"source": "op_identity", "target": "op_system"}},
            {"data": {"source": "op_system", "target": "op_opportunity"}},
            {"data": {"source": "op_opportunity", "target": "op_decision"}},
            {"data": {"source": "op_decision", "target": "op_memory"}},
            {"data": {"source": "op_memory", "target": "op_meta"}},
            {"data": {"source": "op_meta", "target": "op_ingest", "label": "feedback"}},
        ]

        return {"nodes": nodes, "edges": edges}

    def get_full_dashboard(self) -> Dict[str, Any]:
        """Zwraca pelne dane dla wszystkich 5 paneli naraz."""
        return {
            "panel_1_agent_map": self.get_agent_map(),
            "panel_2_decision_stream": self.get_decision_stream(20),
            "panel_3_system_health": self.get_system_health(),
            "panel_4_belief_tree": self.get_belief_tree(),
            "panel_5_dependency_graph": self.get_dependency_graph(),
            "meta": {"generated_at": datetime.now().isoformat(), "version": "2.0"},
        }
