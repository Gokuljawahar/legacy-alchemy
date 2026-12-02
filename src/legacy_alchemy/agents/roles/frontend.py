"""Frontend Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class FrontendEngineer(RoleAgent):
    role = "frontend_engineer"
    role_label = "Frontend Engineer"
    trigger_keywords = [
        "ui",
        "frontend",
        "component",
        "view",
        "template",
        "page",
        "css",
        "html",
        "javascript",
        "typescript",
        "react",
        "vue",
        "angular",
        "form",
        "render",
        "layout",
        "style",
        "client",
    ]
    description = "UI components, templates, client-side state, routing, accessibility"

    def analyse(self, question: str, topic: str) -> Finding:
        view_files = self._files_touching("view") + self._files_touching("template")
        component_files = self._files_touching("component") + self._files_touching(
            "widget"
        )
        route_files = self._files_touching("route") + self._files_touching("router")
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        # Find JS/TS/HTML files in graph
        js_rows = self._cypher(
            "MATCH (f:File) WHERE f.language IN "
            "['javascript','typescript','html','css'] "
            "RETURN f.path AS path, f.language AS lang, f.lines AS lines ORDER BY "
            "f.lines DESC LIMIT 20"
        )
        frontend_files = [r["path"] for r in js_rows]

        all_files = list(
            dict.fromkeys(
                topic_files
                + view_files
                + component_files
                + route_files
                + frontend_files
            )
        )

        concerns: list[str] = []
        if not (view_files or component_files or frontend_files):
            concerns.append(
                "No UI files detected — this may be a backend-only or API-only service"
            )
        if not route_files:
            concerns.append(
                "No routing files found — client-side navigation may be implicit"
            )
        if frontend_files:
            concerns.append(
                f"{len(frontend_files)} client-side file(s) need framework migration "
                f"planning"
            )

        recommendations = [
            "Map all UI components before rewriting — avoid recreating hidden "
            "behaviour",
            "Extract form validation logic — it often encodes undocumented business "
            "rules",
            "Document all client-side API calls to build the full API contract",
            "Identify shared state (global stores, context, session) before "
            "decomposing",
            "Check for accessibility (a11y) compliance during the rewrite window",
        ]

        return self._make_finding(
            question,
            topic,
            files=all_files[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "view_files": len(view_files),
                "component_files": len(component_files),
                "frontend_files": len(frontend_files),
            },
        )
