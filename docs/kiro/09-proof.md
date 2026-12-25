# 09. Proof: is this better than what people already have?

**Goal.** Find out before building more. A plain Claude Code session can also read COBOL, and Anthropic's `code-modernization` plugin extracts rules with citations that a second agent checks. If Legacy Alchemy is not clearly better at something, the design must change.

This prompt adds almost no product code. It prepares a fair test that the maintainer runs.

## The test

- **Sample:** 5 to 8 connected programs from one public COBOL application already pinned in `scripts/large_codebases.py`. Choose programs that share copybooks and call each other. Give the reasons for the choice.
- **The answer key comes first.** Kiro prepares a list of candidate business rules with source lines. The maintainer, or someone who knows COBOL, checks and corrects it **before any run**. It is committed first and not changed afterwards, except for errors, which are listed.
- **A:** plain Claude Code in the source folder, with one good prompt asking for the same spec format. Write that prompt as well as you can. A weak opponent proves nothing.
- **B:** Claude Code with Anthropic's [`code-modernization`](https://claude.com/marketplace/plugins/code-modernization) plugin, only its steps up to the extracted rules, at a fixed version. This is the opponent that matters.
- **C:** Legacy Alchemy `/specs`.
- Same model, three runs each.
- **A second, smaller sample in PowerBuilder**, from the PFC project already used in `docs/BENCHMARKS.md`: 3 connected objects. Large vendors already serve COBOL, so this shows whether we help where they do not.

## Measure

| Measure | How |
|---|---|
| Rules found | of the answer key, checked by a person |
| Wrong rules | statements the code does not support |
| Rules missed without a warning | of the answer key: neither found, nor in the open questions, nor in any list of gaps the tool itself gives |
| Citations that support the rule | sample of 30 per tool, checked by a person without knowing the tool |
| Cost, tokens, time | reported by the agent |
| Same result each time | rules found in all three runs |
| After changing one copybook | what must be redone, and its cost |

## Steps

1. Write `docs/COMPARISON.md` with method, sample, prompt A and empty result tables. **Stop for my review.**
2. Write one script, `scripts/compare.py`, that starts the runs with a spending limit and collects the numbers. It starts nothing without `--yes`.
3. After my runs, fill in the tables with the real numbers, also when they are bad. Do not summarise three runs as one good one.
4. Write the conclusion: where it is better, where it is worse, what to change.

## What the result decides

- **Clearly better** at rules found, wrong rules or repeat cost: go on with 10.
- **Better only at some things:** build the product around those and rewrite prompts 10 to 12.
- **Not better:** stop. The useful part may be the graph and the MCP server alone.
