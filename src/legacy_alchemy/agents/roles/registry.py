"""Role agent registry.

Keeps the canonical list of all 16 role agents.
Import from here — never from individual role modules — so adding a new
role only requires editing this file.
"""

from __future__ import annotations

from typing import Type

from legacy_alchemy.agents.roles.base import RoleAgent

# ---------------------------------------------------------------------------
# Import all role classes
# ---------------------------------------------------------------------------
from legacy_alchemy.agents.roles.backend           import BackendEngineer
from legacy_alchemy.agents.roles.frontend          import FrontendEngineer
from legacy_alchemy.agents.roles.qa                import QAEngineer
from legacy_alchemy.agents.roles.architect         import SolutionArchitect
from legacy_alchemy.agents.roles.sre               import SRE
from legacy_alchemy.agents.roles.business_analyst  import BusinessAnalyst
from legacy_alchemy.agents.roles.devops            import DevOpsEngineer
from legacy_alchemy.agents.roles.security          import SecurityEngineer
from legacy_alchemy.agents.roles.data_engineer     import DataEngineer
from legacy_alchemy.agents.roles.ml_engineer       import MLEngineer
from legacy_alchemy.agents.roles.database_admin    import DatabaseAdmin
from legacy_alchemy.agents.roles.cloud_engineer    import CloudEngineer
from legacy_alchemy.agents.roles.platform_engineer import PlatformEngineer
from legacy_alchemy.agents.roles.tech_lead         import TechLead
from legacy_alchemy.agents.roles.api_designer      import APIDesigner
from legacy_alchemy.agents.roles.performance_engineer import PerformanceEngineer
from legacy_alchemy.agents.roles.documentation_writer import DocumentationWriter

# ---------------------------------------------------------------------------
# Registry: role_id → class
# ---------------------------------------------------------------------------
REGISTRY: dict[str, Type[RoleAgent]] = {
    cls.role: cls  # type: ignore[attr-defined]
    for cls in [
        BackendEngineer,
        FrontendEngineer,
        QAEngineer,
        SolutionArchitect,
        SRE,
        BusinessAnalyst,
        DevOpsEngineer,
        SecurityEngineer,
        DataEngineer,
        MLEngineer,
        DatabaseAdmin,
        CloudEngineer,
        PlatformEngineer,
        TechLead,
        APIDesigner,
        PerformanceEngineer,
        DocumentationWriter,
    ]
}


def get_role(role_id: str) -> Type[RoleAgent] | None:
    return REGISTRY.get(role_id)


def all_roles() -> list[Type[RoleAgent]]:
    return list(REGISTRY.values())
