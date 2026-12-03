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
from sqlalchemy import String, cast, func, or_
from sqlalchemy.exc import IntegrityError

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db


#=========================== BLUEPRINT AND CONSTANTS ===========================
purchase_orders_bp = Blueprint("purchase_orders", __name__)

#=========================== PURCHASE ORDER LIST, SEARCH, SORT, PAGINATE ===========================
@purchase_orders_bp.get("/purchase_orders")
@login_required
def list_purchase_orders():

    # Read and normalize search options from the query string.
    search_query = (request.args.get("q", "", type=str) or "").strip()[:100]
    search_field = (
        request.args.get("search_field", "all_fields", type=str)
        or "all_fields"
    ).strip()

    customer_name = models.Customer.name
    created_by_worker_name = func.concat(
        models.Worker.first_name, " ", models.Worker.last_name
    )

    # Map searchable field names to their database columns.
    search_columns = {
        "po_number": models.PurchaseOrder.po_number,
        "order_date": cast(models.PurchaseOrder.order_date, String),
        "due_date": cast(models.PurchaseOrder.due_date, String),
        "customer_name": customer_name,
        "status": models.PurchaseOrder.status,
        "notes": models.PurchaseOrder.notes,
        "created_by_worker_name": created_by_worker_name,
        "created_at": cast(models.PurchaseOrder.created_at, String),
        "updated_at": cast(models.PurchaseOrder.updated_at, String),
    }

    # Fall back to searching all fields if the requested field is invalid.
    if search_field != "all_fields" and search_field not in search_columns:
        search_field = "all_fields"

    # Build the base purchase order query.
    statement = (
        db.select(models.PurchaseOrder)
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
        "id": models.PurchaseOrder.id,
        "po_number": models.PurchaseOrder.po_number,
        "order_date": models.PurchaseOrder.order_date,
        "due_date": models.PurchaseOrder.due_date,
        "customer_name": customer_name,
        "status": models.PurchaseOrder.status,
        "notes": models.PurchaseOrder.notes,
        "created_by_worker_name": created_by_worker_name,
        "created_at": models.PurchaseOrder.created_at,
        "updated_at": models.PurchaseOrder.updated_at,
    }

    # Validate the requested sort field and direction.
    sort_by = request.args.get("sort", "id")
    if sort_by not in sort_columns:
        sort_by = "id"

    sort_direction = (request.args.get("direction", "asc") or "asc").lower()
    if sort_direction not in {"asc", "desc"}:
        sort_direction = "asc"

    # Build and apply the sort expression.
    sort_column = sort_columns[sort_by]
    order_by = (
        sort_column.asc().nulls_last()
        if sort_direction == "asc"
        else sort_column.desc().nulls_last()
    )
    statement = statement.order_by(order_by, models.PurchaseOrder.id.asc())

    # Retrieve a paginated purchase order result set.
    pagination = db.paginate(
        statement,
        page=request.args.get("page", 1, type=int),
        per_page=10,
        max_per_page=50,
    )

    # Load display names for the current page, including a username fallback when no worker is linked.
    purchase_order_ids = [purchase_order.id for purchase_order in pagination.items]
    customer_name_by_po_id = {}
    creator_name_by_po_id = {}
    if purchase_order_ids:
        display_rows = db.session.execute(
            db.select(
                models.PurchaseOrder.id.label("purchase_order_id"),
                models.Customer.name.label("customer_name"),
                models.User.username.label("creator_username"),
                models.Worker.first_name,
                models.Worker.last_name,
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
            .where(models.PurchaseOrder.id.in_(purchase_order_ids))
        ).all()

        for row in display_rows:
            customer_name_by_po_id[row.purchase_order_id] = row.customer_name or ""
            worker_name = " ".join(
                part for part in (row.first_name, row.last_name) if part
            )
            creator_name_by_po_id[row.purchase_order_id] = (
                worker_name or row.creator_username or ""
            )

    # Send purchase order records and page controls to the template.
    return render_template(
        "purchase-orders.html",
        purchase_orders=pagination.items,
        pagination=pagination,
        search_query=search_query,
        search_field=search_field,
        sort_by=sort_by,
        sort_direction=sort_direction,
        customer_name_by_po_id=customer_name_by_po_id,
        creator_name_by_po_id=creator_name_by_po_id,
    )

#=========================== PURCHASE ORDER READ AND VALIDATE FORM ===========================
def read_purchase_order_form(purchase_order_id):
    # Read the editable PO suffix and form values; derive customer code from the database.
    po_number_suffix = (request.form.get("po_number") or "").strip().upper()
    order_date_value = (request.form.get("order_date") or "").strip()
    due_date_value = (request.form.get("due_date") or "").strip()
    notes = (request.form.get("notes") or request.form.get("description") or "").strip() or None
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

    # Include the customer code and draft ID in the final unique PO number.
    po_number_value = f"{customer.code}-{po_number_suffix}-{purchase_order_id}"
    if len(po_number_value) > 50:
        return None, "The generated purchase order number exceeds 50 characters."

    # The global unique constraint applies to the generated number, excluding this PO.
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


#=========================== PURCHASE ORDER DRAFT FORM ===========================
@purchase_orders_bp.get("/purchase_orders/<int:purchase_order_id>/form")
@login_required
def purchase_order_create_form(purchase_order_id):
    # Load the draft selected by the New PO flow.
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    # Supply customers for the form and their codes for front-end PO number generation.
    customers = db.session.execute(
        db.select(models.Customer).where(models.Customer.status=="Active").order_by(models.Customer.name.asc())
    ).scalars().all()

    # Supply garment types for the form.
    garment_types = db.session.execute(
        db.select(models.GarmentType).where(models.GarmentType.status=="Active").order_by(models.GarmentType.name.asc())
    ).scalars().all()

    # Load the worker linked to the user who created this purchase order.
    created_by_worker = db.session.execute(
        db.select(models.Worker)
        .join(
            models.User,
            models.User.worker_id == models.Worker.id,
        )
        .where(models.User.id == purchase_order.created_by_user_id)
    ).scalar_one_or_none()

    created_by_worker_name = (
        f"{created_by_worker.first_name} {created_by_worker.last_name}"
        if created_by_worker
        else None
    )

    return render_template(
        "purchase-order-form.html",
        purchase_order=purchase_order,
        customers=customers,
        garment_types=garment_types,
        created_by_worker_name=created_by_worker_name,
    )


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
                "purchase_orders.purchase_order_create_form",
                purchase_order_id=purchase_order.id,
            )
        )
    except IntegrityError:
        # Roll back both operations when database constraints fail.
        db.session.rollback()
        if wants_json:
            return jsonify(
                error="Could not save the purchase order. Check that the purchase number is unique."
            ), 409
        flash(
            "Could not save the purchase order. Check that the purchase number is unique.",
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
        return redirect(url_for("purchase_orders.purchase_order_create_form", purchase_order_id=purchase_order_id))

    # Compare editable fields before touching updated_at or writing an audit row.
    changed_values = {
        field: value
        for field, value in values.items()
        if getattr(purchase_order, field) != value
    }

    # Stop without changing anything when no editable field is different.
    if not changed_values:
        flash("No changes were made.", "info")
        return redirect(url_for("purchase_orders.purchase_order_create_form", purchase_order_id=purchase_order_id))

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
            "Could not update the purchase order. Check that the purchase order name is unique.",
            "danger",
        )

    return redirect(url_for("purchase_orders.purchase_order_create_form", purchase_order_id=purchase_order_id))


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
    if status not in {"drafted", "received"}:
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
