"""Embedded SQL read with sqlglot (platform-v1 task 14).

The text is what the grammar captures: the statement without its first
keyword. Host variables (`:WS-ID`, `:ll_count`) are rewritten before parsing,
`SELECT ... INTO :x` targets are not tables, and a statement sqlglot cannot
read gives no tables and an error, never a guess.
"""

from __future__ import annotations

from legacy_alchemy.parsers.query_driven import sql_tables


def tables(sql: str, op: str = "read") -> tuple[tuple[str, str, int], ...]:
    found = sql_tables(sql, op)
    assert found.error is None, found.error
    return found.tables


def test_a_cobol_host_variable_is_not_an_expression_problem() -> None:
    assert tables(" NAME FROM CUSTOMER WHERE ID = :WS-ID") == (("CUSTOMER", "read", 0),)


def test_select_into_host_variables_are_not_tables() -> None:
    sql = " A, B INTO :WS-A, :WS-B:WS-IND FROM CUST\n WHERE ID = :WS-KEY"
    assert tables(sql) == (("CUST", "read", 0),)


def test_select_into_one_powerbuilder_variable_is_not_a_table() -> None:
    assert tables(" count(*) INTO :ll_count FROM orders WHERE id = :al_id") == (
        ("orders", "read", 0),
    )


def test_joins_subqueries_and_schemas_are_read() -> None:
    sql = (
        " o.id FROM sales.orders o JOIN items i ON i.oid = o.id\n"
        " WHERE o.cust IN (SELECT id FROM customers)"
    )
    assert tables(sql) == (
        ("sales.orders", "read", 0),
        ("items", "read", 0),
        ("customers", "read", 1),
    )


def test_a_cte_name_is_not_a_table() -> None:
    sql = " * FROM (WITH recent AS (SELECT id FROM orders) SELECT * FROM recent) x"
    assert tables(sql) == (("orders", "read", 0),)


def test_insert_update_and_delete_targets_get_their_op() -> None:
    assert tables(" INTO log (a) SELECT a FROM src", "write") == (
        ("log", "write", 0),
        ("src", "read", 0),
    )
    assert tables(" acct SET bal = :ld_bal WHERE id = :al_id", "update") == (
        ("acct", "update", 0),
    )
    assert tables(" FROM tmp WHERE id IN (SELECT id FROM done)", "delete") == (
        ("tmp", "delete", 0),
        ("done", "read", 0),
    )


def test_a_powerscript_transaction_object_is_not_sql() -> None:
    # pfcscanner_n_cst_securityscanner.sru:442 ends with `USING a_trans`
    sql = " count(*) INTO :ll_count FROM security_scan WHERE 1 = 0 USING a_trans"
    assert tables(sql) == (("security_scan", "read", 0),)


def test_sql_join_using_columns_is_kept() -> None:
    assert tables(" * FROM a JOIN b USING (id)") == (("a", "read", 0), ("b", "read", 0))


def test_a_table_named_by_a_host_variable_is_not_guessed() -> None:
    assert tables(" * FROM :ls_table") == ()


def test_a_placeholder_never_equals_a_word_of_the_statement() -> None:
    # `:ist` once became `hist`, the table's own name, and the table was dropped
    assert tables(" a INTO :x FROM hist WHERE id = :ist") == (("hist", "read", 0),)


def test_an_empty_table_name_is_never_dropped_silently() -> None:
    # the default dialect reads `emp (NOLOCK)` as a table with no name
    assert tables(" a INTO :x FROM emp (NOLOCK)") == (("emp", "read", 0),)


def test_tsql_is_tried_when_the_default_dialect_fails() -> None:
    sql = " TOP 1 a INTO :x FROM emp#1 (NOLOCK) WHERE id = :k"
    assert tables(sql) == (("emp#1", "read", 0),)


def test_old_outer_joins_and_isolation_clauses_do_not_hide_tables() -> None:
    assert tables(" a FROM emp e, dept d\n WHERE e.d *= d.id") == (
        ("emp", "read", 0),
        ("dept", "read", 0),
    )
    assert tables(" a FROM emp e, dept d WHERE e.d =* d.id") == (
        ("emp", "read", 0),
        ("dept", "read", 0),
    )
    assert tables(" a FROM emp WITH UR") == (("emp", "read", 0),)
    assert tables(" a FROM emp WHERE n = 'x *= y' WITH CS") == (("emp", "read", 0),)


def test_a_select_from_that_yields_no_table_is_reported() -> None:
    found = sql_tables(" a FROM (SELECT 1 AS a) t", "read")
    assert found.tables == ()
    assert found.error is not None and "no table" in found.error


def test_an_insert_that_yields_no_table_is_reported() -> None:
    found = sql_tables(" INTO (SELECT 1) VALUES (1)", "write")
    assert found.tables == ()
    assert found.error is not None


def test_a_select_without_from_needs_no_table() -> None:
    found = sql_tables(" 1 INTO :x", "read")
    assert found.tables == () and found.error is None


def test_sqlglot_is_imported_only_when_a_statement_needs_it() -> None:
    import subprocess
    import sys

    code = (
        "import sys, legacy_alchemy.parsers.query_driven as q\n"
        "print('sqlglot' in sys.modules)\n"
        "q.sql_tables(' a FROM t', 'read')\n"
        "print('sqlglot' in sys.modules)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.split()
    assert out == ["False", "True"]


def test_sql_that_cannot_be_parsed_is_recorded_not_guessed() -> None:
    found = sql_tables(" FROM WHERE (", "read")
    assert found.tables == ()
    assert found.error is not None and "could not parse" in found.error
