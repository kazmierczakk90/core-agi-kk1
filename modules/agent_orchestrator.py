#!/usr/bin/env python3
"""
KK1 — Agent Orchestrator v2.0
Maszyna stanow dla 47 agentow, task queue, dependency graph, health monitor.
FUKO-AUTH integration: root, rewizyjny, tymczasowy.
"""

import json, sqlite3, time, os, uuid
from typing import Dict, Any, Optional, List, Set
from enum import Enum
from dataclasses import dataclass, asdict
from datetime import datetime


class AgentState(str, Enum):
    REGISTERED = "registered"
    IDLE = "idle"
    ASSIGNED = "assigned"
    RUNNING = "running"
    COMPLETED = "completed"
    ERROR = "error"
    SUSPENDED = "suspended"


class AuthLevel(str, Enum):
    ROOT = "root"
    REWIZYJNY = "rewizyjny"
    TYMECZASOWY = "tymczasowy"


class AgentLayer(str, Enum):
    POZNAWCZA = "poznawcza"
    SYSTEMOWA = "systemowa"
    WYKONAWCZA = "wykonawcza"
    EMOCJONALNA = "emocjonalna"
    STRATEGICZNA = "strategiczna"


# Alias dla kompatybilnosci z __init__.py
from modules.fuko_flow_v2 import Priority as TaskPriority


@dataclass
class Agent:
    id: str
    name: str
    role: str
    layer: AgentLayer
    auth_level: AuthLevel
    state: AgentState
    capabilities: List[str]
    depends_on: List[str]
    health_last_beat: float
    error_count: int
    tasks_completed: int


class AgentOrchestrator:
    """
    Orkiestrator 47 agentow KK1.
    - Rejestracja i cykl zycia agentow
    - Task queue z priorytetami
    - Dependency graph (networkx-style w SQL)
    - Health monitoring (heartbeat co 5s)
    - FUKO-AUTH integration
    """

    HEARTBEAT_INTERVAL = 30  # sekundy
    MAX_ERRORS = 5

    # 50 predefiniowanych agentow KK1 (47 oryginalnych + 3 z GitHub)
    DEFAULT_AGENTS = [
        # Warstwa Poznawcza (9) — +1 z GitHub (ML Trainer)
        ("@ml_trainer", "ML Model Trainer", AgentLayer.POZNAWCZA, AuthLevel.TYMECZASOWY, ["ml_training", "hyperparameter_optimization", "mlops", "ab_testing", "model_deployment"]),
        ("@analyst", "Data Analyst", AgentLayer.POZNAWCZA, AuthLevel.TYMECZASOWY, ["data_analysis", "metrics", "reporting"]),
        ("@data_scientist", "Data Scientist", AgentLayer.POZNAWCZA, AuthLevel.TYMECZASOWY, ["ml", "modeling", "prediction", "code_first_analytics", "sql_automation", "python_analytics"]),  # +TaskWeaver
        ("@auditor", "System Auditor", AgentLayer.POZNAWCZA, AuthLevel.REWIZYJNY, ["audit", "compliance", "security_check", "architecture_review", "code_audit", "multi_aspect_review"]),  # +Comprehensive Review
        ("@researcher", "Market Researcher", AgentLayer.POZNAWCZA, AuthLevel.TYMECZASOWY, ["research", "benchmark", "trend_analysis", "web_scraping", "autonomous_research", "synthesis"]),  # +GPT-Researcher
        ("@psychologist", "User Psychologist", AgentLayer.POZNAWCZA, AuthLevel.TYMECZASOWY, ["psychology", "behavior", "persona"]),
        ("@philosopher", "System Philosopher", AgentLayer.POZNAWCZA, AuthLevel.REWIZYJNY, ["ethics", "reflection", "belief_analysis"]),
        ("@linguist", "Language Analyst", AgentLayer.POZNAWCZA, AuthLevel.TYMECZASOWY, ["nlp", "sentiment", "classification"]),
        ("@therapist", "Emotional Therapist", AgentLayer.POZNAWCZA, AuthLevel.REWIZYJNY, ["emotion", "reflection", "coaching"]),
        # Warstwa Systemowa (10)
        ("@system_admin", "System Administrator", AgentLayer.SYSTEMOWA, AuthLevel.ROOT, ["system_mgmt", "deploy", "config"]),
        ("@devops", "DevOps Engineer", AgentLayer.SYSTEMOWA, AuthLevel.ROOT, ["ci_cd", "docker", "monitoring", "iac_validation", "config_generators", "shell_scripting"]),  # +cc-devops-skills
        ("@security", "Security Officer", AgentLayer.SYSTEMOWA, AuthLevel.ROOT, ["security", "auth", "encryption", "static_analysis", "vulnerability_detection", "smart_contract_audit"]),  # +Trail of Bits
        ("@network", "Network Engineer", AgentLayer.SYSTEMOWA, AuthLevel.TYMECZASOWY, ["network", "load_balancer", "proxy"]),
        ("@db_admin", "Database Administrator", AgentLayer.SYSTEMOWA, AuthLevel.REWIZYJNY, ["database", "backup", "migration"]),
        ("@backup", "Backup Manager", AgentLayer.SYSTEMOWA, AuthLevel.TYMECZASOWY, ["backup", "restore", "archive"]),
        ("@monitor", "System Monitor", AgentLayer.SYSTEMOWA, AuthLevel.TYMECZASOWY, ["monitoring", "alerting", "metrics"]),
        ("@executor", "Task Executor", AgentLayer.SYSTEMOWA, AuthLevel.TYMECZASOWY, ["execution", "automation", "scripting"]),
        ("@scheduler", "Task Scheduler", AgentLayer.SYSTEMOWA, AuthLevel.TYMECZASOWY, ["cron", "scheduling", "triggers"]),
        ("@emergency", "Emergency Responder", AgentLayer.SYSTEMOWA, AuthLevel.ROOT, ["emergency", "kill_switch", "recovery"]),
        # Warstwa Wykonawcza (12)
        ("@copywriter", "Copywriter", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["copy", "content", "email", "ads"]),
        ("@designer", "Visual Designer", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["design", "ui", "graphics", "brand"]),
        ("@content_creator", "Content Creator", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["content", "social_media", "blog"]),
        ("@seo", "SEO Specialist", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["seo", "keywords", "ranking"]),
        ("@cro", "CRO Specialist", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["cro", "ab_test", "conversion"]),
        ("@paid_ads", "Paid Ads Manager", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["meta_ads", "google_ads", "tiktok_ads"]),
        ("@email_marketer", "Email Marketer", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["email", "sequence", "newsletter"]),
        ("@video_editor", "Video Editor", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["video", "vsl", "motion"]),
        ("@web_dev", "Web Developer", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["frontend", "backend", "api", "python_pro", "django_pro", "fastapi_pro"]),  # +wshobson Python
        ("@qa", "QA Tester", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["testing", "qa", "bug_report"]),
        ("@sales", "Sales Representative", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["sales", "outbound", "crm"]),
        ("@support", "Support Agent", AgentLayer.WYKONAWCZA, AuthLevel.TYMECZASOWY, ["support", "ticket", "faq"]),
        # Warstwa Emocjonalna (7)
        ("@empathy", "Empathy Engine", AgentLayer.EMOCJONALNA, AuthLevel.REWIZYJNY, ["empathy", "active_listening", "comfort"]),
        ("@motivator", "Motivator", AgentLayer.EMOCJONALNA, AuthLevel.TYMECZASOWY, ["motivation", "encouragement", "coaching"]),
        ("@devil_advocate", "Devil's Advocate", AgentLayer.EMOCJONALNA, AuthLevel.REWIZYJNY, ["challenge", "critique", "red_team"]),
        ("@storyteller", "Brand Storyteller", AgentLayer.EMOCJONALNA, AuthLevel.TYMECZASOWY, ["storytelling", "brand_voice", "narrative"]),
        ("@culture", "Culture Keeper", AgentLayer.EMOCJONALNA, AuthLevel.REWIZYJNY, ["culture", "values", "ethics"]),
        ("@trust", "Trust Builder", AgentLayer.EMOCJONALNA, AuthLevel.TYMECZASOWY, ["trust", "rapport", "relationship"]),
        ("@mood", "Mood Detector", AgentLayer.EMOCJONALNA, AuthLevel.TYMECZASOWY, ["mood", "sentiment", "emotion_detection"]),
        # Warstwa Strategiczna (13) — +3 z GitHub (FinGPT, TradingGPT)
        ("@fingpt", "FinGPT Analyst", AgentLayer.STRATEGICZNA, AuthLevel.REWIZYJNY, ["financial_analysis", "risk_modeling", "market_forecasting", "due_diligence", "valuation"]),
        ("@tradinggpt", "TradingGPT Strategist", AgentLayer.STRATEGICZNA, AuthLevel.TYMECZASOWY, ["backtesting", "technical_analysis", "trading_simulation", "risk_management", "portfolio_optimization"]),
        ("@ceo", "CEO Agent", AgentLayer.STRATEGICZNA, AuthLevel.ROOT, ["strategy", "vision", "leadership", "decisions"]),
        ("@strategist", "Chief Strategist", AgentLayer.STRATEGICZNA, AuthLevel.ROOT, ["strategy", "gtm", "positioning"]),
        ("@market_analyst", "Market Analyst", AgentLayer.STRATEGICZNA, AuthLevel.REWIZYJNY, ["market", "competition", "trends"]),
        ("@cto", "CTO Agent", AgentLayer.STRATEGICZNA, AuthLevel.ROOT, ["tech", "architecture", "innovation"]),
        ("@cmo", "CMO Agent", AgentLayer.STRATEGICZNA, AuthLevel.ROOT, ["marketing", "brand", "growth"]),
        ("@cfo", "CFO Agent", AgentLayer.STRATEGICZNA, AuthLevel.REWIZYJNY, ["finance", "pricing", "roi"]),
        ("@product", "Product Manager", AgentLayer.STRATEGICZNA, AuthLevel.ROOT, ["product", "roadmap", "user_research"]),
        ("@legal", "Legal Advisor", AgentLayer.STRATEGICZNA, AuthLevel.REWIZYJNY, ["legal", "compliance", "gdpr"]),
        ("@hr", "HR Manager", AgentLayer.STRATEGICZNA, AuthLevel.TYMECZASOWY, ["hr", "recruitment", "culture"]),
        ("@innovation", "Innovation Lead", AgentLayer.STRATEGICZNA, AuthLevel.ROOT, ["innovation", "r_d", "experiment"]),
    ]

    def __init__(self, db_path: str = None):
        if db_path is None:
            db_path = os.path.join(os.path.expanduser("~"), ".kk1-core-v2", "orchestrator.db")
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_db()
        self._register_default_agents()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agents (
                    id TEXT PRIMARY KEY, name TEXT, role TEXT, layer TEXT,
                    auth_level TEXT, state TEXT DEFAULT 'idle',
                    capabilities TEXT, depends_on TEXT,
                    health_last_beat REAL, error_count INTEGER DEFAULT 0,
                    tasks_completed INTEGER DEFAULT 0
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, title TEXT, description TEXT,
                    assigned_agent TEXT, priority TEXT, status TEXT DEFAULT 'pending',
                    depends_on TEXT, created_at REAL, started_at REAL,
                    completed_at REAL, result TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_health_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT, timestamp REAL, status TEXT, latency_ms INTEGER
                )
            """)
            conn.commit()

    def _register_default_agents(self):
        with sqlite3.connect(self.db_path) as conn:
            for id_, name, layer, auth, caps in self.DEFAULT_AGENTS:
                conn.execute(
                    """INSERT OR IGNORE INTO agents
                    (id, name, role, layer, auth_level, state, capabilities, depends_on, health_last_beat)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (id_, name, id_.replace("@", ""), layer.value, auth.value, "idle",
                     json.dumps(caps), "[]", time.time())
                )
            conn.commit()

    def get_agent(self, agent_id: str) -> Optional[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
            return dict(row) if row else None

    def list_agents(self, layer: str = None, state: str = None) -> List[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            query = "SELECT * FROM agents WHERE 1=1"
            params = []
            if layer:
                query += " AND layer = ?"
                params.append(layer)
            if state:
                query += " AND state = ?"
                params.append(state)
            query += " ORDER BY layer, id"
            rows = conn.execute(query, params).fetchall()
            return [dict(r) for r in rows]

    def update_agent_state(self, agent_id: str, new_state: AgentState):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE agents SET state = ? WHERE id = ?", (new_state.value, agent_id))
            conn.commit()

    def heartbeat(self, agent_id: str) -> bool:
        """Rejestruje heartbeat agenta. Returns False jesli agent nie istnieje."""
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "UPDATE agents SET health_last_beat = ?, error_count = 0 WHERE id = ?",
                (time.time(), agent_id)
            )
            conn.commit()
            return cur.rowcount > 0

    def check_health(self) -> List[Dict]:
        """Sprawdza health wszystkich agentow. Zwraga liste problemow."""
        threshold = time.time() - self.HEARTBEAT_INTERVAL * 3  # 3x interval = dead
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            # Agenci bez heartbeat
            dead = conn.execute(
                "SELECT * FROM agents WHERE health_last_beat < ?", (threshold,)
            ).fetchall()
            # Agenci z za duzo bledow
            errors = conn.execute(
                "SELECT * FROM agents WHERE error_count >= ?", (self.MAX_ERRORS,)
            ).fetchall()
        return [{"type": "no_heartbeat", "agent": dict(r)} for r in dead] + [{"type": "max_errors", "agent": dict(r)} for r in errors]

    def create_task(self, title: str, description: str, agent_id: str,
                    priority: str = "p2", depends_on: List[str] = None) -> str:
        """Tworzy nowe zadanie."""
        task_id = f"task_{uuid.uuid4().hex[:8]}"
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL)",
                (task_id, title, description, agent_id, priority, "pending",
                 json.dumps(depends_on or []), time.time())
            )
            conn.commit()
        return task_id

    def get_next_task(self, agent_id: str) -> Optional[Dict]:
        """Pobiera nastepne zadanie dla agenta (najwyzszy priorytet)."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            # Sprawdz czy zaleznosci sa spelnione
            row = conn.execute(
                """SELECT * FROM tasks WHERE assigned_agent = ? AND status = 'pending'
                ORDER BY CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END, created_at
                LIMIT 1""", (agent_id,)
            ).fetchone()
            if not row:
                return None

            task = dict(row)
            deps = json.loads(task.get("depends_on", "[]") or "[]")
            if deps:
                # Sprawdz czy zaleznosci sa completed
                for dep_id in deps:
                    dep = conn.execute("SELECT status FROM tasks WHERE id = ?", (dep_id,)).fetchone()
                    if not dep or dep[0] != "completed":
                        return None  # Zaleznosci niespelnione

            # Oznacz jako assigned
            conn.execute("UPDATE tasks SET status = 'assigned', started_at = ? WHERE id = ?",
                        (time.time(), task["id"]))
            conn.commit()
            return task

    def complete_task(self, task_id: str, result: str):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE tasks SET status = 'completed', completed_at = ?, result = ? WHERE id = ?",
                (time.time(), result, task_id)
            )
            conn.commit()

    def get_stats(self) -> Dict[str, Any]:
        with sqlite3.connect(self.db_path) as conn:
            total_agents = conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0]
            active = conn.execute("SELECT COUNT(*) FROM agents WHERE state IN ('idle', 'running')").fetchone()[0]
            dead = conn.execute("SELECT COUNT(*) FROM agents WHERE health_last_beat < ?",
                               (time.time() - self.HEARTBEAT_INTERVAL * 3,)).fetchone()[0]
            tasks_pending = conn.execute("SELECT COUNT(*) FROM tasks WHERE status = 'pending'").fetchone()[0]
            tasks_completed = conn.execute("SELECT COUNT(*) FROM tasks WHERE status = 'completed'").fetchone()[0]
            by_layer = conn.execute("SELECT layer, COUNT(*) FROM agents GROUP BY layer").fetchall()

        return {
            "total_agents": total_agents, "active": active, "dead": dead,
            "tasks_pending": tasks_pending, "tasks_completed": tasks_completed,
            "by_layer": dict(by_layer),
        }
