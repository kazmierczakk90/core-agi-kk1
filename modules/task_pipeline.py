#!/usr/bin/env python3
"""KK1 Task Pipeline — multi-step task decomposition and progress tracking"""

import json, uuid, logging
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, asdict, field
from datetime import datetime
from enum import Enum

logger = logging.getLogger("kk1.task_pipeline")

class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    FAILED = "failed"

class PipelineStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"

@dataclass
class SubTask:
    """Single subtask within a pipeline"""
    id: str
    title: str
    description: str
    status: TaskStatus
    assigned_agent: str
    priority: str  # p0, p1, p2
    dependencies: List[str] = field(default_factory=list)
    started_at: str = ""
    completed_at: str = ""
    progress_percent: int = 0

@dataclass
class TaskPipeline:
    """Multi-step task pipeline"""
    id: str
    tenant_id: str
    title: str
    description: str
    status: PipelineStatus
    subtasks: List[SubTask]
    created_at: str
    updated_at: str
    overall_progress: int = 0

class PipelineManager:
    """Central pipeline registry"""
    
    def __init__(self, storage_path: str = None):
        self._pipelines: Dict[str, TaskPipeline] = {}
        self._storage_path = storage_path or "/mnt/agents/output/kk1-core-v2/data/pipelines.json"
        self._load()
    
    def create_pipeline(self, tenant_id: str, title: str, description: str = "", subtask_defs: List[Dict] = None) -> TaskPipeline:
        """Create new pipeline with subtasks"""
        pipeline_id = f"pl_{uuid.uuid4().hex[:8]}"
        now = datetime.now().isoformat()
        
        subtasks = []
        if subtask_defs:
            for i, std in enumerate(subtask_defs):
                st = SubTask(
                    id=f"st_{uuid.uuid4().hex[:6]}",
                    title=std.get("title", f"Step {i+1}"),
                    description=std.get("description", ""),
                    status=TaskStatus.PENDING,
                    assigned_agent=std.get("agent", "@ceo"),
                    priority=std.get("priority", "p1"),
                    dependencies=std.get("dependencies", []),
                )
                subtasks.append(st)
        
        pipeline = TaskPipeline(
            id=pipeline_id,
            tenant_id=tenant_id,
            title=title,
            description=description,
            status=PipelineStatus.ACTIVE,
            subtasks=subtasks,
            created_at=now,
            updated_at=now,
        )
        self._pipelines[pipeline_id] = pipeline
        self._save()
        logger.info(f"Pipeline created: {pipeline_id} ({title})")
        return pipeline
    
    def get_pipeline(self, pipeline_id: str) -> Optional[TaskPipeline]:
        return self._pipelines.get(pipeline_id)
    
    def list_pipelines(self, tenant_id: str = None) -> List[TaskPipeline]:
        pipelines = list(self._pipelines.values())
        if tenant_id:
            pipelines = [p for p in pipelines if p.tenant_id == tenant_id]
        return sorted(pipelines, key=lambda p: p.created_at, reverse=True)
    
    def update_subtask(self, pipeline_id: str, subtask_id: str, status: TaskStatus = None, progress: int = None) -> bool:
        pipeline = self._pipelines.get(pipeline_id)
        if not pipeline:
            return False
        for st in pipeline.subtasks:
            if st.id == subtask_id:
                if status:
                    st.status = status
                    if status == TaskStatus.IN_PROGRESS and not st.started_at:
                        st.started_at = datetime.now().isoformat()
                    if status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
                        st.completed_at = datetime.now().isoformat()
                if progress is not None:
                    st.progress_percent = min(100, max(0, progress))
                break
        # Recalculate overall progress
        if pipeline.subtasks:
            total = sum(st.progress_percent for st in pipeline.subtasks)
            pipeline.overall_progress = total // len(pipeline.subtasks)
        pipeline.updated_at = datetime.now().isoformat()
        self._save()
        return True
    
    def auto_decompose(self, tenant_id: str, task_description: str) -> TaskPipeline:
        """Auto-decompose a complex task into subtasks"""
        # Heuristic decomposition based on keywords
        subtasks = []
        task_lower = task_description.lower()
        
        if any(k in task_lower for k in ["project", "projekt"]):
            subtasks = [
                {"title": "Analiza i research", "description": "Zebranie wymagan i analiza rynku", "agent": "@researcher", "priority": "p0"},
                {"title": "Strategia", "description": "Opracowanie strategii i planu", "agent": "@strategist", "priority": "p0", "dependencies": []},
                {"title": "Design", "description": "Projektowanie rozwiazania", "agent": "@designer", "priority": "p1", "dependencies": [2]},
                {"title": "Implementacja", "description": "Wdrozenie kodu", "agent": "@web_dev", "priority": "p1", "dependencies": [3]},
                {"title": "Testy", "description": "Walidacja i QA", "agent": "@qa", "priority": "p1", "dependencies": [4]},
                {"title": "Deploy", "description": "Wdrozenie produkcyjne", "agent": "@devops", "priority": "p0", "dependencies": [5]},
            ]
        elif any(k in task_lower for k in ["analysis", "analiza"]):
            subtasks = [
                {"title": "Zbieranie danych", "description": "Pobranie i czyszczenie danych", "agent": "@data_scientist", "priority": "p0"},
                {"title": "Eksploracja", "description": "EDA i wstepna analiza", "agent": "@analyst", "priority": "p0", "dependencies": [0]},
                {"title": "Modelowanie", "description": "Budowa modelu analizy", "agent": "@data_scientist", "priority": "p1", "dependencies": [1]},
                {"title": "Raport", "description": "Synteza i prezentacja wynikow", "agent": "@analyst", "priority": "p1", "dependencies": [2]},
            ]
        else:
            subtasks = [
                {"title": "Inicjalizacja", "description": "Start zadania i konfiguracja", "agent": "@ceo", "priority": "p0"},
                {"title": "Wykonanie", "description": "Glowna faza wykonawcza", "agent": "@executor", "priority": "p0", "dependencies": [0]},
                {"title": "Weryfikacja", "description": "Sprawdzenie wynikow", "agent": "@auditor", "priority": "p1", "dependencies": [1]},
            ]
        
        return self.create_pipeline(tenant_id, task_description[:100], task_description, subtasks)
    
    def _load(self):
        try:
            with open(self._storage_path, 'r') as f:
                data = json.load(f)
                for pid, pdata in data.items():
                    if "subtasks" in pdata:
                        pdata["subtasks"] = [SubTask(**st) for st in pdata["subtasks"]]
                    self._pipelines[pid] = TaskPipeline(**pdata)
        except (FileNotFoundError, json.JSONDecodeError):
            pass
    
    def _save(self):
        import os
        os.makedirs(os.path.dirname(self._storage_path), exist_ok=True)
        with open(self._storage_path, 'w') as f:
            result = {}
            for pid, pl in self._pipelines.items():
                d = asdict(pl)
                d["subtasks"] = [asdict(st) for st in pl.subtasks]
                result[pid] = d
            json.dump(result, f, indent=2, default=str)

# Singleton
pipeline_manager = PipelineManager()
