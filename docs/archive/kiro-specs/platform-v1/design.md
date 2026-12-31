# Design: platform-v1

> **Archived.** This design was implemented and then superseded. Current storage decision A3 is in `docs/ARCHITECTURE.md`: Relate owns code context and SQLite owns work history.

The design at the time was `docs/ARCHITECTURE.md`, kept there so contributors without Kiro could read it:

#[[file:docs/ARCHITECTURE.md]]

At that time, decision A3 made SQLite the source of truth and Relate an export. The 2026-12-31 A3 correction supersedes it.

Resolver rules and reason codes (T5) and the store's as-built notes (T6) remain valid in:

#[[file:docs/archive/kiro-specs/legacy-alchemy-core/design.md]]

Record deviations in `docs/ARCHITECTURE.md` in the same commit as the code that causes them.
