HA$PBExportHeader$w_orders.srw
$PBExportComments$Order entry window
forward
global type w_orders from w_sheet
end type
type dw_orders from u_dw within w_orders
end type
type cb_save from commandbutton within w_orders
end type
end forward

global type w_orders from w_sheet
string title = "Orders"
dw_orders dw_orders
cb_save cb_save
end type
global w_orders w_orders

forward prototypes
public function integer of_save ()
public subroutine of_reset ()
end prototypes

public function integer of_save ();long ll_count
n_cst_audit lnv_audit
SELECT count(*) INTO :ll_count FROM "orders" WHERE status = 'OPEN';
INSERT INTO order_log (id) VALUES (1);
UPDATE order_audit SET saved = 1;
DELETE FROM order_tmp WHERE id = 1;
lnv_audit = create n_cst_audit
lnv_audit.of_record(ll_count)
Return dw_orders.Update()
end function

public subroutine of_reset ();dw_orders.Reset()
end subroutine

event open;call super::open;dw_orders.DataObject = "d_orders"
Open(w_order_detail)
end event

on w_orders.create
this.dw_orders=create dw_orders
this.cb_save=create cb_save
end on

type dw_orders from u_dw within w_orders
string DataObject = "d_orders_grid"
end type

event clicked;call super::clicked;parent.of_save()
end event

type cb_save from commandbutton within w_orders
string text = "Save"
end type

event clicked;TriggerEvent(parent, "ue_save")
of_reset()
end event
