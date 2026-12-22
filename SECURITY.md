# Security

Please report vulnerabilities privately through **Security → Report a vulnerability** on GitHub, not in a public issue. Only the latest version on `main` is supported.

Useful to know:

- Grammars are native code, compiled locally from pinned commits and loaded in-process.
- Source code is untrusted input to your agent. Comments in it could contain instructions aimed at the model. Review what an agent produces.
- Reports about reading files outside the source root, writing through the read-only Cypher tool, or damaging a host's configuration are especially welcome.
