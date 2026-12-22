-- Schema v6: module specs, their rules and citations, reviews, and run costs
-- (platform-v1 task 15). The rows are the validated contracts in
-- contracts/specs.py; the workflow writes them (task 17), nothing does yet.
--
-- * specs: one row per spec an Analyst run produced. A retry adds a row with
--   the next attempt number, so a rejected spec and its reviews are kept.
-- * spec_rules, rule_citations: the spec's rules as data (ARCHITECTURE.md
--   section 7). A rule may cite any file of the module's context, such as a
--   copybook it includes; each citation keeps that file's hash, so a change to
--   it makes the rule stale (R5.2).
-- * reviews: one row per Reviewer run. A trigger refuses a review by the run
--   that wrote the spec (R6.5).
-- * run_costs: usage per run. NULL tokens or cost mean the runner did not
--   report them; they are shown as "unknown", never as 0 (R8.3).
CREATE TABLE specs (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   module_path TEXT NOT NULL CHECK (module_path <> ''),
   -- the module's own file when the context was issued
   source_sha256 TEXT NOT NULL CHECK (length(source_sha256) = 64),
   attempt INTEGER NOT NULL CHECK (attempt >= 1),
   status TEXT NOT NULL DEFAULT 'draft' CHECK (
      status IN ('draft', 'in_review', 'accepted', 'approved', 'rejected', 'stale')),
   -- the Analyst run that wrote it
   run_id INTEGER NOT NULL REFERENCES agent_runs(id),
   contract TEXT NOT NULL,
   body_json TEXT NOT NULL,
   created_at TEXT NOT NULL,
   UNIQUE (run_id),
   UNIQUE (project_id, module_path, source_sha256, attempt)
);
CREATE INDEX idx_specs_module ON specs (project_id, module_path, status);
CREATE TABLE spec_rules (
   id INTEGER PRIMARY KEY,
   spec_id INTEGER NOT NULL REFERENCES specs(id) ON DELETE CASCADE,
   -- BR-<MODULE>-NNN
   rule_key TEXT NOT NULL CHECK (rule_key GLOB 'BR-*'),
   position INTEGER NOT NULL CHECK (position >= 1),
   title TEXT NOT NULL CHECK (title <> ''),
   statement TEXT NOT NULL CHECK (statement <> ''),
   confidence TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
   UNIQUE (spec_id, rule_key),
   UNIQUE (spec_id, position)
);
CREATE INDEX idx_spec_rules_key ON spec_rules (rule_key);
CREATE TABLE rule_citations (
   id INTEGER PRIMARY KEY,
   rule_id INTEGER NOT NULL REFERENCES spec_rules(id) ON DELETE CASCADE,
   path TEXT NOT NULL CHECK (path <> ''),
   start_line INTEGER NOT NULL CHECK (start_line >= 1),
   end_line INTEGER NOT NULL,
   -- the cited file's hash when the context was issued
   file_sha256 TEXT NOT NULL CHECK (length(file_sha256) = 64),
   CHECK (end_line >= start_line)
);
CREATE INDEX idx_rule_citations_rule ON rule_citations (rule_id);
CREATE INDEX idx_rule_citations_path ON rule_citations (path);
CREATE TABLE reviews (
   id INTEGER PRIMARY KEY,
   spec_id INTEGER NOT NULL REFERENCES specs(id) ON DELETE CASCADE,
   -- the Reviewer run; never the run that wrote the spec
   run_id INTEGER NOT NULL REFERENCES agent_runs(id),
   verdict TEXT NOT NULL CHECK (verdict IN ('accept', 'reject')),
   contract TEXT NOT NULL,
   findings_json TEXT NOT NULL DEFAULT '[]',
   created_at TEXT NOT NULL,
   UNIQUE (run_id),
   CHECK (verdict = 'accept' OR findings_json <> '[]')
);
CREATE INDEX idx_reviews_spec ON reviews (spec_id);
CREATE TRIGGER reviews_not_by_the_author
BEFORE INSERT ON reviews
WHEN NEW.run_id = (SELECT run_id FROM specs WHERE id = NEW.spec_id)
BEGIN
   SELECT RAISE(ABORT, 'a run may not review the spec it wrote');
END;
CREATE TABLE run_costs (
   id INTEGER PRIMARY KEY,
   project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
   run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
   stage TEXT NOT NULL CHECK (stage <> ''),
   -- NULL: not tied to one module
   module_path TEXT,
   agent TEXT NOT NULL CHECK (agent <> ''),
   model TEXT,
   -- NULL: not reported, shown as "unknown"
   input_tokens INTEGER CHECK (input_tokens IS NULL OR input_tokens >= 0),
   output_tokens INTEGER CHECK (output_tokens IS NULL OR output_tokens >= 0),
   cost_usd REAL CHECK (cost_usd IS NULL OR cost_usd >= 0),
   recorded_at TEXT NOT NULL
);
CREATE INDEX idx_run_costs_project_stage ON run_costs (project_id, stage);
