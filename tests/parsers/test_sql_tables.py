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


def test_sql_that_cannot_be_parsed_is_recorded_not_guessed() -> None:
    found = sql_tables(" FROM WHERE (", "read")
    assert found.tables == ()
    assert found.error is not None and "could not parse" in found.error
