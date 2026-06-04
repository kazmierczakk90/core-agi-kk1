#!/usr/bin/env python3
"""KK1 Community Knowledge Exchange — cross-tenant anonymous sharing"""

import json, uuid, logging, hashlib
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, asdict
from datetime import datetime

logger = logging.getLogger("kk1.knowledge_exchange")

@dataclass
class KnowledgeInsight:
    """Anonymous insight shared by a tenant"""
    id: str
    title: str
    content: str
    category: str  # strategic, operational, technical, cultural
    tags: List[str]
    tenant_hash: str  # Anonymized tenant identifier
    region: str
    language: str
    upvotes: int
    views: int
    created_at: str

class KnowledgeExchange:
    """Anonymous cross-tenant knowledge sharing platform"""
    
    CATEGORIES = ["strategic", "operational", "technical", "cultural"]
    
    def __init__(self, storage_path: str = None):
        self._insights: List[KnowledgeInsight] = []
        self._storage_path = storage_path or "/mnt/agents/output/kk1-core-v2/data/knowledge_exchange.json"
        self._load()
        # Add sample insights if empty
        if not self._insights:
            self._add_sample_insights()
    
    def _add_sample_insights(self):
        samples = [
            KnowledgeInsight(id=f"ki_{uuid.uuid4().hex[:8]}", title="Leverage w projektach B2B SaaS", content="W projektach B2B SaaS leverage osiaga 0.35+ gdy produkt ma wbudowany viral loop (np. invite, share, collaborate). Kluczowe: mnoznik network effect.", category="strategic", tags=["saas", "b2b", "leverage", "viral"], tenant_hash="t_a1b2", region="EU", language="pl", upvotes=12, views=89, created_at=datetime.now().isoformat()),
            KnowledgeInsight(id=f"ki_{uuid.uuid4().hex[:8]}", title="Risk management w high-uncertainty markets", content="W rynkach wysokiej niepewnosci (UAI > 70) lepiej dziala phased approach: 30% research, 40% MVP, 30% scale. Zamiast big-bang.", category="operational", tags=["risk", "uncertainty", "phased", "mvp"], tenant_hash="t_c3d4", region="NA", language="en", upvotes=8, views=56, created_at=datetime.now().isoformat()),
            KnowledgeInsight(id=f"ki_{uuid.uuid4().hex[:8]}", title="Group decision making w Japonii", content="W kulturach high-context (np. JP) decyzje grupowe wymagaja 'nemawashi' — nieformalnych konsultacji przed oficjalnym spotkaniem. Bez tego decyzja nie przejdzie.", category="cultural", tags=["japan", "group", "decision", "high-context"], tenant_hash="t_e5f6", region="APAC", language="en", upvotes=15, views=120, created_at=datetime.now().isoformat()),
        ]
        for s in samples:
            self._insights.append(s)
        self._save()
    
    def share_insight(self, tenant_id: str, region: str, language: str, title: str, content: str, category: str, tags: List[str] = None) -> KnowledgeInsight:
        """Share anonymous insight"""
        if category not in self.CATEGORIES:
            category = "strategic"
        insight = KnowledgeInsight(
            id=f"ki_{uuid.uuid4().hex[:8]}",
            title=title,
            content=content,
            category=category,
            tags=tags or [],
            tenant_hash=hashlib.sha256(tenant_id.encode()).hexdigest()[:8],
            region=region,
            language=language,
            upvotes=0,
            views=0,
            created_at=datetime.now().isoformat(),
        )
        self._insights.insert(0, insight)
        self._save()
        logger.info(f"Insight shared: {insight.id}")
        return insight
    
    def list_insights(self, category: str = None, region: str = None, limit: int = 50) -> List[KnowledgeInsight]:
        results = self._insights
        if category:
            results = [i for i in results if i.category == category]
        if region:
            results = [i for i in results if i.region == region]
        return results[:limit]
    
    def get_insight(self, insight_id: str) -> Optional[KnowledgeInsight]:
        for i in self._insights:
            if i.id == insight_id:
                i.views += 1
                self._save()
                return i
        return None
    
    def upvote(self, insight_id: str) -> bool:
        for i in self._insights:
            if i.id == insight_id:
                i.upvotes += 1
                self._save()
                return True
        return False
    
    def search(self, query: str) -> List[KnowledgeInsight]:
        query = query.lower()
        return [i for i in self._insights if query in i.title.lower() or query in i.content.lower() or any(query in t.lower() for t in i.tags)]
    
    def get_cross_cultural_insights(self, topic: str) -> List[Dict[str, Any]]:
        """Get insights on topic from different cultural perspectives"""
        results = {}
        for insight in self._insights:
            if topic.lower() in insight.title.lower() or topic.lower() in insight.content.lower():
                region = insight.region
                if region not in results:
                    results[region] = []
                results[region].append(insight)
        return [{"region": r, "insights": [{"title": i.title, "content": i.content[:200], "upvotes": i.upvotes} for i in vals[:3]]} for r, vals in results.items()]
    
    def _load(self):
        try:
            with open(self._storage_path, 'r') as f:
                data = json.load(f)
                self._insights = [KnowledgeInsight(**item) for item in data]
        except (FileNotFoundError, json.JSONDecodeError):
            pass
    
    def _save(self):
        import os
        os.makedirs(os.path.dirname(self._storage_path), exist_ok=True)
        with open(self._storage_path, 'w') as f:
            json.dump([asdict(i) for i in self._insights], f, indent=2, default=str)

# Singleton
knowledge_exchange = KnowledgeExchange()
