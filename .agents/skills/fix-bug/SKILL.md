---
name: fix-bug
description: Fix a bug in Legacy Alchemy, starting from a failing test. Use when working on an issue labelled bug or when behaviour is wrong.
---

# Fix a bug

1. Read the whole issue and its comments. If someone else is assigned, stop and tell the user.
2. Reproduce it on an up-to-date `main`. If you cannot, report what you tried instead of guessing at a fix.
3. Write the smallest test that shows the bug. Run it and confirm it fails for the reason in the issue.
4. Find the cause. Search for the same mistake elsewhere and mention other cases, but fix only those the issue covers.
5. Make the smallest change that fixes the cause. Do not catch an exception just to hide it.
6. Run the new test, then the full checks in `AGENTS.md`. Compare any remaining failure with `main` before calling it unrelated.
7. Continue with the `prepare-pull-request` procedure.
