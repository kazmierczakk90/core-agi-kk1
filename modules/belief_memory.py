#!/usr/bin/env python3
"""
KK1 — Belief Memory + Emotion Traces
Trwala pamiec przekonan i sladow emocjonalnych z wektorowym retrieval.
Storage: SQLite + keyword-based vectors (bez zewnetrznego API).
"""

import json, sqlite3, time, os, hashlib, re
from typing import Dict, Any, Optional, List
from datetime import datetime
from dataclasses import dataclass, asdict


@dataclass
class Belief:
    id: str
    content: str
    confidence: float
    source: str
    category: str
    created_at: str
    last_accessed: str
    access_count: int
    decay_factor: float
    tags: List[str]


@dataclass
class EmotionTrace:
    id: str
    trigger: str
    emotion: str
    intensity: float
    context: str
    related_belief_id: str
    created_at: str
    decayed_intensity: float


class BeliefMemory:
    """
    Pamiec przekonan z:
    - SQLite storage (trwalosc miedzy sesjami)
    - Keyword-based vector retrieval (bez Pinecone)
    - Decay mechanism (przekonania starzeja sie)
    - Confidence scoring
    """

    DECAY_RATE = 0.02  # 2% confidencji spada dziennie
    CONSOLIDATION_THRESHOLD = 3  # access_count >= 3 -> boost confidence

    def __init__(self, db_path: str = None):
        if db_path is None:
            db_path = os.path.join(os.path.expanduser("~"), ".kk1-core-v2", "belief_memory.db")
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS beliefs (
                    id TEXT PRIMARY KEY, content TEXT NOT NULL,
                    confidence REAL DEFAULT 0.5, source TEXT,
                    category TEXT, created_at TEXT, last_accessed TEXT,
                    access_count INTEGER DEFAULT 0, decay_factor REAL DEFAULT 1.0,
                    tags TEXT DEFAULT '[]', vector_hash TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS emotion_traces (
                    id TEXT PRIMARY KEY, trigger TEXT, emotion TEXT,
                    intensity REAL, context TEXT, related_belief_id TEXT,
                    created_at TEXT, decayed_intensity REAL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_belief_category ON beliefs(category)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_belief_confidence ON beliefs(confidence)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_emotion_belief ON emotion_traces(related_belief_id)")
            conn.commit()

    def _hash_vector(self, text: str) -> str:
        """Prosta reprezentacja wektorowa — hash slow kluczowych."""
        words = sorted(set(re.findall(r'\b[a-zA-Z_\u00f3\u0142\u0105\u015b\u0107\u017c\u017a\u0119\u0144]{3,}\b', text.lower())))
        return hashlib.md5(','.join(words).encode()).hexdigest()[:16]

    def _keyword_similarity(self, text1: str, text2: str) -> float:
        """Keyword overlap jako miara podobienstwa (0-1)."""
        words1 = set(re.findall(r'\b[a-zA-Z_\u00f3\u0142\u0105\u015b\u0107\u017c\u017a\u0119\u0144]{3,}\b', text1.lower()))
        words2 = set(re.findall(r'\b[a-zA-Z_\u00f3\u0142\u0105\u015b\u0107\u017c\u017a\u0119\u0144]{3,}\b', text2.lower()))
        if not words1 or not words2:
            return 0.0
        return len(words1 & words2) / max(len(words1), len(words2))

    def store_belief(self, content: str, confidence: float = 0.8, source: str = "session",
                     category: str = "general", tags: List[str] = None) -> str:
        """Zapisuje nowe przekonanie."""
        belief_id = f"b_{int(time.time())}_{hash(content) % 10000}"
        tags = tags or []
        now = datetime.now().isoformat()
        vector_hash = self._hash_vector(content)

        with sqlite3.connect(self.db_path) as conn:
            # Deduplikacja — sprawdz czy podobne przekonanie juz istnieje
            conn.row_factory = sqlite3.Row
            existing = conn.execute("SELECT id, content FROM beliefs WHERE category = ?", (category,)).fetchall()
            for row in existing:
                if self._keyword_similarity(content, row["content"]) > 0.7:
                    # Update istniejacego
                    conn.execute(
                        "UPDATE beliefs SET confidence = MAX(confidence, ?), access_count = access_count + 1, last_accessed = ? WHERE id = ?",
                        (confidence, now, row["id"])
                    )
                    conn.commit()
                    return row["id"]

            conn.execute(
                "INSERT INTO beliefs VALUES (?, ?, ?, ?, ?, ?, ?, 0, 1.0, ?, ?)",
                (belief_id, content, confidence, source, category, now, now, json.dumps(tags), vector_hash)
            )
            conn.commit()
        return belief_id

    def retrieve(self, query: str, top_k: int = 5, min_confidence: float = 0.3) -> List[Dict]:
        """Pobiera top-k przekonan najbardziej relevantnych do query."""
        self._apply_decay()

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM beliefs WHERE confidence >= ? ORDER BY confidence DESC",
                (min_confidence,)
            ).fetchall()

        scored = []
        for row in rows:
            similarity = self._keyword_similarity(query, row["content"])
            effective_conf = row["confidence"] * row["decay_factor"]
            score = similarity * effective_conf * (1 + row["access_count"] * 0.1)
            scored.append((score, dict(row)))

        scored.sort(key=lambda x: x[0], reverse=True)
        top = [b for _, b in scored[:top_k]]

        # Update access_count
        for b in top:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    "UPDATE beliefs SET access_count = access_count + 1, last_accessed = ? WHERE id = ?",
                    (datetime.now().isoformat(), b["id"])
                )
                conn.commit()

        return top

    def store_emotion(self, trigger: str, emotion: str, intensity: float,
                      context: str = "", related_belief_id: str = "") -> str:
        """Rejestruje slad emocjonalny."""
        trace_id = f"e_{int(time.time())}_{hash(trigger) % 10000}"
        now = datetime.now().isoformat()

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO emotion_traces VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (trace_id, trigger, emotion, intensity, context, related_belief_id, now, intensity)
            )
            conn.commit()
        return trace_id

    def retrieve_emotions(self, belief_id: str = None, limit: int = 10) -> List[Dict]:
        """Pobiera slady emocjonalne — wszystkie lub dla konkretnego belief."""
        self._apply_emotion_decay()
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if belief_id:
                rows = conn.execute(
                    "SELECT * FROM emotion_traces WHERE related_belief_id = ? ORDER BY created_at DESC LIMIT ?",
                    (belief_id, limit)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM emotion_traces ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(r) for r in rows]

    def _apply_decay(self):
        """Stosuje decay do confidencji przekonan."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE beliefs SET decay_factor = MAX(0.1, 1.0 - (? * (julianday('now') - julianday(created_at)))), confidence = confidence * decay_factor WHERE decay_factor > 0.1",
                (self.DECAY_RATE,)
            )
            conn.commit()

    def _apply_emotion_decay(self):
        """Stosuje decay do intensywnosci emocji."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE emotion_traces SET decayed_intensity = intensity * MAX(0.1, 1.0 - (0.05 * (julianday('now') - julianday(created_at))))"
            )
            conn.commit()

    def get_memory_summary(self) -> Dict[str, Any]:
        """Podsumowanie pamieci dla KIMI context."""
        with sqlite3.connect(self.db_path) as conn:
            beliefs_count = conn.execute("SELECT COUNT(*) FROM beliefs").fetchone()[0]
            emotions_count = conn.execute("SELECT COUNT(*) FROM emotion_traces").fetchone()[0]
            avg_confidence = conn.execute("SELECT AVG(confidence) FROM beliefs").fetchone()[0] or 0
            top_beliefs = conn.execute(
                "SELECT content, confidence FROM beliefs ORDER BY confidence DESC LIMIT 5"
            ).fetchall()

        return {
            "beliefs_count": beliefs_count,
            "emotions_count": emotions_count,
            "avg_confidence": round(avg_confidence, 3),
            "top_beliefs": [{"content": b[0][:80], "confidence": round(b[1], 2)} for b in top_beliefs],
            "last_updated": datetime.now().isoformat(),
        }

    def export_to_markdown(self, filepath: str = "kk1_belief_memory.md"):
        """Eksportuje cala pamiec do .md (dla KIMI long context)."""
        summary = self.get_memory_summary()
        beliefs = self.retrieve("*", top_k=50, min_confidence=0.0)
        emotions = self.retrieve_emotions(limit=20)

        lines = [
            "# KK1 Belief Memory + Emotion Traces",
            f"> Export: {datetime.now().isoformat()}",
            f"> Beliefs: {summary['beliefs_count']} | Emotions: {summary['emotions_count']} | Avg Confidence: {summary['avg_confidence']}",
            "",
            "## Core Beliefs",
            "",
        ]
        for b in beliefs[:20]:
            lines.append(f"- **{b['id']}** (conf: {b['confidence']:.2f}): {b['content'][:100]}")

        lines.extend(["", "## Recent Emotion Traces", ""])
        for e in emotions[:10]:
            lines.append(f"- [{e['created_at'][:10]}] {e['emotion']} ({e['decayed_intensity']:.1f}): {e['trigger'][:60]}")

        with open(filepath, 'w') as f:
            f.write('\n'.join(lines))
        return filepath

    def get_stats(self) -> Dict[str, Any]:
        with sqlite3.connect(self.db_path) as conn:
            return {
                "beliefs": conn.execute("SELECT COUNT(*), AVG(confidence) FROM beliefs").fetchone(),
                "emotions": conn.execute("SELECT COUNT(*), AVG(decayed_intensity) FROM emotion_traces").fetchone(),
            }
