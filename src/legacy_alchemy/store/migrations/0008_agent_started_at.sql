-- Schema v8: when the agent itself started. agent_runs.started_at is set when
-- a run is queued (the workflow creates the row before the agent starts, so
-- the run id is in the checkpoint), so finished_at - started_at includes the
-- wait for a free worker. agent_started_at is set each time the agent is
-- started for the run; a call made again after a kill or Ctrl+C overwrites
-- it. NULL: no agent has started for this run.
ALTER TABLE agent_runs ADD COLUMN agent_started_at TEXT;
