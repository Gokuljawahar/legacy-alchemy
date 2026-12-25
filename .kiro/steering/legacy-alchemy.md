---
inclusion: auto
name: legacy-alchemy
description: Legacy Alchemy is available as an MCP server in this workspace. Use it to analyse legacy codebases and write Language-Agnostic Specs.
---

# Legacy Alchemy — MCP Tools

Legacy Alchemy parses code and builds a code graph in plain Python. It never
calls an LLM: **you write the specs**, from the context its tools return.

It parses legacy languages only: COBOL with copybooks, JCL and PowerBuilder today.
Python, Java and C# are not legacy languages; `la_analyze` lists Python files
under `not_a_legacy_language` and does not index them.

## Available tools

| Tool | What it does |
|------|-------------|
| `la_init` | Initialise a legacy-alchemy project (`directory`, `name`, `description`, `force`) |
| `la_analyze` | Parse the source into the code graph; unchanged files are not parsed again (`directory`, `source`, `force`) |
| `la_status` | The state of every module's spec as JSON (`directory`) |
| `la_spec_next` | Modules that still need a spec, dependencies first (`directory`, `limit`) |
| `la_spec_context` | The input `legacy-alchemy run` gives its Analyst for one module, and the JSON schema of the spec (`directory`, `relative_path`) |
| `la_spec_write` | Validate and save the spec you wrote as a draft; returns errors naming the field (`directory`, `relative_path`, `content`) |
| `la_gaps` | The code that no rule of a spec cites, per module, and the files that could not be read (`directory`, `relative_path`) |
| `la_spec_list` | The current spec of every module that has one (`directory`) |
| `la_spec_read` | One spec as Markdown, by module path (`directory`, `spec_name`) |
| `la_graph_stats` | Graph statistics — file count, languages, hubs (`directory`) |
| `la_graph_query` | Dependency query for a file (`directory`, `relative_path`, `direction`) |
| `la_graph_symbols` | Functions/classes/methods in a file with line ranges, callees and callers (`directory`, `relative_path`) |
| `la_read_source` | Read source lines or one symbol, to ground claims in code (`directory`, `relative_path`, `start_line`, `end_line`, `symbol`) |
| `la_search` | Find units by name, and specs by purpose or rule statement (`directory`, `query`, `limit`) |
| `la_graph_cypher` | Read-only Cypher over File/Symbol nodes and DEFINES/INCLUDES/CALLS edges (`directory`, `statement`, `params`) |

## Workflow

```
1. la_init       directory="/path/to/project"
2. la_analyze    directory="/path/to/project"  source="/path/to/legacy/src"
3. la_spec_next  directory="/path/to/project"
4. for each module in "next":
     la_spec_context  directory=...  relative_path=<module>
     write the spec yourself as JSON matching "output_schema"
     la_spec_write    directory=...  relative_path=<module>  content=<json>
     if "saved" is false, fix the listed errors and call la_spec_write again
5. repeat 3-4 until "remaining" is 0
```

Rules for writing specs:
- Only state what the input and source show. Read more with `la_read_source` if needed.
- Every rule cites lines of a file in the input, as path, start_line and end_line.
- Put anything unclear in "open_questions".
- A saved spec is a draft. `legacy-alchemy run` has it reviewed; the user approves it.

The `directory` argument is always the project root where `.legacy-alchemy/` lives.
