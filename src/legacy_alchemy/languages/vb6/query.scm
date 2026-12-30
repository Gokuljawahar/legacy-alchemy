; Visual Basic 6 / VBA — grammar: joannefan/tree-sitter-vb6
; Capture conventions: see legacy_alchemy/parsers/query_driven.py

; ---------------------------------------------------------------- identity
(attribute_line
  (identifier) @_k
  (string) @module.name
  (#match? @_k "(?i)^vb_name$"))

; ---------------------------------------------------------------- forms / controls
; The form is an object and what is on it are controls: neither holds code, so
; /gaps does not ask for a rule about them. Event handlers are module-level Subs.
(metadata
  (component_defn_block
    (member_access)
    (identifier) @name) @definition.object)

(component_defn_block
  (component_defn_block
    (member_access)
    (identifier) @name) @definition.control)

; ---------------------------------------------------------------- procedures, functions & properties
(sub_declaration
  (identifier) @name) @definition.procedure

(function_declaration
  (identifier) @name) @definition.function

(property_declaration
  (identifier) @name) @definition.property

; ---------------------------------------------------------------- calls
; Method calls: obj.Method arg / obj.Child.Run arg
; Anchor the final identifier with trailing `.` so intermediate `Child.` is never captured.
(method_invocation
  . (member_access
      . (name_access) @qualifier
      . (identifier) @name .)) @reference.call

(method_invocation
  . (member_access
      (identifier) @qualifier
      . (identifier) @name .)
  (#not-match? @name "^[.]")) @reference.call

; Method arg
(method_invocation
  . (name_access) @name) @reference.call

; Function calls inside expressions: x = Compute(3) / If IsOk(x) Then / obj.GetVal(x)
(function_invocation
  . (member_access
      . (name_access) @qualifier
      . (identifier) @name .)) @reference.call

(function_invocation
  . (member_access
      (identifier) @qualifier
      . (identifier) @name .)
  (#not-match? @name "^[.]")) @reference.call

(function_invocation
  . (name_access) @name) @reference.call

; RaiseEvent runs the handlers of the event
(raise_event . (identifier) @name) @reference.call @names_event

; Known gaps: calls inside With blocks, RaiseEvent without brackets (the grammar
; rejects it), Event and Declare statements (no code), and `a(1)` on an array is
; taken for a call.
