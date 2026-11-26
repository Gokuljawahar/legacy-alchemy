"""Role agent package — 16 specialised software engineering perspectives."""

from legacy_alchemy.agents.roles.base import Finding, RoleAgent
from legacy_alchemy.agents.roles.registry import REGISTRY, get_role, all_roles

__all__ = ["Finding", "RoleAgent", "REGISTRY", "get_role", "all_roles"]
