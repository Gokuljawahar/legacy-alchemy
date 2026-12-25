; JCL (z/OS job control) for tree-sitter-jcl.
;
; Statements are flat siblings of source_file, so jobs, procedures and steps
; are headers: a unit runs from its statement to the next one of the same or
; an outer kind (job, then procedure, then step). PEND ends an in-stream
; procedure.
;
; Steps:     EXEC PGM=X runs the program X (a call to COBOL program X).
;            EXEC PROC=X and EXEC X run the procedure X.
; Datasets:  DD DSN=X with DISP status SHR (read), OLD (update: exclusive
;            use), NEW or MOD (write). A DD without DISP is not listed: its
;            effect depends on defaults the file does not show.

(job_statement (name) @name) @definition.job.header
(proc_statement (name) @name) @definition.procedure.header
(pend_statement) @definition.procedure.end
(exec_statement (name) @name) @definition.step.header

; EXEC PGM=X
(exec_statement
  (operands
    (parameter (keyword) @_k (value (word) @name))
    (#match? @_k "(?i)^pgm$"))) @reference.call.program

; EXEC PROC=X
(exec_statement
  (operands
    (parameter (keyword) @_k (value (word) @name))
    (#match? @_k "(?i)^proc$"))) @reference.call.any

; EXEC X: the first operand without a keyword names a procedure
(exec_statement
  (operands
    .
    (parameter . (value (word) @name)))) @reference.call.any

; DD DSN=X,DISP=status or DISP=(status,...)
(dd_statement
  (operands
    (parameter (keyword) @_k (value (word) @name))
    (#match? @_k "(?i)^(dsn|dsname)$")
    (parameter (keyword) @_d
      (value [(word) @_s (list . (parameter (value (word) @_s)))]))
    (#match? @_d "(?i)^disp$")
    (#match? @_s "(?i)^shr$"))) @reference.data.dataset.read

(dd_statement
  (operands
    (parameter (keyword) @_k (value (word) @name))
    (#match? @_k "(?i)^(dsn|dsname)$")
    (parameter (keyword) @_d
      (value [(word) @_s (list . (parameter (value (word) @_s)))]))
    (#match? @_d "(?i)^disp$")
    (#match? @_s "(?i)^old$"))) @reference.data.dataset.update

(dd_statement
  (operands
    (parameter (keyword) @_k (value (word) @name))
    (#match? @_k "(?i)^(dsn|dsname)$")
    (parameter (keyword) @_d
      (value [(word) @_s (list . (parameter (value (word) @_s)))]))
    (#match? @_d "(?i)^disp$")
    (#match? @_s "(?i)^(new|mod)$"))) @reference.data.dataset.write
