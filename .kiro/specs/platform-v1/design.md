# Design: platform-v1

The design is `docs/ARCHITECTURE.md`, kept there so contributors without Kiro can read it:

#[[file:docs/ARCHITECTURE.md]]

Decision A3 (SQLite is the source of truth, relate is an optional export) is accepted and replaces D2 of `legacy-alchemy-core`.

Resolver rules and reason codes (T5) and the store's as-built notes (T6) remain valid in:

#[[file:.kiro/specs/legacy-alchemy-core/design.md]]

Record deviations in `docs/ARCHITECTURE.md` in the same commit as the code that causes them.
