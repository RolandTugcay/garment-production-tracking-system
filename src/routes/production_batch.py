from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required
from pathlib import Path
from sqlalchemy import String, cast, func, or_, literal
from sqlalchemy.exc import IntegrityError

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db

production_batch_bp = Blueprint("production_batch", __name__)


@production_batch_bp.get("/storage/attachments/<path:filename>")
@login_required
def serve_attachment_image(filename):
    """Serve stored attachment files to signed-in users."""
    storage_root = Path(__file__).resolve().parents[2] / "storage" / "attachments"
    return send_from_directory(
        storage_root,
        filename,
        as_attachment=False,
        conditional=True,
    )

@production_batch_bp.get("/garment-type-images/<path:filename>")
@login_required
def serve_garment_type_image(filename):
    """Serve garment type images to signed-in users."""
    image_root = (
        Path(__file__).resolve().parents[2]
        / "static"
        / "images"
        / "garment_types"
    )

    return send_from_directory(
        image_root,
        filename,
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
        "item_code": models.ProductionBatch.item_code,
        "garment_type_code": garment_type_code,
        "style_name": models.ProductionBatch.style_name,
        "quantity": models.ProductionBatch.quantity,
        "status": models.ProductionBatch.status,
        "created_by": created_by,
        "created_at": cast(models.ProductionBatch.created_at, String),
        "updated_at": cast(models.ProductionBatch.updated_at, String),
    }

    # Fall back to an all-fields search when the requested field is invalid.
    if search_field != "all_fields" and search_field not in search_columns:
        search_field = "all_fields"

    # Start with the production batch and join User, Worker, PurchaseOrder, GarmentType
    statement = (
        db.select(
            models.ProductionBatch,
            models.Worker,
            models.PurchaseOrder,
            models.GarmentType
        ).join(
            models.User,
            models.ProductionBatch.created_by_user_id == models.User.id
        ).outerjoin(
            models.Worker,
            models.User.worker_id == models.Worker.id
        ).join(
            models.PurchaseOrder,
            models.ProductionBatch.purchase_order_id == models.PurchaseOrder.id
        ).join(
            models.GarmentType,
            models.ProductionBatch.garment_type_id == models.GarmentType.id
        ).where(
            ~models.ProductionBatch.status.in_(("Canceled", "Completed"))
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
        "item_code": models.ProductionBatch.item_code,
        "garment_type_code": garment_type_code,
        "style_name": models.ProductionBatch.style_name,
        "quantity": models.ProductionBatch.quantity,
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

    # Load batch list to be created
    row_num = func.row_number().over()

    batch_code_num = func.row_number().over(
        partition_by=models.PurchaseOrder.id,
        order_by=models.PurchaseOrder.id,
    )

    batch_code = (
        literal("B")
        + literal("-")
        + models.PurchaseOrderItem.code
        + literal("-")
        + cast(batch_code_num, String)
    )

    create_batch_smt = (
        db.select(
            row_num.label("row_num"),
            batch_code.label("batch_code"),
            models.PurchaseOrder.id.label("purchase_order_id"),
            models.PurchaseOrder.po_number,
            models.GarmentType.id.label("garment_type_id"),
            models.GarmentType.code.label("garment_type_code"),
            models.PurchaseOrderItem.code.label("item_code"),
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
            models.PurchaseOrder.status == 'Received'
        )
        .group_by(
            models.PurchaseOrder.id,
            models.PurchaseOrder.po_number,
            models.GarmentType.id,
            models.GarmentType.code,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.style_name,
        )
    )

    create_batch_items = db.session.execute(create_batch_smt).all()


    return render_template(
        "production-batch.html",
        batches=pagination.items,
        pagination=pagination,
        search_query=search_query,
        search_field=search_field,
        create_batch_items=create_batch_items,
        sort_by=sort_by,
        sort_direction=sort_direction,
    )
