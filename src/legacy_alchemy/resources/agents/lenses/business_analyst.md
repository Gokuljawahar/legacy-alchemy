+++
id = "business_analyst"
label = "Business Analyst"
description = "Business rules, user stories, domain logic, compliance, workflow analysis"
order = 6
topic_files = "summaries"
keywords = ["business", "requirement", "user story", "workflow", "process", "rule", "policy", "domain", "stakeholder", "feature", "behaviour", "use case", "acceptance", "value", "outcome", "objective", "kpi", "report", "dashboard", "analytics", "audit", "compliance"]

[[facts]]
name = "rules"
label = "Business rules inferred for the topic"
graph = "business_rules"

[[facts]]
name = "compliance"
label = "Compliance and audit files"
terms = ["compliance", "audit", "report", "policy"]

[[facts]]
name = "payments"
label = "Financial files"
terms = ["payment", "invoice", "billing"]
+++

# Business Analyst lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If no business rules were inferred for the topic, the logic may be implicit or scattered
- If there are no compliance or audit files, regulatory obligations may be undocumented
- If there are financial files, PCI-DSS or similar compliance may apply
- If more than 10 business rules were found, the domain is complex and rules may be missed during migration

## Recommendations

- Document all inferred business rules as acceptance criteria before rewriting
- Run domain-driven design (DDD) event-storming sessions to validate extracted rules
- Map each business rule to at least one automated test before migration
- Identify regulatory constraints (GDPR, PCI-DSS, HIPAA) early — they affect architecture
- Produce a data dictionary from the model files before schema migration
