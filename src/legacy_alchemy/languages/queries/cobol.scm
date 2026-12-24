; COBOL (IBM Enterprise COBOL, CICS, DB2) — grammar: Spantree/tree-sitter-cobol-enterprise
; Capture conventions: see legacy_alchemy/parsing.py

; ---------------------------------------------------------------- identity
(no_such_node_kind . (no_such_node_kind) @module.name)

(program_definition
  (identification_division (program_id_paragraph . (_) @name))) @definition.program

; Sections and paragraphs are headers: their body is the following siblings.
(section . (_) @name) @definition.section.header
(paragraph . (_) @name) @definition.paragraph.header

; ---------------------------------------------------------------- constants
; 01/05… VALUE 'LITERAL' items — lets CALL WS-PGM / DATASET(WS-FILE) resolve.
((data_description
   (level_number) @_lvl
   (entry_name (_) @constant.name)
   (value_clause (string_literal) @constant.value))
 (#not-eq? @_lvl "88"))

; ---------------------------------------------------------------- assignments
; Statements that may change a data item, so CALL WS-PGM resolves only when
; WS-PGM is never written. Deliberately broad: a false "written" only costs an
; exact label; a missed write would make a wrong edge look certain.
; MOVE 'LITERAL' TO a b        -> value 'LITERAL'
(move_statement . (string_literal) @binding.value (identifier . (WORD) @binding.target))
; MOVE other-item TO a b       -> value unknown
(move_statement . (identifier) (identifier . (WORD) @binding.target))
(initialize_statement (identifier . (WORD) @binding.target))
(accept_statement (identifier . (WORD) @binding.target))
(read_statement (identifier . (WORD) @binding.target))
(string_statement (identifier . (WORD) @binding.target))
(unstring_statement (identifier . (WORD) @binding.target))
(set_statement (identifier . (WORD) @binding.target))
(compute_statement (identifier . (WORD) @binding.target))
; CALL ... USING item: passed by reference by default, the callee may change it
(call_statement . (_) (identifier . (WORD) @binding.target))

; ---------------------------------------------------------------- calls
; PERFORM para [THRU para]; condition operands are other node types
(perform_statement [(WORD) (numeric_name)] @name) @reference.call.local
; CALL 'PGM' names the program; CALL WS-PGM names a data item whose value does (@variable)
(call_statement . [(string_literal) @name (identifier) @name @variable (WORD) @name @variable]) @reference.call.program

(cics_link (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^program$")) @reference.call.program
(cics_xctl (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^program$")) @reference.call.program
(cics_return (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^transid$")) @reference.data.transaction.access

; ---------------------------------------------------------------- includes
(copy_statement . (_) @name) @reference.include
(sql_include . (WORD) @name) @reference.include

; ---------------------------------------------------------------- CICS files / queues / screens
; An option value in quotes names the store; a bare data name holds it (@variable).
(cics_read     (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^(dataset|file)$")) @reference.data.file.read
(cics_readnext (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^(dataset|file)$")) @reference.data.file.read
(cics_readprev (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^(dataset|file)$")) @reference.data.file.read
(cics_startbr  (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^(dataset|file)$")) @reference.data.file.read
(cics_write    (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^(dataset|file)$")) @reference.data.file.write
(cics_rewrite  (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^(dataset|file)$")) @reference.data.file.update
(cics_delete   (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^(dataset|file)$")) @reference.data.file.delete
(cics_writeq   (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^(queue|qname)$")) @reference.data.queue.write
(cics_send     (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^mapset$")) @reference.data.screen.write
(cics_receive  (cics_option (WORD) @_k . [(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]) (#match? @_k "(?i)^mapset$")) @reference.data.screen.read

; ---------------------------------------------------------------- batch files (SELECT … ASSIGN TO ddname)
(select_statement . (_) @name) @definition.file

; ---------------------------------------------------------------- DB2 tables
(sql_select (WORD) @_k . (WORD) @name (#match? @_k "(?i)^(from|join)$")) @reference.data.table.read
(sql_select (WORD) @_k . (WORD) @qualifier . "." . (WORD) @name (#match? @_k "(?i)^(from|join)$")) @reference.data.table.read
(sql_declare_cursor (WORD) @_k . (WORD) @name (#match? @_k "(?i)^(from|join)$")) @reference.data.table.read
(sql_declare_cursor (WORD) @_k . (WORD) @qualifier . "." . (WORD) @name (#match? @_k "(?i)^(from|join)$")) @reference.data.table.read
(sql_insert (WORD) @_k . (WORD) @name (#match? @_k "(?i)^into$")) @reference.data.table.write
(sql_insert (WORD) @_k . (WORD) @qualifier . "." . (WORD) @name (#match? @_k "(?i)^into$")) @reference.data.table.write
(sql_update . (WORD) @name) @reference.data.table.update
(sql_update . (WORD) @qualifier . "." . (WORD) @name) @reference.data.table.update
(sql_delete_sql (WORD) @_k . (WORD) @name (#match? @_k "(?i)^from$")) @reference.data.table.delete
(sql_delete_sql (WORD) @_k . (WORD) @qualifier . "." . (WORD) @name (#match? @_k "(?i)^from$")) @reference.data.table.delete
