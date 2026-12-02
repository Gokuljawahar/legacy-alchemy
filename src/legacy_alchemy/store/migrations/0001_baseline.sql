-- Baseline (legacy schema v1), as created by MigrationState before the store layer.
-- Every statement is idempotent: a database that already has these tables is left alone.

CREATE TABLE IF NOT EXISTS "meta" (
   "key" TEXT PRIMARY KEY,
   "value" TEXT
);

CREATE TABLE IF NOT EXISTS "modules" (
   "relative_path" TEXT PRIMARY KEY,
   "status" TEXT,
   "language" TEXT,
   "summary" TEXT,
   "spec_path" TEXT,
   "error" TEXT,
   "updated_at" TEXT
);

CREATE TABLE IF NOT EXISTS "business_rules" (
   "id" INTEGER PRIMARY KEY,
   "relative_path" TEXT REFERENCES "modules"("relative_path"),
   "rule" TEXT,
   "created_at" TEXT
);

CREATE TABLE IF NOT EXISTS "pipeline" (
   "key" TEXT PRIMARY KEY,
   "value" TEXT
);

INSERT OR IGNORE INTO "pipeline" ("key", "value") VALUES
   ('pipeline_status', 'idle'),
   ('source_root', ''),
   ('started_at', ''),
   ('completed_at', '');
