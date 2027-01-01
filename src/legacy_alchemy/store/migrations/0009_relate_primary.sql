-- Schema v9: Relate becomes canonical for legacy-code facts; SQLite keeps
-- workflow history and links each agent result to the graph generation used.
--
-- The pre-migration backup preserves the former SQLite graph. `index` rebuilds
-- the canonical Relate graph deterministically from source.
DROP TABLE dependencies;
DROP TABLE edges;
DROP TABLE entities;
DROP TABLE data_stores;
DROP TABLE source_files;
DROP TABLE graph_pending;
DROP TABLE graph_state;

-- 0 means an older run whose graph generation is unknown.
ALTER TABLE agent_runs ADD COLUMN graph_generation INTEGER NOT NULL DEFAULT 0
   CHECK (graph_generation >= 0);
ALTER TABLE specs ADD COLUMN graph_generation INTEGER NOT NULL DEFAULT 0
   CHECK (graph_generation >= 0);
