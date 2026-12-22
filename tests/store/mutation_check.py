"""Mutation check for the store's guarantees (run by hand, not collected by pytest).

    python tests/store/mutation_check.py

Each mutation breaks one guarantee. The check passes only if the store tests
then fail. A pattern that is not found exactly once is an error, not a skip.
Every file is restored after its mutation, and the suite must be green before
and after the run.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "legacy_alchemy"
TESTS = ["tests/store", "tests/test_legacy_state_durability.py"]


@dataclass(frozen=True)
class Mutation:
    name: str
    file: str
    old: str
    new: str


MUTATIONS = [
    Mutation(
        "no backup before migrating an existing database",
        "store/migrate.py",
        "            backup_file = _backup(db_path, start)\n",
        "            pass\n",
    ),
    Mutation(
        "bookkeeping tables created before the version check and backup",
        "store/migrate.py",
        '    conn.execute("BEGIN IMMEDIATE")\n    try:\n        # Nothing is written',
        '    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version '
        "INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL, checksum "
        'TEXT NOT NULL, adopted INTEGER NOT NULL DEFAULT 0)")\n'
        '    conn.execute("BEGIN IMMEDIATE")\n    try:\n        # Nothing is written',
    ),
    Mutation(
        "edited migrations not detected",
        "store/migrate.py",
        "        elif recorded[m.version] != m.checksum:\n",
        "        elif False:\n",
    ),
    Mutation(
        "a newer database is migrated anyway",
        "store/migrate.py",
        "        if start > latest:\n",
        "        if False:\n",
    ),
    Mutation(
        "a failed migration is not rolled back",
        "store/migrate.py",
        """    except BaseException as exc:
        _rollback(conn)
        if isinstance(exc, MigrationError):""",
        """    except BaseException as exc:
        conn.execute("COMMIT")
        if isinstance(exc, MigrationError):""",
    ),
    Mutation(
        "no re-check of the version under the write lock",
        "store/migrate.py",
        """        if current_version(conn) >= m.version:
            conn.execute("COMMIT")
            return False
""",
        "",
    ),
    Mutation(
        "WAL switch not retried when the database is locked",
        "store/sqlite.py",
        '            if "locked" not in str(exc) or time.monotonic() >= deadline:\n',
        "            if True:\n",
    ),
    Mutation(
        "session does not roll back on error",
        "store/sqlite.py",
        """            if exc_type is None:
                self.commit()
            else:
                self.rollback()""",
        """            self.commit()""",
    ),
    Mutation(
        "foreign keys not enforced",
        "store/sqlite.py",
        '            conn.execute("PRAGMA foreign_keys = ON")\n',
        "",
    ),
    Mutation(
        "self-dependency silently ignored (OR IGNORE)",
        "store/repos.py",
        '"INSERT INTO task_deps (task_id, depends_on_id) VALUES (?, ?) "\n'
        '                "ON CONFLICT (task_id, depends_on_id) DO NOTHING",',
        '"INSERT OR IGNORE INTO task_deps (task_id, depends_on_id) VALUES (?, ?)",',
    ),
    Mutation(
        "engine error leaks out of files.upsert",
        "store/repos.py",
        """        try:
            self._upsert(project_id, file)
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot store file {file.path!r}: {exc}") from exc""",
        """        self._upsert(project_id, file)""",
    ),
    Mutation(
        "LIKE wildcards in user text not escaped",
        "store/repos.py",
        '    escaped = text.replace("\\\\", "\\\\\\\\").replace("%", '
        '"\\\\%").replace("_", "\\\\_")\n',
        "    escaped = text\n",
    ),
    Mutation(
        "legacy close() does not commit",
        "store/progress.py",
        """            try:
                self._db.conn.commit()
            except Exception:
                pass
            try:
                self._db.conn.close()""",
        """            try:
                self._db.conn.close()""",
    ),
]


def run_tests() -> tuple[bool, list[str]]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            *TESTS,
            "-q",
            "--no-cov",
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    failed = [
        line.split("::")[1].split(" ")[0]
        for line in proc.stdout.splitlines()
        if line.startswith("FAILED")
    ]
    return proc.returncode != 0, failed


def main() -> int:
    if run_tests()[0]:
        print("The unmutated store already fails its tests. Fix that first.")
        return 2
    problems = 0
    for number, m in enumerate(MUTATIONS, 1):
        path = SRC / m.file
        source = path.read_text(encoding="utf-8")
        if source.count(m.old) != 1:
            print(
                f"{number}. ERROR  pattern not found exactly once in {m.file}: {m.name}"
            )
            problems += 1
            continue
        path.write_text(source.replace(m.old, m.new, 1), encoding="utf-8", newline="\n")
        try:
            caught, failed = run_tests()
        finally:
            path.write_text(source, encoding="utf-8", newline="\n")
        by = f" by {failed[0]}" if failed else ""
        print(f"{number}. {'CAUGHT' if caught else 'MISSED'}  {m.name}{by}")
        problems += 0 if caught else 1
    if run_tests()[0]:
        print("Tests are not green after the run. Check git diff.")
        return 2
    print(f"\n{len(MUTATIONS) - problems} of {len(MUTATIONS)} mutations caught")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
