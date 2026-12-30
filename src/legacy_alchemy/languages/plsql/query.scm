; Oracle PL/SQL — grammar: njank/tree-sitter-plsql
; Capture conventions: see legacy_alchemy/parsers/query_driven.py

; ---------------------------------------------------------------- packages
(create_package
  (identifier) @name
  [(kw_as) (kw_is)]) @definition.package

(create_package_body
  (identifier) @name
  [(kw_as) (kw_is)]) @definition.package

; ---------------------------------------------------------------- procedures & functions
; Match only the unit name (never the schema prefix in `CREATE PROCEDURE app.standalone`).
(create_procedure
  "."
  . (identifier) @name) @definition.procedure

(create_procedure
  (kw_procedure)
  . (identifier) @name
  . [(parameter_declaration) (kw_is) (kw_as)]) @definition.procedure

(procedure_definition
  (kw_procedure)
  . (identifier) @name) @definition.procedure

(create_function
  "."
  . (identifier) @name) @definition.function

(create_function
  (kw_function)
  . (identifier) @name
  . [(parameter_declaration) (return_declaration) (kw_is) (kw_as)]) @definition.function

(function_definition
  (kw_function)
  . (identifier) @name) @definition.function

; ---------------------------------------------------------------- triggers
(create_trigger
  "."
  . (identifier) @name) @definition.trigger

(create_trigger
  (kw_trigger)
  . (identifier) @name
  . [(kw_before) (kw_after) (kw_instead)]) @definition.trigger

; ---------------------------------------------------------------- calls
; schema.pkg.proc(...) — keep package name as @qualifier
(ref_call
  (referenced_element
    . (identifier)
    . "."
    . (identifier) @qualifier
    . "."
    . (identifier) @name .)) @reference.call

; pkg.proc(...)
(ref_call
  (referenced_element
    . (identifier) @qualifier
    . "."
    . (identifier) @name .)) @reference.call

; proc(...)
(ref_call
  (referenced_element
    . (identifier) @name .)) @reference.call

; Calls without parentheses: schema.pkg.proc; / pkg.proc; / init_all;
(statement
  . (referenced_element
      . (identifier)
      . "."
      . (identifier) @qualifier
      . "."
      . (identifier) @name .)
  ";") @reference.call

(statement
  . (referenced_element
      . (identifier) @qualifier
      . "."
      . (identifier) @name .)
  ";") @reference.call

(statement
  . (referenced_element
      . (identifier) @name .)
  ";") @reference.call

; ---------------------------------------------------------------- table access
; A FROM list is a read wherever it stands: a statement, a subquery, an inline
; view, WITH, a cursor or INSERT ... SELECT. DUAL is Oracle's dummy table.
; Known gap: a WITH name in a FROM list is taken for a table.
(table_list
  (table_list_element
    (referenced_element
      . (identifier) @qualifier
      "."
      (identifier) @name .))) @reference.data.table.read

(table_list
  (table_list_element
    (referenced_element
      . (identifier) @name .))
  (#not-match? @name "(?i)^dual$")) @reference.data.table.read

; [schema.]table JOIN [schema.]table
(join_clause
  (referenced_element
    . (identifier) @qualifier
    "."
    (identifier) @name .)) @reference.data.table.read

(join_clause
  (referenced_element
    . (identifier) @name .)) @reference.data.table.read

; MERGE INTO [schema.]target USING [schema.]source
(sql_statement_merge
  (kw_into)
  . (referenced_element
      . (identifier) @qualifier
      "."
      (identifier) @name .)) @reference.data.table.write

(sql_statement_merge
  (kw_into)
  . (referenced_element
      . (identifier) @name .)) @reference.data.table.write

(sql_statement_merge
  (kw_using)
  . (referenced_element
      . (identifier) @qualifier
      "."
      (identifier) @name .)) @reference.data.table.read

(sql_statement_merge
  (kw_using)
  . (referenced_element
      . (identifier) @name .)) @reference.data.table.read

; INSERT INTO [schema.]table
(sql_statement_insert
  (single_table_insert
    (kw_into)
    . (referenced_element
        . (identifier) @qualifier
        "."
        (identifier) @name .))) @reference.data.table.write

(sql_statement_insert
  (single_table_insert
    (kw_into)
    . (referenced_element
        . (identifier) @name .))) @reference.data.table.write

; UPDATE [schema.]table
(sql_statement_update
  (referenced_element
    . (identifier) @qualifier
    "."
    (identifier) @name .)) @reference.data.table.update

(sql_statement_update
  (referenced_element
    . (identifier) @name .)) @reference.data.table.update

; DELETE FROM [schema.]table
(sql_statement_delete
  (referenced_element
    . (identifier) @qualifier
    "."
    (identifier) @name .)) @reference.data.table.delete

(sql_statement_delete
  (referenced_element
    . (identifier) @name .)) @reference.data.table.delete
