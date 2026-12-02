<!-- legacy-alchemy: source_sha256=27095482504fde2251ccf06b126cae3730f294d174ceeea1a32a1e0c8951c7a7 written_at=2026-12-02T10:58:58.070617+00:00 author=llm -->
# Spec: `legacy_alchemy/init.py`

## Purpose
Sets up a Legacy Alchemy project in a directory, much like `git init`. It creates the project's state folder, a configuration file that names and describes the project, and an ignore file that tells the scanner which paths to skip. Both the command-line tool and the MCP server use it to initialise projects and to check whether a directory is already a project.

## Responsibilities
- `is_initialized` reports whether a directory is already a Legacy Alchemy project.
- `run_init` validates the target directory, refuses to overwrite an existing project unless forced, creates the project files and reports the result.
- `_write_config` writes the project configuration (name, description, creation time, format version).
- `_write_ignore` writes the default ignore list, only when none exists.
- `_legacy_dir` gives the location of the state folder inside a project directory.

## Business Rules
- A directory counts as a project only when its state folder contains the configuration file; the folder alone is not enough. (L26-L27)
- The state folder is always named `.legacy-alchemy`, the configuration file `config.toml`, and the ignore file `.legacyignore`. (L17-L19)
- When no directory is given, the current working directory is used; a given directory is resolved to an absolute path. (L61)
- Initialisation fails if the target directory does not exist. (L63-L65)
- Initialising an existing project fails unless the caller forces it. (L67-L79)
- The project name defaults to the directory's name when none is given. (L81)
- The configuration records the project name, the description, the creation time in UTC, and format version "1". (L30-L43)
- A forced re-initialisation rewrites the configuration, so the creation time is reset. (L83-L84)
- An existing ignore file is never overwritten, even when forced. (L48)
- The default ignore list excludes virtual environments, Python bytecode and caches, Git metadata, and build output. (L50-L56)
- The steps run in a fixed order: create the state folder, then write the configuration, then write the ignore file. (L82-L91)

## Inputs and Outputs
Inputs: an optional directory path, an optional project name, a description string, and a force flag.
Outputs: the state folder and `config.toml` inside it, plus `.legacyignore` in the project directory. Progress and the final result are shown to the user as console messages. Failures end the operation with an abort signal rather than a return value. `is_initialized` takes a directory and returns true or false.

## Dependencies
It has no dependencies inside Legacy Alchemy. It uses a command-line framework only for its abort signal, and a console-formatting library for messages. The command-line tool and the MCP server both call `run_init` and `is_initialized`.

## Data Access
- `.legacy-alchemy/` directory: create (L83)
- `.legacy-alchemy/config.toml`: read existence (L27), write (L33)
- `.legacyignore`: read existence (L48), write (L49)

## Error Handling
A missing target directory, or an existing project without force, prints an explanatory message and raises an abort (L64-L65, L68-L79). Callers are expected to catch it; the MCP server, for example, turns it into an "already initialised" reply. File-system errors while creating the folder or writing files are not handled and reach the caller.

## Migration Notes
- The configuration is built by inserting the name and description into text without escaping, so a name or description containing a double quote produces an invalid configuration file. A rewrite should use a proper TOML writer.
- The abort signal comes from the command-line framework, which ties this logic to the CLI. A rewrite should return a result or raise a domain error, and let the CLI and MCP layers present it.
- Console output is mixed into the logic. It should move to the presentation layer.

## Open Questions
- Should a forced re-initialisation keep the original creation time instead of resetting it?
- Should forcing also refresh the ignore file? Currently it never does.
