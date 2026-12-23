#=========================== IMPORTS AND DEPENDENCIES ===========================
from datetime import date, datetime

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
from sqlalchemy.orm import aliased
from sqlalchemy.exc import IntegrityError

import src.models as models
import src.models_snap as models_snap
from src.audit import snapshot_record, write_audit_log
from src.extensions import db


#=========================== BLUEPRINT AND CONSTANTS ===========================
purchase_orders_bp = Blueprint("purchase_orders", __name__)


#=========================== HELPER: BUILD COMPLETED PO ROWS FROM SNAPSHOTS ===========================
def _build_completed_po_rows():
    """Build list rows for completed purchase orders from the snapshot tables.

    Mirrors the live query's CTE semantics over the snap tables:
    - effective_quantity: item groups tied to a non-canceled batch
    - inspected: Initial QC on non-canceled batches, non-voided
    - delivered: non-voided Initial deliveries (snap deliveries cannot be
      voided after completion, so no delivery join filter is needed beyond
      copying the live semantics where they exist)
    """
    # Item totals per PO.
    item_totals = (
        select(
            models_snap.PurchaseOrderItemSnap.purchase_order_id.label("purchase_order_id"),
            func.sum(models_snap.PurchaseOrderItemSnap.quantity).label("quantity"),
        )
        .group_by(models_snap.PurchaseOrderItemSnap.purchase_order_id)
        .cte("snap_item_total_qty")
    )

    # Effective quantity: items joined to a non-canceled snapshot batch.
    effective_qty = (
        select(
            models_snap.PurchaseOrderItemSnap.purchase_order_id.label("purchase_order_id"),
            func.sum(models_snap.PurchaseOrderItemSnap.quantity).label("effective_quantity"),
        )
        .join(
            models_snap.ProductionBatchSnap,
            (models_snap.PurchaseOrderItemSnap.purchase_order_id == models_snap.ProductionBatchSnap.purchase_order_id)
            & (models_snap.PurchaseOrderItemSnap.brand == models_snap.ProductionBatchSnap.brand)
            & (models_snap.PurchaseOrderItemSnap.code == models_snap.ProductionBatchSnap.item_code)
            & (models_snap.PurchaseOrderItemSnap.style_name == models_snap.ProductionBatchSnap.style_name),
        )
        .where(
            func.lower(models_snap.ProductionBatchSnap.status) != "canceled",
        )
        .group_by(models_snap.PurchaseOrderItemSnap.purchase_order_id)
        .cte("snap_effective_qty")
    )

    # Inspected: Initial QC rows on non-canceled batches, excluding voided QC.
    inspected = (
        select(
            models_snap.ProductionBatchSnap.purchase_order_id.label("purchase_order_id"),
            func.sum(models_snap.ProductionBatchQCSnap.quantity).label("inspected"),
        )
        .join(
            models_snap.ProductionBatchQCSnap,
            models_snap.ProductionBatchSnap.production_batch_id == models_snap.ProductionBatchQCSnap.production_batch_id,
        )
        .where(
            models_snap.ProductionBatchQCSnap.voided_at.is_(None),
            models_snap.ProductionBatchQCSnap.type == "Initial",
            func.lower(models_snap.ProductionBatchSnap.status) != "canceled",
        )
        .group_by(models_snap.ProductionBatchSnap.purchase_order_id)
        .cte("snap_inspected")
    )

    # Delivered: Initial deliveries, matching live semantics.
    delivered = (
        select(
            models_snap.PurchaseOrderDeliverySnap.purchase_order_id.label("purchase_order_id"),
            func.sum(models_snap.PurchaseOrderDeliveryItemSnap.quantity).label("delivered"),
        )
        .join(
            models_snap.PurchaseOrderDeliveryItemSnap,
            (models_snap.PurchaseOrderDeliverySnap.purchase_order_id == models_snap.PurchaseOrderDeliveryItemSnap.purchase_order_id)
            & (models_snap.PurchaseOrderDeliverySnap.purchase_order_delivery_id == models_snap.PurchaseOrderDeliveryItemSnap.purchase_order_delivery_id),
        )
        .join(
            models_snap.PurchaseOrderItemSnap,
            models_snap.PurchaseOrderDeliveryItemSnap.purchase_order_item_id == models_snap.PurchaseOrderItemSnap.purchase_order_item_id,
        )
        .join(
            models_snap.ProductionBatchSnap,
            (models_snap.PurchaseOrderItemSnap.purchase_order_id == models_snap.ProductionBatchSnap.purchase_order_id)
            & (models_snap.PurchaseOrderItemSnap.brand == models_snap.ProductionBatchSnap.brand)
            & (models_snap.PurchaseOrderItemSnap.code == models_snap.ProductionBatchSnap.item_code)
            & (models_snap.PurchaseOrderItemSnap.style_name == models_snap.ProductionBatchSnap.style_name),
        )
        .where(
            models_snap.PurchaseOrderDeliverySnap.voided_at.is_(None),
            models_snap.PurchaseOrderDeliverySnap.type == "Initial",
            func.lower(models_snap.ProductionBatchSnap.status) != "canceled",
        )
        .group_by(models_snap.PurchaseOrderDeliverySnap.purchase_order_id)
        .cte("snap_delivered")
    )

    snap_total_quantity = func.coalesce(item_totals.c.quantity, 0)
    snap_effective_quantity = func.coalesce(effective_qty.c.effective_quantity, 0)
    snap_inspected = func.coalesce(inspected.c.inspected, 0)
    snap_delivered = func.coalesce(delivered.c.delivered, 0)

    snap_progress_pct = case(
        (
            (snap_effective_quantity == 0) | (snap_inspected == 0),
            0,
        ),
        else_=cast(
            func.round(
                cast(inspected.c.inspected, Numeric)
                / effective_qty.c.effective_quantity
                * 100
            ),
            Integer,
        ),
    ).label("progress_pct")

    snap_delivered_pct = case(
        (
            (snap_effective_quantity == 0) | (snap_delivered == 0),
            0,
        ),
        else_=cast(
            func.round(
                cast(delivered.c.delivered, Numeric)
                / effective_qty.c.effective_quantity
                * 100
            ),
            Integer,
        ),
    ).label("delivered_pct")

    statement = (
        select(
            models_snap.PurchaseOrderSnap,
            snap_total_quantity.label("total_quantity"),
            snap_effective_quantity.label("effective_quantity"),
            snap_inspected.label("inspected"),
            snap_progress_pct,
            snap_delivered.label("delivered"),
            snap_delivered_pct,
            models_snap.PurchaseOrderSnap.completed_by_user_id.label("completed_by_user_id"),
            models.User.username.label("completer_username"),
            models.Worker.first_name.label("completer_first_name"),
            models.Worker.last_name.label("completer_last_name"),
        )
        .outerjoin(item_totals, models_snap.PurchaseOrderSnap.purchase_order_id == item_totals.c.purchase_order_id)
        .outerjoin(effective_qty, models_snap.PurchaseOrderSnap.purchase_order_id == effective_qty.c.purchase_order_id)
        .outerjoin(inspected, models_snap.PurchaseOrderSnap.purchase_order_id == inspected.c.purchase_order_id)
        .outerjoin(delivered, models_snap.PurchaseOrderSnap.purchase_order_id == delivered.c.purchase_order_id)
        .outerjoin(
            models.User,
            models_snap.PurchaseOrderSnap.completed_by_user_id == models.User.id,
        )
        .outerjoin(
            models.Worker,
            models.User.worker_id == models.Worker.id,
        )
        .order_by(models_snap.PurchaseOrderSnap.updated_at.desc(), models_snap.PurchaseOrderSnap.purchase_order_id.desc())
    )

    rows = []
    for row in db.session.execute(statement).all():
        po_snap = row[0]

        rows.append({
            "id": po_snap.purchase_order_id,
            "po_number": po_snap.po_number or "",
            "customer_name": po_snap.customer_name or "",
            "order_date": po_snap.order_date.isoformat() if po_snap.order_date else "",
            "due_date": po_snap.due_date.isoformat() if po_snap.due_date else "",
            # Completed rows display 0 due-in days (Roland's decision):
            # the live overdue calculation would otherwise count forever.
            "due_in_days": None,
            "status": po_snap.status,
            "total_quantity": row[1] or 0,
            "effective_quantity": row[2] or 0,
            "inspected": row[3] or 0,
            "inspected_pct": row[4] or 0,
            "delivered": row[5] or 0,
            "delivered_pct": row[6] or 0,
            "completed_at": _format_datetime(po_snap.completed_at),
            "completed_by_worker_name": _resolve_worker_name(
                row[8], row[9], row[10]
            ),
            "notes": po_snap.notes or "",
            "created_by_worker_name": po_snap.created_by or "",
            "created_at": _format_datetime(po_snap.created_at),
            "updated_at": _format_datetime(po_snap.updated_at),
            "_sort_updated_at": po_snap.updated_at,
        })
    return rows


#=========================== HELPER: BUILD PO ROW DATA ===========================
def _format_datetime(dt):
    """Format datetime for display like production-batch-qc: 'YYYY-MM-DD HH:MM AM/PM'"""
    return dt.strftime("%Y-%m-%d %I:%M %p") if dt else ""


def _resolve_worker_name(username, first_name, last_name):
    """Display name from Worker first/last when linked, else the username."""
    if first_name or last_name:
        return " ".join(p for p in (first_name, last_name) if p)
    return username or ""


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

    # Main statement with all joins. Completed purchase orders are excluded
    # here; they come from the snapshot tables instead (union below).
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
            models.PurchaseOrder.completed_at,
            models.PurchaseOrder.completed_by_user_id.label("completed_by_user_id"),
        )
        .where(
            func.lower(models.PurchaseOrder.status) != "completed",
            func.lower(models.PurchaseOrder.status) != "canceled",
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
        # Completer (the user who completed the PO) resolved through a second
        # aliased User/Worker join so it does not clash with the creator join.
        .outerjoin(
            completer_user := aliased(models.User),
            models.PurchaseOrder.completed_by_user_id == completer_user.id,
        )
        .outerjoin(
            completer_worker := aliased(models.Worker),
            completer_user.worker_id == completer_worker.id,
        )
        .add_columns(
            completer_user.username.label("completer_username"),
            completer_worker.first_name.label("completer_first_name"),
            completer_worker.last_name.label("completer_last_name"),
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
        completed_at = row[11]
        completer_username = row[12]
        completer_first = row[13]
        completer_last = row[14]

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
        # Raw datetime kept alongside for the merged sort below; the formatted
        # string would sort wrong across AM/PM.
        rows[-1]["completed_at"] = _format_datetime(completed_at)
        rows[-1]["completed_by_worker_name"] = _resolve_worker_name(
            completer_username, completer_first, completer_last
        )
        rows[-1]["_sort_updated_at"] = po.updated_at

    # Union completed purchase orders from the snapshot tables, then sort
    # the merged set by updated_at desc (both sides carry the field).
    rows.extend(_build_completed_po_rows())
    rows.sort(key=lambda row: (row["_sort_updated_at"] or datetime.min, row["id"]), reverse=True)
    for row in rows:
        del row["_sort_updated_at"]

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