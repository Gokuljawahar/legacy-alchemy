# Contributing

Thank you for helping to modernize legacy code. First-time contributors are welcome.

You do not have to write Python. A small COBOL, JCL, PowerBuilder, PL/SQL, VB6 or RPG sample with the correct answer is one of the most useful contributions.

By taking part you agree to the [code of conduct](CODE_OF_CONDUCT.md) and the [AI policy](AI_POLICY.md).

## 1. Find or raise an issue

- **Start here:** [good first issues](https://github.com/Gokuljawahar/legacy-alchemy/labels/good%20first%20issue) or [help wanted](https://github.com/Gokuljawahar/legacy-alchemy/labels/help%20wanted).
- **Claim it** by commenting, and wait to be assigned so that two people do not do the same work. If there is no activity for 14 days, someone else may take it.
- **Raise a new one** with a [template](https://github.com/Gokuljawahar/legacy-alchemy/issues/new/choose). Search first. One problem per issue.
- **Typos and small documentation fixes** need no issue.
- **Larger changes**, new dependencies, and changes to CLI commands or MCP tools must be agreed in an issue before you write code.
- **Security problems** are reported privately. See [SECURITY.md](SECURITY.md).

Issues labelled `status: blocked` or `status: in progress` are not ready to be picked up.

## 2. Set up

You need Python 3.11+, git and [uv](https://docs.astral.sh/uv/). Fork the repository on GitHub, then:

```bash
git clone https://github.com/<your-name>/legacy-alchemy.git
cd legacy-alchemy
git remote add upstream https://github.com/Gokuljawahar/legacy-alchemy.git
uv venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
uv pip install -e ".[dev]"
pytest -m "not slow" --no-cov
```

Some tests are skipped until you build a grammar: `legacy-alchemy grammars build powerbuilder`.

If tests fail on a fresh copy, check [the latest run on `main`](https://github.com/Gokuljawahar/legacy-alchemy/actions/workflows/ci.yml?query=branch%3Amain) to see whether the failure is known.

### Using an AI agent

Start it in the repository root. [`AGENTS.md`](AGENTS.md) holds the project rules, and `.agents/skills/` holds step-by-step procedures. For example:

> Read AGENTS.md. Work on issue #8 using the add-language procedure. Show me your plan first.

Then read the result yourself. You are responsible for it.

## 3. Make the change

```bash
git fetch upstream
git switch -c fix/short-description upstream/main
```

- Name branches `feat/`, `fix/`, `docs/`, `test/`, `refactor/` or `chore/` plus a short description.
- Follow the [coding standards](docs/CODING_STANDARDS.md).
- Add a test that fails without your change.

Before you push:

```bash
ruff check src tests
ruff format src tests
mypy src
pytest
```

Command help, MCP tools and output are compared with files in `tests/snapshots/` and `tests/expected/`. After an **intended** change, update them and explain the difference in the pull request:

```bash
UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py tests/test_expected_output.py --no-cov
# PowerShell: $env:UPDATE_SNAPSHOTS=1; pytest ...; Remove-Item Env:UPDATE_SNAPSHOTS
```

## 4. Open a pull request

1. Push to your fork and open a pull request against `main`. Open it as a **draft** if you want early feedback.
2. Use a title like `fix: handle empty COBOL paragraphs`. The types are `feat`, `fix`, `docs`, `test`, `refactor` and `chore`.
3. Fill in the template and link the issue with `Closes #123`.
4. Leave "Allow edits by maintainers" on.

**What happens next**

- For your first contribution, a maintainer has to start the automated checks, so they may show as waiting.
- `lint` must pass. Other checks should show no new failures compared with `main`.
- We aim to reply within a week. If you hear nothing, a polite reminder is fine.
- Push fixes as new commits. Do not force-push after a review has started, because it hides what changed.
- Contributor pull requests are squashed into one commit, so your local history does not have to be tidy.
- Pull requests that wait 30 days for their author may be closed. You can always reopen them.

## Add a language

Follow [the add-language procedure](.agents/skills/add-language/SKILL.md). It is written for people as well as agents.

The catalog lists only the languages in tiers 1 to 3 of section 1 of [the architecture](docs/ARCHITECTURE.md). For any other legacy language, start with [docs/LANGUAGES.md](docs/LANGUAGES.md): it lists the grammars, licences and error rates found so far. Python, Java and C# are not legacy languages and are not parsed.

## Licence and samples

Your contribution is licensed under the project's [MIT license](LICENSE). There is no separate agreement to sign.

**Only submit what you have the right to share.** Legacy code usually belongs to an employer or client, so write a small synthetic sample instead of copying real code, even if you rename things.

## Questions

Ask in [Discussions](https://github.com/Gokuljawahar/legacy-alchemy/discussions). No question is too basic.
