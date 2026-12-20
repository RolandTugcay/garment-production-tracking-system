#=========================== IMPORTS AND DEPENDENCIES ===========================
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
from sqlalchemy import String, cast, func, or_, select, null
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db


#=========================== BLUEPRINT AND CONSTANTS ===========================
purchase_order_delivery_bp = Blueprint("purchase_order_delivery", __name__)


#=========================== HELPER: CLEAR ORIGINAL REDELIVERY LINK ===========================
def clear_original_redelivery_link(voided_delivery):
    """When a redelivery is voided, clear the original delivery's redelivery_id
    so it can be redelivered again. Also set the original's status to 'Needs work'
    since it now has open rejections that need to be addressed.

    Updates the original and writes its audit log; returns the original (or None
    if the voided delivery is not a redelivery)."""
    original = db.session.scalar(
        db.select(models.PurchaseOrderDelivery).where(
            models.PurchaseOrderDelivery.redelivery_id == voided_delivery.id
        )
    )
    if original is None:
        return None

    original_old_values = snapshot_record(original)
    original.redelivery_id = None
    original.status = "Needs rework"
    write_audit_log(
        db=db,
        record=original,
        action="UPDATE",
        old_values=original_old_values,
        new_values=snapshot_record(original),
        change_summary=(
            f"Redelivery {voided_delivery.code} of delivery {original.code} voided; "
            f"delivery {original.code} set to Needs rework and can be redelivered again"
        ),
    )
    return original


#=========================== VOID DELIVERY ===========================
@purchase_order_delivery_bp.post("/deliveries/<int:delivery_id>/void")
@login_required
def void_delivery(delivery_id):
    """Void a delivery and its rejections.

    Only the specified delivery is voided (not the original or any redeliveries).
    If the voided delivery is a redelivery, the original delivery's redelivery_id
    is cleared and its status is set to 'Needs rework' so it can be redelivered again.
    """
    delivery = db.session.get(models.PurchaseOrderDelivery, delivery_id)
    if delivery is None:
        abort(404)

    list_url = url_for(
        "purchase_order_delivery.list_delivery",
        purchase_order_id=delivery.purchase_order_id,
    )

    # A voided delivery cannot be voided again.
    if delivery.voided_at is not None:
        flash("This delivery has already been voided.", "danger")
        return redirect(list_url)

    raw_void_reason = (request.form.get("void_reason") or "").strip()
    if not raw_void_reason:
        flash("A void reason is required.", "danger")
        return redirect(list_url)
    if len(raw_void_reason) > 255:
        flash("The void reason cannot exceed 255 characters.", "danger")
        return redirect(list_url)

    try:
        # Void the delivery
        old_delivery_values = snapshot_record(delivery)
        delivery.voided_by_user_id = current_user.id
        delivery.voided_at = datetime.now()
        delivery.void_reason = raw_void_reason
        delivery.status = "Voided"

        write_audit_log(
            db=db,
            record=delivery,
            action="UPDATE",
            old_values=old_delivery_values,
            new_values=snapshot_record(delivery),
            change_summary=f"Delivery {delivery.code} voided",
        )

        # Void all non-voided rejections for this delivery's items
        delivery_item_ids = db.session.scalars(
            select(models.PurchaseOrderDeliveryItems.id).where(
                models.PurchaseOrderDeliveryItems.purchase_order_delivery_id == delivery_id
            )
        ).all()

        if delivery_item_ids:
            open_rejections = db.session.scalars(
                select(models.PurchaseOrderDeliveryRejections).where(
                    models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id.in_(delivery_item_ids),
                    models.PurchaseOrderDeliveryRejections.voided_at.is_(None),
                )
            ).all()

            for rejection in open_rejections:
                old_rejection_values = snapshot_record(rejection)
                rejection.voided_by_user_id = current_user.id
                rejection.voided_at = datetime.now()
                rejection.void_reason = f"Voided with delivery {delivery.code}"

                write_audit_log(
                    db=db,
                    record=rejection,
                    action="UPDATE",
                    old_values=old_rejection_values,
                    new_values=snapshot_record(rejection),
                    change_summary=f"Rejection {rejection.code} voided with delivery {delivery.code}",
                )

        # If the voided delivery is a redelivery, clear the original's link
        # and set it to 'Needs rework' so it can be redelivered again.
        original = clear_original_redelivery_link(delivery)
        if original:
            flash(
                f"Delivery {delivery.code} voided. Original delivery {original.code} "
                f"set to 'Needs rework' and can be redelivered again.",
                "success"
            )
        else:
            flash(f"Delivery {delivery.code} and its rejections have been voided.", "success")

        db.session.commit()

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception("Integrity error voiding delivery %s", delivery_id)
        flash(
            "Could not void the delivery because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to void delivery %s", delivery_id)
        flash("Could not void the delivery.", "danger")

    return redirect(list_url)


#=========================== HELPER: FORMAT DELIVERY DATETIME FOR TABULATOR ===========================
def format_delivery_datetime(delivery):
    """Format datetime and numeric fields for Tabulator display. The DB already stores Manila time."""
    for field in ("created_at", "updated_at", "voided_at"):
        value = delivery.get(field)
        delivery[field] = value.strftime("%Y-%m-%d %I:%M %p") if value else None
    # delivery_date is a date; format as yyyy-mm-dd.
    delivery_date = delivery.get("delivery_date")
    delivery["delivery_date"] = (
        delivery_date.strftime("%Y-%m-%d")
        if hasattr(delivery_date, "strftime")
        else delivery_date
    )
    # SUM() can return Decimal, which is not JSON-serializable for tojson.
    for field in ("total_quantity", "rejected_quantity", "passed_quantity"):
        delivery[field] = int(delivery.get(field) or 0)
    delivery["redelivery_id"] = delivery.get("redelivery_id") or None
    return delivery


#=========================== PURCHASE ORDER DELIVERY LIST (TABULATOR - CLIENT-SIDE) ===========================
@purchase_order_delivery_bp.get("/purchase_order/<int:purchase_order_id>/deliveries")
@login_required
def list_delivery(purchase_order_id):
    """List deliveries for a purchase order. Data is passed to Tabulator for client-side handling."""
    # Confirm the parent purchase order exists before listing its deliveries.
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    # Read and normalize search options from the query string (for initial filter).
    search_query = (request.args.get("q", "", type=str) or "").strip()[:100]
    search_field = (
        request.args.get("search_field", "all_fields", type=str)
        or "all_fields"
    ).strip()

    # Aliases so creator and voider joins do not collide on the same tables.
    created_by_user = aliased(models.User)
    created_by_worker = aliased(models.Worker)
    voided_by_user = aliased(models.User)
    voided_by_worker = aliased(models.Worker)

    created_by_worker_name = func.coalesce(
        func.concat(created_by_worker.first_name, " ", created_by_worker.last_name),
        created_by_user.username,
    )
    voided_by_worker_name = func.coalesce(
        func.concat(voided_by_worker.first_name, " ", voided_by_worker.last_name),
        voided_by_user.username,
    )

    # Self-alias so the Redelivery Code column can search and sort by the referenced delivery's code.
    redelivery = aliased(models.PurchaseOrderDelivery)

    # Map searchable field names to their database columns.
    search_columns = {
        "code": models.PurchaseOrderDelivery.code,
        "type": models.PurchaseOrderDelivery.type,
        "delivery_date": cast(models.PurchaseOrderDelivery.delivery_date, String),
        "status": models.PurchaseOrderDelivery.status,
        "created_by_worker_name": created_by_worker_name,
        "created_at": cast(models.PurchaseOrderDelivery.created_at, String),
        "updated_at": cast(models.PurchaseOrderDelivery.updated_at, String),
        "redelivery_code": redelivery.code,
        "voided_by_worker_name": voided_by_worker_name,
        "voided_at": cast(models.PurchaseOrderDelivery.voided_at, String),
    }

    # Fall back to searching all fields if the requested field is invalid.
    if search_field != "all_fields" and search_field not in search_columns:
        search_field = "all_fields"

    #========= Build the base purchase order delivery query =========#

    # Delivery items total quantity subquery
    rejected_quantity = (
        select(
            models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id,
            func.sum(models.PurchaseOrderDeliveryRejections.quantity).label("rejected_quantity"),
        )
        .where(models.PurchaseOrderDeliveryRejections.voided_at.is_(None))
        .group_by(models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id)
        .cte("rejected_quantity")
    )

    total_qty_expr = func.sum(models.PurchaseOrderDeliveryItems.quantity)
    rejected_qty_expr = func.coalesce(func.sum(rejected_quantity.c.rejected_quantity), 0)

    delivery_quantities = (
        select(
            models.PurchaseOrderDeliveryItems.purchase_order_delivery_id.label("delivery_id"),
            total_qty_expr.label("total_quantity"),
            rejected_qty_expr.label("rejected_quantity"),
            (total_qty_expr - rejected_qty_expr).label("passed_quantity"),
        )
        .outerjoin(
            rejected_quantity,
            models.PurchaseOrderDeliveryItems.id
            == rejected_quantity.c.purchase_order_delivery_item_id,
        )
        .group_by(models.PurchaseOrderDeliveryItems.purchase_order_delivery_id)
        .cte("delivery_quantities")
    )

    total_quantity = func.coalesce(delivery_quantities.c.total_quantity, 0)
    rejected_quantity_col = func.coalesce(delivery_quantities.c.rejected_quantity, 0)
    passed_quantity = func.coalesce(delivery_quantities.c.passed_quantity, 0)

    statement = (
        select(
            models.PurchaseOrderDelivery.id.label("id"),
            models.PurchaseOrderDelivery.code.label("code"),
            models.PurchaseOrderDelivery.type.label("type"),
            models.PurchaseOrderDelivery.delivery_date.label("delivery_date"),
            models.PurchaseOrderDelivery.status.label("status"),
            total_quantity.label("total_quantity"),
            rejected_quantity_col.label("rejected_quantity"),
            passed_quantity.label("passed_quantity"),
            models.PurchaseOrderDelivery.notes.label("notes"),
            models.PurchaseOrderDelivery.void_reason.label("void_reason"),
            created_by_worker_name.label("created_by_worker_name"),
            func.coalesce(models.PurchaseOrderDelivery.created_at, null()).label("created_at"),
            func.coalesce(models.PurchaseOrderDelivery.updated_at, null()).label("updated_at"),
            func.coalesce(redelivery.code, "").label("redelivery_code"),
            func.coalesce(models.PurchaseOrderDelivery.redelivery_id, 0).label("redelivery_id"),
            voided_by_worker_name.label("voided_by_worker_name"),
            models.PurchaseOrderDelivery.voided_at.label("voided_at"),
        )
        .outerjoin(
            redelivery,
            models.PurchaseOrderDelivery.redelivery_id == redelivery.id,
        )
        .outerjoin(
            delivery_quantities,
            models.PurchaseOrderDelivery.id == delivery_quantities.c.delivery_id,
        )
        .outerjoin(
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
        .where(
            models.PurchaseOrderDelivery.purchase_order_id == purchase_order_id
        )
    )

    # Apply a search across all fields or one selected field.
    if search_query:
        search_pattern = f"%{search_query}%"

        if search_field == "all_fields":
            statement = statement.where(
                or_(
                    *(
                        column.ilike(search_pattern)
                        for column in search_columns.values()
                    )
                )
            )
        else:
            statement = statement.where(
                search_columns[search_field].ilike(search_pattern)
            )

    # Sort by requested column (for initial sort when page loads).
    sort_columns = {
        "id": models.PurchaseOrderDelivery.id,
        "code": models.PurchaseOrderDelivery.code,
        "type": models.PurchaseOrderDelivery.type,
        "delivery_date": models.PurchaseOrderDelivery.delivery_date,
        "status": models.PurchaseOrderDelivery.status,
        "total_quantity": total_quantity,
        "rejected_quantity": rejected_quantity_col,
        "passed_quantity": passed_quantity,
        "notes": models.PurchaseOrderDelivery.notes,
        "created_by_worker_name": created_by_worker_name,
        "created_at": models.PurchaseOrderDelivery.created_at,
        "updated_at": models.PurchaseOrderDelivery.updated_at,
        "redelivery_code": redelivery.code,
        "voided_by_worker_name": voided_by_worker_name,
        "voided_at": models.PurchaseOrderDelivery.voided_at,
        "void_reason": models.PurchaseOrderDelivery.void_reason,
    }

    sort_by = request.args.get("sort", "updated_at")
    if sort_by not in sort_columns:
        sort_by = "updated_at"

    sort_direction = (request.args.get("direction", "desc") or "desc").lower()
    if sort_direction not in {"asc", "desc"}:
        sort_direction = "desc"

    sort_column = sort_columns[sort_by]
    order_by = (
        sort_column.asc().nulls_last()
        if sort_direction == "asc"
        else sort_column.desc().nulls_last()
    )

    statement = statement.order_by(order_by, models.PurchaseOrderDelivery.id.desc())

    # Fetch ALL deliveries (no pagination) - Tabulator handles client-side pagination.
    deliveries_raw = db.session.execute(statement).all()

    # Format deliveries into a list of dicts for Tabulator.
    deliveries = []
    for row in deliveries_raw:
        delivery = dict(row._mapping)
        deliveries.append(format_delivery_datetime(delivery))

    return render_template(
        "purchase-order-delivery.html",
        purchase_order=purchase_order,
        deliveries=deliveries,
        search_query=search_query,
        search_field=search_field,
    )