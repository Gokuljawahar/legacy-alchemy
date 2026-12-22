-- Schema v5: the parse result of each file (platform-v1 task 9).
--
-- Resolution needs the facts of every file, changed or not. Keeping them here
-- lets indexing parse only files whose hash or parser version changed (R2.5).
-- NULL means "not cached": the file is parsed on the next run.
ALTER TABLE source_files ADD COLUMN facts_json TEXT;
