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
        .outerjoin(
            models.ProductionBatchQCRejections,
            models.ProductionBatchQCRejections.production_batch_qc_id == models.ProductionBatchQC.id,
        )
        .where(
            models.ProductionBatchQC.type == "Reinspection",
            models.ProductionBatchQC.voided_at.is_(None),
            models.ProductionBatchQCRejections.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("reinspection")
    )

    # Net rejected = initial_rejected - (reinspection_qty - reinspection_rejected) + reinspection_rejected
    rejected = (
        db.select(
            func.coalesce(initial_rejected.c.purchase_order_item_id, reinspection.c.purchase_order_item_id).label("purchase_order_item_id"),
            (
                func.coalesce(initial_rejected.c.quantity_rejected, 0)
                - func.coalesce(reinspection.c.reinspection_qty, 0)
                + func.coalesce(reinspection.c.reinspection_rejected, 0)
                + func.coalesce(reinspection.c.reinspection_rejected, 0)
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
    qty_available = (
        func.coalesce(inspected.c.quantity_inspected, 0)
        - func.coalesce(rejected.c.quantity_rejected, 0)
        - func.coalesce(initial_delivered.c.quantity_delivered, 0)
    ).label("quantity_available")

    statement = (
        db.select(
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.id.label("purchase_order_item_id"),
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
        .outerjoin(
            models.ProductionBatchQCRejections,
            models.ProductionBatchQCRejections.production_batch_qc_id == models.ProductionBatchQC.id,
        )
        .where(
            models.ProductionBatchQC.type == "Reinspection",
            models.ProductionBatchQC.voided_at.is_(None),
            models.ProductionBatchQCRejections.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("reinspection")
    )

    # Net rejected = initial_rejected - (reinspection_qty - reinspection_rejected) + reinspection_rejected
    rejected = (
        db.select(
            func.coalesce(initial_rejected.c.purchase_order_item_id, reinspection.c.purchase_order_item_id).label("purchase_order_item_id"),
            (
                func.coalesce(initial_rejected.c.quantity_rejected, 0)
                - func.coalesce(reinspection.c.reinspection_qty, 0)
                + func.coalesce(reinspection.c.reinspection_rejected, 0)
                + func.coalesce(reinspection.c.reinspection_rejected, 0)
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
            (
                func.coalesce(inspected.c.quantity_inspected, 0)
                - func.coalesce(rejected.c.quantity_rejected, 0)
                - func.coalesce(initial_delivered.c.quantity_delivered, 0)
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


#=========================== INITIALIZE FORM (VIEW DELIVERY) ===========================
@purchase_order_delivery_form_bp.get("/inspections/<int:delivery_id>/view/form")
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
        .outerjoin(
            models.ProductionBatchQCRejections,
            models.ProductionBatchQCRejections.production_batch_qc_id == models.ProductionBatchQC.id,
        )
        .where(
            models.ProductionBatchQC.type == "Reinspection",
            models.ProductionBatchQC.voided_at.is_(None),
            models.ProductionBatchQCRejections.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.purchase_order_item_id)
        .cte("reinspection")
    )

    # Net rejected = initial_rejected - (reinspection_qty - reinspection_rejected) + reinspection_rejected
    rejected = (
        db.select(
            func.coalesce(initial_rejected.c.purchase_order_item_id, reinspection.c.purchase_order_item_id).label("purchase_order_item_id"),
            (
                func.coalesce(initial_rejected.c.quantity_rejected, 0)
                - func.coalesce(reinspection.c.reinspection_qty, 0)
                + func.coalesce(reinspection.c.reinspection_rejected, 0)
                + func.coalesce(reinspection.c.reinspection_rejected, 0)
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
    qty_available = (
        func.coalesce(inspected.c.quantity_inspected, 0)
        - func.coalesce(rejected.c.quantity_rejected, 0)
        - func.coalesce(initial_delivered.c.quantity_delivered, 0)
    ).label("quantity_available")

    statement = (
        db.select(
            models.PurchaseOrderDeliveryItems.id.label("delivery_item_id"),
            models.PurchaseOrderDeliveryItems.quantity.label("deliver_quantity"),
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.id.label("purchase_order_item_id"),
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