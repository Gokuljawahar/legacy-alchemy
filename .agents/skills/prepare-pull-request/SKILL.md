---
name: prepare-pull-request
description: Check a finished change and draft its pull request for Legacy Alchemy. Use before pushing or opening a pull request.
---

# Prepare a pull request

1. Update from `main` and resolve conflicts without dropping anyone's changes.
2. Read the full diff. Remove debugging code, unrelated edits, generated files and local paths.
3. Look for secrets, personal data and code that may not be shared.
4. Run every command and keep the output:
   ```bash
   ruff check src tests
   ruff format --check src tests
   mypy src
   pytest
   ```
5. If `tests/snapshots/` or `tests/expected/` changed, be ready to explain each file.
6. Update documentation, and add a line to `CHANGELOG.md` under "Unreleased" if users will notice the change.
7. Draft the title as `type: what changed` (`feat`, `fix`, `docs`, `test`, `refactor`, `chore`). Fill in the template briefly, from what actually happened. Include `Closes #<issue>`, any failures and which AI tools were used.
8. Show the diff summary and the draft to the user. They must understand the change and approve it before anything is pushed or posted.
