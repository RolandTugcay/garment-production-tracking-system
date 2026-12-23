import json
from datetime import date

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    send_from_directory,
    request,
    url_for,
)

from flask_login import current_user, login_required
from pathlib import Path
from datetime import datetime
from sqlalchemy import and_, func, literal, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db
from src.routes.purchase_order_form import get_purchase_order_status_group

purchase_order_delivery_form_bp = Blueprint("purchase_order_delivery_form", __name__)


#=========================== INITIALIZE FORM (NEW DELIVERY) ===========================
@purchase_order_delivery_form_bp.get("/purchase_order/<int:purchase_order_id>/deliveries/new/form")
@login_required
def new_delivery(purchase_order_id):
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    # Set delivery to none
    delivery = None

    # Inspected = Initial QC only (unique items physically inspected)
    inspected = (
        db.select(
            models.ProductionBatchQC.purchase_order_item_id,
            func.sum(models.ProductionBatchQC.quantity).label("quantity_inspected"),
        )
        .where(
            models.ProductionBatchQC.type == "Initial",
            models.ProductionBatchQC.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("inspected")
    )

    # Initial rejections
    initial_rejected = (
        db.select(
            models.ProductionBatchQC.purchase_order_item_id,
            func.sum(models.ProductionBatchQCRejections.quantity).label("quantity_rejected"),
        )
        .join(
            models.ProductionBatchQC,
            models.ProductionBatchQC.id == models.ProductionBatchQCRejections.production_batch_qc_id,
        )
        .where(
            models.ProductionBatchQC.type == "Initial",
            models.ProductionBatchQC.voided_at.is_(None),
            models.ProductionBatchQCRejections.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("initial_rejected")
    )

    # Reinspection: qty re-checked, rejections = new failures
    reinspection = (
        db.select(
            models.ProductionBatchQC.purchase_order_item_id,
            func.sum(models.ProductionBatchQC.quantity).label("reinspection_qty"),
            func.coalesce(func.sum(models.ProductionBatchQCRejections.quantity), 0).label("reinspection_rejected"),
        )
        # The voided filter must live in the ON clause: putting it in WHERE
        # would drop every reinspection that has no rejections at all, and
        # their passed-reinspection quantity is exactly what resolves the
        # parent's rejections.
        .outerjoin(
            models.ProductionBatchQCRejections,
            (models.ProductionBatchQCRejections.production_batch_qc_id == models.ProductionBatchQC.id)
            & (models.ProductionBatchQCRejections.voided_at.is_(None)),
        )
        .where(
            models.ProductionBatchQC.type == "Reinspection",
            models.ProductionBatchQC.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("reinspection")
    )

    # Net rejected = initial_rejected - (reinspection_qty - reinspection_rejected) + reinspection_rejected
    # = initial_rejected - reinspection_qty + 2 * reinspection_rejected
    #
    # Explanation:
    # - initial_rejected: items that failed initial inspection
    # - reinspection_qty: total items rechecked (includes re-reinspections)
    # - reinspection_rejected: new failures found during recheck
    # - passed_reinspection = reinspection_qty - reinspection_rejected (items that passed, resolving parent rejections)
    # - new_rejections = reinspection_rejected (add to net rejected)
    # - net = initial_rejected - passed_reinspection + new_rejections
    #       = initial_rejected - (reinspection_qty - reinspection_rejected) + reinspection_rejected
    #       = initial_rejected - reinspection_qty + 2 * reinspection_rejected
    rejected = (
        db.select(
            func.coalesce(initial_rejected.c.purchase_order_item_id, reinspection.c.purchase_order_item_id).label("purchase_order_item_id"),
            (
                func.coalesce(initial_rejected.c.quantity_rejected, 0)
                - func.coalesce(reinspection.c.reinspection_qty, 0)
                + 2 * func.coalesce(reinspection.c.reinspection_rejected, 0)
            ).label("quantity_rejected"),
        )
        .select_from(initial_rejected)
        .outerjoin(
            reinspection,
            reinspection.c.purchase_order_item_id == initial_rejected.c.purchase_order_item_id,
        )
        .cte("rejected")
    )

    initial_delivered = (
        db.select(
            models.PurchaseOrderDeliveryItems.purchase_order_item_id,
            func.sum(models.PurchaseOrderDeliveryItems.quantity).label("quantity_delivered"),
        )
        .join(
            models.PurchaseOrderDelivery,
            models.PurchaseOrderDelivery.id == models.PurchaseOrderDeliveryItems.purchase_order_delivery_id,
        )
        .where(
            models.PurchaseOrderDelivery.type == "Initial",
            models.PurchaseOrderDelivery.voided_at.is_(None),
        )
        .group_by(models.PurchaseOrderDeliveryItems.purchase_order_item_id)
        .cte("initial_delivered")
    )

    qty_inspected = func.coalesce(inspected.c.quantity_inspected, 0).label("quantity_inspected")
    qty_rejected = func.coalesce(rejected.c.quantity_rejected, 0).label("quantity_rejected")
    qty_delivered = func.coalesce(initial_delivered.c.quantity_delivered, 0).label("quantity_delivered")
    # Clamp at 0: available quantity cannot be negative for delivery purposes
    qty_available = func.greatest(
        func.coalesce(inspected.c.quantity_inspected, 0)
        - func.coalesce(rejected.c.quantity_rejected, 0)
        - func.coalesce(initial_delivered.c.quantity_delivered, 0),
        0,
    ).label("quantity_available")

    statement = (
        db.select(
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.id.label("purchase_order_item_id"),
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.code.label("item_code"),
            models.PurchaseOrderItem.style_name,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
            models.PurchaseOrderItem.quantity.label("ordered_quantity"),
            qty_inspected,
            qty_rejected,
            qty_delivered,
            qty_available,
        )
        .outerjoin(
            inspected,
            inspected.c.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .outerjoin(
            rejected,
            rejected.c.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .outerjoin(
            initial_delivered,
            initial_delivered.c.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .where(models.PurchaseOrderItem.purchase_order_id == purchase_order_id)
        .group_by(
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.id,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.style_name,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
            models.PurchaseOrderItem.quantity,
            inspected.c.quantity_inspected,
            rejected.c.quantity_rejected,
            initial_delivered.c.quantity_delivered,
        )
        .order_by(
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
        )
    )

    # The select returns plain columns (not an ORM entity first), so each
    # result row must be converted to a dict for the template's |tojson.
    purchase_order_items = [
        row._asdict()
        for row in db.session.execute(statement).all()
    ]

    return render_template(
        "purchase-order-delivery-form.html",
        delivery=delivery,
        purchase_order=purchase_order,
        purchase_order_items=purchase_order_items,
        purchase_order_id=purchase_order_id,
        po_number=purchase_order.po_number,
    )


#=========================== SAVE NEW DELIVERY ===========================
@purchase_order_delivery_form_bp.post("/purchase_order/<int:purchase_order_id>/deliveries/new/form")
@login_required
def save_delivery(purchase_order_id):
    """Create a new delivery with selected items."""
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    # Safeguard: deliveries cannot be created against a locked purchase order
    # (Canceled, Partially Completed, Completed), even if the POST is crafted
    # outside the UI.
    if get_purchase_order_status_group(purchase_order) == "locked":
        flash("Deliveries cannot be created for a purchase order with this status.", "danger")
        return redirect(url_for("purchase_order_delivery.list_delivery", purchase_order_id=purchase_order_id))

    # Safeguard: reject any attempt to overwrite fields the UI never submits.
    # Deliveries and their items are immutable once saved; only creation is allowed.
    ignored_fields = ("code", "status", "type", "redelivery_id", "created_by_user_id")
    for field in ignored_fields:
        if field in request.form:
            flash("Deliveries cannot be modified through this form.", "danger")
            current_app.logger.warning(
                "Blocked delivery save attempt with restricted field %r for PO %s",
                field, purchase_order_id,
            )
            return redirect(url_for("purchase_order_delivery.list_delivery", purchase_order_id=purchase_order_id))

    # Get and validate delivery date (required)
    delivery_date_str = request.form.get("delivery_date", "").strip()
    if not delivery_date_str:
        flash("Delivery date is required.", "danger")
        return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

    try:
        delivery_date = datetime.strptime(delivery_date_str, "%Y-%m-%d").date()
    except ValueError:
        flash("Invalid delivery date format.", "danger")
        return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

    # Get notes
    notes = request.form.get("notes", "").strip() or None

    # Parse selected delivery items from the hidden field
    try:
        new_delivery_items = json.loads(request.form.get("new_delivery_items", "[]"))
    except (TypeError, json.JSONDecodeError):
        flash("Could not read delivery items. Please try again.", "danger")
        return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

    if not isinstance(new_delivery_items, list) or len(new_delivery_items) == 0:
        flash("Please select at least one item for delivery.", "danger")
        return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

    # Recalculate available quantities to validate server-side
    # Inspected = Initial QC only (unique items physically inspected)
    inspected = (
        db.select(
            models.ProductionBatchQC.purchase_order_item_id,
            func.sum(models.ProductionBatchQC.quantity).label("quantity_inspected"),
        )
        .where(
            models.ProductionBatchQC.type == "Initial",
            models.ProductionBatchQC.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("inspected")
    )

    # Initial rejections
    initial_rejected = (
        db.select(
            models.ProductionBatchQC.purchase_order_item_id,
            func.sum(models.ProductionBatchQCRejections.quantity).label("quantity_rejected"),
        )
        .join(
            models.ProductionBatchQC,
            models.ProductionBatchQC.id == models.ProductionBatchQCRejections.production_batch_qc_id,
        )
        .where(
            models.ProductionBatchQC.type == "Initial",
            models.ProductionBatchQC.voided_at.is_(None),
            models.ProductionBatchQCRejections.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("initial_rejected")
    )

    # Reinspection: qty re-checked, rejections = new failures
    reinspection = (
        db.select(
            models.ProductionBatchQC.purchase_order_item_id,
            func.sum(models.ProductionBatchQC.quantity).label("reinspection_qty"),
            func.coalesce(func.sum(models.ProductionBatchQCRejections.quantity), 0).label("reinspection_rejected"),
        )
        # The voided filter must live in the ON clause: putting it in WHERE
        # would drop every reinspection that has no rejections at all, and
        # their passed-reinspection quantity is exactly what resolves the
        # parent's rejections.
        .outerjoin(
            models.ProductionBatchQCRejections,
            (models.ProductionBatchQCRejections.production_batch_qc_id == models.ProductionBatchQC.id)
            & (models.ProductionBatchQCRejections.voided_at.is_(None)),
        )
        .where(
            models.ProductionBatchQC.type == "Reinspection",
            models.ProductionBatchQC.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("reinspection")
    )

    # Net rejected = initial_rejected - (reinspection_qty - reinspection_rejected) + reinspection_rejected
    # = initial_rejected - reinspection_qty + 2 * reinspection_rejected
    #
    # Explanation:
    # - initial_rejected: items that failed initial inspection
    # - reinspection_qty: total items rechecked (includes re-reinspections)
    # - reinspection_rejected: new failures found during recheck
    # - passed_reinspection = reinspection_qty - reinspection_rejected (items that passed, resolving parent rejections)
    # - new_rejections = reinspection_rejected (add to net rejected)
    # - net = initial_rejected - passed_reinspection + new_rejections
    #       = initial_rejected - (reinspection_qty - reinspection_rejected) + reinspection_rejected
    #       = initial_rejected - reinspection_qty + 2 * reinspection_rejected
    rejected = (
        db.select(
            func.coalesce(initial_rejected.c.purchase_order_item_id, reinspection.c.purchase_order_item_id).label("purchase_order_item_id"),
            (
                func.coalesce(initial_rejected.c.quantity_rejected, 0)
                - func.coalesce(reinspection.c.reinspection_qty, 0)
                + 2 * func.coalesce(reinspection.c.reinspection_rejected, 0)
            ).label("quantity_rejected"),
        )
        .select_from(initial_rejected)
        .outerjoin(
            reinspection,
            reinspection.c.purchase_order_item_id == initial_rejected.c.purchase_order_item_id,
        )
        .cte("rejected")
    )

    initial_delivered = (
        db.select(
            models.PurchaseOrderDeliveryItems.purchase_order_item_id,
            func.sum(models.PurchaseOrderDeliveryItems.quantity).label("quantity_delivered"),
        )
        .join(
            models.PurchaseOrderDelivery,
            models.PurchaseOrderDelivery.id == models.PurchaseOrderDeliveryItems.purchase_order_delivery_id,
        )
        .where(
            models.PurchaseOrderDelivery.type == "Initial",
            models.PurchaseOrderDelivery.voided_at.is_(None),
        )
        .group_by(models.PurchaseOrderDeliveryItems.purchase_order_item_id)
        .cte("initial_delivered")
    )

    qty_available_stmt = (
        db.select(
            models.PurchaseOrderItem.id,
            func.greatest(
                func.coalesce(inspected.c.quantity_inspected, 0)
                - func.coalesce(rejected.c.quantity_rejected, 0)
                - func.coalesce(initial_delivered.c.quantity_delivered, 0),
                0,
            ).label("quantity_available")
        )
        .outerjoin(
            inspected,
            inspected.c.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .outerjoin(
            rejected,
            rejected.c.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .outerjoin(
            initial_delivered,
            initial_delivered.c.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .where(models.PurchaseOrderItem.purchase_order_id == purchase_order_id)
    )

    available_by_item_id = {
        row.id: row.quantity_available
        for row in db.session.execute(qty_available_stmt).all()
    }

    # Validate each item
    delivery_items_to_create = []
    seen_item_ids = set()
    for idx, item_data in enumerate(new_delivery_items):
        if not isinstance(item_data, dict):
            flash(f"Delivery item {idx + 1} is invalid.", "danger")
            return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

        # Safeguard: reject payloads carrying fields the UI never sends, so
        # forged keys cannot inject values into the delivery item rows.
        extra_keys = set(item_data.keys()) - {"purchase_order_item_id", "deliver_quantity"}
        if extra_keys:
            flash(f"Delivery item {idx + 1} contains unexpected data.", "danger")
            current_app.logger.warning(
                "Blocked delivery item payload with extra keys %s for PO %s",
                sorted(extra_keys), purchase_order_id,
            )
            return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

        po_item_id = item_data.get("purchase_order_item_id")
        deliver_quantity = item_data.get("deliver_quantity")

        if po_item_id is None or deliver_quantity is None:
            flash(f"Delivery item {idx + 1} is missing required fields.", "danger")
            return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

        try:
            po_item_id = int(po_item_id)
            deliver_quantity = int(deliver_quantity)
        except (ValueError, TypeError):
            flash(f"Delivery item {idx + 1} has invalid values.", "danger")
            return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

        # Safeguard: each PO item may appear only once per delivery (matches
        # the uq_purchase_order_delivery_items_delivery_po_item constraint).
        if po_item_id in seen_item_ids:
            flash(f"Delivery item {idx + 1} is a duplicate of an earlier item.", "danger")
            return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))
        seen_item_ids.add(po_item_id)

        # Safeguard: the item must belong to this purchase order. An unknown
        # id is not in available_by_item_id, so this also rejects foreign or
        # invented item ids.
        if po_item_id not in available_by_item_id:
            flash(f"Delivery item {idx + 1} does not belong to this purchase order.", "danger")
            return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

        available = available_by_item_id[po_item_id]
        if available <= 0:
            flash(f"Delivery item {idx + 1} has no available quantity.", "danger")
            return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

        if deliver_quantity <= 0:
            flash(f"Delivery item {idx + 1} quantity must be greater than 0.", "danger")
            return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

        if deliver_quantity > available:
            flash(f"Delivery item {idx + 1} quantity ({deliver_quantity}) exceeds available quantity ({available}).", "danger")
            return redirect(url_for("purchase_order_delivery_form.new_delivery", purchase_order_id=purchase_order_id))

        delivery_items_to_create.append({
            "purchase_order_item_id": po_item_id,
            "quantity": deliver_quantity,
        })

    # Create the delivery record
    delivery = models.PurchaseOrderDelivery(
        purchase_order_id=purchase_order_id,
        created_by_user_id=current_user.id,
        delivery_date=delivery_date,
        notes=notes,
        type="Initial",
        status="Completed",
    )

    try:
        db.session.add(delivery)
        db.session.flush()  # Get the delivery ID

        # Set delivery code to "DEL-" + id
        delivery.code = f"DEL-{delivery.id}"

        # Create delivery items
        created_items = []
        for item_data in delivery_items_to_create:
            delivery_item = models.PurchaseOrderDeliveryItems(
                purchase_order_delivery_id=delivery.id,
                purchase_order_item_id=item_data["purchase_order_item_id"],
                quantity=item_data["quantity"],
            )
            created_items.append(delivery_item)

        db.session.add_all(created_items)
        db.session.flush()

        # Audit log for delivery
        write_audit_log(
            db=db,
            record=delivery,
            action="CREATE",
            old_values=None,
            new_values=snapshot_record(delivery),
            change_summary=f"Delivery created for PO {purchase_order.po_number}",
        )

        # Audit logs for delivery items
        for item in created_items:
            db.session.refresh(item)
            write_audit_log(
                db=db,
                record=item,
                action="CREATE",
                old_values=None,
                new_values=snapshot_record(item),
                change_summary=f"Delivery item added to delivery {delivery.code}",
            )

        db.session.commit()
        flash("Delivery created successfully.", "success")
    except IntegrityError as error:
        db.session.rollback()
        constraint_name = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        current_app.logger.exception(
            "Integrity error saving delivery (constraint=%s)",
            constraint_name,
        )
        flash("Could not save the delivery because a database constraint was violated.", "danger")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to save delivery")
        flash("Could not save the delivery.", "danger")

    return redirect(url_for("purchase_order_delivery.list_delivery", purchase_order_id=purchase_order_id))


#=========================== REDELIVERY HELPERS ===========================
def load_rejected_items_for_delivery(delivery_id):
    """Rejected quantity per PO item for one delivery.

    Sums the delivery's non-voided rejections grouped by the PO item behind
    each delivery item. Returns {purchase_order_item_id: rejected_qty}.
    """
    rows = db.session.execute(
        db.select(
            models.PurchaseOrderDeliveryItems.purchase_order_item_id,
            func.sum(models.PurchaseOrderDeliveryRejections.quantity).label("rejected_qty"),
        ).join(
            models.PurchaseOrderDeliveryRejections,
            models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id
            == models.PurchaseOrderDeliveryItems.id,
        ).where(
            models.PurchaseOrderDeliveryItems.purchase_order_delivery_id == delivery_id,
            models.PurchaseOrderDeliveryRejections.voided_at.is_(None),
        ).group_by(
            models.PurchaseOrderDeliveryItems.purchase_order_item_id,
        )
    ).all()

    return {row.purchase_order_item_id: int(row.rejected_qty) for row in rows}


def load_redelivery_table_items(purchase_order_id, rejected_by_po_item_id):
    """Item rows for the redelivery form's items table: the rejected PO items
    with their rejected quantity as the (non-editable) deliver quantity."""
    rows = db.session.execute(
        db.select(
            models.PurchaseOrderItem.id.label("purchase_order_item_id"),
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.code.label("item_code"),
            models.PurchaseOrderItem.style_name,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
            models.PurchaseOrderItem.quantity.label("ordered_quantity"),
        ).where(
            models.PurchaseOrderItem.id.in_(list(rejected_by_po_item_id.keys())),
            models.PurchaseOrderItem.purchase_order_id == purchase_order_id,
        ).order_by(
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
        )
    ).all()

    redelivery_items = []
    for row in rows:
        item = row._asdict()
        item["quantity_available"] = rejected_by_po_item_id[row.purchase_order_item_id]
        item["deliver_quantity"] = rejected_by_po_item_id[row.purchase_order_item_id]
        item["selected_for_delivery"] = True
        redelivery_items.append(item)

    return redelivery_items


#=========================== INITIALIZE FORM (REDELIVERY) ===========================
@purchase_order_delivery_form_bp.get("/deliveries/<int:delivery_id>/redeliver/form")
@login_required
def redelivery_form(delivery_id):
    """Render the delivery form as a redelivery of the given delivery's
    rejected items. The items table is pre-filled from the original
    delivery's non-voided rejections and is not editable; delivery date and
    notes are editable."""
    original = db.session.get(models.PurchaseOrderDelivery, delivery_id)
    if original is None:
        abort(404)

    list_url = url_for(
        "purchase_order_delivery.list_delivery",
        purchase_order_id=original.purchase_order_id,
    )

    # A voided delivery cannot be redelivered.
    if original.voided_at is not None:
        flash("A voided delivery cannot be redelivered.", "danger")
        return redirect(list_url)

    # A delivery can only be redelivered once.
    if original.redelivery_id is not None:
        flash("This delivery has already been redelivered.", "danger")
        return redirect(list_url)

    rejected_by_po_item_id = load_rejected_items_for_delivery(delivery_id)
    if not rejected_by_po_item_id:
        flash("This delivery has no open (non-voided) rejections to redeliver.", "danger")
        return redirect(list_url)

    po_number = db.session.scalar(
        db.select(models.PurchaseOrder.po_number).where(
            models.PurchaseOrder.id == original.purchase_order_id,
        )
    )

    redelivery_items = load_redelivery_table_items(
        original.purchase_order_id, rejected_by_po_item_id
    )

    return render_template(
        "purchase-order-delivery-form.html",
        delivery=None,
        redelivery={
            "source_delivery_id": original.id,
            "source_code": original.code,
        },
        redelivery_items=redelivery_items,
        purchase_order_id=original.purchase_order_id,
        po_number=po_number,
    )


#=========================== SAVE REDELIVERY ===========================
@purchase_order_delivery_form_bp.post("/deliveries/<int:delivery_id>/redeliver/form")
@login_required
def save_redelivery(delivery_id):
    """Insert the redelivery with one item per rejected PO item.

    The items table is read-only in the UI, so the submitted quantities are
    validated against the server-computed rejected quantities rather than
    trusted: a quantity that differs from the current non-voided rejections
    is rejected.
    """
    original = db.session.get(models.PurchaseOrderDelivery, delivery_id)
    if original is None:
        abort(404)

    list_url = url_for(
        "purchase_order_delivery.list_delivery",
        purchase_order_id=original.purchase_order_id,
    )
    form_url = url_for(
        "purchase_order_delivery_form.redelivery_form",
        delivery_id=delivery_id,
    )

    # A voided delivery cannot be redelivered.
    if original.voided_at is not None:
        flash("A voided delivery cannot be redelivered.", "danger")
        return redirect(list_url)

    # A delivery can only be redelivered once.
    if original.redelivery_id is not None:
        flash("This delivery has already been redelivered.", "danger")
        return redirect(list_url)

    # Safeguard: reject any attempt to overwrite fields the UI never submits.
    ignored_fields = ("code", "status", "type", "redelivery_id", "created_by_user_id")
    for field in ignored_fields:
        if field in request.form:
            flash("Redeliveries cannot be modified through this form.", "danger")
            current_app.logger.warning(
                "Blocked redelivery save attempt with restricted field %r for delivery %s",
                field, delivery_id,
            )
            return redirect(list_url)

    # Get and validate delivery date (required)
    delivery_date_str = request.form.get("delivery_date", "").strip()
    if not delivery_date_str:
        flash("Delivery date is required.", "danger")
        return redirect(form_url)

    try:
        delivery_date = datetime.strptime(delivery_date_str, "%Y-%m-%d").date()
    except ValueError:
        flash("Invalid delivery date format.", "danger")
        return redirect(form_url)

    notes = request.form.get("notes", "").strip() or None

    # Server-side source of truth: the original delivery's non-voided
    # rejections per PO item at save time.
    rejected_by_po_item_id = load_rejected_items_for_delivery(delivery_id)
    if not rejected_by_po_item_id:
        flash("This delivery has no open (non-voided) rejections to redeliver.", "danger")
        return redirect(list_url)

    # Parse the submitted items (read-only table, but validate the payload).
    try:
        submitted_items = json.loads(request.form.get("new_delivery_items", "[]"))
    except (TypeError, json.JSONDecodeError):
        flash("Could not read the redelivery items. Please try again.", "danger")
        return redirect(form_url)

    if not isinstance(submitted_items, list) or len(submitted_items) == 0:
        flash("No redelivery items were submitted.", "danger")
        return redirect(form_url)

    redelivery_items_to_create = []
    seen_po_item_ids = set()
    for idx, item_data in enumerate(submitted_items):
        if not isinstance(item_data, dict):
            flash(f"Redelivery item {idx + 1} is invalid.", "danger")
            return redirect(form_url)

        # Safeguard: reject payloads carrying fields the UI never sends.
        extra_keys = set(item_data.keys()) - {"purchase_order_item_id", "deliver_quantity"}
        if extra_keys:
            flash(f"Redelivery item {idx + 1} contains unexpected data.", "danger")
            current_app.logger.warning(
                "Blocked redelivery item payload with extra keys %s for delivery %s",
                sorted(extra_keys), delivery_id,
            )
            return redirect(form_url)

        po_item_id = item_data.get("purchase_order_item_id")
        deliver_quantity = item_data.get("deliver_quantity")

        if po_item_id is None or deliver_quantity is None:
            flash(f"Redelivery item {idx + 1} is missing required fields.", "danger")
            return redirect(form_url)

        try:
            po_item_id = int(po_item_id)
            deliver_quantity = int(deliver_quantity)
        except (ValueError, TypeError):
            flash(f"Redelivery item {idx + 1} has invalid values.", "danger")
            return redirect(form_url)

        # Safeguard: each PO item may appear only once (mirrors the delivery
        # items unique constraint).
        if po_item_id in seen_po_item_ids:
            flash(f"Redelivery item {idx + 1} is a duplicate of an earlier item.", "danger")
            return redirect(form_url)
        seen_po_item_ids.add(po_item_id)

        # The item must be one of the original delivery's rejected items, and
        # the quantity must equal its current rejected quantity.
        if po_item_id not in rejected_by_po_item_id:
            flash(f"Redelivery item {idx + 1} is not a rejected item of this delivery.", "danger")
            return redirect(form_url)

        if deliver_quantity != rejected_by_po_item_id[po_item_id]:
            flash(
                f"Redelivery item {idx + 1} quantity does not match the rejected quantity "
                f"({rejected_by_po_item_id[po_item_id]}). Please reload the form and try again.",
                "danger",
            )
            return redirect(form_url)

        redelivery_items_to_create.append({
            "purchase_order_item_id": po_item_id,
            "quantity": deliver_quantity,
        })

    # Create the redelivery record: typed Redelivery so quantity aggregations
    # can tell it apart from initial deliveries. The link back to the
    # redelivery is stored on the ORIGINAL delivery's redelivery_id.
    delivery = models.PurchaseOrderDelivery(
        purchase_order_id=original.purchase_order_id,
        created_by_user_id=current_user.id,
        delivery_date=delivery_date,
        notes=notes,
        type="Redelivery",
        status="Completed",
    )

    try:
        db.session.add(delivery)
        db.session.flush()  # Get the delivery ID

        # Set delivery code to "DEL-" + id
        delivery.code = f"DEL-{delivery.id}"

        # Create redelivery items
        created_items = []
        for item_data in redelivery_items_to_create:
            delivery_item = models.PurchaseOrderDeliveryItems(
                purchase_order_delivery_id=delivery.id,
                purchase_order_item_id=item_data["purchase_order_item_id"],
                quantity=item_data["quantity"],
            )
            created_items.append(delivery_item)

        db.session.add_all(created_items)
        db.session.flush()

        # Audit log for the redelivery
        write_audit_log(
            db=db,
            record=delivery,
            action="CREATE",
            old_values=None,
            new_values=snapshot_record(delivery),
            change_summary=f"Redelivery {delivery.code} created for delivery {original.code}",
        )

        # Audit logs for redelivery items
        for item in created_items:
            db.session.refresh(item)
            write_audit_log(
                db=db,
                record=item,
                action="CREATE",
                old_values=None,
                new_values=snapshot_record(item),
                change_summary=f"Redelivery item added to redelivery {delivery.code}",
            )

        # Record the redelivery on the ORIGINAL delivery: its redelivery_id
        # points at the redelivery row just created.
        old_original = snapshot_record(original)
        original.redelivery_id = delivery.id

        # Flip the original delivery back to Completed now that the rejected
        # quantities have been redelivered
        if original.status != "Completed":
            original.status = "Completed"

        write_audit_log(
            db=db,
            record=original,
            action="UPDATE",
            old_values=old_original,
            new_values=snapshot_record(original),
            change_summary=f"Delivery {original.code} linked to redelivery {delivery.code} and set to Completed",
        )

        db.session.commit()
        flash("Redelivery created successfully.", "success")
    except IntegrityError as error:
        db.session.rollback()
        constraint_name = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        current_app.logger.exception(
            "Integrity error saving redelivery (constraint=%s)",
            constraint_name,
        )
        flash("Could not save the redelivery because a database constraint was violated.", "danger")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to save redelivery")
        flash("Could not save the redelivery.", "danger")

    return redirect(list_url)


#=========================== INITIALIZE FORM (VIEW DELIVERY) ===========================
@purchase_order_delivery_form_bp.get("/deliveries/<int:delivery_id>/view/form")
@login_required
def initialize_form(delivery_id):

    delivery = db.session.get(models.PurchaseOrderDelivery, delivery_id)
    if delivery is None:
        abort(404)

    # Delivery Context
    created_by_user = aliased(models.User)
    created_by_worker = aliased(models.Worker)
    voided_by_user = aliased(models.User)
    voided_by_worker = aliased(models.Worker)

    created_by = func.coalesce(
        created_by_worker.first_name + literal(" ") + created_by_worker.last_name,
        created_by_user.username,
    ).label("created_by")

    voided_by = func.coalesce(
        voided_by_worker.first_name + literal(" ") + voided_by_worker.last_name,
        voided_by_user.username,
    ).label("voided_by")

    delivery_stmt = (
        select(
            models.PurchaseOrderDelivery.id,
            models.PurchaseOrderDelivery.purchase_order_id,
            models.PurchaseOrderDelivery.delivery_date,
            models.PurchaseOrderDelivery.code,
            models.PurchaseOrderDelivery.notes,
            models.PurchaseOrderDelivery.created_by_user_id,
            models.PurchaseOrderDelivery.created_at,
            models.PurchaseOrderDelivery.updated_at,
            models.PurchaseOrderDelivery.voided_at,
            models.PurchaseOrderDelivery.voided_by_user_id,
            models.PurchaseOrderDelivery.void_reason,
            models.PurchaseOrderDelivery.status,
            models.PurchaseOrderDelivery.redelivery_id,
            models.PurchaseOrderDelivery.type,
            models.PurchaseOrder.po_number,
            created_by,
            voided_by,
        )
        .join(
            models.PurchaseOrder,
            models.PurchaseOrderDelivery.purchase_order_id == models.PurchaseOrder.id,
        )
        .join(
            created_by_user,
            models.PurchaseOrderDelivery.created_by_user_id == created_by_user.id,
        )
        .outerjoin(
            created_by_worker,
            created_by_user.worker_id == created_by_worker.id,
        )
        .outerjoin(
            voided_by_user,
            models.PurchaseOrderDelivery.voided_by_user_id == voided_by_user.id,
        )
        .outerjoin(
            voided_by_worker,
            voided_by_user.worker_id == voided_by_worker.id,
        )
        .where(models.PurchaseOrderDelivery.id == delivery_id)
    )

    delivery_row = db.session.execute(delivery_stmt).one_or_none()

    if delivery_row is None:
        abort(404)

    #==================== Delivery items ====================#
    # Inspected = Initial QC only (unique items physically inspected)
    inspected = (
        db.select(
            models.ProductionBatchQC.purchase_order_item_id,
            func.sum(models.ProductionBatchQC.quantity).label("quantity_inspected"),
        )
        .where(
            models.ProductionBatchQC.type == "Initial",
            models.ProductionBatchQC.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("inspected")
    )

    # Initial rejections
    initial_rejected = (
        db.select(
            models.ProductionBatchQC.purchase_order_item_id,
            func.sum(models.ProductionBatchQCRejections.quantity).label("quantity_rejected"),
        )
        .join(
            models.ProductionBatchQC,
            models.ProductionBatchQC.id == models.ProductionBatchQCRejections.production_batch_qc_id,
        )
        .where(
            models.ProductionBatchQC.type == "Initial",
            models.ProductionBatchQC.voided_at.is_(None),
            models.ProductionBatchQCRejections.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("initial_rejected")
    )

    # Reinspection: qty re-checked, rejections = new failures
    reinspection = (
        db.select(
            models.ProductionBatchQC.purchase_order_item_id,
            func.sum(models.ProductionBatchQC.quantity).label("reinspection_qty"),
            func.coalesce(func.sum(models.ProductionBatchQCRejections.quantity), 0).label("reinspection_rejected"),
        )
        # The voided filter must live in the ON clause: putting it in WHERE
        # would drop every reinspection that has no rejections at all, and
        # their passed-reinspection quantity is exactly what resolves the
        # parent's rejections.
        .outerjoin(
            models.ProductionBatchQCRejections,
            (models.ProductionBatchQCRejections.production_batch_qc_id == models.ProductionBatchQC.id)
            & (models.ProductionBatchQCRejections.voided_at.is_(None)),
        )
        .where(
            models.ProductionBatchQC.type == "Reinspection",
            models.ProductionBatchQC.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("reinspection")
    )

    # Net rejected = initial_rejected - (reinspection_qty - reinspection_rejected) + reinspection_rejected
    # = initial_rejected - reinspection_qty + 2 * reinspection_rejected
    #
    # Explanation:
    # - initial_rejected: items that failed initial inspection
    # - reinspection_qty: total items rechecked (includes re-reinspections)
    # - reinspection_rejected: new failures found during recheck
    # - passed_reinspection = reinspection_qty - reinspection_rejected (items that passed, resolving parent rejections)
    # - new_rejections = reinspection_rejected (add to net rejected)
    # - net = initial_rejected - passed_reinspection + new_rejections
    #       = initial_rejected - (reinspection_qty - reinspection_rejected) + reinspection_rejected
    #       = initial_rejected - reinspection_qty + 2 * reinspection_rejected
    rejected = (
        db.select(
            func.coalesce(initial_rejected.c.purchase_order_item_id, reinspection.c.purchase_order_item_id).label("purchase_order_item_id"),
            (
                func.coalesce(initial_rejected.c.quantity_rejected, 0)
                - func.coalesce(reinspection.c.reinspection_qty, 0)
                + 2 * func.coalesce(reinspection.c.reinspection_rejected, 0)
            ).label("quantity_rejected"),
        )
        .select_from(initial_rejected)
        .outerjoin(
            reinspection,
            reinspection.c.purchase_order_item_id == initial_rejected.c.purchase_order_item_id,
        )
        .cte("rejected")
    )

    initial_delivered = (
        db.select(
            models.PurchaseOrderDeliveryItems.purchase_order_item_id,
            func.sum(models.PurchaseOrderDeliveryItems.quantity).label("quantity_delivered"),
        )
        .join(
            models.PurchaseOrderDelivery,
            models.PurchaseOrderDelivery.id == models.PurchaseOrderDeliveryItems.purchase_order_delivery_id,
        )
        .where(
            models.PurchaseOrderDelivery.type == "Initial",
            models.PurchaseOrderDelivery.voided_at.is_(None),
        )
        .group_by(models.PurchaseOrderDeliveryItems.purchase_order_item_id)
        .cte("initial_delivered")
    )
    
    qty_inspected = func.coalesce(inspected.c.quantity_inspected, 0).label("quantity_inspected")
    qty_rejected = func.coalesce(rejected.c.quantity_rejected, 0).label("quantity_rejected")
    qty_delivered = func.coalesce(initial_delivered.c.quantity_delivered, 0).label("quantity_delivered")
    # Clamp at 0: available quantity cannot be negative for delivery purposes
    qty_available = func.greatest(
        func.coalesce(inspected.c.quantity_inspected, 0)
        - func.coalesce(rejected.c.quantity_rejected, 0)
        - func.coalesce(initial_delivered.c.quantity_delivered, 0),
        0,
    ).label("quantity_available")

    statement = (
        db.select(
            models.PurchaseOrderDeliveryItems.id.label("delivery_item_id"),
            models.PurchaseOrderDeliveryItems.quantity.label("deliver_quantity"),
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.id.label("purchase_order_item_id"),
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.code.label("item_code"),
            models.PurchaseOrderItem.style_name,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
            models.PurchaseOrderItem.quantity.label("ordered_quantity"),
            qty_inspected,
            qty_rejected,
            qty_delivered,
            qty_available,
        ).outerjoin(
            models.PurchaseOrderItem,
            models.PurchaseOrderDeliveryItems.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .outerjoin(
            inspected,
            inspected.c.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .outerjoin(
            rejected,
            rejected.c.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .outerjoin(
            initial_delivered,
            initial_delivered.c.purchase_order_item_id == models.PurchaseOrderItem.id,
        )
        .where(
            models.PurchaseOrderDeliveryItems.purchase_order_delivery_id == delivery_id)
        .group_by(
            models.PurchaseOrderDeliveryItems.id,
            models.PurchaseOrderDeliveryItems.quantity,
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.id,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.style_name,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
            models.PurchaseOrderItem.quantity,
            inspected.c.quantity_inspected,
            rejected.c.quantity_rejected,
            initial_delivered.c.quantity_delivered,
        )
        .order_by(
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
        )
    )

    # The select returns plain columns (not an ORM entity first), so each
    # result row must be converted to a dict for the template's |tojson.
    delivery_items = [
        row._asdict()
        for row in db.session.execute(statement).all()
    ]

    return render_template(
        "purchase-order-delivery-form.html",
        delivery=delivery_row,
        delivery_items=delivery_items,
        purchase_order_id=delivery.purchase_order_id
    )