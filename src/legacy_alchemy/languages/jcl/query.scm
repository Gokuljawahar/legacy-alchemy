; JCL (z/OS job control) for tree-sitter-jcl.
;
; Statements are flat siblings of source_file, so jobs, procedures and steps
; are headers: a unit runs from its statement to the next one of the same or
; an outer kind (job, then procedure, then step). PEND ends an in-stream
; procedure.
;
; Steps:     EXEC PGM=X runs the program X (a call to COBOL program X).
;            EXEC PROC=X and EXEC X run the procedure X.
; Datasets:  //NAME DD DSN=X gives the program the dataset X as NAME, its
;            @external name. A DD without a name continues the one above.
;            What the step does is known for DISP status NEW or MOD (write) and
;            for a dataset it deletes. SHR and OLD only say whether others may
;            use it at the same time (access).
; Symbols:   &NAME gets its value from SET (a binding), or from a PROC or EXEC
;            statement (a constant); resolver.py puts the values in.

(job_statement (name) @name) @definition.job.header
(proc_statement (name) @name) @definition.procedure.header
(pend_statement) @definition.procedure.end
(exec_statement (name) @name) @definition.step.header
; a step without a name is called after what it runs
(exec_statement . (operands . (parameter (value . (word) @name))))
  @definition.step.header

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

; A program that another one starts: under TSO, as DB2 programs are, with
; RUN PROGRAM(X) in the data for SYSTSIN; under IMS with PARM='BMP,X,...'
((dd_statement (name) @_n) . (instream_data) @name @reference.call.program
  (#match? @_n "(?i)(^|\\.)systsin$")
  (#set! name.part "(?i)\\bRUN[\\s+-]+PROG(?:RAM)?\\s*\\(\\s*([\\w@#$]+)"))
(exec_statement
  (operands
    (parameter (keyword) @_k (value (word) @_v))
    (parameter (keyword) @_p (value) @name))
  (#match? @_k "(?i)^pgm$")
  (#match? @_v "(?i)^dfsrrc00$")
  (#match? @_p "(?i)^parm$")
  (#set! name.part "^['(]+\\w+,([\\w@#$]+)")) @reference.call.program

; INCLUDE MEMBER=X: the statements of the member stand here. They are recorded,
; the member itself is not read into the job
(include_statement
  (operands (parameter (keyword) @_k (value (word) @name)))
  (#match? @_k "(?i)^member$")) @reference.include

; DD DSN=X. A statement may go on in the next line: `//` and blanks
((dd_statement (name)? @external
   (operands (parameter (keyword) @_k (value . [(word) (string)] @name))) @_all)
  @reference.data.dataset.access
  (#match? @_k "(?i)^(dsn|dsname)$")
  (#not-match? @_all "(?i)\\bDISP=\\(?[\\s/]*(NEW|MOD|(?=,))(?!,[\\s/]*DELETE)")
  (#not-match? @_all "(?i)\\bDISP=\\([\\s/]*(OLD|SHR|MOD),[\\s/]*DELETE"))
((dd_statement (name)? @external
   (operands (parameter (keyword) @_k (value . [(word) (string)] @name))) @_all)
  @reference.data.dataset.write
  (#match? @_k "(?i)^(dsn|dsname)$")
  (#match? @_all "(?i)\\bDISP=\\(?[\\s/]*(NEW|MOD|(?=,))(?!,[\\s/]*DELETE)"))
((dd_statement (name)? @external
   (operands (parameter (keyword) @_k (value . [(word) (string)] @name))) @_all)
  @reference.data.dataset.delete
  (#match? @_k "(?i)^(dsn|dsname)$")
  (#match? @_all "(?i)\\bDISP=\\([\\s/]*(OLD|SHR|MOD),[\\s/]*DELETE"))

; A DD that names no dataset. What it says instead: SYSOUT, PATH or SUBSYS where
; it has one of them, else its first word: DUMMY, * or DATA (data in the job
; itself), UNIT ...; "DD" when it says nothing
((dd_statement (name)? @external) @name @_all @reference.data.none.access
  (#not-match? @_all "(?i)\\bDSN(AME)?=")
  (#set! name.part "(?is)^//\\S*\\s+(?:DD\\s+(?:.*\\b(?=(?:SYSOUT|PATH|SUBSYS)=))?)?(\\*|\\w+)"))

; SET HLQ=PROD; the defaults in PROC HLQ=TEST; the values in EXEC P,HLQ=PROD.
; A value that is empty or a list gives a name without a value.
(set_statement (operands (parameter
  (keyword) @binding.target (value . [(word) (string)] @binding.value)?)))
(proc_statement (operands (parameter
  (keyword) @constant.name (value . [(word) (string)] @constant.value)?)))
(exec_statement
  (operands (parameter
    (keyword) @constant.name (value . [(word) (string)] @constant.value)?))
  (#not-match? @constant.name "(?i)^(acct|addrspc|ccsid|cond|dynamnbr|memlimit|parm|parmdd|perform|pgm|proc|rd|region|regionx|rlstmout|time|tvsamcom|tvsmsg)(\\.|$)"))
