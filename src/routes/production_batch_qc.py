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
from sqlalchemy import String, cast, func, or_, literal, and_, tuple_
from sqlalchemy.orm import aliased
from sqlalchemy.exc import IntegrityError

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db

production_batch_qc_bp = Blueprint("production_batch_qc", __name__)

@production_batch_qc_bp.get("/images/<path:path>")
@login_required
def serve_image(path):
    """Serve default/uploaded image."""
    image_root = Path(__file__).resolve().parents[2] / "static" / "images"

    return send_from_directory(
        image_root,
        path,
        as_attachment=False,
        conditional=True,
    )

#=========================== PRODUCTION BATCH QC: LIST, SEARCH, FILTER, SORT, PAGINATE ===========================
@production_batch_qc_bp.get("/production_batch/<int:production_batch_id>/inspections")
@login_required
def list_production_batch_qc(production_batch_id):
    # Read and limit the search and filter inputs from the request.
    search_query = (request.args.get("q", "", type=str) or "").strip()[:100]
    
    search_field = (
        request.args.get("search_field", "all_fields", type=str)
        or "all_fields"
    ).strip()

    created_by_worker = aliased(models.Worker)

    worker_fullname = func.concat(
        models.Worker.first_name, " ", models.Worker.last_name
    )

    created_by_fullname = func.concat(
        created_by_worker.first_name, " ", created_by_worker.last_name
    )

    search_columns = {
        "code": models.ProductionBatchQC.code,
        "worker": worker_fullname,
        "location": models.ProductionBatchQC.location,
        "stage": models.ProductionBatchQC.stage,
        "type": models.ProductionBatchQC.type,
        "color": models.ProductionBatchQC.color,
        "size": models.ProductionBatchQC.size,
        "quantity": models.ProductionBatchQC.quantity,
        "created_by": created_by_fullname,
        "created_at": cast(models.ProductionBatchQC.created_at, String),
        "voided_at": cast(models.ProductionBatchQC.voided_at, String),
    }

    # Fall back to an all-fields search when the requested field is invalid.
    if search_field != "all_fields" and search_field not in search_columns:
        search_field = "all_fields"


    # Start with the production batch qc and join ProductionBatch, User, Worker, PurchaseOrder, GarmentType, Customer
    inspection_stmt = (
        db.select(
            models.ProductionBatchQC,
            models.ProductionBatch,
            models.User,
            models.Worker,
        ).join(
            models.ProductionBatch,
            models.ProductionBatchQC.production_batch_id == models.ProductionBatch.id
        ).join(
            models.User,
            models.ProductionBatchQC.created_by_user_id == models.User.id
        ).join(
            models.Worker,
            models.ProductionBatchQC.worker_id == models.Worker.id
        ).outerjoin(
            created_by_worker,
            models.User.worker_id == created_by_worker.id
        ).where(
            models.ProductionBatch.id == production_batch_id
        )
    )

    # Apply text search across the selected field or all searchable fields.
    if search_query:
        search_pattern = f"%{search_query}%"
        if search_field == "all_fields":
            inspection_stmt = inspection_stmt.where(
                or_(
                    *(
                        column.ilike(search_pattern)
                        for column in search_columns.values()
                    )
                )
            )
        else:
            inspection_stmt = inspection_stmt.where(
                search_columns[search_field].ilike(search_pattern)
            )

    # Map allowed sort options to model columns.
    sort_columns = {
        "id": models.ProductionBatchQC.id,
        "code": models.ProductionBatchQC.code,
        "worker": worker_fullname,
        "location": models.ProductionBatchQC.location,
        "stage": models.ProductionBatchQC.stage,
        "type": models.ProductionBatchQC.type,
        "color": models.ProductionBatchQC.color,
        "size": models.ProductionBatchQC.size,
        "quantity": models.ProductionBatchQC.quantity,
        "created_by": created_by_fullname,
        "created_at": cast(models.ProductionBatchQC.created_at, String),
        "voided_at": cast(models.ProductionBatchQC.voided_at, String),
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

    inspection_stmt = inspection_stmt.order_by(order_by, models.ProductionBatch.id.desc())

    # Execute the query and paginate the results.
    pagination = db.paginate(
        inspection_stmt,
        page=request.args.get("page", 1, type=int),
        per_page=20,
        max_per_page=60,
    )

    return render_template(
        "production-batch-qc.html",
        inspections=pagination.items,
        pagination=pagination,
        search_query=search_query,
        search_field=search_field,
        sort_by=sort_by,
        sort_direction=sort_direction,
    )