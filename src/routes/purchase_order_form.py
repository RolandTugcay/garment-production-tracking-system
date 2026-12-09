#=========================== IMPORTS AND DEPENDENCIES ===========================
from datetime import date
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
from uuid import uuid4

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    current_app,
    send_file,
    url_for,
)
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename
from sqlalchemy import String, cast, func, or_
from sqlalchemy.exc import IntegrityError

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db


#=========================== BLUEPRINT AND CONSTANTS ===========================
purchase_order_form_bp = Blueprint("purchase_order_form", __name__)

# File types accepted for purchase order attachments.
PO_ATTACHMENT_ALLOWED_EXTENSIONS = {".pdf", ".doc", ".docx", ".png", ".jpg", ".jpeg"}

#=========================== HELPER FUNCTIONS ===========================
def parse_dashed_code(value: str | None, delimiter: str = "-") -> tuple[str, str]:
    """Return (before_first_delimiter, between_first_and_last_delimiter)."""
    if not value:
        return "", ""

    parts = value.split(delimiter)
    before_first = parts[0]
    between_first_and_last = delimiter.join(parts[1:-1]) if len(parts) >= 3 else ""
    return before_first, between_first_and_last

#=========================== STATUS PERMISSION HELPERS ===========================
# Status groups controlling what may be changed on a purchase order:
# - full edit (header, attachments, line items, cancel): Drafted, Received, Planned, Sampling
# - partial edit (attachments, notes, cancel only):      In-production
# - locked (read-only, no save or cancel):               Canceled, Partially Completed, Completed
PO_FULL_EDIT_STATUSES = ("drafted", "received", "planned", "sampling",)
PO_PARTIAL_EDIT_STATUSES = ("in-production",)
PO_LOCKED_STATUSES = ("canceled", "partially completed", "completed")


def get_purchase_order_status_group(purchase_order):
    """Return 'full', 'partial', or 'locked' for the purchase order's status."""
    status = (purchase_order.status or "").strip().casefold()
    if status in PO_FULL_EDIT_STATUSES:
        return "full"
    if status in PO_PARTIAL_EDIT_STATUSES:
        return "partial"
    return "locked"


#=========================== PURCHASE ORDER DRAFT FORM ===========================
@purchase_order_form_bp.get("/purchase_orders/<int:purchase_order_id>/form")
@login_required
def initialize_form(purchase_order_id):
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

    # get the row for the user/worker who created the PO.
    row = db.session.execute(
        db.select(models.User, models.Worker)
        .outerjoin(
            models.Worker,
            models.User.worker_id == models.Worker.id,
        )
        .where(models.User.id == purchase_order.created_by_user_id)
    ).one_or_none()

    user, worker = row if row else (None, None)

    if worker is None:
        created_display_name = user.username
    else:
        created_display_name=f'{worker.code}: {worker.first_name} {worker.last_name}'

    # separate the customer code and PO number from the PO number.
    customer_code, po_number = parse_dashed_code(purchase_order.po_number)

    # get purchase order items
    statement = db.select(models.PurchaseOrderItem)

    if purchase_order_id is not None:
        statement = statement.where(
            models.PurchaseOrderItem.purchase_order_id == purchase_order_id
            ).order_by(
                models.PurchaseOrderItem.id.asc(),
                )
        
    # Retrieve a paginated garment jobs result set.
    pagination = db.paginate(
        statement,
        page=request.args.get("page", 1, type=int),
        per_page=20,
        max_per_page=20,
    )

    # Supply files already attached to this purchase order for display and removal.
    attachments = db.session.execute(
        db.select(models.Attachment)
        .where(
            models.Attachment.entity_name == "purchase_order",
            models.Attachment.entity_record_id == purchase_order_id,
        )
        .order_by(models.Attachment.id.asc())
    ).scalars().all()

    return render_template(
        "purchase-order-form.html",
        purchase_order=purchase_order,
        customers=customers,
        garment_types=garment_types,
        customer_code=customer_code,
        po_number=po_number,
        created_display_name=created_display_name,
        pagination=pagination,
        purchase_order_items=pagination.items,
        attachments=attachments,
    )


#=========================== PURCHASE ORDER FORM SAVE ===========================
@purchase_order_form_bp.post("/purchase_orders/<int:purchase_order_id>/form")
@login_required
def save_purchase_order_form(purchase_order_id):
    """Save PO header values, new line items, and uploaded attachments."""
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    # Locked statuses cannot be edited at all; partial statuses may still save
    # notes and attachments through this form.
    status_group = get_purchase_order_status_group(purchase_order)
    if status_group == "locked":
        flash("A purchase order cannot be edited with this status.", "danger")
        return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

    # Reuse the header validation and generated PO number logic used by the PO list routes.
    from src.routes.purchase_orders import read_purchase_order_form

    if status_group == "partial":
        # Header fields are disabled (and thus not submitted) for partial
        # statuses; only the notes travel with this save.
        values = {
            "notes": (request.form.get("notes") or "").strip() or None
        }
    else:
        values, error = read_purchase_order_form(purchase_order_id)
        if error:
            flash(error, "danger")
            return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

    # Read only rows the browser marked as saved locally and that do not have a database ID.
    try:
        submitted_items = json.loads(request.form.get("new_purchase_order_items", "[]"))
    except (TypeError, json.JSONDecodeError):
        flash("The purchase order items could not be read. Please try again.", "danger")
        return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

    if not isinstance(submitted_items, list):
        flash("The purchase order items could not be read. Please try again.", "danger")
        return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

    # Line items cannot be added once the PO moves past full-edit statuses.
    if submitted_items and status_group != "full":
        flash("Purchase order items cannot be added with this status.", "danger")
        return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

    new_items = []
    for index, item_data in enumerate(submitted_items, start=1):
        if not isinstance(item_data, dict):
            flash(f"Line item {index} is invalid.", "danger")
            return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

        code = str(item_data.get("code") or "").strip()
        style_name = str(item_data.get("style_name") or "").strip()
        raw_type_id = str(item_data.get("garment_type_id") or "").strip()
        raw_quantity = str(item_data.get("quantity") or "").strip()
        brand = str(item_data.get("brand") or "").strip()
        size = str(item_data.get("size") or "").strip()
        color = str(item_data.get("color") or "").strip()
        raw_unit_price = str(item_data.get("unit_price") or "").strip()

        if not code or not brand or not style_name or not raw_type_id or not raw_quantity or not size or not color:
            flash(f"Line item {index} needs a code, brand, garment type, style name, size, color, and quantity.", "danger")
            return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))
        if len(code) > 50 or len(brand) > 50 or len(style_name) > 100 or len(size) > 20 or len(color) > 50:
            flash(f"Line item {index} contains a value that is too long.", "danger")
            return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

        try:
            garment_type_id = int(raw_type_id)
            quantity = int(raw_quantity)
        except ValueError:
            flash(f"Line item {index} has an invalid garment type or quantity.", "danger")
            return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))
        if quantity < 0 or db.session.get(models.GarmentType, garment_type_id) is None:
            flash(f"Line item {index} has an invalid garment type or quantity.", "danger")
            return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

        unit_price = None
        if raw_unit_price:
            try:
                unit_price = Decimal(raw_unit_price)
                if not unit_price.is_finite() or unit_price < 0 or unit_price.as_tuple().exponent < -2:
                    raise InvalidOperation
            except InvalidOperation:
                flash(f"Line item {index} has an invalid unit price. Use up to two decimal places.", "danger")
                return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

        new_items.append(models.PurchaseOrderItem(
            purchase_order_id=purchase_order.id,
            garment_type_id=garment_type_id,
            code=code,
            brand=brand,
            style_name=style_name,
            size=size,
            color=color,
            quantity=quantity,
            unit_price=unit_price,
        ))

    # Write files beneath the project storage directory and retain their relative paths in the database.
    storage_root = Path(__file__).resolve().parents[2] / "storage" / "attachments"
    saved_paths = []
    attachments = []
    uploads = []
    for uploaded_file in request.files.getlist("po_attachment_select"):
        if not uploaded_file or not uploaded_file.filename:
            continue
        clean_name = secure_filename(uploaded_file.filename)
        if not clean_name:
            flash("An attachment has an invalid filename.", "danger")
            return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))
        extension = Path(clean_name).suffix.lower()
        if extension not in PO_ATTACHMENT_ALLOWED_EXTENSIONS:
            flash(
                f"Attachment {clean_name} is not an allowed file type. "
                "Allowed types: PDF, DOC, DOCX, PNG, JPG, JPEG.",
                "danger",
            )
            return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))
        uploads.append((uploaded_file, clean_name))

    try:
        for uploaded_file, clean_name in uploads:
            storage_root.mkdir(parents=True, exist_ok=True)
            disk_name = f"{uuid4().hex}_{clean_name}"
            disk_path = storage_root / disk_name
            uploaded_file.save(disk_path)
            saved_paths.append(disk_path)
            attachments.append(models.Attachment(
                uploaded_by_user_id=current_user.id,
                entity_name="purchase_order",
                entity_record_id=purchase_order.id,
                file_name=clean_name[:255],
                storage_path=f"storage/attachments/{disk_name}",
                content_type=uploaded_file.mimetype or None,
                file_size_bytes=disk_path.stat().st_size,
            ))
    except OSError:
        for saved_path in saved_paths:
            saved_path.unlink(missing_ok=True)
        current_app.logger.exception("Failed to store purchase order attachment")
        flash("Could not store the selected attachment.", "danger")
        return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

    # Move a draft PO to Received when this save creates its first line items.
    if new_items and (purchase_order.status or "").strip().casefold() == "drafted":
        values["status"] = "Received"

    # Apply header changes and add item/attachment records as a single database transaction.
    changed_values = {
        field: value for field, value in values.items()
        if getattr(purchase_order, field) != value
    }
    old_values = snapshot_record(purchase_order) if changed_values else None
    for field, value in changed_values.items():
        setattr(purchase_order, field, value)
    if changed_values:
        purchase_order.updated_at = db.func.current_timestamp()

    try:
        db.session.add_all(new_items + attachments)
        db.session.flush()

        if changed_values:
            db.session.refresh(purchase_order)
            write_audit_log(
                db=db,
                record=purchase_order,
                action="UPDATE",
                old_values=old_values,
                new_values=snapshot_record(purchase_order),
                change_summary=f"Purchase order {purchase_order.po_number} updated",
            )
        for item in new_items:
            db.session.refresh(item)
            write_audit_log(
                db=db,
                record=item,
                action="CREATE",
                old_values=None,
                new_values=snapshot_record(item),
                change_summary=f"Purchase order item {item.code} added",
            )

        db.session.commit()
        flash("Purchase order saved successfully.", "success")
    except IntegrityError as error:
        db.session.rollback()
        for saved_path in saved_paths:
            saved_path.unlink(missing_ok=True)
        constraint_name = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        current_app.logger.exception(
            "Integrity error saving purchase order form (constraint=%s)",
            constraint_name,
        )
        flash("Could not save the purchase order because a database constraint was violated.", "danger")
    except Exception:
        db.session.rollback()
        for saved_path in saved_paths:
            saved_path.unlink(missing_ok=True)
        current_app.logger.exception("Failed to save purchase order form")
        flash("Could not save the purchase order.", "danger")

    return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))


#=========================== PURCHASE ORDER CANCEL ===========================
@purchase_order_form_bp.post("/purchase_orders/<int:purchase_order_id>/cancel")
@login_required
def cancel_purchase_order(purchase_order_id):
    """Mark a draft or received purchase order as canceled and audit the change."""
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    status = (purchase_order.status or "").strip().casefold()
    if status == "canceled":
        flash("This purchase order is already canceled.", "info")
        return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))
    if get_purchase_order_status_group(purchase_order) == "locked":
        flash("A purchase order with this status cannot be canceled.", "info")
        return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))

    old_values = snapshot_record(purchase_order)
    purchase_order.status = "Canceled"
    purchase_order.updated_at = db.func.current_timestamp()

    try:
        db.session.flush()
        db.session.refresh(purchase_order)
        write_audit_log(
            db=db,
            record=purchase_order,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(purchase_order),
            change_summary=f"Purchase order {purchase_order.po_number or purchase_order.id} canceled",
        )
        db.session.commit()
        flash("Purchase order canceled.", "success")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to cancel purchase order %s", purchase_order_id)
        flash("Could not cancel the purchase order.", "danger")

    return redirect(url_for("purchase_order_form.initialize_form", purchase_order_id=purchase_order_id))


#=========================== PURCHASE ORDER ITEM UPDATE ===========================
@purchase_order_form_bp.post(
    "/purchase_orders/<int:purchase_order_id>/items/<int:item_id>/edit"
)
@login_required
def update_purchase_order_item(purchase_order_id, item_id):
    """Validate and update an existing item belonging to the selected PO."""
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)
    if get_purchase_order_status_group(purchase_order) != "full":
        return jsonify(error="Items cannot be edited with this status."), 409

    item = db.session.execute(
        db.select(models.PurchaseOrderItem).where(
            models.PurchaseOrderItem.id == item_id,
            models.PurchaseOrderItem.purchase_order_id == purchase_order_id,
        )
    ).scalar_one_or_none()
    if item is None:
        abort(404)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Invalid purchase order item data."), 400

    code = str(data.get("code") or "").strip()
    style_name = str(data.get("style_name") or "").strip()
    raw_type_id = str(data.get("garment_type_id") or "").strip()
    raw_quantity = str(data.get("quantity") or "").strip()
    brand = str(data.get("brand") or "").strip()
    size = str(data.get("size") or "").strip()
    color = str(data.get("color") or "").strip()
    raw_unit_price = str(data.get("unit_price") or "").strip()

    if not code or not brand or not style_name or not raw_type_id or not raw_quantity or not size or not color:
        return jsonify(error="Code, brand, garment type, style name, size, color, and quantity are required."), 400
    if len(code) > 50 or len(brand) > 50 or len(style_name) > 100 or len(size) > 20 or len(color) > 50:
        return jsonify(error="One or more purchase order item values are too long."), 400

    try:
        garment_type_id = int(raw_type_id)
        quantity = int(raw_quantity)
    except ValueError:
        return jsonify(error="Enter a valid garment type and whole-number quantity."), 400
    if quantity < 0 or db.session.get(models.GarmentType, garment_type_id) is None:
        return jsonify(error="Select a valid garment type and nonnegative quantity."), 400

    unit_price = None
    if raw_unit_price:
        try:
            unit_price = Decimal(raw_unit_price)
            if not unit_price.is_finite() or unit_price < 0 or unit_price.as_tuple().exponent < -2:
                raise InvalidOperation
        except InvalidOperation:
            return jsonify(error="Enter a nonnegative unit price with at most two decimals."), 400

    values = {
        "code": code,
        "garment_type_id": garment_type_id,
        "brand": brand,
        "style_name": style_name,
        "size": size,
        "color": color,
        "quantity": quantity,
        "unit_price": unit_price,
    }
    changed_values = {
        field: value for field, value in values.items()
        if getattr(item, field) != value
    }
    if not changed_values:
        return jsonify(success=True, item_id=item.id, changed=False)

    old_values = snapshot_record(item)
    for field, value in changed_values.items():
        setattr(item, field, value)
    item.updated_at = db.func.current_timestamp()

    try:
        db.session.flush()
        db.session.refresh(item)
        write_audit_log(
            db=db,
            record=item,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(item),
            change_summary=f"Purchase order item {item.code} updated",
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception("Integrity error updating purchase order item %s", item_id)
        return jsonify(error="Could not update the purchase order item because a database constraint was violated."), 409
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to update purchase order item %s", item_id)
        return jsonify(error="Could not update the purchase order item."), 500

    return jsonify(success=True, item_id=item_id, changed=True)


#=========================== PURCHASE ORDER ITEM DELETE ===========================
@purchase_order_form_bp.post(
    "/purchase_orders/<int:purchase_order_id>/items/<int:item_id>/delete"
)
@login_required
def delete_purchase_order_item(purchase_order_id, item_id):
    """Delete one persisted line item belonging to the selected purchase order."""
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)
    if get_purchase_order_status_group(purchase_order) != "full":
        return jsonify(error="Items cannot be deleted with this status."), 409

    item = db.session.execute(
        db.select(models.PurchaseOrderItem).where(
            models.PurchaseOrderItem.id == item_id,
            models.PurchaseOrderItem.purchase_order_id == purchase_order_id,
        )
    ).scalar_one_or_none()
    if item is None:
        abort(404)

    old_values = snapshot_record(item)
    item_code = item.code
    try:
        write_audit_log(
            db=db,
            record=item,
            action="DELETE",
            old_values=old_values,
            new_values=None,
            change_summary=f"Purchase order item {item_code} deleted",
        )
        db.session.delete(item)
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to delete purchase order item %s", item_id)
        return jsonify(error="Could not delete the purchase order item."), 500

    return jsonify(success=True, item_id=item_id)


#=========================== PURCHASE ORDER ATTACHMENT DOWNLOAD ===========================
@purchase_order_form_bp.get(
    "/purchase_orders/<int:purchase_order_id>/attachments/<int:attachment_id>/download"
)
@login_required
def download_purchase_order_attachment(purchase_order_id, attachment_id):
    """Download an attachment belonging to the selected purchase order."""
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    attachment = db.session.execute(
        db.select(models.Attachment).where(
            models.Attachment.id == attachment_id,
            models.Attachment.entity_name == "purchase_order",
            models.Attachment.entity_record_id == purchase_order_id,
        )
    ).scalar_one_or_none()
    if attachment is None:
        abort(404)

    # Restrict downloads to the application's purchase order attachment directory.
    project_root = Path(__file__).resolve().parents[2]
    storage_root = (project_root / "storage" / "attachments").resolve()
    stored_path = (project_root / attachment.storage_path).resolve()
    if not stored_path.is_relative_to(storage_root) or not stored_path.is_file():
        abort(404)

    return send_file(
        stored_path,
        as_attachment=True,
        download_name=attachment.file_name,
        mimetype=attachment.content_type or None,
    )


#=========================== PURCHASE ORDER ATTACHMENT DELETE ===========================
@purchase_order_form_bp.post(
    "/purchase_orders/<int:purchase_order_id>/attachments/<int:attachment_id>/delete"
)
@login_required
def delete_purchase_order_attachment(purchase_order_id, attachment_id):
    """Delete an attachment belonging to the selected purchase order."""
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)
    if get_purchase_order_status_group(purchase_order) == "locked":
        return jsonify(error="Attachments cannot be deleted with this status."), 409

    attachment = db.session.execute(
        db.select(models.Attachment).where(
            models.Attachment.id == attachment_id,
            models.Attachment.entity_name == "purchase_order",
            models.Attachment.entity_record_id == purchase_order_id,
        )
    ).scalar_one_or_none()
    if attachment is None:
        abort(404)

    old_values = snapshot_record(attachment)
    storage_root = (Path(__file__).resolve().parents[2] / "storage" / "attachments").resolve()
    stored_path = (Path(__file__).resolve().parents[2] / attachment.storage_path).resolve()
    file_to_remove = stored_path if stored_path.is_relative_to(storage_root) else None

    try:
        write_audit_log(
            db=db,
            record=attachment,
            action="DELETE",
            old_values=old_values,
            new_values=None,
            change_summary=f"Attachment {attachment.file_name} deleted from purchase order {purchase_order_id}",
        )
        db.session.delete(attachment)
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to delete purchase order attachment")
        return jsonify(error="Could not delete the attachment."), 500

    # Remove the stored file only after its database row has been deleted successfully.
    if file_to_remove is not None:
        try:
            file_to_remove.unlink(missing_ok=True)
        except OSError:
            current_app.logger.exception("Could not remove stored attachment file %s", file_to_remove)

    return jsonify(success=True, attachment_id=attachment_id)


