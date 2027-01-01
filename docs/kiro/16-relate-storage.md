# 16. Relate code graph, SQLite work history

**Goal.** Keep the two kinds of memory separate. Relate is the canonical graph of the legacy system. SQLite is the durable ledger of what people and agents asked, decided, attempted, approved, completed and still need to do.

## A. Canonical graph

- `index` writes files, units, calls, includes, inheritance, data access, diagnostics, dependencies and cached parser output directly to `.legacy-alchemy/code.rl`.
- Every structured graph query and `la_graph_cypher` reads that same Relate graph.
- Build a complete temporary Relate generation and atomically replace the old file. Killing the process before or after replacement leaves one complete graph.
- A missing or damaged graph fails closed and is rebuilt only by `index`, never from SQLite.
- Keep the public `File` and `Symbol` labels and properties. Use entity-to-entity `DEFINES` for nested containment; every symbol carries its file path.

## B. Link work to code context

- Add the Relate generation to every SQLite `agent_run` and `spec`.
- Keep stable `node_id` values in SQLite task scopes and decisions when they refer to code.
- Never copy parsed entities or relationships into new SQLite workflow tables.
- Remove the obsolete SQLite graph tables and repository code in schema 9 after creating the automatic migration backup.

## C. Durable conversations and decisions, for prompt 07

- Add sessions and interactions to SQLite: actor, question or answer, time, Relate generation, referenced node ids, and whether the record is raw, summarized, accepted, rejected or superseded.
- Treat old agent answers as history, not truth. Only approved specs and accepted human decisions enter future context as established facts.
- Build bounded context per message: relevant Relate neighborhood and source lines, then relevant SQLite decisions, completed work, pending work and previous interactions. Rank and trim it; never dump the whole history into a prompt.
- Mark records stale when their graph generation or source hashes no longer match. Keep the record for audit, but label it before an agent sees it.
- Provide retention and deletion controls before storing long conversations by default.

## D. Modernization trace

- Link each work item to stable legacy node ids and target files/tests.
- Record proposed, approved, in-progress, verifying, done, failed and blocked transitions as events rather than overwriting the explanation of what happened.
- Answer both directions: “what remains for this legacy capability?” and “which legacy rules does this modern file implement?”.
- Put relationship-heavy traceability in Relate; keep status transitions, approvals and evidence in SQLite. Each fact has one writable owner.

## E. Operations and proof

- `doctor` checks both files, schema versions, generation links, read-only Cypher and recovery by reindexing.
- Back up SQLite before migrations. Relate remains rebuildable from source; document whether accepted semantic nodes need a separate export before they are added.
- Benchmark index time, second-index time, graph size and query latency on the four pinned large projects.
- Run the comparison in prompt 09 only after the intended Relate-backed product passes its tests.

## Done when

- Fresh indexing creates no SQLite graph tables and all graph reads still work.
- The full test suite and required grammar conformance suite pass on Windows, Linux and macOS.
- A killed index exposes either the old or new complete Relate generation.
- An agent run and its spec record the Relate generation used.
- Deleting `code.rl` makes code questions refuse with a reindex instruction while SQLite workflow history remains intact.
