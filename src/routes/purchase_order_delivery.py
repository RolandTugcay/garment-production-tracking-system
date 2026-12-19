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
from sqlalchemy import String, cast, func, or_, select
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


#=========================== PURCHASE ORDER DELIVERY LIST, SEARCH, SORT, PAGINATE ===========================
@purchase_order_delivery_bp.get("/purchase_order/<int:purchase_order_id>/deliveries")
@login_required
def list_delivery(purchase_order_id):
    # Confirm the parent purchase order exists before listing its deliveries.
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    # Read and normalize search options from the query string.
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
    rejected_quantity = func.coalesce(delivery_quantities.c.rejected_quantity, 0)
    passed_quantity = func.coalesce(delivery_quantities.c.passed_quantity, 0)

    statement = (
        select(
            models.PurchaseOrderDelivery,
            total_quantity.label("total_quantity"),
            rejected_quantity.label("rejected_quantity"),
            passed_quantity.label("passed_quantity"),
        )
        .outerjoin(
            redelivery,
            models.PurchaseOrderDelivery.redelivery_id == redelivery.id,
        )
        .outerjoin(
            delivery_quantities,
            models.PurchaseOrderDelivery.id == delivery_quantities.c.delivery_id,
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

    # Map sort names to database columns.
    sort_columns = {
        "id": models.PurchaseOrderDelivery.id,
        "code": models.PurchaseOrderDelivery.code,
        "type": models.PurchaseOrderDelivery.type,
        "delivery_date": models.PurchaseOrderDelivery.delivery_date,
        "status": models.PurchaseOrderDelivery.status,
        "total_quantity": total_quantity,
        "rejected_quantity": rejected_quantity,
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

    # Validate the requested sort field and direction.
    sort_by = request.args.get("sort", "updated_at")
    if sort_by not in sort_columns:
        sort_by = "updated_at"

    sort_direction = (request.args.get("direction", "desc") or "desc").lower()
    if sort_direction not in {"asc", "desc"}:
        sort_direction = "desc"

    # Build and apply the sort expression.
    sort_column = sort_columns[sort_by]
    order_by = (
        sort_column.asc().nulls_last()
        if sort_direction == "asc"
        else sort_column.desc().nulls_last()
    )

    statement = statement.order_by(order_by, models.PurchaseOrderDelivery.id.desc())

    # Retrieve a paginated purchase order delivery result set.
    pagination = db.paginate(
        statement,
        page=request.args.get("page", 1, type=int),
        per_page=10,
        max_per_page=50,
    )

    # Load display names and totals for the current page, including a username fallback when no worker is linked.
    delivery_ids = [delivery.id for delivery in pagination.items]
    creator_name_by_del_id = {}
    voided_name_by_del_id = {}
    total_qty_by_del_id = {}
    rejected_qty_by_del_id = {}
    passed_qty_by_del_id = {}
    redelivery_id_by_del_id = {}
    redelivery_code_by_del_id = {}

    if delivery_ids:
        display_rows = db.session.execute(
            db.select(
                models.PurchaseOrderDelivery.id.label("delivery_id"),
                created_by_user.username.label("creator_username"),
                created_by_worker.first_name.label("creator_first_name"),
                created_by_worker.last_name.label("creator_last_name"),
                voided_by_user.username.label("voided_username"),
                voided_by_worker.first_name.label("voided_first_name"),
                voided_by_worker.last_name.label("voided_last_name"),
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
            .where(models.PurchaseOrderDelivery.id.in_(delivery_ids))
        ).all()

        for row in display_rows:
            creator_worker_name = " ".join(
                part for part in (row.creator_first_name, row.creator_last_name) if part
            )
            creator_name_by_del_id[row.delivery_id] = (
                creator_worker_name or row.creator_username or ""
            )

            voided_worker_name = " ".join(
                part for part in (row.voided_first_name, row.voided_last_name) if part
            )
            voided_name_by_del_id[row.delivery_id] = (
                voided_worker_name or row.voided_username or ""
            )

        total_quantity_rows = db.session.execute(
            db.select(
                delivery_quantities.c.delivery_id,
                delivery_quantities.c.total_quantity,
                delivery_quantities.c.rejected_quantity,
                delivery_quantities.c.passed_quantity,
            ).where(
                delivery_quantities.c.delivery_id.in_(delivery_ids)
            )
        ).all()

        for row in total_quantity_rows:
            total_qty_by_del_id[row.delivery_id] = int(row.total_quantity or 0)
            rejected_qty_by_del_id[row.delivery_id] = int(row.rejected_quantity or 0)
            passed_qty_by_del_id[row.delivery_id] = int(row.passed_quantity or 0)

        # Redelivery ids and codes for each delivery on the current page.
        # The redelivery itself is another delivery row, referenced by redelivery_id.
        redelivered = [
            delivery for delivery in pagination.items if delivery.redelivery_id
        ]

        if redelivered:
            redelivery_rows = db.session.execute(
                db.select(
                    models.PurchaseOrderDelivery.id,
                    models.PurchaseOrderDelivery.code,
                ).where(
                    models.PurchaseOrderDelivery.id.in_(
                        [delivery.redelivery_id for delivery in redelivered]
                    )
                )
            ).all()

            redelivery_code_by_redelivery_id = {
                row.id: row.code for row in redelivery_rows
            }

            for delivery in redelivered:
                redelivery_id_by_del_id[delivery.id] = delivery.redelivery_id
                redelivery_code_by_del_id[delivery.id] = (
                    redelivery_code_by_redelivery_id.get(delivery.redelivery_id, "")
                )

    # Send purchase order delivery records and page controls to the template.
    return render_template(
        "purchase-order-delivery.html",
        purchase_order=purchase_order,
        deliveries=pagination.items,
        pagination=pagination,
        search_query=search_query,
        search_field=search_field,
        sort_by=sort_by,
        sort_direction=sort_direction,
        creator_name_by_del_id=creator_name_by_del_id,
        voided_name_by_del_id=voided_name_by_del_id,
        total_qty_by_del_id=total_qty_by_del_id,
        rejected_qty_by_del_id=rejected_qty_by_del_id,
        passed_qty_by_del_id=passed_qty_by_del_id,
        redelivery_id_by_del_id=redelivery_id_by_del_id,
        redelivery_code_by_del_id=redelivery_code_by_del_id,
    )