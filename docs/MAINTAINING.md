# Maintainer guide

How to run the project day to day. It assumes no earlier experience with open source.

## Weekly routine (about 30 minutes)

1. **New issues:** thank the person, label it, and ask for what is missing. Close duplicates with a link.
2. **Claims:** assign people who ask. Release claims with no activity for 14 days.
3. **Pull requests:** oldest first. A short reply today is better than a perfect review next month.
4. **Dependabot:** merge when checks pass. Read the release notes of major versions.
5. Keep at least five open `good first issue` or `help wanted` issues.

## Labels

| Label | Meaning |
|---|---|
| `bug`, `enhancement`, `documentation`, `question` | kind |
| `good first issue` | small, clear, can be finished in an evening |
| `help wanted` | open to anyone |
| `language` | legacy language support |
| `status: needs info` | waiting for the reporter |
| `status: in progress` | someone is working on it |
| `status: blocked` | cannot start yet; say why |

**A good contributor issue** says what is wrong or missing, where in the code to look, how to tell that it is finished, and what is out of scope. **Before you build something yourself, assign the issue to yourself.** Push unfinished work as a draft pull request so that others can see it.

## Reviewing and merging

1. **Read the diff before starting checks or running code.** A pull request can contain anything. Take special care with `.github/`, `pyproject.toml`, `AGENTS.md`, skills, `catalog.toml` and tests that start processes.
2. Start the checks for first-time contributors with "Approve and run".
3. Compare failures with `main`. Only new ones matter to the author.
4. Ask for changes with suggestions the author can apply.
5. **Squash and merge** contributor pull requests. Use a merge commit only for your own stacked branches, because squashing those creates conflicts.
6. Thank the author, and suggest a next issue.

You can use the `review-pull-request` procedure with an agent. The decision stays yours.

**Saying no** is part of the job: "Thank you for this. We won't take it because ... I'm sorry that this wasn't clear earlier." For work that was clearly not read, link to the [AI policy](../AI_POLICY.md) and close it. You do not owe a long explanation.

## Protecting `main`

- All changes go through a pull request, and `lint` must pass. Nobody can force-push to `main` or delete it.
- No approval is required while there is one maintainer, because GitHub does not let you approve your own pull request.
- **Once the test jobs are green on `main`,** make them required too: Settings → Rules → `main`.
- **When a second maintainer joins,** require one approval and a review from code owners.

## Giving people access

Contributors need no access; they work from forks. Give **Triage** first and **Write** only to people who have earned trust over time. Never give Admin for convenience. Turn on two-factor authentication for your own account.

## Security reports

They appear under Security → Advisories. Reply within a few days, fix the problem in a private fork, release, then publish the advisory and credit the reporter. If a secret is ever committed, revoke it first. Deleting the commit is not enough.

## Releases

Not published yet; see milestone M2 in the [roadmap](ROADMAP.md). When it is time:

1. Move "Unreleased" in `CHANGELOG.md` under the new version, and update both `pyproject.toml` and `src/legacy_alchemy/__init__.py`.
2. Merge with all checks green, then create a GitHub release with a tag like `v0.2.0`.
3. Publish to PyPI through trusted publishing, so that no token is stored. A published version cannot be replaced, only withdrawn.

## Finding contributors

- Announce when a stranger can install it and get a useful answer in five minutes (M2). A first impression happens once.
- Go where the knowledge is: COBOL, PowerBuilder and mainframe communities. Follow each community's rules about promotion.
- Show a short recording of a real question being answered.
- Reply quickly and credit people by name. That is what brings them back.
- Never buy stars, trade contributions or split work to raise numbers. It breaks GitHub's rules and can disqualify the project from support programmes.
