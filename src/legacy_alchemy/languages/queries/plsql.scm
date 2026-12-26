; Oracle PL/SQL — grammar: njank/tree-sitter-plsql
; Capture conventions: see legacy_alchemy/parsers/query_driven.py

; ---------------------------------------------------------------- packages
(create_package
  (identifier) @name) @definition.package

(create_package_body
  (identifier) @name) @definition.package

; ---------------------------------------------------------------- procedures & functions
(create_procedure
  (identifier) @name) @definition.procedure

(procedure_definition
  (identifier) @name) @definition.procedure

(create_function
  (identifier) @name) @definition.function

(function_definition
  (identifier) @name) @definition.function

; ---------------------------------------------------------------- triggers
(create_trigger
  (identifier) @name) @definition.trigger

; ---------------------------------------------------------------- calls
; pkg.proc(...)
(ref_call
  (referenced_element
    . (identifier) @qualifier
    "."
    (identifier) @name .)) @reference.call

; proc(...)
(ref_call
  (referenced_element
    . (identifier) @name .)) @reference.call

; ---------------------------------------------------------------- table access
; SELECT ... FROM [schema.]table
(sql_statement_select
  (table_list
    (table_list_element
      (referenced_element
        . (identifier) @qualifier
        "."
        (identifier) @name .)))) @reference.data.table.read

(sql_statement_select
  (table_list
    (table_list_element
      (referenced_element
        . (identifier) @name .)))) @reference.data.table.read

; SELECT ... FROM [schema.]table JOIN [schema.]table
(join_clause
  (referenced_element
    . (identifier) @qualifier
    "."
    (identifier) @name .)) @reference.data.table.read

(join_clause
  (referenced_element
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
