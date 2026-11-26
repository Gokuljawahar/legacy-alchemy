---
inclusion: auto
name: legacy-alchemy
description: Legacy Alchemy is available as an MCP server in this workspace. Use it to analyse legacy codebases and generate Language-Agnostic Specs.
---

# Legacy Alchemy — MCP Tools

Legacy Alchemy is installed in this workspace. You can call its tools directly.

## Available tools

| Tool | What it does |
|------|-------------|
| `la_init` | Initialise a legacy-alchemy project (`directory`, `name`, `description`, `force`) |
| `la_analyze` | Run the full pipeline — Scan → Graph → Archaeologist → Logic Miner → Spec Writer (`directory`, `source`, `force`) |
| `la_status` | Return migration progress as JSON (`directory`) |
| `la_spec_list` | List all generated spec files (`directory`) |
| `la_spec_read` | Read a spec by name (`directory`, `spec_name`) |
| `la_graph_stats` | Graph statistics — file count, languages, hubs (`directory`) |
| `la_graph_query` | Dependency query for a file (`directory`, `relative_path`, `direction`) |
| `la_graph_cypher` | Run arbitrary read-only Cypher against the code graph (`directory`, `statement`, `params`) |
| `la_graph_find_feature` | Find all files defining symbols matching a keyword — locate feature boundaries (`directory`, `keyword`) |
| `la_graph_import_chain` | Shortest import path between two files (`directory`, `from_path`, `to_path`) |
| `la_search` | FTS5 full-text search over module summaries (`directory`, `query`) |
| `la_memory_set` | Persist a cross-session agent memory entry (`directory`, `key`, `value`, `agent`) |
| `la_memory_get` | Retrieve a memory entry (`directory`, `key`) |

## Graph schema (Cypher)

The code graph lives in `.legacy-alchemy/code.rl` — a relate embedded Cypher database.

```
(:File   {path, language, lines, sha256, size_bytes})
(:Symbol {name, kind})

(:File)-[:IMPORTS]->(:File)    — file imports another file
(:File)-[:DEFINES]->(:Symbol)  — file defines a function or class
```

### Example Cypher queries for `la_graph_cypher`

```cypher
-- Top 10 most-imported files (architectural hubs)
MATCH (f:File)<-[:IMPORTS]-(g) RETURN f.path, count(g) AS fan_in ORDER BY fan_in DESC LIMIT 10

-- All files touching auth/login logic
MATCH (f:File)-[:DEFINES]->(s:Symbol)
WHERE toLower(s.name) =~ '.*(auth|login|token|session).*'
RETURN f.path, s.name

-- All files that import a specific module
MATCH (f:File)-[:IMPORTS]->(:File {path: 'src/models.py'}) RETURN f.path

-- Full import chain (shortest path)
MATCH path = shortestPath((:File {path: $from})-[:IMPORTS*1..10]->(:File {path: $to}))
RETURN [n IN nodes(path) | n.path] AS chain
```

## Typical workflow

```
1. la_init      directory="/path/to/project"
2. la_analyze   directory="/path/to/project"  source="/path/to/legacy/src"
3. la_status    directory="/path/to/project"
4. la_spec_list directory="/path/to/project"
5. la_spec_read directory="/path/to/project"  spec_name="<name from list>"
```

The `directory` argument is always the project root where `.legacy-alchemy/` lives.
