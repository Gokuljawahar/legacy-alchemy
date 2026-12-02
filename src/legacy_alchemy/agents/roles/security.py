"""Security Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class SecurityEngineer(RoleAgent):
    role = "security_engineer"
    role_label = "Security Engineer"
    trigger_keywords = [
        "security",
        "auth",
        "authentication",
        "authorisation",
        "permission",
        "token",
        "jwt",
        "oauth",
        "session",
        "password",
        "hash",
        "encrypt",
        "vulnerability",
        "injection",
        "xss",
        "csrf",
        "sanitize",
        "validate",
        "secret",
        "credential",
        "access control",
        "rbac",
        "privilege",
    ]
    description = (
        "Auth flows, secrets handling, injection risks, access control, CVE surface"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        auth_files = (
            self._files_touching("auth")
            + self._files_touching("login")
            + self._files_touching("session")
            + self._files_touching("token")
            + self._files_touching("jwt")
            + self._files_touching("oauth")
        )
        crypto_files = (
            self._files_touching("encrypt")
            + self._files_touching("hash")
            + self._files_touching("sign")
            + self._files_touching("verify")
        )
        input_files = (
            self._files_touching("validate")
            + self._files_touching("sanitize")
            + self._files_touching("escape")
            + self._files_touching("parse")
        )
        perm_files = (
            self._files_touching("permission")
            + self._files_touching("role")
            + self._files_touching("rbac")
            + self._files_touching("acl")
        )
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        concerns: list[str] = []
        if not auth_files:
            concerns.append("No authentication files found — auth boundary is unclear")
        if not crypto_files:
            concerns.append(
                "No cryptographic operations found — sensitive data may be stored in "
                "plaintext"
            )
        if not input_files:
            concerns.append(
                "No input validation files found — injection risk (SQLi, XSS, path "
                "traversal) is unmitigated"
            )
        if not perm_files:
            concerns.append(
                "No permission/RBAC files found — authorisation may be implicit or "
                "absent"
            )
        if auth_files:
            concerns.append(
                f"{len(auth_files)} auth file(s) — review for hardcoded secrets and "
                f"weak token validation"
            )

        recommendations = [
            "Audit all auth files for hardcoded credentials before migration",
            "Replace custom crypto with standard library equivalents (bcrypt, argon2)",
            "Add input validation at every trust boundary in the new codebase",
            "Implement RBAC explicitly — do not inherit legacy implicit access "
            "patterns",
            "Run a dependency audit (pip-audit, npm audit) on the modernised stack",
            "Enable SAST scanning in CI from day one of the new project",
            "Rotate all secrets before first production deploy of the modernised "
            "service",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + auth_files + crypto_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "auth_files": len(auth_files),
                "crypto_files": len(crypto_files),
                "input_files": len(input_files),
                "permission_files": len(perm_files),
            },
        )
