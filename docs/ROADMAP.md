# Roadmap

Each milestone is releasable. A milestone is finished when its exit test passes, not when its tasks are ticked. The work order is in [`docs/kiro/README.md`](kiro/README.md).

| Milestone | Result | Exit test |
|---|---|---|
| **M0 Foundation** | Works on Linux, macOS and Windows; CI; open-source basics | CI green on all three; a new contributor can install and run the tests from the README |
| **M1 One core** | One parser stack, one store | COBOL and PowerBuilder pass the same conformance suite; the old modules are deleted |
| **M2 Session** (prompts 01 to 08) | One spec system, the old pipeline and Python support removed, JCL added, languages as plug-ins, an interactive session with visible agents, chat, and cost control | in one session, a user asks a question and gets a cited answer, runs parallel agents, stops and continues them, and approves the specs; the spending limit holds |
| **M3 Proof** (09) | The same COBOL sample with a plain coding agent and with Legacy Alchemy | published comparison of rules found, errors, cost and time, whatever the result |
| **M4 First release** (02d, 13, 14; `0.2`) | one install command for every agent, prebuilt grammars, `doctor`, more agents | a stranger installs it and gets a correct answer about a COBOL sample within five minutes |
| **M5 Capabilities and plan** (10, 11; `0.3`) | capabilities, target design, tasks | every rule in the sample belongs to a capability or is excluded with a reason |
| **M6 Migration** (12; `0.4`) | Migrator and Verifier | one COBOL program migrated to Java at level V2 or higher, with the full trace published |
| **1.0** | Stable CLI, MCP and spec formats | used on at least one application the maintainers did not choose |

M2 and M3 come first because they test the main idea. If M3 shows no advantage, we change the design before building more. The installer (02d) and the packaging (14) are done early, inside M2, because nobody can try the rest without them; the announcement still waits for M4.

After 1.0: more validated languages, shared team state, a web view.

M4 is the point to announce the project: it is the first version a stranger can install and find useful.
