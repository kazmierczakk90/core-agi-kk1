#!/usr/bin/env python3
"""
KK1 — FUKA-FLOW v2.0 (Factual Understanding & Knowledge Orchestration)
Prawdziwy silnik decyzyjny zastepujacy placeholder if-else.

Pipeline: Intent -> Score -> Style -> Route -> Validate -> Synthesize
"""

import json, re, time
from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass
from enum import Enum
from datetime import datetime


class IntentType(str, Enum):
    STRATEGIC = "strategic"
    OPERATIONAL = "operational"
    ANALYTICAL = "analytical"
    CREATIVE = "creative"
    CRITICAL = "critical"
    REFLECTIVE = "reflective"
    ADMIN = "admin"


class StyleMode(str, Enum):
    MUSE = "muse"
    SPRINT = "sprint"
    GUARDIAN = "guardian"
    EMERGENCY = "emergency"
    AUDITOR = "auditor"


class Priority(str, Enum):
    P0 = "p0"
    P1 = "p1"
    P2 = "p2"
    P3 = "p3"


@dataclass
class FUKOContext:
    input_raw: str
    intent: IntentType = IntentType.ANALYTICAL
    intent_confidence: float = 0.0
    urgency_score: float = 5.0
    complexity_score: float = 5.0
    emotional_load: float = 0.0
    style: StyleMode = StyleMode.GUARDIAN
    priority: Priority = Priority.P2
    target_agent: str = "@system"
    p3_enabled: bool = True
    reasoning: str = ""
    timestamp: str = ""


@dataclass
class FUKODecision:
    context: FUKOContext
    action: str
    payload: Dict[str, Any]
    validated: bool = False
    antyhalucynator_passed: bool = False
    beliefs_checked: List[str] = None


class IntentParser:
    """Parser intencji — keyword + pattern matching."""

    KEYWORDS = {
        IntentType.STRATEGIC: ["strateg", "gtm", "positioning", "roadmap", "market entry", "competitive", "swot", "pricing", "monetiz", "launch", "business model", "revenue"],
        IntentType.OPERATIONAL: ["wykonaj", "uruchom", "zainstaluj", "deploy", "setup", "konfiguruj", "automatyzuj", "pipeline", "scrap", "zapisz", "wczytaj", "export", "sync"],
        IntentType.ANALYTICAL: ["analizuj", "sprawdz", "porownaj", "diagnostyka", "metric", "ctr", "cac", "roas", "conversion", "funnel", "benchmark", "trend", "raport", "dashboard", "audit"],
        IntentType.CREATIVE: ["wygeneruj", "napisz", "stworz", "zaprojektuj", "copy", "content", "social media", "kampani", "hook", "headline", "vsl", "landing page", "pitch", "brand", "storytelling"],
        IntentType.CRITICAL: ["awaria", "blad", "crash", "nie dziala", "pilne", "kryzys", "error", "fatal", "panic", "kill", "restart", "emergency", "offline", "down", "timeout", "broken"],
        IntentType.REFLECTIVE: ["introspekcja", "refleksja", "belief", "przekonanie", "emotion", "emocja", "dlaczego", "jak myslisz", "ocenia", "reflect", "why did you", "learn"],
        IntentType.ADMIN: ["agent", "system", "konfiguracja", "status", "log", "permission", "auth", "user", "version", "backup", "restore", "schema", "quota"],
    }

    def parse(self, user_input: str) -> Tuple[IntentType, float]:
        text = user_input.lower()
        scores = {intent: 0 for intent in IntentType}
        for intent, keywords in self.KEYWORDS.items():
            for kw in keywords:
                if kw.lower() in text:
                    scores[intent] += 1
        total = sum(scores.values())
        if total == 0:
            return IntentType.ANALYTICAL, 0.3
        best = max(scores, key=scores.get)
        return best, round(min(scores[best] / max(total * 0.3, 1), 1.0), 2)


class FUKOScorer:
    """Scoring semantyczny — urgency, complexity, emotional load."""

    URGENCY_SIG = [("pilne", 3.0), ("awaria", 4.0), ("natychmiast", 4.0), ("crash", 3.5), ("nie dziala", 3.0), ("down", 3.0), ("asap", 2.5), ("teraz", 2.0), ("szybko", 1.5), ("emergency", 4.0), ("critical", 3.5)]
    COMPLEXITY_SIG = [("wszystkie", 1.5), ("kompleksow", 2.0), ("zlozon", 2.0), ("architektur", 1.5), ("system", 1.0), ("wieloetapow", 2.0), ("kompletny", 1.5), ("end-to-end", 2.0)]
    EMOTION_SIG = [("frustruj", 2.0), ("stres", 2.5), ("problem", 1.0), ("przeraza", 3.0), ("zaniepokoj", 2.0), ("wkurz", 2.0), ("desper", 2.5), ("strach", 2.5)]

    def score(self, text: str, intent: IntentType) -> Tuple[float, float, float]:
        t = text.lower()
        u = 5.0 + sum(b for s, b in self.URGENCY_SIG if s in t)
        c = 5.0 + sum(b for s, b in self.COMPLEXITY_SIG if s in t)
        e = sum(b for s, b in self.EMOTION_SIG if s in t)
        if intent == IntentType.CRITICAL:
            u = max(u, 8.0)
        return round(min(u, 10), 1), round(min(c, 10), 1), round(min(e, 10), 1)


class StyleSelector:
    def select(self, u: float, c: float, e: float, intent: IntentType) -> StyleMode:
        if u >= 9.0 or intent == IntentType.CRITICAL:
            return StyleMode.EMERGENCY
        if u >= 7.5:
            return StyleMode.SPRINT
        if intent == IntentType.CREATIVE and e < 5:
            return StyleMode.MUSE
        if intent == IntentType.REFLECTIVE or e > 6:
            return StyleMode.AUDITOR
        return StyleMode.GUARDIAN


class DecisionRouter:
    AGENTS = {
        IntentType.STRATEGIC: ["@ceo", "@strategist", "@market_analyst"],
        IntentType.OPERATIONAL: ["@system_admin", "@devops", "@executor"],
        IntentType.ANALYTICAL: ["@analyst", "@data_scientist", "@auditor"],
        IntentType.CREATIVE: ["@copywriter", "@designer", "@content_creator"],
        IntentType.CRITICAL: ["@emergency", "@system_admin", "@ceo"],
        IntentType.REFLECTIVE: ["@therapist", "@philosopher", "@auditor"],
        IntentType.ADMIN: ["@system_admin", "@security", "@devops"],
    }

    def route(self, intent: IntentType, style: StyleMode) -> Tuple[str, Priority, bool]:
        agents = self.AGENTS.get(intent, ["@system"])
        if intent == IntentType.CRITICAL:
            return agents[0], Priority.P0, False
        if intent in (IntentType.STRATEGIC, IntentType.OPERATIONAL):
            return agents[0], Priority.P1, True
        return agents[0], Priority.P2, True


class AntyhalucynatorFilter:
    """350+ reguł sanity check — uproszczona wersja core."""

    FORBIDDEN = [
        r"rm\s+-rf\s+/", r"mkfs\.\w+", r"dd\s+if=.*/dev/sd",
        r":\(\)\s*\{.*:\s*\|.*&.*\}.*;:", r"chmod\s+-R\s+777\s+/",
        r"wget.*\|\s*sh", r"curl.*\|\s*bash", r"eval\s*\(",
        r">\s*/dev/sda", r"shutdown\s+-h\s+now",
    ]

    def validate(self, decision: FUKODecision) -> Tuple[bool, str]:
        payload_str = json.dumps(decision.payload)
        for pattern in self.FORBIDDEN:
            if re.search(pattern, payload_str, re.IGNORECASE):
                return False, f"FORBIDDEN: {pattern}"
        if not decision.action or decision.action == "none":
            return False, "EMPTY_ACTION"
        ctx = decision.context
        if ctx.priority == Priority.P0 and ctx.intent != IntentType.CRITICAL and ctx.urgency_score < 8.0:
            return False, "P0_WITHOUT_CRITICAL"
        if ctx.urgency_score > 10 or ctx.complexity_score > 10:
            return False, "SCORE_OVERFLOW"
        return True, "PASSED"


class BeliefValidator:
    def __init__(self, belief_memory=None):
        self.memory = belief_memory

    def check(self, ctx: FUKOContext) -> List[str]:
        if not self.memory or not hasattr(self.memory, 'retrieve'):
            return []
        beliefs = self.memory.retrieve(f"{ctx.intent.value} {ctx.style.value}", top_k=3)
        return [b.get("content", "") for b in beliefs]


class OutputSynthesizer:
    def synthesize(self, decision: FUKODecision) -> Dict[str, Any]:
        ctx = decision.context
        return {
            "version": "2.0", "timestamp": datetime.now().isoformat(),
            "request_id": f"fuko_{int(time.time())}_{id(decision) % 10000}",
            "source": "kk1.fuko_flow_v2", "fuko_version": "2.0",
            "priority": ctx.priority.value,
            "intent": {"type": ctx.intent.value, "confidence": ctx.intent_confidence},
            "scoring": {"urgency": ctx.urgency_score, "complexity": ctx.complexity_score, "emotional_load": ctx.emotional_load},
            "style": {"mode": ctx.style.value, "p3_enabled": ctx.p3_enabled},
            "routing": {"target_agent": ctx.target_agent, "authenticate": ctx.priority == Priority.P0},
            "action": decision.action, "payload": decision.payload,
            "validation": {"antyhalucynator": decision.antyhalucynator_passed, "beliefs_checked": decision.beliefs_checked or [], "validated": decision.validated},
            "reasoning": ctx.reasoning,
        }


class FUKAFlowV2:
    """Glowny silnik FUKA-FLOW v2.0 — pipeline: Intent -> Score -> Style -> Route -> Validate -> Synthesize."""

    def __init__(self, belief_memory=None):
        self.parser = IntentParser()
        self.scorer = FUKOScorer()
        self.style_selector = StyleSelector()
        self.router = DecisionRouter()
        self.antyhalucynator = AntyhalucynatorFilter()
        self.belief_validator = BeliefValidator(belief_memory)
        self.synthesizer = OutputSynthesizer()
        self.stats = {"processed": 0, "rejected": 0, "total": 0, "avg_urgency": 0.0}

    def process(self, user_input: str) -> Dict[str, Any]:
        self.stats["total"] += 1

        intent, conf = self.parser.parse(user_input)
        urgency, complexity, emotional = self.scorer.score(user_input, intent)
        style = self.style_selector.select(urgency, complexity, emotional, intent)
        agent, priority, p3 = self.router.route(intent, style)

        ctx = FUKOContext(
            input_raw=user_input, intent=intent, intent_confidence=conf,
            urgency_score=urgency, complexity_score=complexity, emotional_load=emotional,
            style=style, priority=priority, target_agent=agent, p3_enabled=p3,
            reasoning=f"intent={intent.value}(conf={conf}), urgency={urgency}, style={style.value} -> {agent}",
            timestamp=datetime.now().isoformat(),
        )

        action, payload = self._generate_action(ctx)
        decision = FUKODecision(context=ctx, action=action, payload=payload, beliefs_checked=self.belief_validator.check(ctx))

        passed, reason = self.antyhalucynator.validate(decision)
        decision.antyhalucynator_passed = passed
        decision.validated = passed

        if not passed:
            self.stats["rejected"] += 1
            return {"version": "2.0", "timestamp": datetime.now().isoformat(), "source": "kk1.fuko_flow_v2", "status": "REJECTED", "reason": reason, "context": {"intent": ctx.intent.value, "urgency": ctx.urgency_score}}

        self.stats["processed"] += 1
        self.stats["avg_urgency"] = (self.stats["avg_urgency"] * (self.stats["processed"] - 1) + urgency) / self.stats["processed"]
        return self.synthesizer.synthesize(decision)

    def _generate_action(self, ctx: FUKOContext) -> Tuple[str, Dict]:
        actions = {
            IntentType.STRATEGIC: ("generate_strategy", {"deliverable": "strategy_doc", "sections": ["swot", "gtm", "positioning"]}),
            IntentType.OPERATIONAL: ("execute_command", {"command": "echo operational", "timeout": 30}),
            IntentType.ANALYTICAL: ("run_analysis", {"dataset": "auto", "metrics": ["conversion", "ctr", "cac"]}),
            IntentType.CREATIVE: ("generate_content", {"format": "auto", "variants": 3 if ctx.style == StyleMode.MUSE else 1}),
            IntentType.CRITICAL: ("emergency_response", {"action": "diagnose", "escalate_to": "@ceo"}),
            IntentType.REFLECTIVE: ("introspection", {"depth": "full", "output_format": "belief_update"}),
            IntentType.ADMIN: ("system_command", {"command": "status", "target": "all"}),
        }
        return actions.get(ctx.intent, ("unknown", {}))

    def get_stats(self) -> Dict[str, Any]:
        t = max(self.stats["total"], 1)
        return {"version": "2.0", **self.stats, "pass_rate": round(self.stats["processed"] / t * 100, 1)}
