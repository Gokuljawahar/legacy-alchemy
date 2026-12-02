"""Business Analyst role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class BusinessAnalyst(RoleAgent):
    role = "business_analyst"
    role_label = "Business Analyst"
    trigger_keywords = [
        "business",
        "requirement",
        "user story",
        "workflow",
        "process",
        "rule",
        "policy",
        "domain",
        "stakeholder",
        "feature",
        "behaviour",
        "use case",
        "acceptance",
        "value",
        "outcome",
        "objective",
        "kpi",
        "report",
        "dashboard",
        "analytics",
        "audit",
        "compliance",
    ]
    description = (
        "Business rules, user stories, domain logic, compliance, workflow analysis"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        # FTS5 search over summaries for the topic
        topic_paths = self._summaries_matching(topic)

        # Collect business rules already inferred from these modules
        all_rules: list[str] = []
        for path in topic_paths[:20]:
            rules = self._business_rules_for(path)
            for r in rules:
                entry = f"`{path}`: {r}"
                if entry not in all_rules:
                    all_rules.append(entry)

        # Find compliance/audit/report symbols
        compliance_files = (
            self._files_touching("compliance")
            + self._files_touching("audit")
            + self._files_touching("report")
            + self._files_touching("policy")
        )
        payment_files = (
            self._files_touching("payment")
            + self._files_touching("invoice")
            + self._files_touching("billing")
        )

        concerns: list[str] = []
        if not all_rules:
            concerns.append(
                f"No business rules inferred for '{topic}' — logic may be implicit or "
                f"scattered"
            )
        if not compliance_files:
            concerns.append(
                "No compliance/audit files found — regulatory obligations may be "
                "undocumented"
            )
        if payment_files:
            concerns.append(
                f"{len(payment_files)} financial file(s) found — PCI-DSS or similar "
                f"compliance may apply"
            )
        if len(all_rules) > 10:
            concerns.append(
                f"{len(all_rules)} business rules found — high domain complexity, risk "
                f"of missing rules during migration"
            )

        recommendations = [
            "Document all inferred business rules as acceptance criteria before "
            "rewriting",
            "Run domain-driven design (DDD) event-storming sessions to validate "
            "extracted rules",
            "Map each business rule to at least one automated test before migration",
            "Identify regulatory constraints (GDPR, PCI-DSS, HIPAA) early — they "
            "affect architecture",
            "Produce a data dictionary from the model files before schema migration",
        ]

        return self._make_finding(
            question,
            topic,
            files=topic_paths[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "rules_found": len(all_rules),
                "compliance_files": len(compliance_files),
                "sample_rules": all_rules[:8],
            },
        )
