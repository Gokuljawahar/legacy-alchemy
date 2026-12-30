CREATE OR REPLACE PACKAGE BODY billing_pkg AS
  FUNCTION calc_tax(p_amount NUMBER) RETURN NUMBER IS
  BEGIN
    RETURN p_amount * 0.1;
  END calc_tax;

  PROCEDURE post_invoice(p_id NUMBER, p_amount NUMBER) IS
    v_tax NUMBER;
  BEGIN
    v_tax := calc_tax(p_amount);
    SELECT status INTO v_tax FROM billing.invoices WHERE id = p_id;
    INSERT INTO audit_log(inv_id, tax) VALUES (p_id, v_tax);
    UPDATE invoices SET status = 'POSTED' WHERE id = p_id;
    DELETE FROM temp_invoices WHERE id = p_id;
    notify_pkg.send_email(p_id);
  END post_invoice;
END billing_pkg;
/

CREATE OR REPLACE PROCEDURE app.standalone IS
BEGIN
  init_all;
  app.util_pkg.deep(3);
  INSERT INTO dst_t SELECT id FROM src_t;
END standalone;
/

CREATE OR REPLACE TRIGGER app.trg_x AFTER INSERT ON emp
BEGIN
  init_all;
END trg_x;
/
