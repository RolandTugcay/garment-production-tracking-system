from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

from flask_login import current_user, login_required
from datetime import datetime
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db

purchase_order_delivery_rejection_bp = Blueprint("purchase_order_delivery_rejection", __name__)


#=========================== CODE GENERATION HELPER ===========================
def build_delivery_rejection_code(rejection_id):
    """Delivery rejection code: DREJ-{rejection.id}."""
    return f"DREJ-{rejection_id}"


#=========================== LIST REJECTIONS FOR A DELIVERY ===========================
@purchase_order_delivery_rejection_bp.get("/deliveries/<int:delivery_id>/rejections")
@login_required
def list_rejections(delivery_id):
    """Rejections management page for one purchase order delivery.

    Saved rejections are rendered as locked rows; a single unsaved "add"
    row (enabled when the last row is saved, or when there are no rows
    yet) provides the entry form for a new rejection.
    """
    # Delivery + parent PO (id and po_number feed the breadcrumb).
    po_row = db.session.execute(
        db.select(
            models.PurchaseOrderDelivery,
            models.PurchaseOrder.id.label("purchase_order_id"),
            models.PurchaseOrder.po_number,
        ).join(
            models.PurchaseOrder,
            models.PurchaseOrderDelivery.purchase_order_id == models.PurchaseOrder.id,
        ).where(
            models.PurchaseOrderDelivery.id == delivery_id,
        )
    ).one_or_none()

    if po_row is None:
        abort(404)

    delivery = po_row[0]

    # Delivery items for the dropdownItem select (this delivery only).
    # Rejected quantity = non-voided rejections already inserted for the item;
    # remaining = delivered - rejected (voiding frees quantity back up).
    inserted_rejected = (
        db.select(
            models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id,
            func.sum(models.PurchaseOrderDeliveryRejections.quantity).label("rejected_qty"),
        )
        .where(models.PurchaseOrderDeliveryRejections.voided_at.is_(None))
        .group_by(models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id)
        .cte("inserted_rejected")
    )

    delivery_items = db.session.execute(
        db.select(
            models.PurchaseOrderDeliveryItems.id.label("delivery_item_id"),
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.code.label("item_code"),
            models.PurchaseOrderItem.style_name,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
            models.PurchaseOrderDeliveryItems.quantity.label("delivered_qty"),
            func.coalesce(inserted_rejected.c.rejected_qty, 0).label("rejected_qty"),
            (
                models.PurchaseOrderDeliveryItems.quantity
                - func.coalesce(inserted_rejected.c.rejected_qty, 0)
            ).label("remaining_qty"),
        ).outerjoin(
            models.PurchaseOrderItem,
            models.PurchaseOrderDeliveryItems.purchase_order_item_id == models.PurchaseOrderItem.id,
        ).outerjoin(
            inserted_rejected,
            inserted_rejected.c.purchase_order_delivery_item_id
            == models.PurchaseOrderDeliveryItems.id,
        ).where(
            models.PurchaseOrderDeliveryItems.purchase_order_delivery_id == delivery_id,
        ).order_by(
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
        )
    ).all()

    # All rejections (voided and non-voided) across this delivery's items,
    # with creator/voider display names.
    created_by_user = aliased(models.User)
    created_by_worker = aliased(models.Worker)
    voided_by_user = aliased(models.User)
    voided_by_worker = aliased(models.Worker)

    rows = db.session.execute(
        db.select(
            models.PurchaseOrderDeliveryRejections,
            models.PurchaseOrderDeliveryItems.id.label("delivery_item_id"),
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.code.label("item_code"),
            models.PurchaseOrderItem.style_name,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
            created_by_user.username.label("created_by_username"),
            created_by_worker.first_name.label("created_by_first_name"),
            created_by_worker.last_name.label("created_by_last_name"),
            voided_by_user.username.label("voided_by_username"),
            voided_by_worker.first_name.label("voided_by_first_name"),
            voided_by_worker.last_name.label("voided_by_last_name"),
        ).join(
            models.PurchaseOrderDeliveryItems,
            models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id
            == models.PurchaseOrderDeliveryItems.id,
        ).outerjoin(
            models.PurchaseOrderItem,
            models.PurchaseOrderDeliveryItems.purchase_order_item_id == models.PurchaseOrderItem.id,
        ).outerjoin(
            created_by_user,
            models.PurchaseOrderDeliveryRejections.created_by_user_id == created_by_user.id,
        ).outerjoin(
            created_by_worker,
            created_by_user.worker_id == created_by_worker.id,
        ).outerjoin(
            voided_by_user,
            models.PurchaseOrderDeliveryRejections.voided_by_user_id == voided_by_user.id,
        ).outerjoin(
            voided_by_worker,
            voided_by_user.worker_id == voided_by_worker.id,
        ).where(
            models.PurchaseOrderDeliveryItems.purchase_order_delivery_id == delivery_id,
        ).order_by(
            models.PurchaseOrderDeliveryRejections.id.asc(),
        )
    ).all()

    # Flatten into dicts so the template can access display names directly.
    rejections = []
    for row in rows:
        created_by_worker_name = " ".join(
            part for part in (row.created_by_first_name, row.created_by_last_name) if part
        )
        voided_by_worker_name = " ".join(
            part for part in (row.voided_by_first_name, row.voided_by_last_name) if part
        )
        rejections.append({
            "rejection": row[0],
            "delivery_item_id": row.delivery_item_id,
            "brand": row.brand,
            "item_code": row.item_code,
            "style_name": row.style_name,
            "color": row.color,
            "size": row.size,
            "created_by": created_by_worker_name or row.created_by_username or "",
            "voided_by": voided_by_worker_name or row.voided_by_username or "",
        })

    # remaining/delivered per delivery item, for the Quantity display column
    # (remaining = delivered minus non-voided inserted rejections).
    qty_info_by_item_id = {
        item.delivery_item_id: {
            "remaining": int(item.remaining_qty or 0),
            "delivered": int(item.delivered_qty or 0),
        }
        for item in delivery_items
    }

    return render_template(
        "purchase-order-delivery-rejection.html",
        delivery=delivery,
        purchase_order_id=po_row.purchase_order_id,
        po_number=po_row.po_number,
        delivery_items=delivery_items,
        qty_info_by_item_id=qty_info_by_item_id,
        rejections=rejections,
    )


#=========================== SAVE REJECTION ===========================
@purchase_order_delivery_rejection_bp.post("/deliveries/<int:delivery_id>/rejections/save")
@login_required
def save_rejection(delivery_id):
    """Insert one new rejection row submitted from the add-row."""
    page_url = url_for(
        "purchase_order_delivery_rejection.list_rejections",
        delivery_id=delivery_id,
    )

    delivery = db.session.get(models.PurchaseOrderDelivery, delivery_id)
    if delivery is None:
        abort(404)

    # A voided delivery cannot receive new rejections.
    if delivery.voided_at is not None:
        flash("Rejections cannot be added to a voided delivery.", "danger")
        return redirect(page_url)

    # Redeliveries cannot receive new rejections.
    if delivery.redelivery_id is not None:
        flash("Rejections cannot be added to a redelivery.", "danger")
        return redirect(page_url)

    # --- Field validation ---
    raw_delivery_item_id = (request.form.get("delivery_item_id") or "").strip()
    raw_quantity = (request.form.get("quantity") or "").strip()
    reason = (request.form.get("reason") or "").strip()

    if not raw_delivery_item_id or not raw_quantity or not reason:
        flash("A delivery item, quantity, and reason are required.", "danger")
        return redirect(page_url)

    try:
        delivery_item_id = int(raw_delivery_item_id)
        quantity = int(raw_quantity)
    except ValueError:
        flash("The delivery item or quantity is invalid.", "danger")
        return redirect(page_url)

    # The delivery item must belong to this delivery.
    delivery_item = db.session.execute(
        db.select(models.PurchaseOrderDeliveryItems).where(
            models.PurchaseOrderDeliveryItems.id == delivery_item_id,
            models.PurchaseOrderDeliveryItems.purchase_order_delivery_id == delivery_id,
        )
    ).scalar_one_or_none()
    if delivery_item is None:
        flash("The selected delivery item does not belong to this delivery.", "danger")
        return redirect(page_url)

    if quantity < 1:
        flash("The quantity must be at least 1.", "danger")
        return redirect(page_url)

    # Remaining = delivered minus non-voided rejections already inserted for
    # this item (voiding a rejection frees its quantity back up).
    rejected_qty = db.session.scalar(
        db.select(
            func.coalesce(func.sum(models.PurchaseOrderDeliveryRejections.quantity), 0)
        ).where(
            models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id
            == delivery_item_id,
            models.PurchaseOrderDeliveryRejections.voided_at.is_(None),
        )
    )
    remaining_qty = delivery_item.quantity - rejected_qty

    if quantity > remaining_qty:
        flash(
            f"The quantity cannot exceed the remaining quantity ({remaining_qty}).",
            "danger",
        )
        return redirect(page_url)

    if len(reason) > 255:
        flash("The reason cannot exceed 255 characters.", "danger")
        return redirect(page_url)

    # --- Insert as a single transaction ---
    # The code embeds the row id, so the row is flushed first to get its
    # database-assigned id, then the code is set — all before commit.
    rejection = models.PurchaseOrderDeliveryRejections(
        purchase_order_delivery_item_id=delivery_item_id,
        created_by_user_id=current_user.id,
        quantity=quantity,
        reason=reason,
    )
    db.session.add(rejection)
    db.session.flush()  # assigns rejection.id

    rejection.code = build_delivery_rejection_code(rejection.id)

    try:
        # A delivery with any non-voided rejection needs rework; voiding all
        # rejections restores Completed (see void_rejection).
        delivery_old_values = snapshot_record(delivery)
        delivery.status = "Needs rework"
        write_audit_log(
            db=db,
            record=delivery,
            action="UPDATE",
            old_values=delivery_old_values,
            new_values=snapshot_record(delivery),
            change_summary=f"Delivery {delivery.code} set to Needs rework (rejection {rejection.code} added)",
        )
        write_audit_log(
            db=db,
            record=rejection,
            action="CREATE",
            old_values=None,
            new_values=snapshot_record(rejection),
            change_summary=f"Rejection {rejection.code} added to delivery {delivery.code}",
        )
        db.session.commit()
        flash("Rejection saved successfully.", "success")
    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error saving rejection for delivery %s", delivery_id
        )
        flash(
            "Could not save the rejection because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to save rejection for delivery %s", delivery_id
        )
        flash("Could not save the rejection.", "danger")

    return redirect(page_url)


#=========================== VOID REJECTION ===========================
@purchase_order_delivery_rejection_bp.post(
    "/deliveries/<int:delivery_id>/rejections/<int:rejection_id>/void"
)
@login_required
def void_rejection(delivery_id, rejection_id):
    """Mark a persisted rejection as voided with the reason from the modal."""
    page_url = url_for(
        "purchase_order_delivery_rejection.list_rejections",
        delivery_id=delivery_id,
    )

    # The rejection must belong to one of this delivery's items.
    rejection = db.session.execute(
        db.select(models.PurchaseOrderDeliveryRejections)
        .join(
            models.PurchaseOrderDeliveryItems,
            models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id
            == models.PurchaseOrderDeliveryItems.id,
        ).where(
            models.PurchaseOrderDeliveryRejections.id == rejection_id,
            models.PurchaseOrderDeliveryItems.purchase_order_delivery_id == delivery_id,
        )
    ).scalar_one_or_none()
    if rejection is None:
        abort(404)

    # A voided rejection cannot be voided again.
    if rejection.voided_at is not None:
        flash("This rejection has already been voided.", "danger")
        return redirect(page_url)

    # Redeliveries cannot have rejections voided.
    delivery = db.session.get(models.PurchaseOrderDelivery, delivery_id)
    if delivery and delivery.redelivery_id is not None:
        flash("Rejections cannot be voided on a redelivery.", "danger")
        return redirect(page_url)

    raw_void_reason = (request.form.get("void_reason") or "").strip()
    if not raw_void_reason:
        flash("A void reason is required.", "danger")
        return redirect(page_url)
    if len(raw_void_reason) > 255:
        flash("The void reason cannot exceed 255 characters.", "danger")
        return redirect(page_url)

    try:
        old_values = snapshot_record(rejection)
        rejection.voided_by_user_id = current_user.id
        rejection.voided_at = datetime.now()
        rejection.void_reason = raw_void_reason
        write_audit_log(
            db=db,
            record=rejection,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(rejection),
            change_summary=f"Rejection {rejection.code} voided on delivery",
        )

        # With every rejection of this delivery now voided, no rework is
        # needed anymore: restore the delivery to Completed.
        open_rejections = db.session.scalar(
            db.select(
                func.count(models.PurchaseOrderDeliveryRejections.id)
            ).join(
                models.PurchaseOrderDeliveryItems,
                models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id
                == models.PurchaseOrderDeliveryItems.id,
            ).where(
                models.PurchaseOrderDeliveryItems.purchase_order_delivery_id == delivery_id,
                models.PurchaseOrderDeliveryRejections.voided_at.is_(None),
            )
        )
        if open_rejections == 0 and delivery.status == "Needs rework":
            delivery_old_values = snapshot_record(delivery)
            delivery.status = "Completed"
            write_audit_log(
                db=db,
                record=delivery,
                action="UPDATE",
                old_values=delivery_old_values,
                new_values=snapshot_record(delivery),
                change_summary=f"Delivery {delivery.code} set to Completed (all rejections voided)",
            )

        db.session.commit()
        flash("Rejection voided successfully.", "success")

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error voiding rejection %s", rejection_id
        )
        flash(
            "Could not void the rejection because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to void rejection %s", rejection_id)
        flash("Could not void the rejection.", "danger")

    return redirect(page_url)
