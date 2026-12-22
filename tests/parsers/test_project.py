"""Project driver: walking, ignore rules, hashing, dependencies, unparsed languages."""

from __future__ import annotations

import codecs
import hashlib
import json
from pathlib import Path

from legacy_alchemy.parsers.base import ParsedProject
from legacy_alchemy.parsers.lookup import language_for, parse_bytes
from legacy_alchemy.parsers.project import parse_project


def make_tree(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def test_parse_project_walks_sorted_and_honours_legacyignore(tmp_path: Path) -> None:
    make_tree(
        tmp_path,
        {
            "b.py": "def b(): ...\n",
            "a.py": "def a(): ...\n",
            "skip/c.py": "def c(): ...\n",
            ".legacyignore": "skip/\n",
            "notes.txt": "not source\n",
        },
    )
    project = parse_project(tmp_path)
    assert [f.path for f in project.files] == ["a.py", "b.py"]
    assert project.root == str(tmp_path)


def test_sha256_and_lines_come_from_the_file_bytes(tmp_path: Path) -> None:
    raw = b"def f():\n    return 1\n"
    make_tree(tmp_path, {})
    (tmp_path / "m.py").write_bytes(raw)
    (f,) = parse_project(tmp_path).files
    assert f.sha256 == hashlib.sha256(raw).hexdigest()
    assert f.lines == 3


def test_non_utf8_bytes_are_replaced_not_fatal(tmp_path: Path) -> None:
    (tmp_path / "latin.py").write_bytes(b"# caf\xe9\ndef f(): ...\n")
    (f,) = parse_project(tmp_path).files
    assert f.diagnostics == ()
    assert [e.kind for e in f.entities] == ["module", "function"]


def test_utf16_export_is_decoded_before_parsing(tmp_path: Path) -> None:
    """PowerBuilder exports are often UTF-16LE with a byte order mark."""
    text = "x = 1\ndef f():\n    return 'é'\n"
    raw = codecs.BOM_UTF16_LE + text.encode("utf-16-le")
    (tmp_path / "m.py").write_bytes(raw)
    (f,) = parse_project(tmp_path).files
    assert [e.kind for e in f.entities] == ["module", "function"]
    assert f.sha256 == hashlib.sha256(raw).hexdigest()


def test_unparsed_languages_are_reported_and_files_still_listed(tmp_path: Path) -> None:
    make_tree(
        tmp_path, {"a.py": "x = 1\n", "app.js": "var x;\n", "Main.java": "class A {}\n"}
    )
    project = parse_project(tmp_path)
    assert project.unparsed_languages == ("java", "javascript")
    by_path = {f.path: f for f in project.files}
    assert (
        by_path["app.js"].entities == () and by_path["app.js"].language == "javascript"
    )
    assert by_path["app.js"].sha256 == hashlib.sha256(b"var x;\n").hexdigest()
    assert by_path["a.py"].entities


def test_syntax_error_in_one_file_does_not_stop_the_rest(tmp_path: Path) -> None:
    make_tree(tmp_path, {"bad.py": "def (:\n", "good.py": "def ok(): ...\n"})
    project = parse_project(tmp_path)
    by_path = {f.path: f for f in project.files}
    assert by_path["bad.py"].diagnostics
    assert [e.name for e in by_path["good.py"].entities] == ["good", "ok"]


def test_parser_output_carries_no_dependency_classification(tmp_path: Path) -> None:
    """Whether an import is internal, stdlib or third party needs whole-project
    resolution. That lives in the resolver, so parser output must not offer a
    guess that something could persist by accident."""
    make_tree(tmp_path, {"a.py": "import os\nimport requests\n", "util.py": ""})
    project = parse_project(tmp_path)
    assert not hasattr(project, "dependencies")
    assert "dependencies" not in project.to_dict()
    assert [i.target for i in project.files[0].imports] == ["os", "requests"]


def test_parser_versions_are_recorded(tmp_path: Path) -> None:
    make_tree(tmp_path, {"m.py": ""})
    # Every registered parser is recorded, used or not.
    assert parse_project(tmp_path).parser_versions == {
        "cobol": "3",
        "powerbuilder": "3",
        "python": "1",
    }


def test_project_round_trips_through_json(tmp_path: Path) -> None:
    make_tree(tmp_path, {"a.py": "import os\ndef f(): os.getcwd()\n", "x.js": "1\n"})
    project = parse_project(tmp_path)
    again = ParsedProject.from_dict(json.loads(json.dumps(project.to_dict())))
    assert again == project


def test_parse_project_is_deterministic(tmp_path: Path) -> None:
    make_tree(tmp_path, {"a.py": "def f(): g()\n", "b/c.py": "class K: ...\n"})
    assert parse_project(tmp_path) == parse_project(tmp_path)


def test_language_for_prefers_parser_then_extension_table() -> None:
    assert language_for("x/y.py") == "python"
    assert language_for("x/y.JS") == "javascript"
    assert language_for("x/y.cbl") == "cobol"
    assert language_for("README.md") is None


def test_language_for_falls_back_to_the_catalog() -> None:
    """Copybooks have no parser but must be listed, so COPY can resolve."""
    assert language_for("copy/CVACT01Y.cpy") == "copybook"
    assert language_for("jcl/RUN.JCL") == "jcl"


def test_copybooks_are_listed_as_unparsed_files(tmp_path: Path) -> None:
    make_tree(tmp_path, {"CVACT01Y.cpy": "       01  ACCT-REC PIC X.\n"})
    project = parse_project(tmp_path)
    assert [f.path for f in project.files] == ["CVACT01Y.cpy"]
    assert project.unparsed_languages == ("copybook",)


def test_parse_bytes_returns_none_without_a_parser() -> None:
    assert parse_bytes("a.js", b"var x;") is None
