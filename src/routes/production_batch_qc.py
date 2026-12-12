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

def get_production_batch_context(production_batch_id):

    #purchase order total quantity
    po_total_qty_expr = func.sum(models.PurchaseOrderItem.quantity)

    po_total_qty = (
        db.select(
            models.PurchaseOrderItem.purchase_order_id,
            po_total_qty_expr.label("total_qty"),
        ).group_by(
            models.PurchaseOrderItem.purchase_order_id
        ).subquery()
    )

    # Production batch quantity = sum of items quantity for each purchase order
    total_qty_expr = func.sum(models.PurchaseOrderItem.quantity)

    po_item_totals = (
        db.select(
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.style_name,
            total_qty_expr.label("total_qty"),
        )
        .group_by(
            models.PurchaseOrderItem.purchase_order_id,
            models.PurchaseOrderItem.brand,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.style_name,
        )
        .having(total_qty_expr > 0)
        .subquery()
    )

    po_created_by_user = aliased(models.User)
    po_created_by_worker = aliased(models.Worker)

    batch_stmt = db.select(
            models.ProductionBatch.id,
            models.ProductionBatch.code,
            models.ProductionBatch.brand,
            models.ProductionBatch.item_code,
            models.ProductionBatch.style_name,
            models.ProductionBatch.status,
            models.ProductionBatch.image,
            models.ProductionBatch.created_at,
            models.ProductionBatch.updated_at,
            models.PurchaseOrder.po_number,
            models.PurchaseOrder.order_date,
            models.PurchaseOrder.due_date,
            models.PurchaseOrder.status.label('po_status'),
            func.coalesce(po_total_qty.c.total_qty, 0).label("po_qty"),
            func.coalesce(po_item_totals.c.total_qty, 0).label("batch_qty"),
            po_created_by_user.username.label('po_created_by_username'),
            po_created_by_worker.code.label('po_created_by_worker_code'),
            po_created_by_worker.first_name.label('po_created_by_first_name'),
            po_created_by_worker.last_name.label('po_created_by_last_name'),
            models.PurchaseOrder.created_at.label('po_created_at'),
            models.PurchaseOrder.updated_at.label('po_updated_at'),
            models.Customer.code.label('customer_code'),
            models.Customer.name.label('customer_name'),
            models.GarmentType.code.label('garment_type_code'),
            models.GarmentType.name.label('garment_type_name'),
            models.GarmentType.image.label('garment_type_image'),
            models.User.username,
            models.Worker.code.label('worker_code'),
            models.Worker.first_name,
            models.Worker.last_name
        ).join(
            models.PurchaseOrder,
            models.ProductionBatch.purchase_order_id == models.PurchaseOrder.id
        ).outerjoin(
            po_item_totals,
            and_(po_item_totals.c.purchase_order_id == models.ProductionBatch.purchase_order_id,
                 po_item_totals.c.code == models.ProductionBatch.item_code
            )
        ).outerjoin(
            po_total_qty,
            po_total_qty.c.purchase_order_id == models.ProductionBatch.purchase_order_id
        ).join(
            po_created_by_user,
            models.PurchaseOrder.created_by_user_id == po_created_by_user.id
        ).outerjoin(
            po_created_by_worker,
            po_created_by_user.worker_id == po_created_by_worker.id
        ).join(
            models.Customer,
            models.PurchaseOrder.customer_id == models.Customer.id
        ).join(
            models.GarmentType,
            models.ProductionBatch.garment_type_id == models.GarmentType.id
        ).join(
            models.User,
            models.ProductionBatch.created_by_user_id == models.User.id
        ).outerjoin(
            models.Worker,
            models.User.worker_id == models.Worker.id
        ).where(
            models.ProductionBatch.id == production_batch_id
        )

    batch = db.session.execute(batch_stmt).one_or_none()

    if batch is None:
        abort(404, description="Production batch not found")
    
    return(batch)


#=========================== PRODUCTION BATCH QC: DATE FORMATTING ===========================
def format_inspection_datetimes(inspection):
    """Format datetime fields for display. The DB already stores Manila time."""
    for field in ("inspected_at", "voided_at"):
        value = inspection.get(field)
        inspection[field] = value.strftime("%Y-%m-%d %I:%M %p") if value else None
    return inspection


#=========================== PRODUCTION BATCH QC: LIST (TABULATOR HANDLES FILTER, SORT, PAGINATION CLIENT-SIDE) ===========================
@production_batch_qc_bp.get("/production_batch/<int:production_batch_id>/inspections")
@login_required
def list_production_batch_qc(production_batch_id):
    voided_user = aliased(models.User)
    voided_worker = aliased(models.Worker)

    # Total non-voided rejected quantity per inspection.
    rejection_count = (
        db.select(
            models.ProductionBatchQCRejections.production_batch_qc_id.label("rej_id"),
            func.sum(models.ProductionBatchQCRejections.quantity).label("rejection_count"),
        ).where(
            models.ProductionBatchQCRejections.voided_by_user_id.is_(None)
        ).group_by(
            models.ProductionBatchQCRejections.production_batch_qc_id
        ).subquery()
    )

    rejection_count_scalar = func.coalesce(rejection_count.c.rejection_count, 0)

    # Fetch all inspections for this batch. Row counts per batch are small,
    # so filter/sort/pagination are handled client-side by Tabulator.
    inspection_stmt = (
        db.select(
            models.ProductionBatchQC.id,
            models.ProductionBatchQC.production_batch_id,
            models.ProductionBatchQC.purchase_order_item_id,
            models.ProductionBatchQC.inspected_by_user_id,
            models.ProductionBatchQC.reinspection_qc_id,
            models.ProductionBatchQC.voided_by_user_id,
            models.ProductionBatchQC.code,
            models.ProductionBatchQC.stage,
            models.ProductionBatchQC.type,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
            models.ProductionBatchQC.quantity,
            (models.ProductionBatchQC.quantity - rejection_count_scalar).label("passed"),
            rejection_count_scalar.label("rejected"),
            models.ProductionBatchQC.notes,
            func.coalesce(
                models.Worker.first_name + ' ' + models.Worker.last_name,
                models.User.username,
            ).label("inspected_by"),
            models.ProductionBatchQC.inspected_at,
            func.coalesce(
                voided_worker.first_name + ' ' + voided_worker.last_name,
                voided_user.username,
            ).label("voided_by"),
            models.ProductionBatchQC.voided_at,
            models.ProductionBatchQC.void_reason,
        ).outerjoin(
            rejection_count,
            rejection_count.c.rej_id == models.ProductionBatchQC.id
        ).join(
            models.ProductionBatch,
            models.ProductionBatchQC.production_batch_id == models.ProductionBatch.id
        ).join(
            models.PurchaseOrder,
            models.ProductionBatch.purchase_order_id == models.PurchaseOrder.id
        ).join(
            models.User,
            models.ProductionBatchQC.inspected_by_user_id == models.User.id
        ).outerjoin(
            models.Worker,
            models.User.worker_id == models.Worker.id
        ).outerjoin(
            voided_user,
            models.ProductionBatchQC.voided_by_user_id == voided_user.id
        ).outerjoin(
            voided_worker,
            voided_user.worker_id == voided_worker.id
        ).outerjoin(
            models.PurchaseOrderItem,
            models.PurchaseOrderItem.id == models.ProductionBatchQC.purchase_order_item_id
        ).where(
            models.ProductionBatch.id == production_batch_id
        ).order_by(
            models.ProductionBatchQC.id.desc()
        )
    )

    inspections = [
        format_inspection_datetimes(dict(row._mapping))
        for row in db.session.execute(inspection_stmt).all()
    ]

    batch = get_production_batch_context(production_batch_id)

    return render_template(
        "production-batch-qc.html",
        batch=batch,
        inspections=inspections,
    )
