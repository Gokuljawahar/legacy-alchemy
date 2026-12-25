# Comparison: is this better than what people already have?

**Status: ready for review. No run has been made, and there are no results yet.**

A plain Claude Code session can read COBOL. Anthropic's [`code-modernization`](https://claude.com/marketplace/plugins/code-modernization) plugin extracts cited rules that a second agent checks. This page describes a test of whether Legacy Alchemy is better at anything. The results go here whatever they are.

## What you need to do

1. Check the two answer keys (below). Nothing starts before every rule has a name under `checked_by`.
2. Read [prompt A](../benchmarks/comparison/prompt-a.md) and improve it if you can. A weak opponent proves nothing.
3. Start with one run of each tool on the COBOL sample. Look at the cost before you start the rest.

```
python scripts/compare.py run --model MODEL --sample cobol --runs 1          # shows what it would start
python scripts/compare.py run --model MODEL --sample cobol --runs 1 --yes    # starts it; costs money
python scripts/compare.py run --model MODEL --yes                            # the remaining runs
python scripts/compare.py sheets                                             # tables for you to judge
python scripts/compare.py run --model MODEL --sample cobol --changed --yes   # after one copybook changed
```

A run stops at 30 dollars (`--limit-usd`). All 18 runs together can therefore cost at most about 540 dollars. That is the limit, not the expected cost.

## The three tools

| | Tool | How it runs |
|---|---|---|
| **A** | Claude Code with one prompt | [prompt A](../benchmarks/comparison/prompt-a.md), in the source folder. It may start subagents. It returns the same spec format as C. |
| **B** | Claude Code with the `code-modernization` plugin, version 1.2.0 at commit `c9308d8` | `modernize-map`, then `modernize-extract-rules` at its default depth, Standard |
| **C** | Legacy Alchemy | `index`, then `run`: an Analyst and a Reviewer for each program |

All three get the same model, the same files and the same limit. None of them gets your settings, plugins, MCP servers or memory, or access to the web: both applications are public, and a description of them could be looked up.

Three points about B, because it is the opponent that matters:

- It asks a person before it starts many agents. For the COBOL sample it estimates 60 to 260 agents and 1.0 to 4.2 million tokens. The script approves the highest number, as the plugin's README describes.
- It leaves out PowerBuilder files, because it does not know their extensions, and says that they can be added by hand. The approval tells it to do that.
- Standard groups several decisions into one rule. That is no disadvantage here: a rule of the key counts as found wherever it is stated. If C only wins narrowly, B should also run at its more expensive depth, Thorough, before we claim anything.

## The samples

**COBOL: five programs of [AWS CardDemo](https://github.com/aws-samples/aws-mainframe-modernization-carddemo)** at commit `59cc6c2`, 2,972 lines, with the 14 copybooks they include.

| Program | Lines | What it does |
|---|---|---|
| `CBTRN02C` | 731 | checks and posts the daily transactions |
| `CBACT04C` | 652 | calculates monthly interest |
| `CBTRN03C` | 649 | prints the transaction report |
| `COTRN02C` | 783 | the screen that adds a transaction |
| `CSUTLDTC` | 157 | checks a date |

Why these: together they are the life of a transaction. It is entered or posted, it changes balances, interest is calculated from those balances, and it is reported. Four of the five share the transaction record (`CVTRA05Y`) and the card cross-reference (`CVACT03Y`), and three share the account record (`CVACT01Y`). They mix batch and screen programs, and contain behaviour that only shows when the control flow is followed.

Only one of them calls another (`COTRN02C` calls `CSUTLDTC`). The others are connected by files and copybooks, which is normal for batch COBOL.

**PowerBuilder: three objects of the PEAT demo in [PFC 2025](https://github.com/OpenSourcePFCLibraries/2025-Solution)** at commit `aebc16b`, 1,226 lines: the project list (`w_s_projectlist`), the wizard it opens (`w_r_projectwizard`), and the application manager through which the wizard refreshes the list (`n_cst_peat`). They have rules of their own, unlike most of PFC, which is a library.

## The answer keys

- [`key-cobol.csv`](../benchmarks/comparison/key-cobol.csv): 48 rules
- [`key-powerbuilder.csv`](../benchmarks/comparison/key-powerbuilder.csv): 17 rules

**They are candidates.** Claude wrote them by reading the programs, before any run and without using the three tools. A person who knows the language has to check each one: correct it, delete it, add what is missing, and put a name under `checked_by`. Adding matters most. The keys were written by a model of the same family as the one tested, so what such a model overlooks may be missing in both.

Check these first. They say that the program does something that looks like a mistake:

| Rule | Claim |
|---|---|
| C07 | A transaction that is over the limit and too late is only reported as too late. |
| C12 | When an account cannot be rewritten, the transaction is posted anyway. |
| C21 | The last account in the file never gets its interest. |
| C28 | The first transaction outside the date range ends the whole report. |
| C30, C31 | The last card's total is missing, and the last amount is counted twice. |
| P14 | The question about a team or complexity row says "category". |

The keys are committed before the first run. After that they change only for errors, and each change is listed here.

## How it is judged

`sheets` writes tables that name each run by a code, not by its tool. `codes.json` says which code is which. Open it only when everything is judged. The style of a rule can still give its tool away.

| Measure | How |
|---|---|
| Rules found | `found-*.csv`: for each rule of the key and each run, is it stated? The sheet points to the rules that cite the same lines. If none of them fits, look through the others. |
| Rules missed without a warning | same sheet: not found, and not in the run's open questions or gaps either |
| Citations that support the rule | `citations-*.csv`: 30 for each tool, mixed, with the source lines next to them |
| Wrong rules | same sheet: the code contradicts the rule |
| Cost, tokens, time | as Claude Code reports them, subagents included |
| Same result each time | rules of the key found in all three runs |
| After one copybook changed | the credit limit in `CVACT01Y` loses its decimals, and each tool updates its first run: A is told which file changed, B extracts again, C runs again |

A run that fails or stops at the limit is reported as that. If it stopped at the limit, it is repeated with a higher one, not counted as rules missed.

## Results

Not run yet. Three numbers in a cell are the three runs, not their average.

### COBOL, 48 rules

| Measure | A | B | C |
|---|---|---|---|
| Rules found | | | |
| Found in all three runs | | | |
| Missed without a warning | | | |
| Citations that support the rule, of 30 | | | |
| Wrong rules, of 30 | | | |
| Cost | | | |
| Tokens in / out | | | |
| Time | | | |
| After the copybook changed: programs done again, cost | | | |

### PowerBuilder, 17 rules

| Measure | A | B | C |
|---|---|---|---|
| Rules found | | | |
| Found in all three runs | | | |
| Missed without a warning | | | |
| Citations that support the rule, of 30 | | | |
| Wrong rules, of 30 | | | |
| Cost | | | |
| Tokens in / out | | | |
| Time | | | |

## What this test cannot show

- **Both samples are small.** With five programs, everything fits into one context. A graph should help more in a system of thousands of programs, but this test does not show that.
- **CardDemo is well known.** The model may have seen it in training, and the plugin's README names it as one of its test projects. Both can only help the tools, not hurt them. PEAT is much less known.
- **We made this test and one of the tools.** That is why the key comes first, the judging is blind, and the prompts, the script and every raw result are in the repository.

## What was tried without a model

The script was run with Claude Code 2.1.358 against a stand-in for the model on this computer, which costs nothing. All three tools started with the options above, B's scripts and agents were allowed to work, and B was not allowed to change or delete the source. After the change in `CVACT01Y`, C did three programs again (`CBTRN02C`, `CBACT04C`, `COTRN02C`) and kept the other two. This says nothing about the quality of the rules.
