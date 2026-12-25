# 05b. What did we miss?

**Goal.** Show, without a model, which code no business rule mentions. A spec that leaves something out looks the same as a complete one. That is the most dangerous mistake in a modernization, and general tools do not report it.

```
/gaps                 all modules: how much of the code is in no rule
/gaps LATEFEE.cbl     the parts of one module, where they are and what they do
```

## How it works

- A **part** is the smallest unit that runs code: a paragraph, function, event or step. Code that stands outside every paragraph is a part too, as far as the graph knows calls and data accesses there.
- A part counts as covered when a citation of any rule touches its lines. Nothing is guessed and no agent is asked.
- Parts that are known to write data come first, the rest follow in source order.
- The Reviewer gets the list and must read each part. It rejects a spec when one of them holds a rule that the spec leaves out.
- `/approve` shows the number for each spec before the user decides.
- Any agent can use it: the MCP tool `la_gaps`, and `la_spec_write` returns the list for the spec just written.

## What it does not say

- A part without a rule can be fine: opening a file, an exit paragraph.
- A covered part can hold a second rule that nobody wrote down, and a citation of a whole program covers everything.
- A module that could not be read completely may have more parts. The report says so.
- "Known calls and data" is what the graph has. **`READ`, `WRITE`, `REWRITE`, `DELETE` and `START` on ordinary COBOL files are not in the graph yet**, only CICS and SQL. A batch paragraph that updates a master file is listed, but not as a writer. This is the first thing to fix in the COBOL work, because `/impact` misses it too.
- Files in which nothing was recognised as code are counted by language and never called complete: copybooks, DataWindows and languages without an extraction query, such as PL/I today.
- A spec whose source changed is not measured, because its line numbers mean nothing.

## Next, if the proof (09) shows that it helps

Let the Analyst give a reason for each part that needs no rule. Then every part is either in a rule or excluded with a reason, and code can check that.
