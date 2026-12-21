#=========================== IMPORTS AND DEPENDENCIES ===========================
from datetime import date

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import case, cast, func, String, Integer, Numeric, select, or_
from sqlalchemy.exc import IntegrityError

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db


#=========================== BLUEPRINT AND CONSTANTS ===========================
purchase_orders_bp = Blueprint("purchase_orders", __name__)


#=========================== HELPER: BUILD PO ROW DATA ===========================
def _format_datetime(dt):
    """Format datetime for display like production-batch-qc: 'YYYY-MM-DD HH:MM AM/PM'"""
    return dt.strftime("%Y-%m-%d %I:%M %p") if dt else ""


def _build_po_row(purchase_order, customer_name, creator_name, total_qty, effective_qty, inspected, progress_pct, delivered, delivered_pct):
    """Build a single PO row dict for Tabulator JSON response."""

    # Days until the due date: current date - due date (negative = still open days,
    # zero = due today, positive = overdue days).
    due_in_days = None
    if purchase_order.due_date:
        due_in_days = (date.today() - purchase_order.due_date).days

    return {
        "id": purchase_order.id,
        "po_number": purchase_order.po_number,
        "customer_name": customer_name or "",
        "order_date": purchase_order.order_date.isoformat() if purchase_order.order_date else "",
        "due_date": purchase_order.due_date.isoformat() if purchase_order.due_date else "",
        "due_in_days": due_in_days,
        "status": purchase_order.status,
        "total_quantity": total_qty,
        "effective_quantity": effective_qty,
        "inspected": inspected,
        "inspected_pct": progress_pct,
        "delivered": delivered,
        "delivered_pct": delivered_pct,
        "notes": purchase_order.notes or "",
        "created_by_worker_name": creator_name or "",
        "created_at": _format_datetime(purchase_order.created_at),
        "updated_at": _format_datetime(purchase_order.updated_at),
    }


#=========================== PURCHASE ORDER LIST, SEARCH, SORT, PAGINATE ===========================
@purchase_orders_bp.get("/purchase_orders")
@login_required
def list_purchase_orders():

    #========= Build the base purchase order query =========#
    po_inspected = (
        select(
            models.ProductionBatch.purchase_order_id.label("purchase_order_id"),
            func.sum(models.ProductionBatchQC.quantity).label("inspected"),
        )
        .join(
            models.ProductionBatchQC,
            models.ProductionBatch.id == models.ProductionBatchQC.production_batch_id,
        )
        .where(
            models.ProductionBatchQC.voided_at.is_(None),
            models.ProductionBatchQC.type == "Initial",
            # Exclude QC rows belonging to canceled batches.
            func.lower(models.ProductionBatch.status) != "canceled",
        )
        .group_by(models.ProductionBatch.purchase_order_id)
        .cte("po_inspected")
    )

    po_item_total_qty = (
        select(
            models.PurchaseOrderItem.purchase_order_id.label("purchase_order_id"),
            func.sum(models.PurchaseOrderItem.quantity).label("quantity"),
        )
        .group_by(models.PurchaseOrderItem.purchase_order_id)
        .cte("po_item_total_qty")
    )

    # Effective quantity: only item groups tied to a non-canceled production batch
    # count (inner-join semantics). Items whose batch does not exist yet, or whose
    # batch is canceled, are excluded. Batches are identified by the full
    # (purchase_order_id, brand, item_code, style_name) group match.
    po_effective_qty = (
        select(
            models.PurchaseOrderItem.purchase_order_id.label("purchase_order_id"),
            func.sum(models.PurchaseOrderItem.quantity).label("effective_quantity"),
        )
        .join(
            models.ProductionBatch,
            (models.PurchaseOrderItem.purchase_order_id == models.ProductionBatch.purchase_order_id)
            & (models.PurchaseOrderItem.brand == models.ProductionBatch.brand)
            & (models.PurchaseOrderItem.code == models.ProductionBatch.item_code)
            & (models.PurchaseOrderItem.style_name == models.ProductionBatch.style_name),
        )
        .where(
            func.lower(models.ProductionBatch.status) != "canceled",
        )
        .group_by(models.PurchaseOrderItem.purchase_order_id)
        .cte("po_effective_qty")
    )

    # Delivered quantity: only deliveries tied to item groups with a non-canceled
    # production batch count (same inner-join semantics as effective_quantity).
    po_delivered = (
        select(
            models.PurchaseOrderDelivery.purchase_order_id.label("purchase_order_id"),
            func.sum(models.PurchaseOrderDeliveryItems.quantity).label("delivered"),
        )
        .join(
            models.PurchaseOrderDeliveryItems,
            models.PurchaseOrderDelivery.id == models.PurchaseOrderDeliveryItems.purchase_order_delivery_id,
        )
        .join(
            models.PurchaseOrderItem,
            models.PurchaseOrderDeliveryItems.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .join(
            models.ProductionBatch,
            (models.PurchaseOrderItem.purchase_order_id == models.ProductionBatch.purchase_order_id)
            & (models.PurchaseOrderItem.brand == models.ProductionBatch.brand)
            & (models.PurchaseOrderItem.code == models.ProductionBatch.item_code)
            & (models.PurchaseOrderItem.style_name == models.ProductionBatch.style_name),
        )
        .where(
            models.PurchaseOrderDelivery.voided_at.is_(None),
            models.PurchaseOrderDelivery.type == "Initial",
            func.lower(models.ProductionBatch.status) != "canceled",
        )
        .group_by(models.PurchaseOrderDelivery.purchase_order_id)
        .cte("po_delivered")
    )

    total_quantity = func.coalesce(po_item_total_qty.c.quantity, 0)
    effective_quantity = func.coalesce(po_effective_qty.c.effective_quantity, 0)
    inspected = func.coalesce(po_inspected.c.inspected, 0)
    delivered = func.coalesce(po_delivered.c.delivered, 0)

    # Progress denominators use the effective quantity (canceled-batch groups removed),
    # so a PO can reach 100% after its batch is canceled. Zero-guard returns 0%.
    progress_pct = case(
        (
            (effective_quantity == 0) | (inspected == 0),
            0,
        ),
        else_=cast(
            func.round(
                cast(po_inspected.c.inspected, Numeric)
                / po_effective_qty.c.effective_quantity
                * 100
            ),
            Integer,
        ),
    ).label("progress_pct")

    delivered_pct = case(
        (
            (effective_quantity == 0) | (delivered == 0),
            0,
        ),
        else_=cast(
            func.round(
                cast(po_delivered.c.delivered, Numeric)
                / po_effective_qty.c.effective_quantity
                * 100
            ),
            Integer,
        ),
    ).label("delivered_pct")

    # Main statement with all joins
    statement = (
        select(
            models.PurchaseOrder,
            total_quantity.label("total_quantity"),
            effective_quantity.label("effective_quantity"),
            inspected.label("inspected"),
            progress_pct,
            delivered.label("delivered"),
            delivered_pct,
            models.Customer.name.label("customer_name"),
            models.User.username.label("creator_username"),
            models.Worker.first_name,
            models.Worker.last_name,
        )
        .outerjoin(
            po_item_total_qty,
            models.PurchaseOrder.id == po_item_total_qty.c.purchase_order_id,
        )
        .outerjoin(
            po_effective_qty,
            models.PurchaseOrder.id == po_effective_qty.c.purchase_order_id,
        )
        .outerjoin(
            po_inspected,
            models.PurchaseOrder.id == po_inspected.c.purchase_order_id,
        )
        .outerjoin(
            po_delivered,
            models.PurchaseOrder.id == po_delivered.c.purchase_order_id,
        )
        .outerjoin(
            models.Customer,
            models.PurchaseOrder.customer_id == models.Customer.id,
        )
        .outerjoin(
            models.User,
            models.PurchaseOrder.created_by_user_id == models.User.id,
        )
        .outerjoin(
            models.Worker,
            models.User.worker_id == models.Worker.id,
        )
        .order_by(models.PurchaseOrder.updated_at.desc(), models.PurchaseOrder.id.desc())
    )

    # Execute and build row data
    rows = []
    for row in db.session.execute(statement).all():
        po = row[0]  # PurchaseOrder entity
        total_qty = row[1] or 0
        eff_qty = row[2] or 0
        insp = row[3] or 0
        prog_pct = row[4] or 0
        deliv = row[5] or 0
        deliv_pct = row[6] or 0
        customer_name = row[7] or ""
        creator_username = row[8] or ""
        worker_first = row[9]
        worker_last = row[10]

        worker_name = ""
        if worker_first or worker_last:
            worker_name = " ".join(p for p in (worker_first, worker_last) if p)
        elif creator_username:
            worker_name = creator_username

        rows.append(_build_po_row(
            po,
            customer_name,
            worker_name,
            total_qty,
            eff_qty,
            insp,
            prog_pct,
            deliv,
            deliv_pct,
        ))

    # Send data to template for client-side Tabulator
    return render_template(
        "purchase-orders.html",
        purchase_orders=rows,
    )


#=========================== PURCHASE ORDER READ AND VALIDATE FORM ===========================
def read_purchase_order_form(purchase_order_id):
    # Read the editable PO suffix and form values; derive customer code from the database.
    po_number_suffix = (request.form.get("po_number") or "").strip().upper()
    order_date_value = (request.form.get("order_date") or "").strip()
    due_date_value = (request.form.get("due_date") or "").strip()
    notes = (request.form.get("notes") or request.form.get("notes") or "").strip() or None
    raw_customer_id = (request.form.get("customer_id") or "").strip()

    # Validate the entered PO number component before composing its final unique value.
    if not po_number_suffix:
        return None, "Purchase order number is required."
    if len(po_number_suffix) > 20:
        return None, "The entered purchase order number must be 20 characters or fewer."

    # Parse the selected customer ID and confirm that its customer record exists.
    try:
        customer_id = int(raw_customer_id)
    except (TypeError, ValueError):
        return None, "Select a valid customer."
    if customer_id <= 0:
        return None, "Select a valid customer."

    customer = db.session.get(models.Customer, customer_id)
    if customer is None:
        return None, "The selected customer does not exist."

    # Require and parse both dates when saving the PO details.
    if not order_date_value:
        return None, "Order date is required."
    try:
        order_date = date.fromisoformat(order_date_value)
    except ValueError:
        return None, "Enter a valid order date."

    if not due_date_value:
        return None, "Due date is required."
    try:
        due_date = date.fromisoformat(due_date_value)
    except ValueError:
        return None, "Enter a valid due date."

    # Include the customer code and draft ID in the final unique purchase order number.
    po_number_value = f"{customer.code}-{po_number_suffix}-{purchase_order_id}"
    if len(po_number_value) > 50:
        return None, "The generated purchase order number exceeds 50 characters."

    # Keep the route-level validation aligned with the global database unique constraint.
    duplicate_id = db.session.execute(
        db.select(models.PurchaseOrder.id).where(
            models.PurchaseOrder.po_number == po_number_value,
            models.PurchaseOrder.id != purchase_order_id,
        )
    ).scalar_one_or_none()
    if duplicate_id is not None:
        return None, "A purchase order with this number already exists."

    return {
        "po_number": po_number_value,
        "order_date": order_date,
        "due_date": due_date,
        "customer_id": customer_id,
        "notes": notes,
    }, None


#=========================== PURCHASE ORDER DRAFT CREATE ===========================
@purchase_orders_bp.post("/purchase_orders")
@login_required
def create_purchase_order():
    # Return the generated database ID to AJAX clients that request JSON.
    wants_json = request.accept_mimetypes.best == "application/json"

    # Create an empty Drafted PO so the database ID is available to the form.
    purchase_order = models.PurchaseOrder(created_by_user_id=current_user.id)

    try:
        # Insert and refresh the purchase order.
        db.session.add(purchase_order)
        db.session.flush()
        db.session.refresh(purchase_order)

        # Record the CREATE action in the audit log.
        write_audit_log(
            db=db,
            record=purchase_order,
            action="CREATE",
            new_values=snapshot_record(purchase_order),
            change_summary=f"Drafted purchase order {purchase_order.id} created",
        )

        # Commit the purchase order and audit row together.
        db.session.commit()
        if wants_json:
            return jsonify(
                message="Purchase order draft created successfully.",
                purchase_order_id=purchase_order.id,
            ), 201
        flash("Draft purchase order created. Complete its details.", "success")
        return redirect(
            url_for(
                "purchase_order_form.initialize_form",
                purchase_order_id=purchase_order.id,
            )
        )
    except IntegrityError:
        # Roll back both operations when database constraints fail.
        db.session.rollback()
        if wants_json:
            return jsonify(
                error="Could not create the purchase order draft."
            ), 409
        flash(
            "Could not create the purchase order draft.",
            "danger",
        )

    return redirect(url_for("purchase_orders.list_purchase_orders"))


#=========================== PURCHASE ORDER EDIT ===========================
@purchase_orders_bp.post("/purchase_orders/<int:purchase_order_id>/edit")
@login_required
def edit_purchase_order(purchase_order_id):
    # Load the purchase order or return 404 if it does not exist.
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    # Validate and extract submitted values.
    values, error = read_purchase_order_form(purchase_order_id=purchase_order_id)

    if error:
        flash(error, "danger")
        return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

    # Compare editable fields before touching updated_at or writing an audit row.
    changed_values = {
        field: value
        for field, value in values.items()
        if getattr(purchase_order, field) != value
    }

    # Stop without changing anything when no editable field is different.
    if not changed_values:
        flash("No changes were made.", "info")
        return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

    # Capture the original values for the audit log.
    old_values = snapshot_record(purchase_order)

    # Apply only the fields that changed.
    for field, value in changed_values.items():
        setattr(purchase_order, field, value)

    # Refresh updated_at because the table default only applies on insert.
    purchase_order.updated_at = db.func.current_timestamp()

    try:
        # Flush and refresh so audit values include the final database state.
        db.session.flush()
        db.session.refresh(purchase_order)

        # Record the UPDATE action with old and new values.
        write_audit_log(
            db=db,
            record=purchase_order,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(purchase_order),
            change_summary=f"Purchase order {purchase_order.po_number} updated",
        )

        # Commit the purchase order update and audit row together.
        db.session.commit()
        flash("Purchase order updated successfully.", "success")
    except IntegrityError:
        # Roll back all changes when database constraints fail.
        db.session.rollback()
        flash(
            "Could not update the purchase order. Check that the purchase order number is unique.",
            "danger",
        )

    return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))


#=========================== PURCHASE ORDER DELETE ===========================
@purchase_orders_bp.post("/purchase_orders/<int:purchase_order_id>/delete")
@login_required
def delete_purchase_order(purchase_order_id):
    # Load the purchase order or return 404 if it does not exist.
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    # Allow deletion only before the purchase order enters production.
    status = (purchase_order.status or "").strip().casefold()
    if status not in {"drafted"}:
        flash(
            "This purchase order is already in production and cannot be deleted.",
            "danger",
        )
        return redirect(url_for("purchase_orders.list_purchase_orders"))

    # Capture original values for the DELETE audit row.
    old_values = snapshot_record(purchase_order)

    try:
        # Remove the purchase order and record the DELETE action.
        db.session.delete(purchase_order)

        write_audit_log(
            db=db,
            record=purchase_order,
            action="DELETE",
            old_values=old_values,
            change_summary=f"Purchase order {purchase_order.po_number} deleted",
        )

        # Commit the deletion and audit row together.
        db.session.commit()
        flash("Purchase order deleted successfully.", "success")
    except IntegrityError:
        # Roll back the deletion if it conflicts with database references.
        db.session.rollback()
        flash(
            "This purchase order is referenced by another record and cannot be deleted.",
            "danger",
        )

    return redirect(url_for("purchase_orders.list_purchase_orders"))