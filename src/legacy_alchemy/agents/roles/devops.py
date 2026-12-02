"""DevOps Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class DevOpsEngineer(RoleAgent):
    role = "devops_engineer"
    role_label = "DevOps Engineer"
    trigger_keywords = [
        "devops",
        "deploy",
        "pipeline",
        "ci",
        "cd",
        "build",
        "docker",
        "container",
        "kubernetes",
        "k8s",
        "helm",
        "terraform",
        "ansible",
        "jenkins",
        "github actions",
        "gitlab",
        "infra",
        "environment",
        "config",
        "secret",
        "environment variable",
        "release",
        "rollout",
    ]
    description = (
        "CI/CD pipelines, containerisation, infrastructure-as-code, release strategy"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        config_rows = self._cypher(
            "MATCH (f:File) WHERE toLower(f.path) =~ "
            "'.*(config|settings|env|docker|k8s|helm|"
            "terraform|ansible|deploy|ci|pipeline).*' "
            "RETURN f.path AS path, f.language AS lang"
        )
        infra_files = [r["path"] for r in config_rows]
        secret_files = (
            self._files_touching("secret")
            + self._files_touching("credential")
            + self._files_touching("password")
            + self._files_touching("token")
        )
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        # Find hard-coded config (values in source, not env vars)
        hardcoded_rows = self._cypher(
            "MATCH (f:File)-[:DEFINES]->(s:Symbol) "
            "WHERE toLower(s.name) =~ '.*(config|setting|constant|default).*' "
            "RETURN f.path AS path, s.name AS sym ORDER BY f.path"
        )
        hardcoded_files = list({r["path"] for r in hardcoded_rows})

        concerns: list[str] = []
        if not infra_files:
            concerns.append(
                "No infrastructure or CI/CD config files found — deployment may be "
                "manual"
            )
        if secret_files:
            concerns.append(
                f"{len(secret_files)} file(s) reference secrets/credentials — audit "
                f"for hard-coded values"
            )
        if hardcoded_files:
            concerns.append(
                f"{len(hardcoded_files)} file(s) have config/constant symbols — ensure "
                f"env-var externalisation"
            )
        if not any("docker" in f.lower() for f in infra_files):
            concerns.append(
                "No Dockerfile detected — containerisation strategy not defined"
            )

        recommendations = [
            "Define the target container image and base OS before migration",
            "Move all configuration to environment variables (12-factor app)",
            "Build a CI pipeline stub in the target repo before writing any code",
            "Use feature flags for incremental rollout — reduces blast radius",
            "Define rollback strategy (blue/green or canary) before first production "
            "deploy",
            "Scan for hard-coded secrets with a tool like `truffleHog` or `gitleaks`",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + infra_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "infra_files": len(infra_files),
                "secret_files": len(secret_files),
                "hardcoded_config": len(hardcoded_files),
            },
        )
