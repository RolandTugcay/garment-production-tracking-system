from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
    jsonify,
    current_app
)

from flask_login import current_user, login_required
from pathlib import Path
from uuid import uuid4
from werkzeug.utils import secure_filename
from sqlalchemy import String, Integer, Numeric, cast, case, or_, and_, tuple_, select, func
from sqlalchemy.exc import IntegrityError

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db

production_batch_bp = Blueprint("production_batch", __name__)

@production_batch_bp.get("/garment-type-images/<path:filename>")
@login_required
def serve_garment_type_image(path):
    """Serve garment type images to signed-in users."""
    image_root = (
        Path(__file__).resolve().parents[2]
    )

    return send_from_directory(
        image_root,
        path,
        as_attachment=False,
        conditional=True,
    )

#=========================== PRODUCTION BATCH: LIST, SEARCH, FILTER, SORT, PAGINATE ===========================
@production_batch_bp.get("/production_batch")
@login_required
def list_production_batch():
    # Read and limit the search and filter inputs from the request.
    search_query = (request.args.get("q", "", type=str) or "").strip()[:100]
    
    search_field = (
        request.args.get("search_field", "all_fields", type=str)
        or "all_fields"
    ).strip()

    created_by = func.concat(
        models.Worker.first_name, " ", models.Worker.last_name
    )

    garment_type_code = models.GarmentType.code

    purchase_order = models.PurchaseOrder.po_number

    search_columns = {
        "code": models.ProductionBatch.code,
        "purchase_order": purchase_order,
        "brand": models.ProductionBatch.brand,
        "item_code": models.ProductionBatch.item_code,
        "garment_type_code": garment_type_code,
        "style_name": models.ProductionBatch.style_name,
        "status": models.ProductionBatch.status,
        "created_by": created_by,
        "created_at": cast(models.ProductionBatch.created_at, String),
        "updated_at": cast(models.ProductionBatch.updated_at, String),
    }

    # Fall back to an all-fields search when the requested field is invalid.
    if search_field != "all_fields" and search_field not in search_columns:
        search_field = "all_fields"

    #========== Batch cards ==========
    # Production batch quantity = sum of items quantity for each purchase order
    total_qty_expr = func.sum(models.PurchaseOrderItem.quantity)

    po_item_totals = (
        db.select(
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.style_name,
            total_qty_expr.label("batch_total_qty"),
        )
        .group_by(
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.style_name,
        )
        .having(total_qty_expr > 0)
        .cte("po_item_totals")
    )

    batch_qc_qty = (
        db.select(
            models.ProductionBatchQC.production_batch_id,
            func.sum(models.ProductionBatchQC.quantity).label("batch_qc_qty"),
        )
        .where(
            models.ProductionBatchQC.type == "Initial",
            models.ProductionBatchQC.stage == "Internal",
            models.ProductionBatchQC.voided_at.is_(None),
        )
        .group_by(models.ProductionBatchQC.production_batch_id)
        .cte("batch_qc_qty")
    )

    total_qty_safe = func.coalesce(po_item_totals.c.batch_total_qty, 0)
    qc_qty_safe = func.coalesce(batch_qc_qty.c.batch_qc_qty, 0)

    batch_progress_pct = case(
        (
            (total_qty_safe == 0) | (qc_qty_safe == 0),
            0,
        ),
        else_=cast(
            func.round(
                (cast(batch_qc_qty.c.batch_qc_qty, Numeric) / po_item_totals.c.batch_total_qty)
                * 100
            ),
            Integer,
        ),
    ).label("batch_progress_pct")

    statement = (
        db.select(
            models.ProductionBatch,
            models.Worker,
            models.PurchaseOrder,
            models.GarmentType.image,
            models.GarmentType.code.label("garment_type_code"),
            models.Customer.name,
            po_item_totals.c.batch_total_qty,
            batch_qc_qty.c.batch_qc_qty,
            batch_progress_pct,
        )
        .join(
            models.User,
            models.ProductionBatch.created_by_user_id == models.User.id,
        )
        .outerjoin(
            models.Worker,
            models.User.worker_id == models.Worker.id,
        )
        .join(
            models.PurchaseOrder,
            models.ProductionBatch.purchase_order_id == models.PurchaseOrder.id,
        )
        .outerjoin(
            po_item_totals,
            and_(
                po_item_totals.c.purchase_order_id == models.ProductionBatch.purchase_order_id,
                po_item_totals.c.code == models.ProductionBatch.item_code,
            ),
        )
        .join(
            models.GarmentType,
            models.ProductionBatch.garment_type_id == models.GarmentType.id,
        )
        .outerjoin(
            models.Customer,
            models.PurchaseOrder.customer_id == models.Customer.id,
        )
        .outerjoin(
            batch_qc_qty,
            models.ProductionBatch.id == batch_qc_qty.c.production_batch_id,
        )
        .where(
            ~models.PurchaseOrder.status.in_(("Canceled", "Completed")),
        )
    )

    # Apply text search across the selected field or all searchable fields.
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

    # Map allowed sort options to model columns.
    sort_columns = {
        "id": models.ProductionBatch.id,
        "code": models.ProductionBatch.code,
        "purchase_order": purchase_order,
        "brand": models.ProductionBatch.brand,
        "item_code": models.ProductionBatch.item_code,
        "garment_type_code": garment_type_code,
        "style_name": models.ProductionBatch.style_name,
        "status": models.ProductionBatch.status,
        "created_by": created_by,
        "created_at": cast(models.ProductionBatch.created_at, String),
        "updated_at": cast(models.ProductionBatch.updated_at, String),
    }

    sort_by = request.args.get("sort", "id")
    if sort_by not in sort_columns:
        sort_by = "id"

    sort_direction = (request.args.get("direction", "asc") or "asc").lower()
    if sort_direction not in {"asc", "desc"}:
        sort_direction = "asc"

    # Build the final sort expression and paginate the result.
    sort_column = sort_columns[sort_by]
    order_by = (
        sort_column.asc().nulls_last()
        if sort_direction == "asc"
        else sort_column.desc().nulls_last()
    )

    statement = statement.order_by(order_by, models.ProductionBatch.id.desc())

    pagination = db.paginate(
        statement,
        page=request.args.get("page", 1, type=int),
        per_page=6,
        max_per_page=50,
    )

    # db.paginate() returns only the first element of each row (the batch
    # entity), so re-execute the current page to get the full row tuples.
    page_rows = db.session.execute(
        statement
        .limit(pagination.per_page)
        .offset((pagination.page - 1) * pagination.per_page)
    ).all()

    # Flatten each (batch, worker, purchase_order, image, ...) row
    # into a dict for straightforward card rendering in the template.
    batch_cards = [
        {
            "batch": batch,
            "worker": worker,
            "purchase_order": purchase_order,
            "garment_type_image": image,
            "garment_type_code": garment_type_code,
            "customer_name": customer_name,
            "batch_total_qty": batch_total_qty, 
            "batch_qc_qty": batch_qc_qty,
            "batch_progress_pct": batch_progress_pct

        }
        for 
            batch, 
            worker, 
            purchase_order, 
            image, 
            garment_type_code, 
            customer_name, 
            batch_total_qty, 
            batch_qc_qty, 
            batch_progress_pct 
        in page_rows
    ]

    #========== Load batch list to be created =========
    # sequential row number
    # NOTE: the batch code itself is generated by a database trigger on
    # production_batch at insert time, so it is neither shown per candidate
    # row here nor assigned by the create route.
    row_num = func.row_number().over()

    existing_batch = db.select(
        models.ProductionBatch.purchase_order_id,
        models.ProductionBatch.item_code,
    )

    create_batch_smt = (
        db.select(
            row_num.label("row_num"),
            models.PurchaseOrder.id.label("purchase_order_id"),
            models.PurchaseOrder.po_number,
            models.Customer.code.label("customer_code"),
            models.GarmentType.id.label("garment_type_id"),
            models.GarmentType.code.label("garment_type_code"),
            models.PurchaseOrderItem.code.label("item_code"),
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.style_name,
            func.sum(models.PurchaseOrderItem.quantity).label("batch_quantity"),

        )
        .select_from(models.PurchaseOrderItem)
        .join(
            models.GarmentType,
            models.PurchaseOrderItem.garment_type_id == models.GarmentType.id,
        )
        .join(
            models.PurchaseOrder,
            models.PurchaseOrderItem.purchase_order_id == models.PurchaseOrder.id,
        )
        .join(
            models.Customer,
            models.PurchaseOrder.customer_id == models.Customer.id,
        ).where(
            tuple_(
                models.PurchaseOrder.id,
                models.PurchaseOrderItem.code,
            ).not_in(existing_batch)
        )
        .group_by(
            models.PurchaseOrder.id,
            models.PurchaseOrder.po_number,
            models.Customer.code,
            models.GarmentType.id,
            models.GarmentType.code,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.style_name,
        )
    )

    create_batch_items = db.session.execute(create_batch_smt).all()


    return render_template(
        "production-batch.html",
        batches=batch_cards,
        pagination=pagination,
        search_query=search_query,
        search_field=search_field,
        create_batch_items=create_batch_items,
        sort_by=sort_by,
        sort_direction=sort_direction,
    )

#=========================== PRODUCTION BATCH: BULK CREATE ===========================
@production_batch_bp.post("/production_batch/bulk_create")
@login_required
def production_batch_create_form():
    batch_data = request.get_json(silent=True)

    # Fetch clients expect JSON responses; plain form posts get flash + redirect.
    wants_json = request.accept_mimetypes.best == "application/json" or request.is_json

    if not batch_data:
        flash("No production batch can be created.", "info")
        if wants_json:
            return jsonify(error="No production batches were selected."), 400
        return redirect(url_for("production_batch.list_production_batch"))

    # The browser sends the ids as JSON strings (hidden input values).
    # psycopg 3 sends str parameters as text and PostgreSQL refuses to
    # store text in an integer column, so convert them to int up front.
    try:
        normalized_rows = [
            {
                **row,
                "purchase_order_id": int(row["purchase_order_id"]),
                "garment_type_id": int(row["garment_type_id"]),
            }
            for row in batch_data
        ]
    except (KeyError, TypeError, ValueError):
        if wants_json:
            return jsonify(error="Invalid production batch data."), 400
        flash("Production batch can't be created. Try again.", "danger")
        return redirect(url_for("production_batch.list_production_batch"))

    try:
        batch_items = [
            models.ProductionBatch(
                purchase_order_id=row['purchase_order_id'],
                garment_type_id=row['garment_type_id'],
                created_by_user_id=current_user.id,
                brand=row['brand'],
                item_code=row['item_code'],
                style_name=row['style_name'],
                status='Planned'
            )
            for row in normalized_rows
        ]

        db.session.add_all(batch_items)
        db.session.flush()

        # The id is assigned at insert (Identity), so build the code after
        # the flush: code = "BAT" + id.
        for batch_item in batch_items:
            batch_item.code = f"BAT-{batch_item.id}"

        for batch_item in batch_items:
            write_audit_log(
                        db=db,
                        record=batch_item,
                        action="CREATE",
                        new_values=snapshot_record(batch_item),
                        change_summary=f"Production batch {batch_item.code} created",
                    )

        # Move every purchase order that just received batches from Received to Planned.
        purchase_order_ids = {row['purchase_order_id'] for row in batch_data}
        for purchase_order_id in purchase_order_ids:
            purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
            if purchase_order is None or (purchase_order.status or "").strip().casefold() != "received":
                continue

            old_values = snapshot_record(purchase_order)
            purchase_order.status = "Planned"
            purchase_order.updated_at = db.func.current_timestamp()

            db.session.flush()
            db.session.refresh(purchase_order)
            write_audit_log(
                db=db,
                record=purchase_order,
                action="UPDATE",
                old_values=old_values,
                new_values=snapshot_record(purchase_order),
                change_summary=f"Purchase order {purchase_order.po_number or purchase_order.id} planned",
            )

        db.session.commit()

        # Flash without redirecting for fetch clients: the redirect's automatic
        # follow-up GET would consume the flash inside the fetch call, so the
        # browser never sees it. Returning JSON lets the JS reload the page,
        # and the fresh GET then renders the queued toast.
        flash("Production batch created successfully.", "success")
        if wants_json:
            return jsonify(
                message="Production batch created successfully.",
                created=len(batch_items),
            ), 201
        return redirect(url_for("production_batch.list_production_batch"))

    except IntegrityError as e:
        db.session.rollback()
        current_app.logger.exception("IntegrityError creating production batch")

        flash("Production batch can't be created. Try again.", "danger")
        if wants_json:
            return jsonify(error="Production batch can't be created. Try again."), 409
        return redirect(url_for("production_batch.list_production_batch"))
    except Exception:
        # Surface the actual database error (e.g. a failing code-generation
        # trigger) instead of a generic 500, so the browser shows what broke.
        db.session.rollback()
        current_app.logger.exception("Production batch bulk create failed")

        flash("Production batch can't be created. Try again.", "danger")
        if wants_json:
            return jsonify(error="Production batch can't be created. Try again."), 500
        return redirect(url_for("production_batch.list_production_batch"))
        
        
#=========================== PRODUCTION BATCH IMAGE UPDATE ===========================
PRODUCTION_BATCH_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
PRODUCTION_BATCH_IMAGE_UPLOAD_DIRECTORY = (
    Path(__file__).resolve().parents[2] / "static" / "images" / "uploads" / "production_batches"
)


def remove_production_batch_image(stored_image):
    """Remove a previously uploaded batch image file, if it is one."""
    if not stored_image:
        return

    static_root = (Path(__file__).resolve().parents[2] / "static").resolve()
    upload_root = PRODUCTION_BATCH_IMAGE_UPLOAD_DIRECTORY.resolve()
    stored_path = Path(stored_image)

    if stored_path.is_absolute():
        resolved_path = stored_path.resolve()
    elif len(stored_path.parts) == 1:
        resolved_path = (upload_root / stored_path.name).resolve()
    else:
        resolved_path = (static_root / stored_path).resolve()

    if resolved_path.is_relative_to(upload_root) and resolved_path.is_file():
        try:
            resolved_path.unlink(missing_ok=True)
        except OSError:
            current_app.logger.exception(
                "Could not remove production batch image %s", resolved_path
            )


@production_batch_bp.post("/production_batch/<int:batch_id>/image")
@login_required
def update_production_batch_image(batch_id):
    """Store a locally selected image and set it as the batch's picture."""
    batch = db.session.get(models.ProductionBatch, batch_id)
    if batch is None:
        return jsonify(error="Production batch not found."), 404

    uploaded_file = request.files.get("image")
    if uploaded_file is None or not uploaded_file.filename:
        return jsonify(error="Choose an image file to upload."), 400

    safe_name = secure_filename(uploaded_file.filename)
    extension = Path(safe_name).suffix.lower()
    uploaded_file.stream.seek(0)
    signature = uploaded_file.stream.read(8)
    uploaded_file.stream.seek(0)

    # Verify the signature matches the claimed extension before storing.
    is_png = extension == ".png" and signature == b"\x89PNG\r\n\x1a\n"
    is_jpeg = extension in {".jpg", ".jpeg"} and signature.startswith(b"\xff\xd8\xff")
    if not (is_png or is_jpeg):
        return jsonify(error="Choose a valid JPEG or PNG image."), 400

    stored_name = f"{uuid4().hex}{extension}"
    destination = PRODUCTION_BATCH_IMAGE_UPLOAD_DIRECTORY / stored_name

    try:
        PRODUCTION_BATCH_IMAGE_UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)
        uploaded_file.save(destination)
    except OSError:
        current_app.logger.exception("Failed to store production batch image")
        return jsonify(error="The batch image could not be saved."), 500

    relative_path = f"images/uploads/production_batches/{stored_name}"

    old_values = snapshot_record(batch)
    old_image = batch.image
    batch.image = relative_path
    batch.updated_at = db.func.current_timestamp()

    try:
        db.session.flush()
        db.session.refresh(batch)
        write_audit_log(
            db=db,
            record=batch,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(batch),
            change_summary=f"Production batch {batch.code} image updated",
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        destination.unlink(missing_ok=True)
        current_app.logger.exception(
            "Failed to update production batch image for batch %s", batch_id
        )
        return jsonify(error="Could not update the batch image."), 500

    # Clean up the replaced file only after a successful commit.
    if old_image != relative_path:
        remove_production_batch_image(old_image)

    return jsonify(
        success=True,
        batch_id=batch.id,
        image=relative_path,
        image_url=url_for("static", filename=relative_path),
    )


#=========================== PRODUCTION BATCH: VIEW DETAILS ===========================
@production_batch_bp.get("/production_batch/<int:batch_id>/details")
@login_required
def production_batch_details(batch_id):
    """Return the size/color/quantity breakdown for one production batch."""
    batch = db.session.get(models.ProductionBatch, batch_id)
    if batch is None:
        return jsonify(error="Production batch not found."), 404

    batch_items = (
        select(
            models.ProductionBatch.id.label("production_batch_id"),
            models.PurchaseOrderItem.color.label("color"),
            models.PurchaseOrderItem.size.label("size"),
            models.PurchaseOrderItem.quantity.label("total_quantity"),
            models.PurchaseOrderItem.unit_price.label("unit_price"),
            models.PurchaseOrderItem.id.label("purchase_order_item_id"),
        )
        .join(
            models.PurchaseOrderItem,
            (
                models.PurchaseOrderItem.purchase_order_id
                == models.ProductionBatch.purchase_order_id
            )
            & (
                models.PurchaseOrderItem.garment_type_id
                == models.ProductionBatch.garment_type_id
            ),
        )
        .where(
            and_(models.ProductionBatch.id == batch_id,
                 models.ProductionBatch.item_code == models.PurchaseOrderItem.code
            )
        ).cte("batch_items")
    )

    # Initial inspection: only type="Initial" - unique items physically inspected
    inspected = (
        select(
            models.ProductionBatchQC.production_batch_id.label("production_batch_id"),
            models.PurchaseOrderItem.color.label("color"),
            models.PurchaseOrderItem.size.label("size"),
            func.sum(models.ProductionBatchQC.quantity).label("quantity_inspected"),
        )
        .join(
            models.PurchaseOrderItem,
            models.PurchaseOrderItem.id
            == models.ProductionBatchQC.purchase_order_item_id,
        )
        .where(
            models.ProductionBatchQC.production_batch_id == batch_id,
            models.ProductionBatchQC.type == "Initial",
            models.ProductionBatchQC.voided_at.is_(None),
        )
        .group_by(
            models.ProductionBatchQC.production_batch_id,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
        )
        .cte("inspected")
    )

    # Rejections from Initial QC
    initial_rejected = (
        select(
            models.ProductionBatchQC.production_batch_id.label("production_batch_id"),
            models.PurchaseOrderItem.color.label("color"),
            models.PurchaseOrderItem.size.label("size"),
            func.sum(models.ProductionBatchQCRejections.quantity).label("quantity_rejected"),
        )
        .join(
            models.ProductionBatchQC,
            models.ProductionBatchQC.id
            == models.ProductionBatchQCRejections.production_batch_qc_id,
        )
        .join(
            models.PurchaseOrderItem,
            models.PurchaseOrderItem.id
            == models.ProductionBatchQC.purchase_order_item_id,
        )
        .where(
            models.ProductionBatchQC.production_batch_id == batch_id,
            models.ProductionBatchQC.type == "Initial",
            models.ProductionBatchQC.voided_at.is_(None),
            models.ProductionBatchQCRejections.voided_at.is_(None),
        )
        .group_by(
            models.ProductionBatchQC.production_batch_id,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
        )
        .cte("initial_rejected")
    )

    # Reinspection: quantity = items re-checked, rejections = new failures
    # Passed reinspection = reinspection.quantity - reinspection.rejections
    reinspection = (
        select(
            models.ProductionBatchQC.production_batch_id.label("production_batch_id"),
            models.PurchaseOrderItem.color.label("color"),
            models.PurchaseOrderItem.size.label("size"),
            func.sum(models.ProductionBatchQC.quantity).label("reinspection_qty"),
            func.coalesce(func.sum(models.ProductionBatchQCRejections.quantity), 0).label("reinspection_rejected"),
        )
        .join(
            models.PurchaseOrderItem,
            models.PurchaseOrderItem.id
            == models.ProductionBatchQC.purchase_order_item_id,
        )
        # The voided filter must live in the ON clause: putting it in WHERE
        # would drop every reinspection that has no rejections at all, and
        # their passed-reinspection quantity is exactly what resolves the
        # parent's rejections.
        .outerjoin(
            models.ProductionBatchQCRejections,
            (models.ProductionBatchQCRejections.production_batch_qc_id
             == models.ProductionBatchQC.id)
            & (models.ProductionBatchQCRejections.voided_at.is_(None)),
        )
        .where(
            models.ProductionBatchQC.production_batch_id == batch_id,
            models.ProductionBatchQC.type == "Reinspection",
            models.ProductionBatchQC.voided_at.is_(None),
        )
        .group_by(
            models.ProductionBatchQC.production_batch_id,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
        )
        .cte("reinspection")
    )

    # Outstanding rejected = initial rejections that have not been cleared by
    # reinspection. A reinspection "passes" (reinspection_qty -
    # reinspection_rejected) of the parent's rejected units, and any units it
    # fails again are already covered by the parent's rejection count - they
    # do not add to it. Chained reinspections (reinspection_qc_id -> ... ->
    # final pass) each contribute their own passed quantity, so units that
    # fail once, get re-checked, fail again, and finally pass are counted as
    # rejected 0 in the end.
    rejected = (
        select(
            initial_rejected.c.production_batch_id.label("production_batch_id"),
            initial_rejected.c.color.label("color"),
            initial_rejected.c.size.label("size"),
            (
                func.coalesce(initial_rejected.c.quantity_rejected, 0)
                - func.coalesce(reinspection.c.reinspection_qty, 0)
                + func.coalesce(reinspection.c.reinspection_rejected, 0)
            ).label("quantity_rejected"),
        )
        .select_from(initial_rejected)
        .outerjoin(
            reinspection,
            (reinspection.c.production_batch_id == initial_rejected.c.production_batch_id)
            & (reinspection.c.color == initial_rejected.c.color)
            & (reinspection.c.size == initial_rejected.c.size),
        )
        .cte("rejected")
    )

    # Initial deliveries: quantities shipped to the customer, per PO item.
    # Redelivery-type deliveries are excluded here and added back only in
    # delivered_passed, matching the delivery form's quantity logic.
    delivered = (
        select(
            models.PurchaseOrderDeliveryItems.purchase_order_item_id.label("purchase_order_item_id"),
            func.sum(models.PurchaseOrderDeliveryItems.quantity).label("quantity_delivered"),
        )
        .join(
            models.PurchaseOrderDelivery,
            models.PurchaseOrderDelivery.id
            == models.PurchaseOrderDeliveryItems.purchase_order_delivery_id,
        )
        .where(
            models.PurchaseOrderDelivery.type == "Initial",
            models.PurchaseOrderDelivery.voided_at.is_(None),
        )
        .group_by(models.PurchaseOrderDeliveryItems.purchase_order_item_id)
        .cte("delivered")
    )

    # Redeliveries: replacement quantities shipped for rejected deliveries.
    # Tracked separately so delivered_quantity stays Initial-only while
    # delivered_passed can include these accepted replacement units.
    redelivered = (
        select(
            models.PurchaseOrderDeliveryItems.purchase_order_item_id.label("purchase_order_item_id"),
            func.sum(models.PurchaseOrderDeliveryItems.quantity).label("quantity_redelivered"),
        )
        .join(
            models.PurchaseOrderDelivery,
            models.PurchaseOrderDelivery.id
            == models.PurchaseOrderDeliveryItems.purchase_order_delivery_id,
        )
        .where(
            models.PurchaseOrderDelivery.type == "Redelivery",
            models.PurchaseOrderDelivery.voided_at.is_(None),
        )
        .group_by(models.PurchaseOrderDeliveryItems.purchase_order_item_id)
        .cte("redelivered")
    )

    # Delivery rejections: units the customer rejected at delivery (to be
    # redelivered). Counted from rejections of any non-voided delivery -
    # Initial or Redelivery - so units rejected again on a redelivery still
    # show as open.
    delivery_rejected = (
        select(
            models.PurchaseOrderDeliveryItems.purchase_order_item_id.label("purchase_order_item_id"),
            func.sum(models.PurchaseOrderDeliveryRejections.quantity).label("quantity_delivery_rejected"),
        )
        .join(
            models.PurchaseOrderDeliveryRejections,
            models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id
            == models.PurchaseOrderDeliveryItems.id,
        )
        .join(
            models.PurchaseOrderDelivery,
            models.PurchaseOrderDelivery.id
            == models.PurchaseOrderDeliveryItems.purchase_order_delivery_id,
        )
        .where(
            models.PurchaseOrderDeliveryRejections.voided_at.is_(None),
            models.PurchaseOrderDelivery.voided_at.is_(None),
        )
        .group_by(models.PurchaseOrderDeliveryItems.purchase_order_item_id)
        .cte("delivery_rejected")
    )

    inspected_qty = func.coalesce(inspected.c.quantity_inspected, 0)
    rejected_qty = func.coalesce(rejected.c.quantity_rejected, 0)
    delivered_qty = func.coalesce(delivered.c.quantity_delivered, 0)
    redelivered_qty = func.coalesce(redelivered.c.quantity_redelivered, 0)
    delivery_rejected_qty = func.coalesce(delivery_rejected.c.quantity_delivery_rejected, 0)

    # Delivered = units accepted by the customer: initial deliveries plus
    # accepted redeliveries, minus units still rejected at delivery.
    delivered_passed_qty = delivered_qty + redelivered_qty - delivery_rejected_qty

    delivered_pct = case(
        (
            or_(
                func.coalesce(batch_items.c.total_quantity, 0) == 0,
                delivered_qty == 0,
            ),
            0,
        ),
        else_=cast(
            func.round(
                cast(delivered.c.quantity_delivered, Numeric)
                / batch_items.c.total_quantity
                * 100
            ),
            Integer,
        ),
    )

    progress_pct = case(
        (
            or_(
                func.coalesce(batch_items.c.total_quantity, 0) == 0,
                inspected_qty == 0,
            ),
            0,
        ),
        else_=cast(
            func.round(
                cast(inspected.c.quantity_inspected, Numeric)
                / batch_items.c.total_quantity
                * 100
            ),
            Integer,
        ),
    )

    statement = (
        select(
            batch_items.c.production_batch_id,
            batch_items.c.color,
            batch_items.c.size,
            batch_items.c.total_quantity.label("quantity"),
            inspected_qty.label("inspected"),
            rejected_qty.label("rejected"),
            (inspected_qty - rejected_qty).label("passed"),
            batch_items.c.unit_price,
            progress_pct.label("progress_pct"),
            delivered_qty.label("delivered_quantity"),
            delivered_passed_qty.label("delivered_passed"),
            # Outstanding delivery rejections: total rejections minus the
            # redeliveries that resolved them. Redelivery quantity is fixed
            # to the rejected quantity, so this cannot go negative.
            (delivery_rejected_qty - redelivered_qty).label("delivered_rejected"),
            delivered_pct.label("delivered_pct"),
        )
        .select_from(batch_items)
        .outerjoin(
            inspected,
            (inspected.c.production_batch_id == batch_items.c.production_batch_id)
            & (inspected.c.color == batch_items.c.color)
            & (inspected.c.size == batch_items.c.size),
        )
        .outerjoin(
            rejected,
            (rejected.c.production_batch_id == batch_items.c.production_batch_id)
            & (rejected.c.color == batch_items.c.color)
            & (rejected.c.size == batch_items.c.size),
        )
        .outerjoin(
            delivered,
            delivered.c.purchase_order_item_id
            == batch_items.c.purchase_order_item_id,
        )
        .outerjoin(
            redelivered,
            redelivered.c.purchase_order_item_id
            == batch_items.c.purchase_order_item_id,
        )
        .outerjoin(
            delivery_rejected,
            delivery_rejected.c.purchase_order_item_id
            == batch_items.c.purchase_order_item_id,
        )
        .order_by(batch_items.c.color, batch_items.c.size)
    )

    items = db.session.execute(statement).all()

    # Totals across every size/color row, shown in the details modal footer.
    totals_quantity = sum(item.quantity or 0 for item in items)
    totals_inspected = sum(item.inspected or 0 for item in items)
    totals_delivered_quantity = sum(item.delivered_quantity or 0 for item in items)

    def percent(part, whole):
        return round(part / whole * 100) if whole else 0

    totals = {
        "quantity": totals_quantity,
        "inspected": totals_inspected,
        "passed": sum(item.passed or 0 for item in items),
        "rejected": sum(item.rejected or 0 for item in items),
        "total_inspected_progress_pct": percent(totals_inspected, totals_quantity),
        "delivered_quantity": totals_delivered_quantity,
        "delivered_passed": sum(item.delivered_passed or 0 for item in items),
        "delivered_rejected": sum(item.delivered_rejected or 0 for item in items),
        "total_delivered_progress_pct": percent(totals_delivered_quantity, totals_quantity),
    }

    return jsonify(
        batch_id=batch.id,
        batch_code=batch.code,
        totals=totals,
        items=[
            {
                "size": item.size or "",
                "color": item.color or "",
                "quantity": item.quantity,
                "inspected": item.inspected,
                "passed": item.passed,
                "rejected": item.rejected,
                "progress_pct": item.progress_pct,
                "delivered_quantity": item.delivered_quantity,
                "delivered_passed": item.delivered_passed,
                "delivered_rejected": item.delivered_rejected,
                "delivered_pct": item.delivered_pct,
                "unit_price": str(item.unit_price) if item.unit_price is not None else "",
            }
            for item in items
        ],
    )

#=========================== PRODUCTION BATCH: CHANGE STATUS ===========================
@production_batch_bp.post("/production_batch/<int:batch_id>/status")
@login_required
def update_production_batch_status(batch_id):
    """Change a batch's status and propagate In-production to its purchase order."""
    batch = db.session.get(models.ProductionBatch, batch_id)
    if batch is None:
        return jsonify(error="Production batch not found."), 404

    new_status = (request.form.get("batch_new_status") or "").strip()
    if new_status not in ("In-production", "Canceled"):
        return jsonify(error="Choose a status to change to."), 400

    if (batch.status or "").strip() == new_status:
        return jsonify(error=f"Production batch is already {new_status}."), 409

    # --- 1. Update the batch status (audit logged below). ---
    batch_old_values = snapshot_record(batch)
    batch.status = new_status
    batch.updated_at = db.func.current_timestamp()

    # --- 2. Propagate to the purchase order (logicB). ---
    purchase_order = db.session.get(models.PurchaseOrder, batch.purchase_order_id)
    purchase_order_old_values = None
    purchase_order_changed = False

    if purchase_order is not None:
        if new_status == "In-production":
            purchase_order_old_values = snapshot_record(purchase_order)
            purchase_order.status = "In-production"
            purchase_order.updated_at = db.func.current_timestamp()
            purchase_order_changed = True
        elif new_status == "Canceled":
            # Cancel the purchase order only when every one of its batches is canceled.
            remaining_active = db.session.scalar(
                db.select(func.count(models.ProductionBatch.id)).where(
                    models.ProductionBatch.purchase_order_id == purchase_order.id,
                    models.ProductionBatch.id != batch.id,
                    func.lower(models.ProductionBatch.status) != "canceled",
                )
            )
            if remaining_active == 0:
                purchase_order_old_values = snapshot_record(purchase_order)
                purchase_order.status = "Canceled"
                purchase_order.updated_at = db.func.current_timestamp()
                purchase_order_changed = True
            # else: other batches are still active, retain the purchase order status.

    try:
        db.session.flush()

        db.session.refresh(batch)
        write_audit_log(
            db=db,
            record=batch,
            action="UPDATE",
            old_values=batch_old_values,
            new_values=snapshot_record(batch),
            change_summary=f"Production batch {batch.code} status changed to {new_status}",
        )

        if purchase_order_changed and purchase_order is not None:
            db.session.refresh(purchase_order)
            write_audit_log(
                db=db,
                record=purchase_order,
                action="UPDATE",
                old_values=purchase_order_old_values,
                new_values=snapshot_record(purchase_order),
                change_summary=(
                    f"Purchase order {purchase_order.po_number or purchase_order.id} "
                    f"status changed to {purchase_order.status}"
                ),
            )

        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to change production batch %s status", batch_id)
        return jsonify(error="Could not change the batch status."), 500

    return jsonify(
        success=True,
        batch_id=batch.id,
        batch_status=batch.status,
        purchase_order_status=purchase_order.status if purchase_order else None,
    )
