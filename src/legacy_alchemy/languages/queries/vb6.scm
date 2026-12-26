; Visual Basic 6 / VBA — grammar: joannefan/tree-sitter-vb6
; Capture conventions: see legacy_alchemy/parsers/query_driven.py

; ---------------------------------------------------------------- identity
(attribute_line
  (identifier) @_k
  (string) @module.name
  (#match? @_k "(?i)^vb_name$"))

; ---------------------------------------------------------------- forms / controls
(component_defn_block
  (member_access)
  (identifier) @name) @definition.form

; ---------------------------------------------------------------- procedures, functions & properties
(sub_declaration
  (identifier) @name) @definition.procedure

(function_declaration
  (identifier) @name) @definition.function

(property_declaration
  (identifier) @name) @definition.property

; ---------------------------------------------------------------- calls
; obj.Method arg
(method_invocation
  . (member_access
      (name_access) @qualifier
      (identifier) @name)) @reference.call

; Method arg
(method_invocation
  . (name_access) @name) @reference.call
