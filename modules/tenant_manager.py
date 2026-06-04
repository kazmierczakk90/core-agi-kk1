#!/usr/bin/env python3
"""KK1 Tenant Manager — multi-tenant support"""

import json, uuid, logging
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, asdict
from datetime import datetime
from enum import Enum

logger = logging.getLogger("kk1.tenant_manager")

class TenantStatus(str, Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"

@dataclass
class DNAProfile:
    """Strategic DNA profile per tenant"""
    leverage: float = 0.25
    monopoly: float = 0.20
    compound: float = 0.20
    ecosystem: float = 0.15
    data: float = 0.10
    assets: float = 0.10
    risk_tolerance: str = "medium"  # low, medium, high
    time_preference: str = "long"   # short, medium, long
    decision_style: str = "analytical"  # analytical, intuitive, mixed

@dataclass
class CulturalConfig:
    """Cultural configuration per tenant"""
    language: str = "pl"           # pl, en, de, fr, jp, es, zh
    region: str = "EU"             # EU, NA, APAC, LATAM
    culture_type: str = "low_context"  # low_context, high_context
    # Hofstede dimensions (0-100)
    pdi: int = 50   # Power Distance Index
    idv: int = 50   # Individualism
    mas: int = 50   # Masculinity
    uai: int = 50   # Uncertainty Avoidance
    lto: int = 50   # Long Term Orientation
    ind: int = 50   # Indulgence

@dataclass
class Tenant:
    """Tenant entity"""
    id: str
    name: str
    description: str
    status: TenantStatus
    dna_profile: DNAProfile
    cultural_config: CulturalConfig
    manifest: str = ""  # Custom manifest text
    created_at: str = ""
    updated_at: str = ""
    operator_count: int = 1

class TenantManager:
    """Central tenant registry"""
    
    DEFAULT_TENANT = "default"
    
    def __init__(self, storage_path: str = None):
        self._tenants: Dict[str, Tenant] = {}
        self._storage_path = storage_path or "/mnt/agents/output/kk1-core-v2/data/tenants.json"
        self._load()
        # Ensure default tenant exists
        if self.DEFAULT_TENANT not in self._tenants:
            self.create_default_tenant()
    
    def create_default_tenant(self) -> Tenant:
        """Create Karol's default tenant"""
        return self.create_tenant(
            name="Karol Core",
            description="Default operator — Karol (PL)",
            dna_profile=DNAProfile(leverage=0.30, monopoly=0.20, compound=0.20, ecosystem=0.15, data=0.10, assets=0.05, risk_tolerance="high", time_preference="long", decision_style="mixed"),
            cultural_config=CulturalConfig(language="pl", region="EU", culture_type="low_context", pdi=60, idv=60, mas=60, uai=80, lto=70, ind=45),
            manifest="Karol-Core 8.0 Manifest",
        )
    
    def create_tenant(self, name: str, description: str = "", dna_profile: DNAProfile = None, cultural_config: CulturalConfig = None, manifest: str = "") -> Tenant:
        """Create new tenant"""
        tenant_id = f"t_{uuid.uuid4().hex[:8]}"
        now = datetime.now().isoformat()
        tenant = Tenant(
            id=tenant_id,
            name=name,
            description=description,
            status=TenantStatus.ACTIVE,
            dna_profile=dna_profile or DNAProfile(),
            cultural_config=cultural_config or CulturalConfig(),
            manifest=manifest,
            created_at=now,
            updated_at=now,
        )
        self._tenants[tenant_id] = tenant
        self._save()
        logger.info(f"Tenant created: {tenant_id} ({name})")
        return tenant
    
    def get_tenant(self, tenant_id: str) -> Optional[Tenant]:
        return self._tenants.get(tenant_id)
    
    def list_tenants(self) -> List[Tenant]:
        return list(self._tenants.values())
    
    def update_tenant(self, tenant_id: str, **kwargs) -> Optional[Tenant]:
        tenant = self._tenants.get(tenant_id)
        if not tenant:
            return None
        for key, value in kwargs.items():
            if hasattr(tenant, key):
                setattr(tenant, key, value)
        tenant.updated_at = datetime.now().isoformat()
        self._save()
        return tenant
    
    def delete_tenant(self, tenant_id: str) -> bool:
        if tenant_id == self.DEFAULT_TENANT:
            return False  # Cannot delete default
        if tenant_id in self._tenants:
            del self._tenants[tenant_id]
            self._save()
            return True
        return False
    
    def get_dna_for_tenant(self, tenant_id: str) -> DNAProfile:
        tenant = self._tenants.get(tenant_id)
        return tenant.dna_profile if tenant else DNAProfile()
    
    def _load(self):
        try:
            with open(self._storage_path, 'r') as f:
                data = json.load(f)
                for tid, tdata in data.items():
                    self._tenants[tid] = Tenant(**tdata)
        except (FileNotFoundError, json.JSONDecodeError):
            pass
    
    def _save(self):
        import os
        os.makedirs(os.path.dirname(self._storage_path), exist_ok=True)
        with open(self._storage_path, 'w') as f:
            json.dump({tid: asdict(t) for tid, t in self._tenants.items()}, f, indent=2, default=str)

# Singleton
tenant_manager = TenantManager()
