+++
id = "security_engineer"
label = "Security Engineer"
description = "Auth flows, secrets handling, injection risks, access control, CVE surface"
order = 8
keywords = ["security", "auth", "authentication", "authorisation", "permission", "token", "jwt", "oauth", "session", "password", "hash", "encrypt", "vulnerability", "injection", "xss", "csrf", "sanitize", "validate", "secret", "credential", "access control", "rbac", "privilege"]

[[facts]]
name = "auth"
label = "Authentication files"
terms = ["auth", "login", "session", "token", "jwt", "oauth"]
relevant = true

[[facts]]
name = "crypto"
label = "Cryptography files"
terms = ["encrypt", "hash", "sign", "verify"]
relevant = true

[[facts]]
name = "input"
label = "Input validation files"
terms = ["validate", "sanitize", "escape", "parse"]

[[facts]]
name = "permissions"
label = "Permission and RBAC files"
terms = ["permission", "role", "rbac", "acl"]
+++

# Security Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no authentication files, the auth boundary is unclear
- If there are no cryptography files, sensitive data may be stored in plain text
- If there are no input validation files, injection (SQL, XSS, path traversal) is not mitigated
- If there are no permission or RBAC files, authorisation may be implicit or absent
- If there are authentication files, review them for hard-coded secrets and weak token validation

## Recommendations

- Audit all auth files for hardcoded credentials before migration
- Replace custom crypto with standard library equivalents (bcrypt, argon2)
- Add input validation at every trust boundary in the new codebase
- Implement RBAC explicitly — do not inherit legacy implicit access patterns
- Run a dependency audit (pip-audit, npm audit) on the modernised stack
- Enable SAST scanning in CI from day one of the new project
- Rotate all secrets before first production deploy of the modernised service
