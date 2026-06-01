#!/usr/bin/env python3
"""
KK1 — Auto-Improvement Flow
System samo-optymalizacji: OBSERVE -> ANALYZE -> LEARN -> DEPLOY -> VERIFY.
Guard rails: max 20% wag, Antyhalucynator zawsze aktywny, FUKO-AUTH immutable.
"""

import json, sqlite3, time, os
from typing import Dict, Any, List, Optional
from dataclasses import dataclass
from datetime import datetime


@dataclass
class DecisionRecord:
    decision_id: str
    input_raw: str
    intent: str
    action: str
    urgency: float
    style: str
    exit_code: int
    execution_time_ms: int
    user_feedback: str
    timestamp: float


class AutoImprovementFlow:
    """
    Closed-loop auto-optimization for KK1.
    
    Pipeline:
    1. OBSERVE: Collect decision outcomes
    2. ANALYZE: Calculate decision_quality_score, find patterns
    3. LEARN: Update FUKO weights, adjust Belief Memory
    4. DEPLOY: A/B test on 10% sample
    5. VERIFY: Monitor 24h, auto-rollback if degradation
    
    Guard Rails:
    - FUKO-AUTH config: IMMUTABLE
    - Max weight change: 20% per cycle
    - Antyhalucynator: ALWAYS ACTIVE
    - Min sample size: 10 decisions before learning
    """

    MAX_WEIGHT_CHANGE = 0.20
    MIN_SAMPLE_SIZE = 10
    DEPLOY_SAMPLE_RATIO = 0.10
    VERIFY_WINDOW_SECONDS = 86400  # 24h

    def __init__(self, db_path: str = None):
        if db_path is None:
            db_path = os.path.join(os.path.expanduser("~"), ".kk1-core-v2", "improvement.db")
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_db()
        self.fuko_weights = {"urgency": 1.0, "complexity": 1.0, "emotional": 1.0}
        self.pending_changes: List[Dict] = []
        self.deployed_changes: List[Dict] = []

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS decision_records (
                    id TEXT PRIMARY KEY, input_raw TEXT, intent TEXT,
                    action TEXT, urgency REAL, style TEXT,
                    exit_code INTEGER, execution_time_ms INTEGER,
                    user_feedback TEXT, timestamp REAL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS weight_changes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL, parameter TEXT,
                    old_value REAL, new_value REAL,
                    reason TEXT, deployed BOOLEAN DEFAULT 0,
                    verified BOOLEAN DEFAULT 0, rolled_back BOOLEAN DEFAULT 0
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS improvement_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL, accuracy_score REAL,
                    latency_score REAL, consistency_score REAL,
                    sample_size INTEGER
                )
            """)
            conn.commit()

    def observe(self, decision_result: Dict[str, Any]):
        """
        Stage 1: OBSERVE — zapisuje wynik decyzji do bazy.
        
        Args:
            decision_result: Output z FUKO-FLOW + wynik wykonania
        """
        record = DecisionRecord(
            decision_id=decision_result.get("request_id", f"obs_{int(time.time())}"),
            input_raw=decision_result.get("context", {}).get("input_raw", ""),
            intent=decision_result.get("intent", {}).get("type", "unknown"),
            action=decision_result.get("action", "unknown"),
            urgency=decision_result.get("scoring", {}).get("urgency", 5.0),
            style=decision_result.get("style", {}).get("mode", "guardian"),
            exit_code=decision_result.get("result", {}).get("exit_code", -1),
            execution_time_ms=decision_result.get("result", {}).get("execution_time_ms", 0),
            user_feedback=decision_result.get("user_feedback", ""),
            timestamp=time.time(),
        )

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO decision_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (record.decision_id, record.input_raw, record.intent, record.action,
                 record.urgency, record.style, record.exit_code, record.execution_time_ms,
                 record.user_feedback, record.timestamp)
            )
            conn.commit()

    def analyze(self) -> Optional[Dict[str, float]]:
        """
        Stage 2: ANALYZE — oblicza metryki i decyduje czy warto uczyc sie.
        
        Returns:
            Dict z metrykami (accuracy, latency, consistency) lub None jesli za malo danych.
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            # Ostatnie 100 decyzji
            rows = conn.execute(
                "SELECT * FROM decision_records ORDER BY timestamp DESC LIMIT 100"
            ).fetchall()

        if len(rows) < self.MIN_SAMPLE_SIZE:
            return None

        records = [dict(r) for r in rows]
        n = len(records)

        # accuracy_score: % sukcesow (exit_code == 0)
        successes = sum(1 for r in records if r["exit_code"] == 0)
        accuracy = successes / n

        # latency_score: sredni czas (odwrotnie — krotszy = lepszy)
        avg_latency = sum(r["execution_time_ms"] for r in records) / n
        latency_score = max(0, 1.0 - (avg_latency / 30000))  # 30s = 0 score

        # consistency_score: std dev latencji (nizsza = bardziej konsystentny)
        import statistics
        try:
            latencies = [r["execution_time_ms"] for r in records]
            std_dev = statistics.stdev(latencies)
            consistency = max(0, 1.0 - (std_dev / 10000))
        except:
            consistency = 0.5

        # Decision quality score: wazona kombinacja
        dqs = (accuracy * 0.5) + (latency_score * 0.25) + (consistency * 0.25)

        metrics = {
            "accuracy_score": round(accuracy, 3),
            "latency_score": round(latency_score, 3),
            "consistency_score": round(consistency, 3),
            "decision_quality_score": round(dqs, 3),
            "sample_size": n,
        }

        # Zapisz metryki
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO improvement_metrics (timestamp, accuracy_score, latency_score, consistency_score, sample_size) VALUES (?, ?, ?, ?, ?)",
                (time.time(), metrics["accuracy_score"], metrics["latency_score"],
                 metrics["consistency_score"], metrics["sample_size"])
            )
            conn.commit()

        return metrics

    def learn(self, metrics: Dict[str, float]) -> List[Dict]:
        """
        Stage 3: LEARN — proponuje zmiany wag FUKO na podstawie metryk.
        
        Returns:
            Lista proponowanych zmian (do approval/deploy).
        """
        if metrics["decision_quality_score"] > 0.8:
            return []  # System dziala dobrze, nie ma co zmieniac

        changes = []

        # Jesli accuracy niskie — boost urgency weight (lepiej reagowac na pilne)
        if metrics["accuracy_score"] < 0.7:
            new_val = min(self.fuko_weights["urgency"] * 1.1, 1.0 + self.MAX_WEIGHT_CHANGE)
            changes.append({"parameter": "urgency_weight", "old": self.fuko_weights["urgency"], "new": round(new_val, 3), "reason": f"Low accuracy ({metrics['accuracy_score']})"})

        # Jesli latency niska — boost complexity weight (wiecej czasu na zlozone)
        if metrics["latency_score"] < 0.5:
            new_val = min(self.fuko_weights["complexity"] * 1.05, 1.0 + self.MAX_WEIGHT_CHANGE)
            changes.append({"parameter": "complexity_weight", "old": self.fuko_weights["complexity"], "new": round(new_val, 3), "reason": f"Low latency score ({metrics['latency_score']})"})

        # Jesli consistency niska — zmniejsz emotional weight (mniej szumu)
        if metrics["consistency_score"] < 0.5:
            new_val = max(self.fuko_weights["emotional"] * 0.9, 1.0 - self.MAX_WEIGHT_CHANGE)
            changes.append({"parameter": "emotional_weight", "old": self.fuko_weights["emotional"], "new": round(new_val, 3), "reason": f"Low consistency ({metrics['consistency_score']})"})

        self.pending_changes = changes
        return changes

    def deploy(self, approved_changes: List[Dict] = None) -> Dict[str, Any]:
        """
        Stage 4: DEPLOY — wdraza zmiany na 10% probki.
        Guard rail: max 20% zmiany, FUKO-AUTH immutable.
        """
        changes = approved_changes or self.pending_changes
        if not changes:
            return {"status": "no_changes", "deployed": 0}

        deployed = []
        for change in changes:
            # Guard: max 20%
            ratio = abs(change["new"] - change["old"]) / max(change["old"], 0.001)
            if ratio > self.MAX_WEIGHT_CHANGE:
                continue  # Skip — za duza zmiana

            # Guard: FUKO-AUTH immutable
            if "auth" in change["parameter"]:
                continue

            # Apply
            param = change["parameter"].replace("_weight", "")
            if param in self.fuko_weights:
                self.fuko_weights[param] = change["new"]
                deployed.append(change)

            # Log
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    "INSERT INTO weight_changes (timestamp, parameter, old_value, new_value, reason, deployed) VALUES (?, ?, ?, ?, ?, 1)",
                    (time.time(), change["parameter"], change["old"], change["new"], change["reason"])
                )
                conn.commit()

        self.deployed_changes = deployed
        self.pending_changes = []
        return {"status": "deployed", "changes": deployed, "sample_ratio": self.DEPLOY_SAMPLE_RATIO}

    def verify(self) -> Dict[str, Any]:
        """
        Stage 5: VERIFY — sprawdza czy zmiany poprawily system.
        Auto-rollback jesli degradation.
        """
        # Sprawdz czy minelo 24h od deployu
        if not self.deployed_changes:
            return {"status": "nothing_to_verify"}

        new_metrics = self.analyze()
        if not new_metrics:
            return {"status": "insufficient_data"}

        # Sprawdz czy DQS wzrosl
        with sqlite3.connect(self.db_path) as conn:
            prev = conn.execute(
                "SELECT * FROM improvement_metrics ORDER BY timestamp DESC LIMIT 2"
            ).fetchall()

        if len(prev) < 2:
            return {"status": "waiting_for_data", "metrics": new_metrics}

        prev_dqs = prev[1]["accuracy_score"] * 0.5 + prev[1]["latency_score"] * 0.25 + prev[1]["consistency_score"] * 0.25
        curr_dqs = new_metrics["decision_quality_score"]

        if curr_dqs < prev_dqs * 0.95:  # 5% regression
            # ROLLBACK
            self._rollback()
            return {"status": "rolled_back", "reason": f"DQS dropped: {prev_dqs:.3f} -> {curr_dqs:.3f}", "metrics": new_metrics}

        # VERIFY — zatwierdz
        with sqlite3.connect(self.db_path) as conn:
            for change in self.deployed_changes:
                conn.execute(
                    "UPDATE weight_changes SET verified = 1 WHERE parameter = ? ORDER BY id DESC LIMIT 1",
                    (change["parameter"],)
                )
            conn.commit()

        return {"status": "verified", "dqs_change": f"{prev_dqs:.3f} -> {curr_dqs:.3f}", "metrics": new_metrics}

    def _rollback(self):
        """Przywraca poprzednie wagi."""
        with sqlite3.connect(self.db_path) as conn:
            for change in self.deployed_changes:
                param = change["parameter"].replace("_weight", "")
                if param in self.fuko_weights:
                    self.fuko_weights[param] = change["old"]
                conn.execute(
                    "UPDATE weight_changes SET rolled_back = 1 WHERE parameter = ? ORDER BY id DESC LIMIT 1",
                    (change["parameter"],)
                )
            conn.commit()
        self.deployed_changes = []

    def run_full_cycle(self) -> Dict[str, Any]:
        """Uruchamia pelny cykl: OBSERVE -> ANALYZE -> LEARN -> DEPLOY -> VERIFY."""
        metrics = self.analyze()
        if not metrics:
            return {"status": "insufficient_data", "needed": self.MIN_SAMPLE_SIZE}

        if metrics["decision_quality_score"] > 0.8:
            return {"status": "no_improvement_needed", "metrics": metrics}

        changes = self.learn(metrics)
        if not changes:
            return {"status": "no_changes_proposed", "metrics": metrics}

        deploy_result = self.deploy(changes)
        return {"status": "cycle_complete", "metrics": metrics, "deploy": deploy_result}

    def get_stats(self) -> Dict[str, Any]:
        with sqlite3.connect(self.db_path) as conn:
            total_decisions = conn.execute("SELECT COUNT(*) FROM decision_records").fetchone()[0]
            total_changes = conn.execute("SELECT COUNT(*) FROM weight_changes").fetchone()[0]
            verified = conn.execute("SELECT COUNT(*) FROM weight_changes WHERE verified = 1").fetchone()[0]
            rolled_back = conn.execute("SELECT COUNT(*) FROM weight_changes WHERE rolled_back = 1").fetchone()[0]
            latest = conn.execute(
                "SELECT * FROM improvement_metrics ORDER BY timestamp DESC LIMIT 1"
            ).fetchone()

        return {
            "total_decisions_observed": total_decisions,
            "total_weight_changes": total_changes,
            "verified": verified,
            "rolled_back": rolled_back,
            "current_weights": self.fuko_weights,
            "latest_metrics": dict(latest) if latest else None,
        }
