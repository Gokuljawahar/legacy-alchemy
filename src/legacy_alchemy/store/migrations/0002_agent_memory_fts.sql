-- Legacy schema v2: agent memory, full-text search over module summaries, indexes.
-- Idempotent. A database whose version row says 1 but which already holds these
-- objects (an older run closed before its version bump was committed) is safe.

CREATE TABLE IF NOT EXISTS "agent_memory" (
   "key" TEXT PRIMARY KEY,
   "value" TEXT,
   "agent" TEXT,
   "updated_at" TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS modules_fts
   USING fts5(relative_path, summary, content=modules, content_rowid=rowid);

-- Rebuilding is idempotent and brings the index in line with `modules`.
INSERT INTO modules_fts(modules_fts) VALUES ('rebuild');

CREATE INDEX IF NOT EXISTS "idx_modules_status" ON "modules" ("status");
CREATE INDEX IF NOT EXISTS "idx_modules_language" ON "modules" ("language");
CREATE INDEX IF NOT EXISTS "idx_business_rules_relative_path"
   ON "business_rules" ("relative_path");
