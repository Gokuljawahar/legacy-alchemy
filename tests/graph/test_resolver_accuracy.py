"""Resolution accuracy: the label on each edge must be right.

`exact` means Python's own binding rules decide the target. `heuristic` means a
stated rule chose it and it may be wrong. `unresolved` means there is no target
in the project, or several equally good ones and the resolver refuses to pick.

Every test spells out the source, the label, the reason code and the target, so
a wrong label is a failing test, not a silent change. The cases that matter most
are the refusals: two functions with one name, one method name on two classes,
local modules that shadow others, star imports, and files that did not parse.
"""

from __future__ import annotations

from pathlib import Path

from legacy_alchemy.graph.resolver import Edge, node_id_for
from tests.graph.helpers import call, edges_from, expect, one, resolve_tree

# --- two functions called `main` ----------------------------------------------

TWO_MAINS = {
    "a.py": (
        "def main():\n    return 1\n\n"
        "def run():\n    return main()\n\n"
        "def only_here():\n    return 2\n"
    ),
    "b.py": "def main():\n    return 2\n",
    "c.py": "from a import main\n\ndef go():\n    return main()\n",
    "d.py": "import b\n\ndef go():\n    return b.main()\n",
    "e.py": "def go():\n    return main()\n",
    "f.py": "def go():\n    return only_here()\n",
}


def test_two_mains_have_distinct_node_ids(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, TWO_MAINS)
    ids = [n.node_id for n in r.nodes if n.entity.name == "main"]
    assert ids == ["a.py::a.main", "b.py::b.main"]
    assert node_id_for("a.py", "a.main") == "a.py::a.main"


def test_name_defined_in_scope_is_exact(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, TWO_MAINS)
    expect(call(r, "a.run", "main"), "exact", "scope", "a.py::a.main")


def test_from_import_binds_exactly_to_the_imported_module(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, TWO_MAINS)
    expect(call(r, "c.go", "main"), "exact", "import", "a.py::a.main")


def test_module_attribute_resolves_through_the_import(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, TWO_MAINS)
    expect(call(r, "d.go", "b.main"), "exact", "module-attr", "b.py::b.main")


def test_two_mains_unimported_call_is_refused(tmp_path: Path) -> None:
    """`main()` with no import could be either `main`. The resolver must not pick."""
    r = resolve_tree(tmp_path, TWO_MAINS)
    expect(
        call(r, "e.go", "main"),
        "unresolved",
        "ambiguous-name",
        candidates=("a.py::a.main", "b.py::b.main"),
    )


def test_unique_project_name_is_heuristic_not_exact(tmp_path: Path) -> None:
    """A single project function with that name is a guess: nothing imports it."""
    r = resolve_tree(tmp_path, TWO_MAINS)
    expect(
        call(r, "f.go", "only_here"), "heuristic", "unique-name", "a.py::a.only_here"
    )


# --- one method name on two classes -------------------------------------------

METHODS = {
    "shapes.py": (
        "import external\n\n"
        "class A:\n"
        "    def save(self):\n        return 1\n"
        "    def only_a(self):\n        return 2\n"
        "    def run(self):\n"
        "        self.save()\n"
        "        self.only_a()\n"
        "        def later():\n            self.save()\n"
        "        return later\n\n"
        "class B:\n    def save(self):\n        return 3\n\n"
        "class C(A):\n    def go(self):\n        return self.save()\n\n"
        "class D(A, B):\n    def go(self):\n        return self.save()\n\n"
        "class E(external.Base):\n    def go(self):\n        return self.unknown()\n\n"
        "class F(A):\n    def go(self):\n        return self.nowhere()\n\n"
        "def use(obj, thing):\n"
        "    obj.save()\n"
        "    obj.only_a()\n"
        "    obj.nothing()\n"
        "    thing.deep.chain()\n"
    ),
    "k.py": (
        "def make():\n    return 1\n\n"
        "class K:\n"
        "    attr = make()\n"
        "    def helper(self):\n        return 1\n"
        "    def go(self):\n"
        "        helper()\n"
        "        self.helper()\n"
    ),
}


def test_self_call_resolves_to_own_class_method_not_the_other_class(
    tmp_path: Path,
) -> None:
    r = resolve_tree(tmp_path, METHODS)
    expect(
        call(r, "shapes.A.run", "self.save"),
        "exact",
        "self-method",
        "shapes.py::shapes.A.save",
    )
    expect(
        call(r, "shapes.A.run", "self.only_a"),
        "exact",
        "self-method",
        "shapes.py::shapes.A.only_a",
    )


def test_self_inside_a_nested_function_still_means_the_class(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, METHODS)
    expect(
        call(r, "shapes.A.run.later", "self.save"),
        "exact",
        "self-method",
        "shapes.py::shapes.A.save",
    )


def test_inherited_method_from_a_single_base_is_exact(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, METHODS)
    expect(
        call(r, "shapes.C.go", "self.save"),
        "exact",
        "inherited",
        "shapes.py::shapes.A.save",
    )


def test_inherited_method_with_two_bases_is_only_a_heuristic(tmp_path: Path) -> None:
    """`class D(A, B)`: both define `save`. The MRO decides at run time and
    this resolver approximates it, so the label cannot be `exact`."""
    r = resolve_tree(tmp_path, METHODS)
    expect(
        call(r, "shapes.D.go", "self.save"),
        "heuristic",
        "mro-approx",
        "shapes.py::shapes.A.save",
    )


def test_method_missing_with_an_external_base_is_refused(tmp_path: Path) -> None:
    """`E(external.Base).unknown()` may be defined in the library."""
    r = resolve_tree(tmp_path, METHODS)
    expect(
        call(r, "shapes.E.go", "self.unknown"),
        "unresolved",
        "external-base",
        candidates=("external.Base",),
    )


def test_method_missing_with_only_project_bases_is_attribute_not_found(
    tmp_path: Path,
) -> None:
    r = resolve_tree(tmp_path, METHODS)
    expect(call(r, "shapes.F.go", "self.nowhere"), "unresolved", "attribute-not-found")


def test_same_method_name_on_two_classes_is_refused_for_an_unknown_receiver(
    tmp_path: Path,
) -> None:
    """`obj.save()`: `obj` could be an A or a B. Never pick one."""
    r = resolve_tree(tmp_path, METHODS)
    expect(
        call(r, "shapes.use", "obj.save"),
        "unresolved",
        "ambiguous-method",
        candidates=("shapes.py::shapes.A.save", "shapes.py::shapes.B.save"),
    )


def test_method_name_that_exists_once_is_a_heuristic(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, METHODS)
    expect(
        call(r, "shapes.use", "obj.only_a"),
        "heuristic",
        "unique-method-name",
        "shapes.py::shapes.A.only_a",
    )


def test_unknown_receiver_and_deep_chains_are_not_guessed(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, METHODS)
    expect(call(r, "shapes.use", "obj.nothing"), "unresolved", "unknown-receiver")
    expect(call(r, "shapes.use", "thing.deep.chain"), "unresolved", "unknown-receiver")


def test_class_body_names_are_not_visible_inside_methods(tmp_path: Path) -> None:
    """Python scoping: `helper()` inside a method does not see the class's
    `helper`. It must not resolve to `K.helper`."""
    r = resolve_tree(tmp_path, METHODS)
    expect(call(r, "k.K.go", "helper"), "unresolved", "unknown-name")
    expect(call(r, "k.K.go", "self.helper"), "exact", "self-method", "k.py::k.K.helper")


def test_call_in_a_class_body_belongs_to_the_class_and_sees_module_names(
    tmp_path: Path,
) -> None:
    r = resolve_tree(tmp_path, METHODS)
    expect(call(r, "k.K", "make"), "exact", "scope", "k.py::k.make")


# --- subclass overrides --------------------------------------------------------

OVERRIDES = {
    "tpl.py": (
        "class Base:\n"
        "    def run(self):\n        return self.step()\n"
        "    def step(self):\n        return 1\n"
        "    def go(self):\n        return self.stable()\n"
        "    def stable(self):\n        return 2\n"
        "    def other(self):\n        return self.never_overridden()\n"
        "    def never_overridden(self):\n        return 3\n"
        "    def explicit(self):\n        return Base.step(self)\n\n"
        "class Child(Base):\n"
        "    def step(self):\n        return super().step() + 1\n"
        "    def also(self):\n        return self.step()\n\n"
        "class Grand(Child):\n"
        "    def stable(self):\n        return 4\n\n"
        "class Sibling(Base):\n"
        "    def mine(self):\n        return self.step()\n"
    ),
    "chain.py": (
        "class A:\n    def save(self):\n        return 1\n\n"
        "class C(A):\n    def go(self):\n        return self.save()\n\n"
        "class D(C):\n    def save(self):\n        return 2\n"
    ),
}


def test_self_call_that_a_subclass_overrides_is_only_a_heuristic(
    tmp_path: Path,
) -> None:
    """`Base.run` calls `self.step()`. `Child` redefines `step`, so for a Child
    instance the call runs `Child.step`. `exact` would claim Base.step."""
    r = resolve_tree(tmp_path, OVERRIDES)
    expect(
        call(r, "tpl.Base.run", "self.step"),
        "heuristic",
        "may-be-overridden",
        "tpl.py::tpl.Base.step",
        candidates=("tpl.py::tpl.Child.step",),
    )


def test_override_two_levels_down_still_counts(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, OVERRIDES)
    expect(
        call(r, "tpl.Base.go", "self.stable"),
        "heuristic",
        "may-be-overridden",
        "tpl.py::tpl.Base.stable",
        candidates=("tpl.py::tpl.Grand.stable",),
    )


def test_self_call_with_no_override_stays_exact(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, OVERRIDES)
    expect(
        call(r, "tpl.Base.other", "self.never_overridden"),
        "exact",
        "self-method",
        "tpl.py::tpl.Base.never_overridden",
        candidates=(),
    )


def test_a_class_below_the_override_is_not_affected(tmp_path: Path) -> None:
    """`Child.also` calls `self.step()`. Child defines it itself and Grand does
    not override it, so every receiver runs `Child.step`."""
    r = resolve_tree(tmp_path, OVERRIDES)
    expect(
        call(r, "tpl.Child.also", "self.step"),
        "exact",
        "self-method",
        "tpl.py::tpl.Child.step",
    )


def test_a_sibling_subclass_override_does_not_affect_other_branches(
    tmp_path: Path,
) -> None:
    """`Sibling` and `Child` both extend `Base`, but a Sibling instance is never a
    Child, so `Child.step` cannot be the target of `Sibling.mine`'s call. The
    target is still Base's `step` and `Sibling` has no subclass that redefines it."""
    r = resolve_tree(tmp_path, OVERRIDES)
    expect(
        call(r, "tpl.Sibling.mine", "self.step"),
        "exact",
        "inherited",
        "tpl.py::tpl.Base.step",
    )


def test_super_and_explicit_class_calls_are_bound_statically(tmp_path: Path) -> None:
    """`super().step()` and `Base.step(self)` name their target. An override
    elsewhere cannot change them, so they stay `exact`."""
    r = resolve_tree(tmp_path, OVERRIDES)
    expect(
        call(r, "tpl.Child.step", "super().step"),
        "exact",
        "super-single-base",
        "tpl.py::tpl.Base.step",
    )
    expect(
        call(r, "tpl.Base.explicit", "Base.step"),
        "exact",
        "class-member",
        "tpl.py::tpl.Base.step",
    )


def test_inherited_target_overridden_further_down_is_a_heuristic(
    tmp_path: Path,
) -> None:
    """`C.go` calls `self.save()`, found in `A`. `D(C)` redefines it."""
    r = resolve_tree(tmp_path, OVERRIDES)
    expect(
        call(r, "chain.C.go", "self.save"),
        "heuristic",
        "may-be-overridden",
        "chain.py::chain.A.save",
        candidates=("chain.py::chain.D.save",),
    )


def test_two_override_candidates_are_all_listed(tmp_path: Path) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "m.py": (
                "class Base:\n    def run(self):\n        return self.hook()\n"
                "    def hook(self):\n        return 0\n\n"
                "class One(Base):\n    def hook(self):\n        return 1\n\n"
                "class Two(Base):\n    def hook(self):\n        return 2\n"
            )
        },
    )
    expect(
        call(r, "m.Base.run", "self.hook"),
        "heuristic",
        "may-be-overridden",
        "m.py::m.Base.hook",
        candidates=("m.py::m.One.hook", "m.py::m.Two.hook"),
    )


def test_an_existing_heuristic_keeps_its_own_reason_but_gains_the_candidates(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "m.py": (
                "class A:\n    def hook(self):\n        return 0\n\n"
                "class B:\n    def hook(self):\n        return 1\n\n"
                "class D(A, B):\n    def run(self):\n        return self.hook()\n\n"
                "class E(D):\n    def hook(self):\n        return 2\n"
            )
        },
    )
    expect(
        call(r, "m.D.run", "self.hook"),
        "heuristic",
        "mro-approx",
        "m.py::m.A.hook",
        candidates=("m.py::m.E.hook",),
    )


# --- local modules that shadow other modules ----------------------------------


def test_local_module_shadowing_the_stdlib_is_a_heuristic(tmp_path: Path) -> None:
    """A project file `json.py` next to `import json`. Python prefers the local
    file only if its directory is on the path first. We cannot confirm that
    statically, so the import resolves to the local file but is labelled so."""
    r = resolve_tree(
        tmp_path,
        {
            "json.py": "def dumps(x):\n    return x\n",
            "app.py": "import json\n\ndef go():\n    return json.dumps(1)\n",
        },
    )
    expect(
        one(r, "IMPORTS", "app", "json"), "heuristic", "shadows-stdlib", "json.py::json"
    )
    expect(
        call(r, "app.go", "json.dumps"),
        "heuristic",
        "shadows-stdlib",
        "json.py::json.dumps",
    )
    (dep,) = [d for d in r.dependencies if d.source_file == "app.py"]
    assert (dep.kind, dep.target_path, dep.resolution) == (
        "internal",
        "json.py",
        "heuristic",
    )


def test_stdlib_import_without_a_local_file_is_external_not_internal(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path, {"app.py": "import json\n\ndef go():\n    return json.dumps(1)\n"}
    )
    assert edges_from(r, "IMPORTS", "app") == []
    expect(call(r, "app.go", "json.dumps"), "unresolved", "external:stdlib")
    assert call(r, "app.go", "json.dumps").dst_ref == "json.dumps"
    (dep,) = r.dependencies
    assert (dep.kind, dep.target, dep.target_path) == ("stdlib", "json", None)


def test_package_beats_a_module_of_the_same_name_in_one_directory(
    tmp_path: Path,
) -> None:
    """`utils/__init__.py` and `utils.py` side by side: Python imports the
    package. This is a documented rule of the import system, so it is `exact`."""
    r = resolve_tree(
        tmp_path,
        {
            "utils/__init__.py": "def helper():\n    return 'package'\n",
            "utils.py": "def helper():\n    return 'module'\n",
            "main.py": "import utils\n\ndef go():\n    return utils.helper()\n",
        },
    )
    expect(
        one(r, "IMPORTS", "main", "utils"),
        "exact",
        "package-over-module",
        "utils/__init__.py::utils",
    )
    expect(
        call(r, "main.go", "utils.helper"),
        "exact",
        "module-attr",
        "utils/__init__.py::utils.helper",
    )


def test_same_package_name_under_two_import_roots_is_refused(tmp_path: Path) -> None:
    """`src/pkg` and `lib/pkg` are both importable as `pkg`. Which one wins
    depends on sys.path order, which is not in the source."""
    r = resolve_tree(
        tmp_path,
        {
            "src/pkg/__init__.py": "def f():\n    return 1\n",
            "lib/pkg/__init__.py": "def f():\n    return 2\n",
            "main.py": "import pkg\n\ndef go():\n    return pkg.f()\n",
        },
    )
    expect(
        one(r, "IMPORTS", "main", "pkg"),
        "unresolved",
        "ambiguous-module",
        candidates=("lib/pkg/__init__.py", "src/pkg/__init__.py"),
    )
    expect(call(r, "main.go", "pkg.f"), "unresolved", "ambiguous-module")
    (dep,) = [d for d in r.dependencies if d.source_file == "main.py"]
    assert dep.kind == "unresolved"


def test_src_layout_package_is_found_through_its_import_root(tmp_path: Path) -> None:
    """`src/` is an import root because `src/pkg` is a top-level package. Node ids
    and qualified names are relative to the analysis root, not to the import
    root, so `pkg.mod.f` has the qualified name `src.pkg.mod.f`."""
    r = resolve_tree(
        tmp_path,
        {
            "src/pkg/__init__.py": "",
            "src/pkg/mod.py": "def f():\n    return 1\n",
            "tests/test_x.py": (
                "import pkg.mod\nfrom pkg.mod import f\n\n"
                "def t():\n    pkg.mod.f()\n    f()\n"
            ),
        },
    )
    imports = edges_from(r, "IMPORTS", "tests.test_x", "pkg.mod")
    assert [(e.line, e.resolution, e.reason, e.dst_id) for e in imports] == [
        (1, "exact", "module", "src/pkg/mod.py::src.pkg.mod"),
        (2, "exact", "module", "src/pkg/mod.py::src.pkg.mod"),
    ]
    expect(
        call(r, "tests.test_x.t", "pkg.mod.f"),
        "exact",
        "module-attr",
        "src/pkg/mod.py::src.pkg.mod.f",
    )
    expect(
        call(r, "tests.test_x.t", "f"),
        "exact",
        "import",
        "src/pkg/mod.py::src.pkg.mod.f",
    )


def test_no_suffix_matching_for_imports(tmp_path: Path) -> None:
    """`import mod` must not resolve to `deep/er/mod.py` just because the name
    ends the same way. (The old graph builder did exactly that.)"""
    r = resolve_tree(
        tmp_path,
        {"deep/er/mod.py": "def f():\n    return 1\n", "app.py": "import mod\n"},
    )
    assert [e for e in r.edges if e.kind == "IMPORTS"] == []
    (dep,) = [d for d in r.dependencies if d.source_file == "app.py"]
    assert dep.kind == "third_party"


def test_missing_submodule_of_a_project_package_is_unresolved_not_third_party(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path,
        {"pkg/__init__.py": "", "app.py": "import pkg.missing\nimport pkg\n"},
    )
    expect(one(r, "IMPORTS", "app", "pkg.missing"), "unresolved", "module-not-found")
    expect(one(r, "IMPORTS", "app", "pkg"), "exact", "module", "pkg/__init__.py::pkg")


# --- star imports -------------------------------------------------------------

STARS = {
    "lib.py": "def helper():\n    return 1\n\ndef _private():\n    return 2\n",
    "other.py": "def helper():\n    return 3\n",
    "app1.py": (
        "from lib import *\n\n"
        "def go():\n    helper()\n    _private()\n    zzz()\n    len([])\n"
    ),
    "app2.py": "from lib import *\nfrom other import *\n\ndef go():\n    helper()\n",
    "app3.py": "from os.path import *\n\ndef go():\n    join('a')\n    len([])\n",
    "app4.py": (
        "from lib import *\nfrom other import helper\n\ndef go():\n    helper()\n"
    ),
    "broken.py": "def thing(:\n    pass\n",
    "app5.py": "from broken import *\n\ndef go():\n    thing()\n",
}


def test_name_supplied_by_one_star_import_is_a_heuristic(tmp_path: Path) -> None:
    """A star import's export list depends on `__all__` and run-time state."""
    r = resolve_tree(tmp_path, STARS)
    expect(
        call(r, "app1.go", "helper"), "heuristic", "star-import", "lib.py::lib.helper"
    )


def test_star_import_does_not_export_underscore_names(tmp_path: Path) -> None:
    """`_private` is not exported by `import *`. It still matches exactly one
    module-level function in the project, so the generic unique-name rule
    applies, which is a heuristic and says so. It is not labelled as star-import."""
    r = resolve_tree(tmp_path, STARS)
    expect(
        call(r, "app1.go", "_private"),
        "heuristic",
        "unique-name",
        "lib.py::lib._private",
    )
    expect(call(r, "app1.go", "zzz"), "unresolved", "unknown-name")


def test_two_star_imports_supplying_one_name_are_refused(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, STARS)
    expect(
        call(r, "app2.go", "helper"),
        "unresolved",
        "ambiguous-star",
        candidates=("lib.py::lib.helper", "other.py::other.helper"),
    )


def test_name_that_might_come_from_an_external_star_import_is_refused(
    tmp_path: Path,
) -> None:
    """`from os.path import *` then `join()`: the resolver cannot see os.path,
    so it must say the name may come from there, not that it is unknown."""
    r = resolve_tree(tmp_path, STARS)
    expect(call(r, "app3.go", "join"), "unresolved", "possible-star-import:os.path")


def test_builtins_win_over_an_opaque_star_import(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, STARS)
    expect(call(r, "app3.go", "len"), "unresolved", "builtin")
    expect(call(r, "app1.go", "len"), "unresolved", "builtin")


def test_explicit_import_beats_a_star_import(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, STARS)
    expect(call(r, "app4.go", "helper"), "exact", "import", "other.py::other.helper")


def test_star_import_of_a_partial_module_is_refused(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, STARS)
    expect(
        call(r, "app5.go", "thing"),
        "unresolved",
        "possible-star-import:broken.py(partial)",
    )


# --- files that did not parse -------------------------------------------------


def test_partial_file_gets_a_node_marked_partial(tmp_path: Path) -> None:
    r = resolve_tree(tmp_path, STARS)
    node = r.node("broken.py::broken")
    assert node.kind == "module" and node.parse_status == "partial"
    assert [n.node_id for n in r.nodes if n.path == "broken.py"] == [
        "broken.py::broken"
    ]
    assert r.diagnostics["broken.py"][0].message.startswith("SyntaxError")
    assert r.node("lib.py::lib").parse_status == "parsed"


def test_name_missing_from_a_partial_module_is_not_reported_as_undefined(
    tmp_path: Path,
) -> None:
    """The broken file may well define `thing`. 'Not found' would be a claim
    the resolver cannot make."""
    r = resolve_tree(
        tmp_path,
        {
            "broken.py": "def thing(:\n    pass\n",
            "good.py": "def present():\n    return 1\n",
            "user.py": (
                "from broken import thing\nfrom good import missing\n\n"
                "def go():\n    thing()\n    missing()\n"
            ),
        },
    )
    expect(call(r, "user.go", "thing"), "unresolved", "partial-module")
    expect(call(r, "user.go", "missing"), "unresolved", "name-not-in-module")


def test_unparsed_language_files_get_a_module_node_and_no_edges(tmp_path: Path) -> None:
    r = resolve_tree(
        tmp_path,
        {"app.py": "def f():\n    return 1\n", "web/app.js": "function g() {}\n"},
    )
    js = r.node("web/app.js::web.app")
    assert js.kind == "module" and js.parse_status == "unparsed"
    assert [e for e in r.edges if e.src_id.startswith("web/app.js")] == []


# --- imports and relative imports ---------------------------------------------


def test_relative_imports_resolve_with_their_level(tmp_path: Path) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "pkg/__init__.py": "from .a import f\n",
            "pkg/a.py": "def f():\n    return 1\n",
            "pkg/b.py": (
                "from . import a\nfrom .a import f\nfrom ... import z\n\n"
                "def g():\n    a.f()\n    f()\n"
            ),
            "main.py": "from pkg import f\n\ndef go():\n    return f()\n",
        },
    )
    expect(one(r, "IMPORTS", "pkg.b", "."), "exact", "relative", "pkg/__init__.py::pkg")
    # `from . import a` (the submodule) and `from .a import f` (the module) both
    # point at pkg/a.py, as two statements on two lines
    dots_a = edges_from(r, "IMPORTS", "pkg.b", ".a")
    assert sorted((e.line, e.resolution, e.reason, e.dst_id) for e in dots_a) == [
        (1, "exact", "submodule", "pkg/a.py::pkg.a"),
        (2, "exact", "relative", "pkg/a.py::pkg.a"),
    ]
    expect(call(r, "pkg.b.g", "a.f"), "exact", "module-attr", "pkg/a.py::pkg.a.f")
    expect(call(r, "pkg.b.g", "f"), "exact", "import", "pkg/a.py::pkg.a.f")


def test_relative_import_above_the_root_is_unresolved(tmp_path: Path) -> None:
    r = resolve_tree(
        tmp_path, {"pkg/__init__.py": "", "pkg/b.py": "from ... import z\n"}
    )
    expect(one(r, "IMPORTS", "pkg.b", "..."), "unresolved", "relative-beyond-root")


def test_name_re_exported_by_a_package_init_is_followed(tmp_path: Path) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "pkg/__init__.py": "from .a import f\n",
            "pkg/a.py": "def f():\n    return 1\n",
            "main.py": "from pkg import f\n\ndef go():\n    return f()\n",
        },
    )
    expect(call(r, "main.go", "f"), "exact", "reexport", "pkg/a.py::pkg.a.f")


def test_from_import_of_a_submodule_adds_an_edge_to_the_submodule(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/sub.py": "def f():\n    return 1\n",
            "main.py": "from pkg import sub\n\ndef go():\n    return sub.f()\n",
        },
    )
    expect(one(r, "IMPORTS", "main", "pkg"), "exact", "module", "pkg/__init__.py::pkg")
    expect(
        one(r, "IMPORTS", "main", "pkg.sub"),
        "exact",
        "submodule",
        "pkg/sub.py::pkg.sub",
    )
    expect(call(r, "main.go", "sub.f"), "exact", "module-attr", "pkg/sub.py::pkg.sub.f")


# --- bindings that disagree ---------------------------------------------------


def test_conditional_imports_of_different_modules_under_one_name_are_refused(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "app.py": (
                "try:\n    import json\nexcept ImportError:\n"
                "    import simplejson as json\n\n"
                "def go():\n    return json.loads('x')\n"
            )
        },
    )
    expect(
        call(r, "app.go", "json.loads"),
        "unresolved",
        "ambiguous-binding",
        candidates=("json", "simplejson"),
    )


def test_importing_the_same_thing_twice_is_not_ambiguous(tmp_path: Path) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "a.py": "def f():\n    return 1\n",
            "app.py": (
                "from a import f\n\ndef setup():\n    from a import f\n    return "
                "f()\n\n"
                "def go():\n    return f()\n"
            ),
        },
    )
    expect(call(r, "app.go", "f"), "exact", "import", "a.py::a.f")
    expect(call(r, "app.setup", "f"), "exact", "import", "a.py::a.f")


def test_a_name_both_defined_and_imported_in_one_scope_is_refused(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "a.py": "def f():\n    return 1\n",
            "app.py": "from a import f\n\ndef f():\n    return 2\n\ndef go():\n    "
            "return f()\n",
        },
    )
    expect(call(r, "app.go", "f"), "unresolved", "multiple-bindings")


def test_function_local_import_is_visible_only_inside_that_function(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "a.py": "def f():\n    return 1\n",
            "app.py": (
                "def inside():\n    from a import f\n    return f()\n\n"
                "def outside():\n    return f()\n"
            ),
        },
    )
    expect(call(r, "app.inside", "f"), "exact", "import", "a.py::a.f")
    # `outside` has no binding for f. f is unique in the project, so it is a guess.
    expect(call(r, "app.outside", "f"), "heuristic", "unique-name", "a.py::a.f")


def test_nested_function_is_found_by_its_enclosing_scope_only(tmp_path: Path) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "app.py": (
                "def outer():\n    def inner():\n        return 1\n    return "
                "inner()\n\n"
                "def other():\n    return inner()\n"
            )
        },
    )
    expect(call(r, "app.outer", "inner"), "exact", "scope", "app.py::app.outer.inner")
    expect(call(r, "app.other", "inner"), "unresolved", "unknown-name")


# --- external, builtin, dynamic -----------------------------------------------


def test_external_dynamic_and_builtin_calls_are_unresolved_with_a_reason(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "app.py": (
                "import os\nimport requests as rq\nimport numpy as np\n\n"
                "def go(handlers):\n"
                "    handlers[0]()\n"
                "    len(handlers)\n"
                "    os.path.join('a')\n"
                "    rq.get('u')\n"
                "    np.zeros(3)\n"
            )
        },
    )
    expect(call(r, "app.go", "<dynamic>"), "unresolved", "dynamic")
    expect(call(r, "app.go", "len"), "unresolved", "builtin")
    assert one(r, "CALLS", "app.go", "os.path.join").reason == "external:stdlib"
    # import aliases are expanded in dst_ref so the real target is visible
    expect(call(r, "app.go", "requests.get"), "unresolved", "external:third_party")
    expect(call(r, "app.go", "numpy.zeros"), "unresolved", "external:third_party")
    kinds = {d.target: d.kind for d in r.dependencies}
    assert kinds == {"os": "stdlib", "requests": "third_party", "numpy": "third_party"}


def test_super_call_with_a_single_project_base_is_exact(tmp_path: Path) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "app.py": (
                "class A:\n    def go(self):\n        return 1\n\n"
                "class B(A):\n    def go(self):\n        return super().go()\n\n"
                "class C(object):\n    def go(self):\n        return super().go()\n"
            )
        },
    )
    expect(
        call(r, "app.B.go", "super().go"),
        "exact",
        "super-single-base",
        "app.py::app.A.go",
    )
    expect(call(r, "app.C.go", "super().go"), "unresolved", "builtin")


# --- redefinition and inheritance edges ---------------------------------------


def test_redefined_names_get_distinct_ids_and_calls_are_heuristic(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "r.py": (
                "class C:\n    @property\n    def x(self):\n        return 1\n"
                "    @x.setter\n    def x(self, v):\n        pass\n\n"
                "if flag:\n    def f():\n        return 1\nelse:\n    def f():\n       "
                " return 2\n\n"
                "def use():\n    return f()\n"
            )
        },
    )
    ids = [n.node_id for n in r.nodes]
    assert "r.py::r.C.x" in ids and "r.py::r.C.x#2" in ids
    assert "r.py::r.f" in ids and "r.py::r.f#2" in ids
    assert len(ids) == len(set(ids))
    expect(call(r, "r.use", "f"), "heuristic", "redefined:2", "r.py::r.f#2")


def test_calls_inside_a_redefined_function_are_attributed_to_the_right_one(
    tmp_path: Path,
) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "r.py": (
                "def helper_one():\n    return 1\n\ndef helper_two():\n    return 2\n\n"
                "if flag:\n    def f():\n        return helper_one()\n"
                "else:\n    def f():\n        return helper_two()\n"
            )
        },
    )
    first = one(r, "CALLS", "r.py::r.f", "helper_one")
    second = one(r, "CALLS", "r.py::r.f#2", "helper_two")
    assert first.src_id == "r.py::r.f" and second.src_id == "r.py::r.f#2"


def test_inheritance_edges(tmp_path: Path) -> None:
    r = resolve_tree(
        tmp_path,
        {
            "base.py": "class Base:\n    pass\n\ndef not_a_class():\n    pass\n",
            "app.py": (
                "import missing\nfrom collections import namedtuple\n"
                "from typing import Generic, TypeVar\nfrom base import Base, "
                "not_a_class\n\n"
                "class Local:\n    pass\n\n"
                "class A(Local):\n    pass\n"
                "class B(Base):\n    pass\n"
                "class C(missing.Thing):\n    pass\n"
                "class D(Generic[TypeVar('T')]):\n    pass\n"
                "class E(namedtuple('X', 'a')):\n    pass\n"
                "class F(not_a_class):\n    pass\n"
                "class G(Local, Base):\n    pass\n"
            ),
        },
    )
    expect(one(r, "INHERITS", "app.A", "Local"), "exact", "scope", "app.py::app.Local")
    expect(one(r, "INHERITS", "app.B", "Base"), "exact", "import", "base.py::base.Base")
    expect(
        one(r, "INHERITS", "app.C", "missing.Thing"),
        "unresolved",
        "external:third_party",
    )
    expect(
        one(r, "INHERITS", "app.D", "Generic[TypeVar('T')]"),
        "unresolved",
        "dynamic-base",
    )
    expect(
        one(r, "INHERITS", "app.E", "namedtuple('X', 'a')"),
        "unresolved",
        "dynamic-base",
    )
    expect(one(r, "INHERITS", "app.F", "not_a_class"), "unresolved", "base-not-a-class")
    assert len(edges_from(r, "INHERITS", "app.G")) == 2


# --- the edge type enforces the label contract --------------------------------


def test_an_unresolved_edge_cannot_carry_a_target() -> None:
    import pytest

    with pytest.raises(ValueError, match="dst_id"):
        Edge("CALLS", "a::a", "b::b", "b", 1, "unresolved", "x")
    with pytest.raises(ValueError, match="dst_id"):
        Edge("CALLS", "a::a", None, "b", 1, "exact", "x")
    Edge("CALLS", "a::a", None, "b", 1, "unresolved", "x")
    Edge("CALLS", "a::a", "b::b", "b", 1, "heuristic", "x")
