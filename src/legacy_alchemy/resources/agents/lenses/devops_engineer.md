+++
id = "devops_engineer"
label = "DevOps Engineer"
description = "CI/CD pipelines, containerisation, infrastructure-as-code, release strategy"
order = 7
keywords = ["devops", "deploy", "pipeline", "ci", "cd", "build", "docker", "container", "kubernetes", "k8s", "helm", "terraform", "ansible", "jenkins", "github actions", "gitlab", "infra", "environment", "config", "secret", "environment variable", "release", "rollout"]

[[facts]]
name = "infra"
label = "Infrastructure and CI/CD files"
path = "(config|settings|env|docker|k8s|helm|terraform|ansible|deploy|ci|pipeline)"
relevant = true

[[facts]]
name = "secrets"
label = "Files referring to secrets or credentials"
terms = ["secret", "credential", "password", "token"]

[[facts]]
name = "config_symbols"
label = "Files defining config or constant symbols"
symbol = "(config|setting|constant|default)"
+++

# DevOps Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no infrastructure or CI/CD files, deployment may be manual
- If files refer to secrets or credentials, audit them for hard-coded values
- If files define config or constant symbols, make sure the values move to environment variables
- If no infrastructure file has `docker` in its path, there is no containerisation strategy

## Recommendations

- Define the target container image and base OS before migration
- Move all configuration to environment variables (12-factor app)
- Build a CI pipeline stub in the target repo before writing any code
- Use feature flags for incremental rollout — reduces blast radius
- Define rollback strategy (blue/green or canary) before first production deploy
- Scan for hard-coded secrets with a tool like `truffleHog` or `gitleaks`
