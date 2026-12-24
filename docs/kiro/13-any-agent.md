# 13. Any agent can do the work

**Goal.** The Analyst and Reviewer can run on Kiro and other agents, not only on Claude Code.

Prompt 07 already talks to them over ACP. This prompt uses the same client for the workflow.

## Steps

1. From the result of 07, list per agent: is read-only enforced, does it report usage, does it run on Windows. Offer only agents that pass the first.
2. `AcpRunner` with the same `run` and `stop` as `ClaudeCodeRunner`: one new session per call, so the Reviewer never sees the Analyst's work.
3. ACP has no output schema. The schema goes into the prompt, the answer must contain exactly one JSON object, and the existing contract check does the rest.
4. Compare both runners on the same modules: accepted at the first attempt, invalid outputs, cost. If ACP is as good for Claude too, propose deleting `ClaudeCodeRunner`. **Stop and show me the numbers.**

## Take care

- An agent that does not report usage cannot respect the spending limit from 08. Require a call limit for it.
- Permission requests are refused, except for reading below the source folder.

## Tests

The stand-in ACP agent from 07, and the same contract tests for both runners.

## Line budget

About 150 lines.
