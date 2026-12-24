# 13. Kiro as the agent

**Goal.** Users with Kiro and no Claude Code can use the product.

## What is known

`kiro-cli` 3.8.2 has `chat --no-interactive`, `--resume-id`, `--agent`, `--model` and `--trust-tools`. It is not known whether it can return structured output or report its usage.

## Steps

1. Read the current Kiro CLI documentation and `kiro-cli chat --help`. Answer, with the source for each: how to limit it to read-only tools, how to attach only our MCP server, output format, structured output, exit codes, usage, resuming. **Stop and show me.** If read-only cannot be enforced, we do not build this.
2. `KiroRunner` with the same `run` and `stop` as `ClaudeCodeRunner`. Share the process handling; do not copy it.
3. Without an output schema, the schema goes into the prompt and the answer must contain exactly one JSON object. The existing contract check does the rest.
4. The Guide on Kiro, if streaming and resuming allow it. Otherwise say in `/agent` that chat needs Claude Code.
5. `/agent claude|kiro`, saved in the project's `config.toml`. If only one is installed, use it and say so.

## Take care

- Never use `--trust-all-tools`.
- Usage that Kiro does not report is "unknown". The spending limit from 08 then cannot work, so require a call limit.

## Tests

A stand-in program like `stand_in_claude.py`, and the same contract tests for both runners.

## Line budget

About 250 lines.
