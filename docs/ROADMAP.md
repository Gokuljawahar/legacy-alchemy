# Roadmap

Each milestone is releasable. A milestone is finished when its exit test passes, not when its tasks are ticked. Tasks are in [`.kiro/specs/platform-v1/tasks.md`](../.kiro/specs/platform-v1/tasks.md).

| Milestone | Result | Exit test |
|---|---|---|
| **M0 Foundation** | Works on Linux, macOS and Windows; CI; open-source basics | CI green on all three; a new contributor can install and run the tests from the README |
| **M1 One core** | One parser stack, one store | COBOL, PowerBuilder and Python pass the same conformance suite; the old modules are deleted |
| **M2 Any agent** (`0.2`, first PyPI release) | `init`, `install <host>`, graph query tools | `uvx legacy-alchemy init` to a correct answer about a COBOL sample in Kiro and one other host |
| **M3 Specs** (`0.3`) | Work queue, Analyst, Reviewer, rule ids, coverage | two workers spec a sample application, one is killed midway, and the run completes with no lost or duplicated work |
| **M4 Capabilities and plan** (`0.4`) | L2 to L4 specs, approvals, trace, Kiro export | every rule in the sample belongs to a capability or is excluded with a reason |
| **M5 Migration** (`0.5`) | Migrator and Verifier | one COBOL program migrated at level V2 or higher, with the full trace published |
| **1.0** | Stable CLI, MCP and spec formats | used on at least one application the maintainers did not choose |

After 1.0: more validated languages, shared team state, a graph viewer.

M2 is the point to announce the project: it is the first version a stranger can install and find useful.
