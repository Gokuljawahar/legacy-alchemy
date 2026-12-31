; PowerBuilder PowerScript objects (.srw .sru .srm .sra .srf …) — grammar: pb-shrugged/tree-sitter-powerscript
; Capture conventions: see legacy_alchemy/parsing.py
;
; Layout of an exported object: the object's `global type … end type` header,
; then each nested control's `type … within … end type` header, with events and
; functions written as flat siblings after the header they belong to. Objects
; and controls are therefore headers: an object spans to the end of the file
; (its pattern comes first, so it ranks outer), a control spans to the next
; control. Events and functions nest inside by byte range, giving qualnames
; like w_main.cb_ok.clicked.

; ---------------------------------------------------------------- identity
(export_header_identifier_content (file_name) @module.name)

; ---------------------------------------------------------------- objects and controls
; global type w_main from window          -> the object itself
(class_file
  (class_type_definition
    (class_type_definition_statement
      (global_keyword)
      (class_type_name) @name)) @definition.object.header)

; type cb_ok from commandbutton within w_main   -> nested control / inner type
(class_file
  (class_type_definition
    (class_type_definition_statement
      . (type_keyword)
      (class_type_name) @name)) @definition.control.header)

; ---------------------------------------------------------------- events and functions
; Parameter types (@parameters, @parameter.type) and argument counts
; (@arguments, @argument) let the resolver tell overloads apart.
(event_definition
  (event_definition_statement
    (event_declaration (event_name) @name (parameter_list ((parameter (type) @parameter.type))*)? @parameters))) @definition.event

; on clicked; ... end on: the old form of `event clicked`, nested by position
(on_event_definition
  (on_event_definition_statement
    (valid_identifier (identifier) @name))) @definition.event

; on w_main.create / on m_new.destroy: the block belongs to the object or
; control it names (@owner), wherever the export puts it
(on_event_definition
  (on_event_definition_statement
    (class_name) @owner
    [(create_keyword) (destroy_keyword)] @name)) @definition.event

(function_definition
  (function_definition_statement (function_name) @name (parameter_list ((parameter (type) @parameter.type))*)? @parameters)) @definition.function

(function_definition
  (subroutine_definition_statement (subroutine_name) @name (parameter_list ((parameter (type) @parameter.type))*)? @parameters)) @definition.function

; ---------------------------------------------------------------- inheritance
; global type w_main from w_sheet  /  type cb_ok from u_cb within w_main
(class_file
  (class_type_definition
    (class_type_definition_statement
      (ancenstor_type_name) @name) @reference.inherit))

; ---------------------------------------------------------------- calls
; call super::open  /  call w_sheet::resize
; @names_event marks calls written as event calls; the others reach functions only
(call_statement (call_keyword) @names_event (ancestor_name) @qualifier (event_name) @name) @reference.call

; obj.of_refresh()  /  this.Event ue_save()  /  gnv_app.inv_error.of_message(…)
(method_invocation (method_object) @qualifier (method_name) @name
  (argument_list ((r_value_expression) @argument)*)? @arguments) @reference.call
; the same call written with Event (this.Event ue_save(), this.Post Event …)
(method_invocation (method_object) @qualifier (method_type) @names_event (method_name) @name
  (argument_list ((r_value_expression) @argument)*)? @arguments
  (#match? @names_event "(?i)^event$")) @reference.call

; of_refresh()  /  MessageBox(…)  /  SetPointer(…)
(method_invocation . (method_name) @name
  (argument_list ((r_value_expression) @argument)*)? @arguments) @reference.call

; TriggerEvent(obj, "ue_save")  /  PostEvent("ue_refresh")
(method_invocation
  (method_name) @_m
  (argument_list (r_value_expression (string_literal (string_content) @name)))
  (#match? @_m "(?i)^(triggerevent|postevent)$")) @reference.call

; Open(w_detail)  /  OpenWithParm(w_detail, …)  /  OpenSheet(w_detail, …)
(method_invocation
  . (method_name) @_m
  (argument_list . (open_parenthesis) . (r_value_expression) @name)
  (#match? @_m "(?i)^(open|openwithparm|opensheet|opensheetwithparm|openuserobject|openuserobjectwithparm)$")) @reference.call.program

; lnv_x = create n_cst_x  (also this.cb_ok = create cb_ok for nested controls)
(create_statement (type) @name) @reference.call

; ---------------------------------------------------------------- DataWindow objects
; dw_1.DataObject = "d_customer"
(assignment_statement
  (l_value (field_access (field_name) @_f))
  (r_value (string_literal (string_content) @name))
  (#match? @_f "(?i)^dataobject$")) @reference.data.datawindow.access

; string DataObject = "d_customer"   (property in a control's type body)
(inner_class_variable_declaration
  (local_variable_declaration
    (variable_declaration_list
      (variable_declaration
        (variable_name) @_v
        (initial_value (string_literal (string_content) @name)))))
  (#match? @_v "(?i)^dataobject$")) @reference.data.datawindow.access

; ---------------------------------------------------------------- embedded SQL
; SELECT / INSERT bodies are unparsed text: parsers/query_driven.sql_tables
; reads their tables with sqlglot (INSERT target -> write, others -> read;
; SELECT ... INTO :host-variables are not tables).
(select_statement (rest_of_sql) @name) @reference.data.sql.read
(insert_statement (rest_of_sql) @name) @reference.data.sql.write
(update_statement (table_name) @name) @reference.data.table.update
(delete_statement (table_name) @name) @reference.data.table.delete
