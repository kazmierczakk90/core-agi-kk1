"""
KK1 Core v2.0 — Modular Cognitive-Strategic System for AI Agents
================================================================

Modules:
    fuko_flow_v2      — FUKA-FLOW v2.0 decision engine (Intent->Score->Style->Route->Validate->Synthesize)
    belief_memory     — Persistent belief storage + emotion traces with keyword-based retrieval
    agent_orchestrator — 47-agent orchestrator with state machine, heartbeat, task queue
    dashboard_api     — 5-panel dashboard (Agent Map, Decision Stream, Health, Belief Explorer, Dependencies)
    auto_improvement  — 5-stage closed-loop auto-improvement (OBSERVE->ANALYZE->LEARN->DEPLOY->VERIFY)
    protocol_engine   — KK1 Architecture Initialization protocol engine (5 commands, SIW manifest, System Graph)
    integrator        — KarolCoreV2 singleton integrating all modules

Usage:
    from modules import KarolCoreV2
    core = KarolCoreV2()
    result = core.process("Your request here")
"""

from .integrator import KarolCoreV2
from .fuko_flow_v2 import FUKAFlowV2, IntentType, StyleMode, Priority, FUKOContext, FUKODecision
from .belief_memory import BeliefMemory, Belief, EmotionTrace
from .agent_orchestrator import AgentOrchestrator, AgentState, AgentLayer, AuthLevel, TaskPriority
from .dashboard_api import DashboardAPI
from .auto_improvement import AutoImprovementFlow
from .protocol_engine import (
    ProtocolEngine,
    ModuleManifest,
    ClawPayload,
    CheckpointRecord,
    CheckpointManager,
    ProtocolEngineError,
    ValidationError,
    LayerError,
    AuthError,
    CheckpointError,
)

# W0 — Ingestion (graceful fallback)
try:
    from .w0_ingestion import DataIngestionEngine, IngestedData, SourceType, ExtractedEntities
except ImportError:
    DataIngestionEngine = None  # type: ignore[misc,assignment]
    IngestedData = None  # type: ignore[misc,assignment]
    SourceType = None  # type: ignore[misc,assignment]
    ExtractedEntities = None  # type: ignore[misc,assignment]

# W1 — Identity Core (graceful fallback)
try:
    from .w1_identity_core import (
        IdentityCoreEngine, IdentityResult, TaskClassification, ExecutionRoute,
    )
except ImportError:
    IdentityCoreEngine = None  # type: ignore[misc,assignment]
    IdentityResult = None  # type: ignore[misc,assignment]
    TaskClassification = None  # type: ignore[misc,assignment]
    ExecutionRoute = None  # type: ignore[misc,assignment]

# W4 — Probabilistic Engine (graceful fallback)
try:
    from .w4_fuko_prob import FukoProbEngine
except ImportError:
    FukoProbEngine = None  # type: ignore[misc,assignment]

# W5 — Emotional RAM (graceful fallback)
try:
    from .w5_fuko_ram import FukoRamEngine, EmotionalState, EmotionalMemory, MessageEmotionalContext
except ImportError:
    FukoRamEngine = None  # type: ignore[misc,assignment]
    EmotionalState = None  # type: ignore[misc,assignment]
    EmotionalMemory = None  # type: ignore[misc,assignment]
    MessageEmotionalContext = None  # type: ignore[misc,assignment]

# W6 — Meta Auditor (graceful fallback)
try:
    from .w6_meta_auditor import FukoAuditor, MetaDecisionEngine
except ImportError:
    FukoAuditor = None  # type: ignore[misc,assignment]
    MetaDecisionEngine = None  # type: ignore[misc,assignment]

# W2 — SDA Routing (UniversalSDAGenerator)
try:
    from .w2_routing import SDAGenerator, SDARouter, SDA_Rule, SDARoutingDecision
except ImportError:
    SDAGenerator = None  # type: ignore[misc,assignment]
    SDARouter = None  # type: ignore[misc,assignment]
    SDA_Rule = None  # type: ignore[misc,assignment]
    SDARoutingDecision = None  # type: ignore[misc,assignment]

__version__ = "2.0.0"
__author__ = "Karol-Core (KK1)"
__all__ = [
    "KarolCoreV2",
    "FUKAFlowV2",
    "IntentType",
    "StyleMode",
    "Priority",
    "FUKOContext",
    "FUKODecision",
    "BeliefMemory",
    "Belief",
    "EmotionTrace",
    "AgentOrchestrator",
    "AgentState",
    "AgentLayer",
    "AuthLevel",
    "TaskPriority",
    "DashboardAPI",
    "AutoImprovementFlow",
    "ProtocolEngine",
    "ModuleManifest",
    "ClawPayload",
    "CheckpointRecord",
    "CheckpointManager",
    "ProtocolEngineError",
    "ValidationError",
    "LayerError",
    "AuthError",
    "CheckpointError",
    # W0 — Ingestion
    "DataIngestionEngine",
    "IngestedData",
    "SourceType",
    "ExtractedEntities",
    # W1 — Identity Core
    "IdentityCoreEngine",
    "IdentityResult",
    "TaskClassification",
    "ExecutionRoute",
    # W2 — SDA Routing
    "SDAGenerator",
    "SDARouter",
    "SDA_Rule",
    "SDARoutingDecision",
    # W4 — Probabilistic Engine
    "FukoProbEngine",
    # W5 — Emotional RAM
    "FukoRamEngine",
    "EmotionalState",
    "EmotionalMemory",
    "MessageEmotionalContext",
    # W6 — Meta Auditor
    "FukoAuditor",
    "MetaDecisionEngine",
]
