# 02c. Languages as plug-ins

**Goal.** Adding a language means adding one folder. Nothing else in the program changes. This is the first real plug-in of the microkernel (section 3 of the architecture).

## Today

One language is spread over several places: an entry in `languages/catalog.toml`, a file in `languages/queries/`, a class in `graph/resolver/`, and the fixed list `STRATEGIES` in `graph/resolver/__init__.py`. An outside package can add a parser (`parsers/registry.py`), but not a resolver.

## Target

```
languages/
  cobol/         language.toml   query.scm   resolver.py
  powerbuilder/  language.toml   query.scm   resolver.py
  jcl/           language.toml   query.scm
```

`language.toml` holds what the catalog holds today: label, family, extensions, content pattern, case, status, notes, and the grammar with its pinned commit and licence.

## Steps

1. Show me the smallest interface that covers COBOL, PowerBuilder and JCL. I expect one frozen dataclass `Language` (its settings, its query, an optional resolver) and one function that finds them all. **Stop.**
2. Move the files without changing what they do. The parsing and resolving tests must pass unchanged, apart from import paths.
3. Find outside languages through the entry point group `legacy_alchemy.languages`. Remove the old `legacy_alchemy.parsers` group; nothing was released with it.
4. Remove `catalog.toml`, `STRATEGIES`, the classes made at run time in `catalog_languages.py`, and as much of `parsers/registry.py` as the new way makes unnecessary.
5. One contract test suite that every language passes, ours and outside ones: fixtures parse, a file with a syntax error gives a diagnostic and does not raise, the same input gives the same output, and every edge has a reason.
6. Tests for the rules in section 3: the kernel names no language; a language with a broken `language.toml`, query or resolver is skipped with a clear message and the others still work.
7. Update the add-language skill and `CONTRIBUTING.md`. They should get much shorter.

## Take care

- Pull requests #43 (PL/SQL) and #44 (VB6) add files in the old places. Before you merge, draft a friendly comment that shows the authors where the files go now. I post it.
- Hatch must put the `.toml` and `.scm` files into the wheel. Test it on a built wheel.
- Changing a query must still lead to parsing again. Today the parser version does this; check how it works before moving it.

## Line budget

`src/` must not grow. Aim for 100 to 200 fewer lines.

## Try it yourself

Copy `languages/jcl` to a small separate package with another name and extension, install it, and index a file with that extension. No file in this repository changes.
