"""Platform Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class PlatformEngineer(RoleAgent):
    role = "platform_engineer"
    role_label = "Platform Engineer"
    trigger_keywords = [
        "platform",
        "developer experience",
        "dx",
        "sdk",
        "library",
        "framework",
        "tooling",
        "scaffold",
        "boilerplate",
        "template",
        "shared service",
        "golden path",
        "paved road",
        "internal",
        "developer portal",
        "service mesh",
        "service catalog",
    ]
    description = (
        "Developer experience, shared libraries, internal tooling, golden-path setup"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        shared_files = (
            self._files_touching("shared")
            + self._files_touching("common")
            + self._files_touching("util")
            + self._files_touching("helper")
            + self._files_touching("lib")
        )
        _sdk_files = (
            self._files_touching("sdk")
            + self._files_touching("client")
            + self._files_touching("wrapper")
        )
        topic_files = self._files_touching(topic) if len(topic) > 3 else []
        hubs = [p for p, n in self._graph.hub_files(top_n=10) if n > 2]

        concerns: list[str] = []
        if shared_files:
            concerns.append(
                f"{len(shared_files)} shared/utility file(s) — these become your "
                f"internal SDK candidates"
            )
        if hubs:
            concerns.append(
                f"{len(hubs)} hub file(s) with high fan-in — consider promoting to a "
                f"shared library"
            )

        recommendations = [
            "Extract shared utilities into a versioned internal package before "
            "migration",
            "Build a service template / golden path for new services to follow",
            "Provide a local development setup script (devcontainer or Makefile) for "
            "the new service",
            "Define an internal API style guide before writing new endpoints",
            "Set up a developer portal entry for the modernised service on day one",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + shared_files + hubs))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={"shared_files": len(shared_files), "hub_candidates": hubs[:5]},
        )
