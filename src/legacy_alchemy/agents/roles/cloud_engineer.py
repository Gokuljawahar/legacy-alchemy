"""Cloud Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class CloudEngineer(RoleAgent):
    role = "cloud_engineer"
    role_label = "Cloud Engineer"
    trigger_keywords = [
        "cloud",
        "aws",
        "gcp",
        "azure",
        "s3",
        "lambda",
        "ec2",
        "rds",
        "cloudformation",
        "cdk",
        "pulumi",
        "serverless",
        "storage",
        "bucket",
        "blob",
        "function",
        "compute",
        "networking",
        "vpc",
        "load balancer",
        "cdn",
        "region",
        "availability",
    ]
    description = (
        "Cloud provider mapping, resource usage, serverless candidates, cost estimation"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        cloud_rows = self._cypher(
            "MATCH (f:File) WHERE toLower(f.path) =~ "
            "'.*(aws|gcp|azure|cloud|s3|lambda|ec2|rds|blob).*' "
            "RETURN f.path AS path"
        )
        cloud_files = [r["path"] for r in cloud_rows]
        storage_files = (
            self._files_touching("storage")
            + self._files_touching("s3")
            + self._files_touching("blob")
            + self._files_touching("bucket")
        )
        func_files = (
            self._files_touching("lambda")
            + self._files_touching("function")
            + self._files_touching("serverless")
        )
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        concerns: list[str] = []
        if cloud_files:
            concerns.append(
                f"{len(cloud_files)} cloud-provider-specific file(s) — vendor lock-in "
                f"risk"
            )
        if storage_files:
            concerns.append(
                f"{len(storage_files)} cloud storage file(s) — ensure IAM permissions "
                f"are audited"
            )
        if not cloud_files:
            concerns.append(
                "No cloud-specific code found — infrastructure may be on-premises or "
                "undocumented"
            )

        recommendations = [
            "Abstract cloud-provider calls behind interfaces to enable future provider "
            "switching",
            "Use IaC (Terraform, CDK) for all cloud resources — avoid console-only "
            "configuration",
            "Tag all cloud resources for cost attribution before migration",
            "Define a data residency and sovereignty strategy for each region",
            "Review IAM roles — apply least-privilege before migrating credentials",
            "Identify serverless candidates (stateless, event-driven functions) early",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + cloud_files + storage_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "cloud_files": len(cloud_files),
                "storage_files": len(storage_files),
                "func_files": len(func_files),
            },
        )
