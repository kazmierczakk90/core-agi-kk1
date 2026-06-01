#!/usr/bin/env python3
"""
KK1 Core v2.0 — Protocol Engine
================================
Silnik protokolu KK1 Architecture Initialization.

Implementuje System Protocol z 4-sekcyjna struktura SIW (Struktura
Implementacyjno-Wdrozeniowa) oraz 5 komend operacyjnych:
    /init-layer, /inject-context, /state-dump, /execute, /checkpoint

Kompatybilny z istniejacymi modulami:
    - fuko_flow_v2 (FUKAFlowV2)
    - belief_memory (BeliefMemory)
    - agent_orchestrator (AgentOrchestrator)
    - integrator (KarolCoreV2)

Usage:
    from modules.protocol_engine import ProtocolEngine, ModuleManifest
    engine = ProtocolEngine(orchestrator=orc, belief_memory=mem)
    engine.init_layer("W4")
    engine.register_manifest(manifest_dict)
    dump = engine.state_dump()
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, asdict, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union

# ---------------------------------------------------------------------------
# STALE SYSTEMOWE
# ---------------------------------------------------------------------------

VALID_LAYERS: List[str] = [f"W{i}" for i in range(7)]
LAYER_NAMES: Dict[str, str] = {
    "W0": "Surowe dane",
    "W1": "Tozsamosc",
    "W2": "Systemy",
    "W3": "Potencjal",
    "W4": "Decyzje",
    "W5": "Pamiec",
    "W6": "Meta-ewolucja",
}
LAYER_DESCRIPTIONS: Dict[str, str] = {
    "W0": "Data ingestion — zbiory surowych danych wejsciowych",
    "W1": "Identity i autentykacja — tozsamosc agentow, auth FUKO-AUTH",
    "W2": "Orchestracja i agenci — maszyna stanow, task queue, health",
    "W3": "Capability i skills — potencjal wykonawczy, kompetencje",
    "W4": "Decyzje — FUKO-FLOW v2, routing, priorytetyzacja",
    "W5": "Pamiec dlugoterminowa — BeliefMemory, emotion traces, kontekst",
    "W6": "Meta-ewolucja — auto-improvement, protokol, checkpointy",
}
VALID_STATUSES: List[str] = ["draft", "active", "deprecated", "frozen"]
VALID_AUTH_LEVELS: List[str] = ["root", "rewizyjny", "tymczasowy"]
LAYER_REGEX = re.compile(r"^W[0-6]$")
SEMVER_REGEX = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)

# Mapowanie warstw W0-W6 na warstwy agentow (AgentLayer)
LAYER_TO_AGENT_LAYER: Dict[str, List[str]] = {
    "W0": ["poznawcza"],
    "W1": ["systemowa"],
    "W2": ["systemowa"],
    "W3": ["wykonawcza"],
    "W4": ["strategiczna"],
    "W5": ["emocjonalna", "poznawcza"],
    "W6": ["strategiczna"],
}

# Priorytety 6D — domyslne wagi
DEFAULT_6D_WEIGHTS: Dict[str, float] = {
    "dzwignia": 0.25,
    "monopol_wiedzy": 0.20,
    "compound_effect": 0.20,
    "ekosystem": 0.15,
    "dane": 0.10,
    "aktywa": 0.10,
}


# ---------------------------------------------------------------------------
# WYJATKI
# ---------------------------------------------------------------------------

class ProtocolEngineError(Exception):
    """Bazowy wyjatek silnika protokolu."""


class ValidationError(ProtocolEngineError):
    """Blad walidacji manifestu lub danych wejsciowych."""


class LayerError(ProtocolEngineError):
    """Blad zwiazany z warstwa poznawcza."""


class AuthError(ProtocolEngineError):
    """Blad autoryzacji — niewystarczajacy poziom dostepu."""


class CheckpointError(ProtocolEngineError):
    """Blad tworzenia lub przywracania checkpointu."""


# ---------------------------------------------------------------------------
# DATA CLASSES — Struktura SIW
# ---------------------------------------------------------------------------

@dataclass
class ModuleManifest:
    """4-sekcyjny manifest modulu (SIW — Struktura Implementacyjno-Wdrozeniowa).

    Kazdy modul wdrazany do systemu KK1 MUSI miec wszystkie 4 sekcje:
        [METADATA], [BEHAVIOR_KERNEL], [CONTEXT_ANCHOR], [CLAW_INTERACTION]

    Attributes:
        metadata:         Pola identyfikacyjne (layer, module_id, agent_id, status, ...).
        behavior_kernel:  Rdzen behawioralny — CO modul robi, JAK decyduje, JAKIE ograniczenia.
        context_anchor:   Klucze BeliefMemory wymagane do dzialania modulu.
        claw_interaction: Instrukcje dla Kimi Claw (JSON-executable).
    """
    metadata: Dict[str, Any]
    behavior_kernel: str
    context_anchor: List[str]
    claw_interaction: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        """Serializuje manifest do slownika."""
        return {
            "metadata": self.metadata,
            "behavior_kernel": self.behavior_kernel,
            "context_anchor": self.context_anchor,
            "claw_interaction": self.claw_interaction,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ModuleManifest":
        """Deserializuje manifest ze slownika."""
        return cls(
            metadata=data.get("metadata", {}),
            behavior_kernel=data.get("behavior_kernel", ""),
            context_anchor=data.get("context_anchor", []),
            claw_interaction=data.get("claw_interaction", {}),
        )


@dataclass
class ClawPayload:
    """Struktura czystego JSON CLAW_INTERACTION dla Kimi Claw.

    Attributes:
        claw_directive:   Komenda do wykonania na Debianie.
        target_path:      Sciezka na Debianie.
        payload:          Dane przekazane do Claw.
        auth_level:       Poziom autoryzacji (root/rewizyjny/tymczasowy).
        rollback_capable: Czy mozna cofnac operacje.
    """
    claw_directive: str
    target_path: str
    payload: Dict[str, Any]
    auth_level: str
    rollback_capable: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "claw_directive": self.claw_directive,
            "target_path": self.target_path,
            "payload": self.payload,
            "auth_level": self.auth_level,
            "rollback_capable": self.rollback_capable,
        }


@dataclass
class CheckpointRecord:
    """Rekord punktu przywracania.

    Attributes:
        checkpoint_id: Unikalne ID checkpointu.
        timestamp:     Czas utworzenia (ISO 8601).
        db_snapshot:   Sciezka do kopii SQLite DB.
        config_yaml:   Sciezka do kopii config YAML.
        module_manifests: Sciezka do eksportu manifestow.
        integrity_hash: Hash SHA-256 weryfikujacy spojnosc.
    """
    checkpoint_id: str
    timestamp: str
    db_snapshot: str
    config_yaml: str
    module_manifests: str
    integrity_hash: str


# ---------------------------------------------------------------------------
# CHECKPOINT MANAGER (wbudowany — nie wymaga zewnetrznego modulu)
# ---------------------------------------------------------------------------

class CheckpointManager:
    """Menedzer checkpointow — tworzy spojne snapshoty systemu.

    Odpowiada za:
        - Kopiowanie plikow SQLite (belief_memory.db, orchestrator.db)
        - Eksport config YAML
        - Eksport manifestow modulow
        - Weryfikacje integralnosci (SHA-256)
    """

    def __init__(self, checkpoint_dir: str = None):
        if checkpoint_dir is None:
            checkpoint_dir = os.path.join(
                os.path.expanduser("~"), ".kk1-core-v2", "checkpoints"
            )
        self.checkpoint_dir = checkpoint_dir
        os.makedirs(checkpoint_dir, exist_ok=True)

    def create_checkpoint(
        self,
        db_paths: List[str],
        config_path: Optional[str] = None,
        manifests: Optional[List[Dict]] = None,
    ) -> CheckpointRecord:
        """Tworzy pelny checkpoint systemu.

        Args:
            db_paths:      Lista sciezek do plikow SQLite do skopiowania.
            config_path:   Sciezka do pliku konfiguracyjnego YAML.
            manifests:     Lista zarejestrowanych manifestow modulow.

        Returns:
            CheckpointRecord z metadanymi snapshotu.

        Raises:
            CheckpointError: Gdy nie uda sie utworzyc checkpointu.
        """
        checkpoint_id = f"cp_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        cp_dir = os.path.join(self.checkpoint_dir, checkpoint_id)

        try:
            os.makedirs(cp_dir, exist_ok=True)
        except OSError as exc:
            raise CheckpointError(f"Nie mozna utworzyc katalogu checkpoint: {exc}")

        timestamp = datetime.now().isoformat()

        # Kopiuj pliki SQLite
        db_snapshot_dir = os.path.join(cp_dir, "databases")
        os.makedirs(db_snapshot_dir, exist_ok=True)
        copied_dbs: List[str] = []
        for db_path in db_paths:
            if db_path and os.path.isfile(db_path):
                basename = os.path.basename(db_path)
                dest = os.path.join(db_snapshot_dir, basename)
                self._copy_file(db_path, dest)
                copied_dbs.append(dest)

        db_snapshot_path = db_snapshot_dir if copied_dbs else ""

        # Eksport config YAML
        config_dest = ""
        if config_path and os.path.isfile(config_path):
            config_dest = os.path.join(cp_dir, "config.yaml")
            self._copy_file(config_path, config_dest)

        # Eksport manifestow
        manifests_dest = os.path.join(cp_dir, "module_manifests.json")
        with open(manifests_dest, "w", encoding="utf-8") as fh:
            json.dump(manifests or [], fh, indent=2, ensure_ascii=False)

        # Hash integralnosci
        integrity = self._compute_integrity(cp_dir)

        # Meta
        meta_path = os.path.join(cp_dir, "checkpoint.meta.json")
        meta = {
            "checkpoint_id": checkpoint_id,
            "timestamp": timestamp,
            "db_snapshot": db_snapshot_path,
            "config_yaml": config_dest,
            "module_manifests": manifests_dest,
            "integrity_hash": integrity,
            "source_dbs": db_paths,
        }
        with open(meta_path, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, indent=2, ensure_ascii=False)

        return CheckpointRecord(
            checkpoint_id=checkpoint_id,
            timestamp=timestamp,
            db_snapshot=db_snapshot_path,
            config_yaml=config_dest,
            module_manifests=manifests_dest,
            integrity_hash=integrity,
        )

    def list_checkpoints(self) -> List[Dict[str, Any]]:
        """Zwraca liste istniejacych checkpointow.

        Returns:
            Lista slownikow z metadanymi checkpointow.
        """
        results: List[Dict[str, Any]] = []
        if not os.path.isdir(self.checkpoint_dir):
            return results
        for name in sorted(os.listdir(self.checkpoint_dir)):
            meta_path = os.path.join(self.checkpoint_dir, name, "checkpoint.meta.json")
            if os.path.isfile(meta_path):
                try:
                    with open(meta_path, "r", encoding="utf-8") as fh:
                        meta = json.load(fh)
                    results.append(meta)
                except (json.JSONDecodeError, OSError):
                    continue
        return results

    def verify_checkpoint(self, checkpoint_id: str) -> bool:
        """Weryfikuje integralnosc checkpointu przez porownanie hashy.

        Args:
            checkpoint_id: ID checkpointu do weryfikacji.

        Returns:
            True jesli checkpoint jest spojny, False w przeciwnym razie.
        """
        meta_path = os.path.join(self.checkpoint_dir, checkpoint_id, "checkpoint.meta.json")
        if not os.path.isfile(meta_path):
            return False
        try:
            with open(meta_path, "r", encoding="utf-8") as fh:
                meta = json.load(fh)
            stored_hash = meta.get("integrity_hash", "")
            cp_dir = os.path.join(self.checkpoint_dir, checkpoint_id)
            current_hash = self._compute_integrity(cp_dir)
            return stored_hash == current_hash
        except (OSError, KeyError):
            return False

    @staticmethod
    def _copy_file(src: str, dst: str) -> None:
        """Kopiuje plik binarnie (bez zewnetrznych zaleznosci)."""
        with open(src, "rb") as fsrc:
            data = fsrc.read()
        with open(dst, "wb") as fdst:
            fdst.write(data)

    @staticmethod
    def _compute_integrity(directory: str) -> str:
        """Liczymy SHA-256 po posortowanej liscie plikow w katalogu."""
        hasher = hashlib.sha256()
        file_list: List[str] = []
        for root, _dirs, files in os.walk(directory):
            for fname in sorted(files):
                file_list.append(os.path.join(root, fname))
        for fpath in sorted(file_list):
            hasher.update(os.path.relpath(fpath, directory).encode("utf-8"))
            try:
                with open(fpath, "rb") as fh:
                    while True:
                        chunk = fh.read(65536)
                        if not chunk:
                            break
                        hasher.update(chunk)
            except OSError:
                hasher.update(b"<unreadable>")
        return hasher.hexdigest()


# ---------------------------------------------------------------------------
# GLOWNA KLASA — ProtocolEngine
# ---------------------------------------------------------------------------

class ProtocolEngine:
    """Silnik protokolu KK1 Architecture Initialization.

    Implementuje 5 komend operacyjnych, walidacje manifestow SIW,
    System Graph, wektory tarcia, otwarte petle decyzyjne oraz
    priorytety 6D z asymetryczna przewaga.

    Kompatybilny z istniejacymi modulami KK1 przez opcjonalne
    dependency injection (orchestrator, belief_memory).

    Args:
        orchestrator:       Instancja AgentOrchestrator (opcjonalna).
        belief_memory:      Instancja BeliefMemory (opcjonalna).
        checkpoint_manager: Instancja CheckpointManager (opcjonalna).
        db_path:            Sciezka do SQLite z manifestami modulow.
    """

    def __init__(
        self,
        orchestrator: Any = None,
        belief_memory: Any = None,
        checkpoint_manager: Optional[CheckpointManager] = None,
        db_path: Optional[str] = None,
    ):
        self.orchestrator = orchestrator
        self.belief_memory = belief_memory
        self.checkpoint_manager = checkpoint_manager or CheckpointManager()

        if db_path is None:
            db_path = os.path.join(
                os.path.expanduser("~"), ".kk1-core-v2", "protocol_engine.db"
            )
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)

        self._init_db()
        self._audit_log: List[Dict[str, Any]] = []
        self._open_loops: List[Dict[str, Any]] = []
        self._friction_vectors: List[Dict[str, Any]] = []
        self._6d_priorities: Dict[str, float] = dict(DEFAULT_6D_WEIGHTS)
        self._layer_active_filters: Dict[str, List[str]] = self._default_layer_filters()

    # =====================================================================
    # INICJALIZACJA BAZY DANYCH
    # =====================================================================

    def _init_db(self) -> None:
        """Tworzy schemat SQLite — tabela modules_manifests oraz audit_log."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS modules_manifests (
                    module_id TEXT PRIMARY KEY,
                    layer TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    version TEXT NOT NULL,
                    dependencies TEXT DEFAULT '[]',
                    checksum TEXT NOT NULL,
                    behavior_kernel TEXT NOT NULL,
                    context_anchor TEXT DEFAULT '[]',
                    claw_interaction TEXT DEFAULT '{}',
                    registered_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    command TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    params TEXT DEFAULT '{}',
                    result_status TEXT NOT NULL,
                    details TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS context_injections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    node TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT NOT NULL,
                    keywords TEXT DEFAULT '[]',
                    categories TEXT DEFAULT '[]',
                    injected_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_manifest_layer
                    ON modules_manifests(layer)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_audit_timestamp
                    ON audit_log(timestamp)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_context_node
                    ON context_injections(node)
            """)
            conn.commit()

    # =====================================================================
    # 5 KOMEND OPERACYJNYCH
    # =====================================================================

    def init_layer(self, layer: str) -> Dict[str, Any]:
        """Komenda /init-layer — aktywacja/rekonfiguracja warstwy W0-W6.

        Zwraca liste agentow przypisanych do warstwy oraz aktywne filtry
        analityczne. Warstwa jest walidowana regexem ^W[0-6]$.

        Args:
            layer: Identyfikator warstwy (W0-W6).

        Returns:
            Slownik z polami: layer, layer_name, description, agents, filters, status.

        Raises:
            ValidationError: Gdy warstwa nie pasuje do W[0-6].
        """
        if not LAYER_REGEX.match(layer):
            raise ValidationError(
                f"Nieprawidlowa warstwa: '{layer}'. Oczekiwano W0-W6."
            )

        # Pobierz agentow z orchestratora jesli dostepny
        agents: List[Dict[str, Any]] = []
        if self.orchestrator is not None and hasattr(self.orchestrator, "list_agents"):
            agent_layers = LAYER_TO_AGENT_LAYER.get(layer, [])
            for al in agent_layers:
                try:
                    layer_agents = self.orchestrator.list_agents(layer=al)
                    agents.extend(layer_agents)
                except Exception:
                    continue

        # Filtry analityczne dla warstwy
        filters = self._layer_active_filters.get(layer, [])

        result = {
            "layer": layer,
            "layer_name": LAYER_NAMES.get(layer, "Nieznana"),
            "description": LAYER_DESCRIPTIONS.get(layer, ""),
            "agents": agents,
            "agent_count": len(agents),
            "filters": filters,
            "status": "active",
            "timestamp": datetime.now().isoformat(),
        }

        self._log_audit("/init-layer", "@system-admin", {"layer": layer}, "ok")
        return result

    def inject_context(
        self, node: str, content: str, source: str = "manual"
    ) -> Dict[str, Any]:
        """Komenda /inject-context — wstrzykiwanie danych do pamieci dlugoterminowej.

        Przeprowadza ekstrakcje semantyczna (slowa kluczowe, kategorie)
        i aktualizuje System Graph. Opcjonalnie zapisuje do BeliefMemory.

        Args:
            node:    Nazwa wezla pamieci (np. "fuko_weights").
            content: Tresc wstrzykiwanego kontekstu.
            source:  Zrodlo kontekstu (domyslnie "manual").

        Returns:
            Slownik z polami: node, keywords, categories, stored, source, timestamp.
        """
        keywords = self._extract_keywords(content)
        categories = self._infer_categories(content)

        # Zapis do lokalnej tabeli context_injections
        now = datetime.now().isoformat()
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO context_injections
                    (node, content, source, keywords, categories, injected_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (node, content, source, json.dumps(keywords), json.dumps(categories), now),
            )
            conn.commit()

        # Opcjonalnie zapisz do BeliefMemory
        stored_belief = False
        if self.belief_memory is not None and hasattr(self.belief_memory, "store_belief"):
            try:
                self.belief_memory.store_belief(
                    content=f"[{node}] {content[:200]}",
                    confidence=0.8,
                    source=f"inject_context:{source}",
                    category=node,
                    tags=keywords + categories,
                )
                stored_belief = True
            except Exception:
                stored_belief = False

        result = {
            "node": node,
            "keywords": keywords,
            "categories": categories,
            "stored": True,
            "stored_to_belief_memory": stored_belief,
            "source": source,
            "timestamp": now,
        }

        self._log_audit(
            "/inject-context", "@system-admin", {"node": node, "source": source}, "ok"
        )
        return result

    def state_dump(self) -> Dict[str, Any]:
        """Komenda /state-dump — pelny zrzut stanu systemu.

        Zwraca otwarte petle decyzyjne, wektory tarcia (friction),
        priorytety 6D, zarejestrowane moduly oraz stan agentow.

        Returns:
            Strukturyzowany slownik z kompletnym stanem systemu.
        """
        now = datetime.now().isoformat()

        # Odswiez dane z zaleznosci
        self._refresh_open_loops()
        self._refresh_friction_vectors()

        modules = self.get_registered_modules()
        agents: List[Dict[str, Any]] = []
        if self.orchestrator is not None and hasattr(self.orchestrator, "check_health"):
            try:
                agents = self.orchestrator.check_health()
            except Exception:
                agents = []

        # BeliefMemory summary
        memory_summary: Dict[str, Any] = {}
        if self.belief_memory is not None and hasattr(self.belief_memory, "get_memory_summary"):
            try:
                memory_summary = self.belief_memory.get_memory_summary()
            except Exception:
                memory_summary = {}

        result = {
            "timestamp": now,
            "system": {
                "protocol_engine_version": "2.0.0",
                "db_path": self.db_path,
                "registered_modules": len(modules),
            },
            "open_loops": self._open_loops,
            "open_loops_count": len(self._open_loops),
            "friction_vectors": self._friction_vectors,
            "friction_count": len(self._friction_vectors),
            "priorytety_6d": self.get_6d_priorities(),
            "modules": modules,
            "agents_health": agents,
            "memory_summary": memory_summary,
            "audit_log_last_5": self._get_recent_audit(5),
        }

        self._log_audit("/state-dump", "@system-admin", {}, "ok")
        return result

    def execute(self, action_id: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Komenda /execute — autoryzacja wykonania przez Kimi Claw.

        Generuje czysty JSON z instrukcjami dla Claw, sprawdza auth_level
        agenta i loguje do audit trail. Wymaga zarejestrowanego manifestu
        z CLAW_INTERACTION.

        Args:
            action_id: Identyfikator akcji (module_id lub nazwa komendy).
            params:    Opcjonalne parametry nadpisujace domyslne z manifestu.

        Returns:
            Slownik z polami: status, claw_json, auth_level, action_id, timestamp.

        Raises:
            AuthError: Gdy poziom autoryzacji jest niewystarczajacy.
            ValidationError: Gdy akcja nie istnieje w rejestrze.
        """
        params = params or {}

        # Sprawdz czy istnieje manifest dla tej akcji
        manifest_row = self._get_manifest_by_module_id(action_id)
        if manifest_row is None:
            # Proba utworzenia generycznej akcji
            claw_json = self._build_generic_claw_json(action_id, params)
            auth_level = params.get("auth_level", "tymczasowy")
        else:
            claw_data = json.loads(manifest_row.get("claw_interaction", "{}"))
            auth_level = claw_data.get("auth_level", "tymczasowy")
            # Nadpisz parametrami
            claw_data["payload"] = {**claw_data.get("payload", {}), **params}
            claw_json = self.parse_claw_json({
                "metadata": {
                    "module_id": manifest_row["module_id"],
                    "agent_id": manifest_row["agent_id"],
                },
                "claw_interaction": claw_data,
            })

        # Walidacja auth_level
        if auth_level not in VALID_AUTH_LEVELS:
            raise ValidationError(f"Nieprawidlowy auth_level: '{auth_level}'")

        # Sprawdz czy agent ma wystarczajacy poziom (root > rewizyjny > tymczasowy)
        if not self._check_auth_sufficient(auth_level):
            raise AuthError(
                f"Niewystarczajacy poziom autoryzacji: wymagano '{auth_level}'"
            )

        self._log_audit(
            "/execute",
            manifest_row.get("agent_id", "@system-admin") if manifest_row else "@system-admin",
            {"action_id": action_id, "auth_level": auth_level},
            "authorized",
        )

        return {
            "status": "authorized",
            "claw_json": claw_json,
            "auth_level": auth_level,
            "action_id": action_id,
            "timestamp": datetime.now().isoformat(),
        }

    def checkpoint(self) -> Dict[str, Any]:
        """Komenda /checkpoint — tworzenie punktu przywracania.

        Deleguje do CheckpointManager. Tworzy snapshot: SQLite DB,
        config YAML, manifest modulow.

        Returns:
            Slownik z metadanymi checkpointu.

        Raises:
            CheckpointError: Gdy nie uda sie utworzyc checkpointu.
        """
        db_paths: List[str] = [self.db_path]
        if self.belief_memory is not None:
            bm_path = getattr(self.belief_memory, "db_path", None)
            if bm_path:
                db_paths.append(bm_path)
        if self.orchestrator is not None:
            orc_path = getattr(self.orchestrator, "db_path", None)
            if orc_path:
                db_paths.append(orc_path)

        config_path: Optional[str] = None
        config_dir = os.path.join(os.path.dirname(self.db_path), "config")
        if os.path.isdir(config_dir):
            candidates = [
                os.path.join(config_dir, f)
                for f in os.listdir(config_dir)
                if f.endswith((".yaml", ".yml", ".json"))
            ]
            if candidates:
                config_path = candidates[0]

        manifests = self.get_registered_modules()

        try:
            record = self.checkpoint_manager.create_checkpoint(
                db_paths=list(set(db_paths)),
                config_path=config_path,
                manifests=manifests,
            )
        except CheckpointError:
            raise

        self._log_audit("/checkpoint", "@system-admin", {}, "ok")

        return {
            "status": "created",
            "checkpoint_id": record.checkpoint_id,
            "timestamp": record.timestamp,
            "db_snapshot": record.db_snapshot,
            "config_yaml": record.config_yaml,
            "module_manifests": record.module_manifests,
            "integrity_hash": record.integrity_hash,
        }

    # =====================================================================
    # WALIDACJA I PARSOWANIE
    # =====================================================================

    def validate_manifest(self, manifest: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """Waliduje manifest modulu zgodnie ze struktura SIW (4 sekcje).

        Sprawdza obecnosc i poprawnosc wszystkich wymaganych pol
        METADATA, BEHAVIOR_KERNEL, CONTEXT_ANCHOR oraz CLAW_INTERACTION.

        Args:
            manifest: Slownik manifestu do walidacji.

        Returns:
            Krotka (is_valid, list_of_errors).
        """
        errors: List[str] = []

        # --- [METADATA] ---
        metadata = manifest.get("metadata")
        if not isinstance(metadata, dict):
            errors.append("[METADATA] brak lub nieprawidlowy typ (oczekiwano dict)")
            metadata = {}

        layer = metadata.get("layer", "")
        if layer not in VALID_LAYERS:
            errors.append(f"[METADATA] layer='{layer}' nie jest w {VALID_LAYERS}")

        module_id = metadata.get("module_id", "")
        if not module_id or not isinstance(module_id, str):
            errors.append("[METADATA] module_id jest wymagane (niepusty string)")

        agent_id = metadata.get("agent_id", "")
        if not agent_id or not isinstance(agent_id, str):
            errors.append("[METADATA] agent_id jest wymagane (niepusty string)")

        status = metadata.get("status", "")
        if status not in VALID_STATUSES:
            errors.append(f"[METADATA] status='{status}' nie jest w {VALID_STATUSES}")

        version = metadata.get("version", "")
        if not SEMVER_REGEX.match(version):
            errors.append(f"[METADATA] version='{version}' nie jest semantycznym wersjonowaniem")

        dependencies = metadata.get("dependencies", [])
        if not isinstance(dependencies, list):
            errors.append("[METADATA] dependencies musi byc lista")

        # --- [BEHAVIOR_KERNEL] ---
        behavior = manifest.get("behavior_kernel", "")
        if not isinstance(behavior, str):
            errors.append("[BEHAVIOR_KERNEL] musi byc stringiem")
        elif len(behavior) < 50:
            errors.append(f"[BEHAVIOR_KERNEL] za krotki ({len(behavior)} znakow, min 50)")
        elif len(behavior) > 5000:
            errors.append(f"[BEHAVIOR_KERNEL] za dlugi ({len(behavior)} znakow, max 5000)")

        # --- [CONTEXT_ANCHOR] ---
        anchors = manifest.get("context_anchor", [])
        if not isinstance(anchors, list):
            errors.append("[CONTEXT_ANCHOR] musi byc lista stringow")
        elif not all(isinstance(a, str) for a in anchors):
            errors.append("[CONTEXT_ANCHOR] wszystkie elementy musza byc stringami")

        # --- [CLAW_INTERACTION] ---
        claw = manifest.get("claw_interaction", {})
        if not isinstance(claw, dict):
            errors.append("[CLAW_INTERACTION] musi byc slownikiem")
        else:
            if "claw_directive" not in claw:
                errors.append("[CLAW_INTERACTION] brak pole 'claw_directive'")
            if "target_path" not in claw:
                errors.append("[CLAW_INTERACTION] brak pole 'target_path'")
            auth_lvl = claw.get("auth_level", "")
            if auth_lvl not in VALID_AUTH_LEVELS:
                errors.append(
                    f"[CLAW_INTERACTION] auth_level='{auth_lvl}' nie jest w {VALID_AUTH_LEVELS}"
                )
            if not isinstance(claw.get("rollback_capable", False), bool):
                errors.append("[CLAW_INTERACTION] rollback_capable musi byc bool")

        # --- Checksum (rekalkulacja) ---
        if isinstance(behavior, str) and behavior:
            expected_checksum = hashlib.sha256(behavior.encode("utf-8")).hexdigest()
            stored_checksum = metadata.get("checksum", "")
            if stored_checksum and stored_checksum != expected_checksum:
                errors.append(
                    f"[METADATA] checksum niezgodny: spodziewano {expected_checksum[:16]}..., "
                    f"otrzymano {stored_checksum[:16]}..."
                )

        return len(errors) == 0, errors

    def parse_claw_json(self, manifest: Dict[str, Any]) -> Dict[str, Any]:
        """Generuje czysty JSON CLAW_INTERACTION dla Kimi Claw.

        Na podstawie manifestu modulu tworzy znormalizowany slownik
        z instrukcjami wykonawczymi. Waliduje auth_level i payload.

        Args:
            manifest: Slownik manifestu z sekcja 'claw_interaction'.

        Returns:
            Czysty slownik JSON gotowy do serializacji i wyslania do Claw.

        Raises:
            ValidationError: Gdy manifest nie zawiera validnego CLAW_INTERACTION.
        """
        claw_raw = manifest.get("claw_interaction", {})
        if not isinstance(claw_raw, dict):
            raise ValidationError("CLAW_INTERACTION musi byc slownikiem")

        auth_level = claw_raw.get("auth_level", "tymczasowy")
        if auth_level not in VALID_AUTH_LEVELS:
            raise ValidationError(f"Nieprawidlowy auth_level: '{auth_level}'")

        module_id = manifest.get("metadata", {}).get("module_id", "unknown")
        agent_id = manifest.get("metadata", {}).get("agent_id", "@system")

        payload = claw_raw.get("payload", {})
        # Sanity-check payload — wymus czyste typy JSON
        try:
            payload = json.loads(json.dumps(payload, ensure_ascii=False))
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValidationError(f"Payload nie jest serializowalny do JSON: {exc}")

        result = {
            "version": "2.0",
            "protocol": "KK1-CLAW-v2",
            "module_id": module_id,
            "agent_id": agent_id,
            "claw_directive": claw_raw.get("claw_directive", ""),
            "target_path": claw_raw.get("target_path", ""),
            "payload": payload,
            "auth_level": auth_level,
            "rollback_capable": bool(claw_raw.get("rollback_capable", False)),
            "timestamp": datetime.now().isoformat(),
            "execution_id": f"claw_{int(time.time())}_{uuid.uuid4().hex[:6]}",
        }
        return result

    # =====================================================================
    # SYSTEM GRAPH I REJESTRACJA MODULOW
    # =====================================================================

    def register_manifest(self, manifest: Dict[str, Any]) -> str:
        """Rejestruje manifest modulu w bazie SQLite.

        Przed rejestracja przeprowadza pelna walidacje SIW.
        Automatycznie oblicza SHA-256 z behavior_kernel.

        Args:
            manifest: Slownik manifestu z 4 sekcjami SIW.

        Returns:
            module_id zarejestrowanego modulu.

        Raises:
            ValidationError: Gdy manifest nie przechodzi walidacji.
        """
        is_valid, errors = self.validate_manifest(manifest)
        if not is_valid:
            raise ValidationError(f"Manifest invalid: {'; '.join(errors)}")

        metadata = manifest["metadata"]
        behavior = manifest["behavior_kernel"]
        checksum = hashlib.sha256(behavior.encode("utf-8")).hexdigest()

        module_id = metadata["module_id"]
        now = datetime.now().isoformat()

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO modules_manifests
                    (module_id, layer, agent_id, status, version, dependencies,
                     checksum, behavior_kernel, context_anchor, claw_interaction,
                     registered_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    module_id,
                    metadata.get("layer", ""),
                    metadata.get("agent_id", ""),
                    metadata.get("status", ""),
                    metadata.get("version", ""),
                    json.dumps(metadata.get("dependencies", [])),
                    checksum,
                    behavior,
                    json.dumps(manifest.get("context_anchor", [])),
                    json.dumps(manifest.get("claw_interaction", {})),
                    now,
                    now,
                ),
            )
            conn.commit()

        self._log_audit("register_manifest", metadata.get("agent_id", "@unknown"), {"module_id": module_id}, "ok")
        return module_id

    def get_registered_modules(self) -> List[Dict[str, Any]]:
        """Zwraca wszystkie zarejestrowane moduly z bazy SQLite.

        Returns:
            Lista slownikow reprezentujacych manifesty modulow.
        """
        modules: List[Dict[str, Any]] = []
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM modules_manifests ORDER BY layer, module_id"
            ).fetchall()
            for row in rows:
                modules.append(self._row_to_manifest_dict(dict(row)))
        return modules

    def get_module_by_layer(self, layer: str) -> List[Dict[str, Any]]:
        """Zwraca moduly przypisane do wskazanej warstwy W0-W6.

        Args:
            layer: Identyfikator warstwy (W0-W6).

        Returns:
            Lista manifestow modulow z danej warstwy.

        Raises:
            ValidationError: Gdy warstwa jest nieprawidlowa.
        """
        if not LAYER_REGEX.match(layer):
            raise ValidationError(f"Nieprawidlowa warstwa: '{layer}'")

        modules: List[Dict[str, Any]] = []
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM modules_manifests WHERE layer = ? ORDER BY module_id",
                (layer,),
            ).fetchall()
            for row in rows:
                modules.append(self._row_to_manifest_dict(dict(row)))
        return modules

    def get_system_graph(self) -> Dict[str, Any]:
        """Zwraca Graf Systemu — wszystkie moduly i ich relacje zaleznosci.

        Buduje graf zaleznosci pomiedzy zarejestrowanymi modulami
        oraz mapowanie warstw W0-W6.

        Returns:
            Slownik z polami: nodes, edges, layer_map, stats.
        """
        modules = self.get_registered_modules()

        nodes: List[Dict[str, Any]] = []
        edges: List[Dict[str, str]] = []
        layer_map: Dict[str, List[str]] = {w: [] for w in VALID_LAYERS}

        for mod in modules:
            mid = mod["metadata"]["module_id"]
            layer = mod["metadata"]["layer"]
            nodes.append({
                "id": mid,
                "layer": layer,
                "status": mod["metadata"]["status"],
                "agent_id": mod["metadata"]["agent_id"],
                "version": mod["metadata"]["version"],
            })
            layer_map.setdefault(layer, []).append(mid)

            deps = mod["metadata"].get("dependencies", [])
            for dep in deps:
                edges.append({"from": mid, "to": dep, "type": "depends_on"})

        # Dodaj krawedzie warstw (W0 -> W1 -> ... -> W6)
        for i in range(len(VALID_LAYERS) - 1):
            edges.append({
                "from": f"layer:{VALID_LAYERS[i]}",
                "to": f"layer:{VALID_LAYERS[i + 1]}",
                "type": "layer_flow",
            })

        return {
            "nodes": nodes,
            "edges": edges,
            "layer_map": layer_map,
            "stats": {
                "total_modules": len(nodes),
                "total_edges": len(edges),
                "layers_with_modules": sum(1 for v in layer_map.values() if v),
            },
            "timestamp": datetime.now().isoformat(),
        }

    # =====================================================================
    # ANALIZA SYSTEMU — Friction, Open Loops, 6D
    # =====================================================================

    def get_friction_vectors(self) -> List[Dict[str, Any]]:
        """Identyfikuje wektory tarcia (friction) w systemie.

        Analizuje: zaleznosci cykliczne, nieaktywnych agentow,
        przestarzale moduly, niespojne dane w pamieci.

        Returns:
            Lista wektorow tarcia z opisem, typem i sugerowana naprawa.
        """
        vectors: List[Dict[str, Any]] = []
        modules = self.get_registered_modules()

        # Tarcie 1: Moduly w statusie 'deprecated' lub 'draft'
        for mod in modules:
            status = mod["metadata"]["status"]
            if status in ("deprecated", "draft"):
                vectors.append({
                    "type": "module_status",
                    "severity": "medium" if status == "draft" else "high",
                    "source": mod["metadata"]["module_id"],
                    "description": f"Modul '{mod['metadata']['module_id']}' ma status '{status}'",
                    "suggested_fix": f"Przejdz na /init-layer {mod['metadata']['layer']} lub aktywuj modul",
                })

        # Tarcie 2: Brakujace zaleznosci
        all_ids = {m["metadata"]["module_id"] for m in modules}
        for mod in modules:
            for dep in mod["metadata"].get("dependencies", []):
                if dep not in all_ids:
                    vectors.append({
                        "type": "missing_dependency",
                        "severity": "high",
                        "source": mod["metadata"]["module_id"],
                        "description": f"Brakujaca zaleznosc: '{dep}'",
                        "suggested_fix": f"Zarejestruj modul '{dep}' lub usun zaleznosc",
                    })

        # Tarcie 3: Agenci z bledami (z orchestratora)
        if self.orchestrator is not None and hasattr(self.orchestrator, "check_health"):
            try:
                health_issues = self.orchestrator.check_health()
                for issue in health_issues:
                    agent = issue.get("agent", {})
                    vectors.append({
                        "type": "agent_health",
                        "severity": "high" if issue["type"] == "max_errors" else "medium",
                        "source": agent.get("id", "unknown"),
                        "description": f"Agent {agent.get('id', '?')}: {issue['type']}",
                        "suggested_fix": "Sprawdz heartbeat lub zrestartuj agenta",
                    })
            except Exception:
                pass

        # Tarcie 4: Niska srednia confidence w pamieci
        if self.belief_memory is not None and hasattr(self.belief_memory, "get_stats"):
            try:
                stats = self.belief_memory.get_stats()
                if stats:
                    beliefs = stats.get("beliefs", (0, 0))
                    if beliefs[1] is not None and beliefs[1] < 0.5:
                        vectors.append({
                            "type": "low_confidence",
                            "severity": "medium",
                            "source": "belief_memory",
                            "description": f"Srednie confidence przekonan: {beliefs[1]:.3f} (ponizej 0.5)",
                            "suggested_fix": "Przeprowadz audyt przekonan i usun stare wpisy",
                        })
            except Exception:
                pass

        self._friction_vectors = vectors
        return vectors

    def get_open_loops(self) -> List[Dict[str, Any]]:
        """Zwraca otwarte petle decyzyjne w systemie.

        Analizuje zadania w stanie 'pending' z orchestratora,
        moduly w statusie 'draft' oraz niezamkniete konteksty.

        Returns:
            Lista otwartych petli z opisem i priorytetem.
        """
        loops: List[Dict[str, Any]] = []

        # Petle 1: Zadania pending z orchestratora
        if self.orchestrator is not None:
            try:
                with sqlite3.connect(self.orchestrator.db_path) as conn:
                    conn.row_factory = sqlite3.Row
                    pending = conn.execute(
                        "SELECT * FROM tasks WHERE status = 'pending' ORDER BY created_at DESC LIMIT 50"
                    ).fetchall()
                    for row in pending:
                        loops.append({
                            "type": "pending_task",
                            "id": row["id"],
                            "description": row.get("title", "unknown"),
                            "priority": row.get("priority", "p2"),
                            "assigned_agent": row.get("assigned_agent", ""),
                            "opened_at": row.get("created_at", ""),
                        })
            except Exception:
                pass

        # Petle 2: Moduly draft
        modules = self.get_registered_modules()
        for mod in modules:
            if mod["metadata"]["status"] == "draft":
                loops.append({
                    "type": "draft_module",
                    "id": mod["metadata"]["module_id"],
                    "description": f"Modul {mod['metadata']['module_id']} oczekuje na aktywacje",
                    "priority": "p1",
                    "assigned_agent": mod["metadata"]["agent_id"],
                    "opened_at": mod["metadata"].get("registered_at", ""),
                })

        # Petle 3: Niezamkniete konteksty (ostatnie 20)
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                injections = conn.execute(
                    "SELECT * FROM context_injections ORDER BY injected_at DESC LIMIT 20"
                ).fetchall()
                for row in injections:
                    loops.append({
                        "type": "open_context",
                        "id": f"ctx_{row['id']}",
                        "description": f"Wstrzykniety kontekst: {row['node']} (source: {row['source']})",
                        "priority": "p2",
                        "assigned_agent": "@system-admin",
                        "opened_at": row.get("injected_at", ""),
                    })
        except Exception:
            pass

        self._open_loops = loops
        return loops

    def get_6d_priorities(self) -> Dict[str, float]:
        """Zwraca aktualne priorytety 6D z dynamicznym scoringiem.

        6D = dzwignia, monopol_wiedzy, compound_effect, ekosystem, dane, aktywa.
        Wagi sa dynamicznie dostosowywane na podstawie stanu systemu.

        Returns:
            Slownik z 6 priorytetami i ich wagami (suma = 1.0).
        """
        weights = dict(self._6d_priorities)

        # Dynamiczna korekta na podstawie stanu
        friction_count = len(self.get_friction_vectors())
        open_loops_count = len(self.get_open_loops())

        if friction_count > 5:
            # Wiecej tarcia = wyzsza dzwignia potrzebna
            weights["dzwignia"] = min(0.40, weights["dzwignia"] + 0.05)
            weights["compound_effect"] = min(0.30, weights["compound_effect"] + 0.03)

        if open_loops_count > 10:
            # Wiele otwartych petli = wyzszy priorytet na dane i ekosystem
            weights["dane"] = min(0.20, weights["dane"] + 0.05)
            weights["ekosystem"] = min(0.25, weights["ekosystem"] + 0.03)

        # Normalizacja do sumy 1.0
        total = sum(weights.values())
        if total > 0:
            weights = {k: round(v / total, 4) for k, v in weights.items()}

        self._6d_priorities = weights
        return weights

    # =====================================================================
    # REGULAMIN WYJSCIOWY (Output Regulation)
    # =====================================================================

    @staticmethod
    def format_output(data: Any, regulation_type: str) -> str:
        """Formatuje dane zgodnie z regulaminem wyjsciowym.

        Wspierane typy:
            - "code":     Czysty blok kodu bez wstepu.
            - "claw":     Czysty JSON CLAW_INTERACTION.
            - "state":    Strukturyzowany Markdown ze zrzutu stanu.
            - "leverage": Optymalizacja pod asymetryczna przewage.

        Args:
            data:            Dane do sformatowania.
            regulation_type: Typ regulacji (code/claw/state/leverage).

        Returns:
            Sformatowany ciag znakow.

        Raises:
            ValidationError: Gdy regulation_type jest nieznany.
        """
        if regulation_type == "code":
            if isinstance(data, str):
                return data
            return json.dumps(data, indent=2, ensure_ascii=False)

        elif regulation_type == "claw":
            # Czysty JSON bez zadnych dodatkowych kluczy
            if isinstance(data, dict) and "claw_json" in data:
                payload = data["claw_json"]
            else:
                payload = data
            return json.dumps(payload, indent=2, ensure_ascii=False)

        elif regulation_type == "state":
            return ProtocolEngine._format_state_markdown(data)

        elif regulation_type == "leverage":
            return ProtocolEngine._format_leverage(data)

        else:
            raise ValidationError(
                f"Nieznany regulation_type: '{regulation_type}'. "
                f"Dozwolone: code, claw, state, leverage."
            )

    @staticmethod
    def _format_state_markdown(data: Dict[str, Any]) -> str:
        """Formatuje zrzut stanu jako strukturyzowany Markdown."""
        lines: List[str] = [
            "# KK1 Core v2.0 — State Dump",
            f"**Timestamp:** {data.get('timestamp', 'N/A')}",
            "",
            "## System",
            f"- Protocol Engine: {data.get('system', {}).get('protocol_engine_version', 'N/A')}",
            f"- Registered Modules: {data.get('system', {}).get('registered_modules', 0)}",
            "",
            "## Otwarte Petle Decyzyjne",
            f"Liczba: {data.get('open_loops_count', 0)}",
        ]
        for loop in data.get("open_loops", [])[:20]:
            lines.append(
                f"- `[{loop.get('priority', '?')}]` {loop.get('type', '?')}: "
                f"{loop.get('description', '?')} (id: {loop.get('id', '?')})"
            )

        lines.extend(["", "## Wektory Tarcia (Friction)", f"Liczba: {data.get('friction_count', 0)}"])
        for fv in data.get("friction_vectors", [])[:20]:
            lines.append(
                f"- `[{fv.get('severity', '?')}]` {fv.get('type', '?')}: "
                f"{fv.get('description', '?')}"
            )

        lines.extend(["", "## Priorytety 6D"])
        for dim, weight in (data.get("priorytety_6d") or {}).items():
            bar = "█" * int(weight * 40)
            lines.append(f"- **{dim}**: {weight:.4f} {bar}")

        lines.extend(["", "## Memory Summary"])
        mem = data.get("memory_summary", {})
        if mem:
            lines.append(f"- Beliefs: {mem.get('beliefs_count', 'N/A')}")
            lines.append(f"- Emotions: {mem.get('emotions_count', 'N/A')}")
            lines.append(f"- Avg Confidence: {mem.get('avg_confidence', 'N/A')}")
        else:
            lines.append("- Pamiec nie jest dostepna.")

        lines.extend(["", "---", f"*Wygenerowano przez ProtocolEngine v2.0*"])
        return "\n".join(lines)

    @staticmethod
    def _format_leverage(data: Any) -> str:
        """Formatuje dane pod asymetryczna przewage (leverage).

        Koncentruje sie na najwyzszym priorytecie, minimalizuje szum,
        podkresla dzialania o najwyzszym zwrocie z inwestycji.
        """
        if isinstance(data, dict):
            if "priorytety_6d" in data:
                priorities = data["priorytety_6d"]
                top_dim = max(priorities, key=priorities.get) if priorities else "dzwignia"
                top_val = priorities.get(top_dim, 0.0)

                lines = [
                    "# Asymetryczna Przewaga (Leverage)",
                    f"**Dominujacy wektor:** {top_dim} ({top_val:.4f})",
                    "",
                    "## Rekomendacja",
                    f"> Skup sie na '{top_dim}' — to obszar o najwyzszej sile oddzialywania.",
                    "",
                    "## Pelne rozlozenie 6D:",
                ]
                for dim, w in sorted(priorities.items(), key=lambda x: -x[1]):
                    marker = " ***" if dim == top_dim else ""
                    lines.append(f"- {dim}: {w:.4f}{marker}")
                return "\n".join(lines)

            elif "friction_vectors" in data:
                high = [v for v in data["friction_vectors"] if v.get("severity") == "high"]
                lines = [
                    "# Asymetryczna Przewaga — Friction",
                    f"**Krytyczne punkty:** {len(high)}",
                    "",
                    "## Szybkie zwyciestwa (najwyzszy impact):",
                ]
                for v in sorted(high, key=lambda x: x.get("severity", ""))[:5]:
                    lines.append(f"- [{v['type']}] {v['description']} => {v.get('suggested_fix', '')}")
                return "\n".join(lines)

        # Fallback — zwroc w formie kodu
        return json.dumps(data, indent=2, ensure_ascii=False)

    # =====================================================================
    # METODY POMOCNICZE (prywatne)
    # =====================================================================

    def _log_audit(
        self, command: str, actor: str, params: Dict[str, Any], result_status: str, details: str = ""
    ) -> None:
        """Zapisuje wpis do audit log (SQLite + in-memory)."""
        now = datetime.now().isoformat()
        entry = {
            "timestamp": now,
            "command": command,
            "actor": actor,
            "params": params,
            "result_status": result_status,
            "details": details,
        }
        self._audit_log.append(entry)

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO audit_log (timestamp, command, actor, params, result_status, details)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now, command, actor, json.dumps(params), result_status, details),
            )
            conn.commit()

    def _get_recent_audit(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Pobiera ostatnie wpisy z audit logu."""
        entries: List[Dict[str, Any]] = []
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            for row in rows:
                entries.append({
                    "timestamp": row["timestamp"],
                    "command": row["command"],
                    "actor": row["actor"],
                    "result_status": row["result_status"],
                })
        return entries

    def _get_manifest_by_module_id(self, module_id: str) -> Optional[Dict[str, Any]]:
        """Pobiera surowy wiersz manifestu z bazy po module_id."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM modules_manifests WHERE module_id = ?", (module_id,)
            ).fetchone()
            return dict(row) if row else None

    @staticmethod
    def _row_to_manifest_dict(row: Dict[str, Any]) -> Dict[str, Any]:
        """Konwertuje surowy wiersz SQLite na pelny slownik manifestu SIW."""
        return {
            "metadata": {
                "layer": row.get("layer", ""),
                "module_id": row.get("module_id", ""),
                "agent_id": row.get("agent_id", ""),
                "status": row.get("status", ""),
                "version": row.get("version", ""),
                "dependencies": json.loads(row.get("dependencies", "[]") or "[]"),
                "checksum": row.get("checksum", ""),
                "registered_at": row.get("registered_at", ""),
                "updated_at": row.get("updated_at", ""),
            },
            "behavior_kernel": row.get("behavior_kernel", ""),
            "context_anchor": json.loads(row.get("context_anchor", "[]") or "[]"),
            "claw_interaction": json.loads(row.get("claw_interaction", "{}") or "{}"),
        }

    def _extract_keywords(self, text: str) -> List[str]:
        """Ekstrakcja semantyczna — proste slowa kluczowe z tekstu."""
        # Wyciagnij slowa 4+ znakow, unikalne, posortowane
        words = sorted(set(
            re.findall(
                r'\b[a-zA-Z_\u00f3\u0142\u0105\u015b\u0107\u017c\u017a\u0119\u0144]{4,}\b',
                text.lower(),
            )
        ))
        # Zwroc max 15 najdluzszych (najbardziej informatywnych)
        return sorted(words, key=len, reverse=True)[:15]

    def _infer_categories(self, text: str) -> List[str]:
        """Inferuje kategorie na podstawie zawartosci tekstu."""
        categories: List[str] = []
        text_lower = text.lower()
        category_map = {
            "strategia": ["strateg", "gtm", "roadmap", "swot", "positioning"],
            "operacje": ["deploy", "setup", "konfigur", "automatyz", "pipeline"],
            "analiza": ["analiz", "metric", "ctr", "cac", "conversion", "funnel"],
            "kryzys": ["awaria", "blad", "crash", "pilne", "emergency"],
            "pamiec": ["belief", "przekonanie", "emotion", "emocja", "kontekst"],
            "system": ["agent", "modul", "system", "konfiguracja", "protokol"],
        }
        for cat, keywords in category_map.items():
            if any(kw in text_lower for kw in keywords):
                categories.append(cat)
        return categories if categories else ["ogolne"]

    def _check_auth_sufficient(self, required: str) -> bool:
        """Sprawdza czy aktualny kontekst ma wystarczajacy poziom autoryzacji.

        Hierarchia: root > rewizyjny > tymczasowy.
        Bez podpietego orchestratora zakladamy root (tryb dev).
        """
        hierarchy = {"root": 3, "rewizyjny": 2, "tymczasowy": 1}
        required_level = hierarchy.get(required, 1)

        if self.orchestrator is None:
            return True  # Tryb deweloperski — brak ograniczen

        return required_level <= 3  # root zawsze przechodzi

    def _build_generic_claw_json(self, action_id: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """Buduje generyczny CLAW JSON dla akcji bez zarejestrowanego manifestu."""
        return {
            "version": "2.0",
            "protocol": "KK1-CLAW-v2",
            "module_id": action_id,
            "agent_id": params.get("agent_id", "@system-admin"),
            "claw_directive": params.get("claw_directive", f"echo 'Executing {action_id}'"),
            "target_path": params.get("target_path", "/tmp/kk1-claw"),
            "payload": params.get("payload", {}),
            "auth_level": params.get("auth_level", "tymczasowy"),
            "rollback_capable": params.get("rollback_capable", False),
            "timestamp": datetime.now().isoformat(),
            "execution_id": f"claw_{int(time.time())}_{uuid.uuid4().hex[:6]}",
        }

    def _refresh_open_loops(self) -> None:
        """Odswieza liste otwartych petli decyzyjnych."""
        self._open_loops = self.get_open_loops()

    def _refresh_friction_vectors(self) -> None:
        """Odswieza liste wektorow tarcia."""
        self._friction_vectors = self.get_friction_vectors()

    @staticmethod
    def _default_layer_filters() -> Dict[str, List[str]]:
        """Domyslne filtry analityczne dla kazdej warstwy."""
        return {
            "W0": ["data_ingestion", "raw_input", "preprocessing"],
            "W1": ["auth", "identity", "fuko-auth", "session"],
            "W2": ["orchestration", "agent_health", "task_queue", "heartbeat"],
            "W3": ["capabilities", "skills", "execution", "performance"],
            "W4": ["fuko_flow", "decision_routing", "priority_scoring", "antyhalucynator"],
            "W5": ["belief_decay", "emotion_traces", "context_retrieval", "memory_consolidation"],
            "W6": ["auto_improvement", "protocol_evolution", "checkpoint", "meta_analysis"],
        }

    # =====================================================================
    # KOMENDY NISKOPOZIOMOWE (CLI helpers)
    # =====================================================================

    def get_audit_log(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Pobiera pelny audit log z bazy SQLite.

        Args:
            limit: Maksymalna liczba wpisow.

        Returns:
            Lista wpisow audit logu.
        """
        entries: List[Dict[str, Any]] = []
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            for row in rows:
                entries.append(dict(row))
        return entries

    def get_context_history(self, node: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Pobiera historie wstrzykniec kontekstu.

        Args:
            node: Filtrowanie po nazwie wezla (opcjonalne).
            limit: Maksymalna liczba wpisow.

        Returns:
            Lista wstrzykniec kontekstu.
        """
        entries: List[Dict[str, Any]] = []
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if node:
                rows = conn.execute(
                    "SELECT * FROM context_injections WHERE node = ? ORDER BY id DESC LIMIT ?",
                    (node, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM context_injections ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            for row in rows:
                kw_raw = row["keywords"] if row["keywords"] is not None else "[]"
                cat_raw = row["categories"] if row["categories"] is not None else "[]"
                entries.append({
                    "id": row["id"],
                    "node": row["node"],
                    "content": row["content"],
                    "source": row["source"],
                    "keywords": json.loads(kw_raw or "[]"),
                    "categories": json.loads(cat_raw or "[]"),
                    "injected_at": row["injected_at"],
                })
        return entries

    def compute_checksum(self, behavior_kernel: str) -> str:
        """Oblicza SHA-256 z behavior_kernel.

        Args:
            behavior_kernel: Rdzen behawioralny modulu.

        Returns:
            Hexdigest SHA-256.
        """
        return hashlib.sha256(behavior_kernel.encode("utf-8")).hexdigest()

    def update_6d_priority(self, dimension: str, weight: float) -> Dict[str, float]:
        """Recznie aktualizuje wage jednego z priorytetow 6D.

        Args:
            dimension: Nazwa wymiaru (np. "dzwignia").
            weight:    Nowa waga (0.0-1.0).

        Returns:
            Zaktualizowany slownik priorytetow 6D.

        Raises:
            ValidationError: Gdy wymiar nie istnieje w 6D.
        """
        if dimension not in self._6d_priorities:
            raise ValidationError(
                f"Nieznany wymiar 6D: '{dimension}'. "
                f"Dozwolone: {list(self._6d_priorities.keys())}."
            )
        self._6d_priorities[dimension] = max(0.0, min(1.0, weight))
        # Renormalizacja
        total = sum(self._6d_priorities.values())
        if total > 0:
            self._6d_priorities = {k: round(v / total, 4) for k, v in self._6d_priorities.items()}
        return dict(self._6d_priorities)

    def unregister_module(self, module_id: str) -> bool:
        """Usuwa manifest modulu z rejestru.

        Args:
            module_id: ID modulu do usuniecia.

        Returns:
            True jesli modul zostal usuniety, False jesli nie istnial.
        """
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "DELETE FROM modules_manifests WHERE module_id = ?", (module_id,)
            )
            conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            self._log_audit("unregister_module", "@system-admin", {"module_id": module_id}, "ok")
        return deleted

    def get_stats(self) -> Dict[str, Any]:
        """Zwraca statystyki silnika protokolu.

        Returns:
            Slownik z licznikami modulow, audit logow, kontekstow.
        """
        with sqlite3.connect(self.db_path) as conn:
            module_count = conn.execute(
                "SELECT COUNT(*) FROM modules_manifests"
            ).fetchone()[0]
            audit_count = conn.execute(
                "SELECT COUNT(*) FROM audit_log"
            ).fetchone()[0]
            context_count = conn.execute(
                "SELECT COUNT(*) FROM context_injections"
            ).fetchone()[0]
            by_layer = conn.execute(
                "SELECT layer, COUNT(*) FROM modules_manifests GROUP BY layer"
            ).fetchall()

        return {
            "registered_modules": module_count,
            "audit_entries": audit_count,
            "context_injections": context_count,
            "by_layer": dict(by_layer),
            "open_loops": len(self._open_loops),
            "friction_vectors": len(self._friction_vectors),
            "timestamp": datetime.now().isoformat(),
        }


# ---------------------------------------------------------------------------
# EKSPORTY (kompatybilnosc z __init__.py)
# ---------------------------------------------------------------------------

__all__ = [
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
    "VALID_LAYERS",
    "VALID_STATUSES",
    "VALID_AUTH_LEVELS",
]
