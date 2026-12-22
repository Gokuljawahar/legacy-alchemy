-- Schema v4: facts from legacy languages (platform-v1 task 8).
--
-- * entities.kind is open: COBOL programs and paragraphs, PowerBuilder objects,
--   controls and events are units too. Only an empty kind is refused.
-- * entities.spelling keeps a name as written when it is case-folded.
-- * data_stores: tables, files, queues, screens, DataWindows ... a program uses.
-- * edges gain INCLUDES (COBOL COPY) and ACCESSES (data use, with op). An
--   ACCESSES edge points at a data store, never at an entity.
--
-- SQLite cannot change a CHECK constraint, so entities and edges are rebuilt.
-- Foreign keys are on during migrations and cannot be switched off inside the
-- migration's transaction, and dropping a table that others reference deletes
-- their rows through ON DELETE CASCADE. So the new tables are created beside the
-- old ones and reference each other (edges_v4 -> entities_v4, never the old
-- entities, or dropping that would delete the copied edges); the rows are
-- copied, the old tables dropped, and RENAME updates the references to the
-- final names.
-- Row ids are copied, so nothing that stored an id changes.

CREATE TABLE data_stores (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   -- table | file | dataset | queue | screen | datawindow | transaction ...
   kind TEXT NOT NULL CHECK (kind <> ''),
   name TEXT NOT NULL CHECK (name <> ''),
   -- SQL schema in PROD.ACCOUNT; '' when there is none (NULLs are never equal
   -- in UNIQUE, which would allow duplicates)
   qualifier TEXT NOT NULL DEFAULT '',
   UNIQUE (project_id, kind, qualifier, name)
);

CREATE TABLE entities_v4 (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   file_id INTEGER NOT NULL REFERENCES source_files(id) ON DELETE CASCADE,
   -- path::qualified_name, with #2, #3 for redefinitions in one file
   node_id TEXT NOT NULL,
   kind TEXT NOT NULL CHECK (kind <> ''),
   name TEXT NOT NULL,
   qualified_name TEXT NOT NULL,
   parent_id INTEGER REFERENCES entities_v4(id) ON DELETE CASCADE,
   start_line INTEGER NOT NULL,
   end_line INTEGER NOT NULL,
   signature TEXT,
   docstring TEXT,
   decorators_json TEXT NOT NULL DEFAULT '[]',
   spelling TEXT,
   UNIQUE (project_id, node_id),
   CHECK (start_line >= 1 AND end_line >= start_line)
);

INSERT INTO entities_v4 (id, project_id, file_id, node_id, kind, name,
   qualified_name, parent_id, start_line, end_line, signature, docstring,
   decorators_json)
SELECT id, project_id, file_id, node_id, kind, name, qualified_name, parent_id,
   start_line, end_line, signature, docstring, decorators_json
FROM entities ORDER BY id;

CREATE TABLE edges_v4 (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   kind TEXT NOT NULL CHECK (
      kind IN ('DEFINES', 'IMPORTS', 'INHERITS', 'CALLS', 'INCLUDES', 'ACCESSES')),
   src_entity_id INTEGER NOT NULL REFERENCES entities_v4(id) ON DELETE CASCADE,
   -- Edges into an entity are removed with it; the resolver recreates them.
   dst_entity_id INTEGER REFERENCES entities_v4(id) ON DELETE CASCADE,
   dst_store_id INTEGER REFERENCES data_stores(id) ON DELETE CASCADE,
   -- as written, or the dotted name with aliases expanded for external targets
   dst_ref TEXT NOT NULL,
   line INTEGER NOT NULL,
   resolution TEXT NOT NULL CHECK (resolution IN ('exact', 'heuristic', 'unresolved')),
   reason TEXT NOT NULL,
   candidates_json TEXT NOT NULL DEFAULT '[]',
   -- ACCESSES only: what the statement does to the store
   op TEXT CHECK (op IN ('read', 'write', 'update', 'delete', 'access')),
   CHECK ((kind = 'ACCESSES') = (op IS NOT NULL)),
   -- a store target only on ACCESSES, an entity target never on ACCESSES
   CHECK (dst_store_id IS NULL OR kind = 'ACCESSES'),
   CHECK (dst_entity_id IS NULL OR kind <> 'ACCESSES'),
   -- an edge has a target exactly when it is not unresolved
   CHECK ((resolution = 'unresolved') = (dst_entity_id IS NULL AND dst_store_id IS NULL))
);

INSERT INTO edges_v4 (id, project_id, kind, src_entity_id, dst_entity_id,
   dst_ref, line, resolution, reason, candidates_json)
SELECT id, project_id, kind, src_entity_id, dst_entity_id, dst_ref, line,
   resolution, reason, candidates_json
FROM edges ORDER BY id;

DROP TABLE edges;
DROP TABLE entities;
ALTER TABLE entities_v4 RENAME TO entities;
ALTER TABLE edges_v4 RENAME TO edges;

CREATE INDEX idx_entities_file ON entities (file_id);
CREATE INDEX idx_entities_project_qname ON entities (project_id, qualified_name);
CREATE INDEX idx_entities_name ON entities (name);
CREATE INDEX idx_entities_parent ON entities (parent_id);
CREATE INDEX idx_edges_src ON edges (src_entity_id);
CREATE INDEX idx_edges_dst ON edges (dst_entity_id);
CREATE INDEX idx_edges_dst_store ON edges (dst_store_id);
CREATE INDEX idx_edges_project_kind ON edges (project_id, kind);
