-- Schema v3: projects, parsed files and entities, graph edges, resolver
-- dependencies, modernization tasks, agent runs, decisions, graph sync state.
--
-- SQLite is canonical for parsed facts. The relate graph is a derived index that
-- can be rebuilt from `entities` and `edges` (design.md section 4.1).
-- Foreign keys are enforced by the store (PRAGMA foreign_keys=ON per connection).

CREATE TABLE projects (
   id INTEGER PRIMARY KEY,
   name TEXT NOT NULL,
   root_path TEXT NOT NULL UNIQUE,
   source_root TEXT NOT NULL DEFAULT '',
   created_at TEXT NOT NULL
);

CREATE TABLE source_files (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   path TEXT NOT NULL,
   language TEXT NOT NULL,
   sha256 TEXT NOT NULL,
   lines INTEGER NOT NULL DEFAULT 0,
   size_bytes INTEGER NOT NULL DEFAULT 0,
   parser TEXT,
   parser_version TEXT,
   -- parsed: read fully. partial: parse errors, symbols may be missing.
   -- unparsed: no parser for the language.
   parse_status TEXT NOT NULL DEFAULT 'parsed'
      CHECK (parse_status IN ('parsed', 'partial', 'unparsed')),
   diagnostics_json TEXT NOT NULL DEFAULT '[]',
   parsed_at TEXT,
   UNIQUE (project_id, path)
);

CREATE TABLE entities (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   file_id INTEGER NOT NULL REFERENCES source_files(id) ON DELETE CASCADE,
   -- path::qualified_name, with #2, #3 for redefinitions in one file
   node_id TEXT NOT NULL,
   kind TEXT NOT NULL CHECK (kind IN ('module', 'class', 'function', 'method')),
   name TEXT NOT NULL,
   qualified_name TEXT NOT NULL,
   parent_id INTEGER REFERENCES entities(id) ON DELETE CASCADE,
   start_line INTEGER NOT NULL,
   end_line INTEGER NOT NULL,
   signature TEXT,
   docstring TEXT,
   decorators_json TEXT NOT NULL DEFAULT '[]',
   UNIQUE (project_id, node_id),
   CHECK (start_line >= 1 AND end_line >= start_line)
);
CREATE INDEX idx_entities_file ON entities (file_id);
CREATE INDEX idx_entities_project_qname ON entities (project_id, qualified_name);
CREATE INDEX idx_entities_name ON entities (name);
CREATE INDEX idx_entities_parent ON entities (parent_id);

CREATE TABLE edges (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   kind TEXT NOT NULL CHECK (kind IN ('DEFINES', 'IMPORTS', 'INHERITS', 'CALLS')),
   src_entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
   -- Edges into an entity are removed with it; the resolver recreates them.
   dst_entity_id INTEGER REFERENCES entities(id) ON DELETE CASCADE,
   -- as written, or the dotted name with aliases expanded for external targets
   dst_ref TEXT NOT NULL,
   line INTEGER NOT NULL,
   resolution TEXT NOT NULL CHECK (resolution IN ('exact', 'heuristic', 'unresolved')),
   reason TEXT NOT NULL,
   -- other possible targets: the candidates of an ambiguous edge, the overrides
   -- of a self call (node ids)
   candidates_json TEXT NOT NULL DEFAULT '[]',
   -- an edge has a target exactly when it is not unresolved
   CHECK ((resolution = 'unresolved') = (dst_entity_id IS NULL))
);
CREATE INDEX idx_edges_src ON edges (src_entity_id);
CREATE INDEX idx_edges_dst ON edges (dst_entity_id);
CREATE INDEX idx_edges_project_kind ON edges (project_id, kind);

CREATE TABLE dependencies (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   source_file_id INTEGER NOT NULL REFERENCES source_files(id) ON DELETE CASCADE,
   target TEXT NOT NULL,
   kind TEXT NOT NULL
      CHECK (kind IN ('internal', 'stdlib', 'third_party', 'unresolved')),
   target_file_id INTEGER REFERENCES source_files(id) ON DELETE CASCADE,
   line INTEGER NOT NULL,
   resolution TEXT NOT NULL CHECK (resolution IN ('exact', 'heuristic', 'unresolved')),
   CHECK ((kind = 'internal') = (target_file_id IS NOT NULL))
);
CREATE INDEX idx_dependencies_source ON dependencies (source_file_id);
CREATE INDEX idx_dependencies_target ON dependencies (target_file_id);

CREATE TABLE mod_tasks (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   title TEXT NOT NULL,
   kind TEXT NOT NULL,
   target_node_id TEXT,
   scope_json TEXT NOT NULL DEFAULT '{}',
   status TEXT NOT NULL DEFAULT 'proposed' CHECK (
      status IN ('proposed', 'approved', 'rejected', 'in_progress',
                 'verifying', 'done', 'failed', 'blocked')),
   priority INTEGER NOT NULL DEFAULT 0,
   plan_json TEXT NOT NULL DEFAULT '{}',
   created_by_run INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
   branch TEXT,
   result_json TEXT,
   created_at TEXT NOT NULL,
   updated_at TEXT NOT NULL
);
CREATE INDEX idx_mod_tasks_project_status ON mod_tasks (project_id, status);

CREATE TABLE task_deps (
   task_id INTEGER NOT NULL REFERENCES mod_tasks(id) ON DELETE CASCADE,
   depends_on_id INTEGER NOT NULL REFERENCES mod_tasks(id) ON DELETE CASCADE,
   PRIMARY KEY (task_id, depends_on_id),
   CHECK (task_id <> depends_on_id)
);

CREATE TABLE agent_runs (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   agent TEXT NOT NULL,
   persona TEXT,
   lens TEXT,
   parent_run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
   task_id INTEGER REFERENCES mod_tasks(id) ON DELETE SET NULL,
   contract TEXT NOT NULL,
   input_json TEXT NOT NULL,
   output_json TEXT,
   status TEXT NOT NULL DEFAULT 'started'
      CHECK (status IN ('started', 'succeeded', 'failed', 'rejected')),
   error TEXT,
   started_at TEXT NOT NULL,
   finished_at TEXT
);
CREATE INDEX idx_agent_runs_project_agent ON agent_runs (project_id, agent);
CREATE INDEX idx_agent_runs_parent ON agent_runs (parent_run_id);
CREATE INDEX idx_agent_runs_task ON agent_runs (task_id);

CREATE TABLE decisions (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   task_id INTEGER REFERENCES mod_tasks(id) ON DELETE SET NULL,
   run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
   kind TEXT NOT NULL CHECK (kind IN ('decision', 'note', 'risk', 'assumption')),
   body TEXT NOT NULL,
   author TEXT NOT NULL DEFAULT '',
   created_at TEXT NOT NULL
);
CREATE INDEX idx_decisions_project ON decisions (project_id, kind);
CREATE INDEX idx_decisions_task ON decisions (task_id);

-- Sync state between this database and the derived relate graph (design 4.1).
CREATE TABLE graph_state (
   project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
   generation INTEGER NOT NULL DEFAULT 0,
   status TEXT NOT NULL DEFAULT 'synced' CHECK (status IN ('synced', 'dirty')),
   entity_count INTEGER NOT NULL DEFAULT 0,
   edge_count INTEGER NOT NULL DEFAULT 0,
   synced_at TEXT
);

CREATE TABLE graph_pending (
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   path TEXT NOT NULL,
   generation INTEGER NOT NULL,
   PRIMARY KEY (project_id, path)
);
