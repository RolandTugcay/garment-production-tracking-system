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


#=========================== PRODUCTION BATCH QC: LIST (TABULATOR HANDLES FILTER, SORT, PAGINATION CLIENT-SIDE) ===========================
@production_batch_qc_bp.get("/production_batch/<int:production_batch_id>/inspections")
@login_required
def list_production_batch_qc(production_batch_id):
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
            models.ProductionBatchQC.quantity,
            models.ProductionBatchQC.notes,
            models.ProductionBatchQC.inspected_at,
            models.ProductionBatchQC.voided_at,
            models.ProductionBatchQC.void_reason,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
            models.User.username,
            models.Worker.first_name,
            models.Worker.last_name,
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
        ).where(
            models.ProductionBatch.id == production_batch_id
        ).order_by(
            models.ProductionBatchQC.id.desc()
        )
    )

    inspections = db.session.execute(inspection_stmt).all()

    batch = get_production_batch_context(production_batch_id)

    return render_template(
        "production-batch-qc.html",
        batch=batch,
        inspections=inspections,
    )