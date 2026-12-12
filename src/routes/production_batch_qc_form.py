import json

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    send_from_directory,
    request,
    url_for,
)

from flask_login import current_user, login_required
from pathlib import Path
from datetime import datetime
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db

production_batch_qc_form_bp = Blueprint("production_batch_qc_form", __name__)

@production_batch_qc_form_bp.get("/images/<path:path>")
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

#=========================== CODE GENERATION HELPERS ===========================
def build_inspection_code(inspection_id):
    """Inspection code: INS-{inspection.id}."""
    return f"INS-{inspection_id}"

def build_rejection_code(rejection_id):
    """Rejection code: REJ-{rejection.id}."""
    return f"REJ-{rejection_id}"

#=========================== FORM CONTEXT HELPERS ===========================
#Purchase order items
def load_po_items_for_batch(batch):
    """Return the purchase order items (color/size lines) of the batch's purchase order."""
    return db.session.execute(
        db.select(
            models.PurchaseOrderItem
        ).where(
            models.PurchaseOrderItem.purchase_order_id == batch.purchase_order_id
        ).order_by(
            models.PurchaseOrderItem.color.asc(),
            models.PurchaseOrderItem.size.asc(),
        )
    ).scalars().all()

#Active workers for the rejections table
def load_active_workers():
    return db.session.query(
        models.Worker,
        models.WorkerClass.code.label("worker_class_code")
    ).join(
        models.WorkerClass,
        models.Worker.worker_class_id == models.WorkerClass.id
    ).filter(
        models.Worker.status == "Active"
    ).order_by(
        models.Worker.code.asc(),
    ).all()

#Garment jobs for the batch's garment type, for the rejections table
def load_garment_jobs_for_batch(batch):
    return db.session.execute(
        db.select(
            models.GarmentJob
        ).where(
            models.GarmentJob.garment_type_id == batch.garment_type_id
        ).order_by(
            models.GarmentJob.sequence_number.asc(),
        )
    ).scalars().all()

# All rejections (voided and non-voided) for the inspection being edited
def load_rejections_for_inspection(inspection_id):
    voided_by_user = aliased(models.User)
    voided_by_worker = aliased(models.Worker)
    rows = db.session.execute(
        db.select(
            models.ProductionBatchQCRejections,
            models.Worker,
            models.GarmentJob,
            voided_by_user.username.label('voided_username'),
            voided_by_worker.first_name.label('voided_by_first_name'),
            voided_by_worker.last_name.label('voided_by_last_name'),
        ).join(
            models.Worker,
            models.ProductionBatchQCRejections.worker_id == models.Worker.id
        ).join(
            models.GarmentJob,
            models.ProductionBatchQCRejections.garment_job_id == models.GarmentJob.id
        ).outerjoin(
            voided_by_user,
            models.ProductionBatchQCRejections.voided_by_user_id == voided_by_user.id
        ).outerjoin(
            voided_by_worker,
            voided_by_user.worker_id == voided_by_worker.id
        ).where(
            models.ProductionBatchQCRejections.production_batch_qc_id == inspection_id,
        ).order_by(
            models.ProductionBatchQCRejections.id.asc(),
        )
    ).all()

    # Flatten into dicts so the template can access voided fields directly
    result = []
    for row in rows:
        rejection, worker, garment_job, voided_username, voided_first_name, voided_last_name = row
        result.append({
            "rejection": rejection,
            "worker": worker,
            "garment_job": garment_job,
            "voided_username": voided_username,
            "voided_by_first_name": voided_first_name,
            "voided_by_last_name": voided_last_name,
        })
    return result


#=========================== INITIALIZE FORM (NEW INSPECTION) ===========================
@production_batch_qc_form_bp.get("/production_batch/<int:production_batch_id>/inspections/new/form")
@login_required
def new_production_batch_qc_form(production_batch_id):
    batch = db.session.get(models.ProductionBatch, production_batch_id)
    if batch is None:
        abort(404)

    po_items = load_po_items_for_batch(batch)
    workers = load_active_workers()
    garment_jobs = load_garment_jobs_for_batch(batch)

    # Garment type image for the batch summary (batch.image falls back to it).
    garment_type_image = db.session.scalar(
        db.select(models.GarmentType.image).where(
            models.GarmentType.id == batch.garment_type_id
        )
    )

    return render_template(
        "production-batch-qc-form.html",
        batch=batch,
        inspection=None,
        rejections=[],
        po_items=po_items,
        workers=workers,
        garment_jobs=garment_jobs,
        garment_type_image=garment_type_image,
    )

#=========================== INITIALIZE FORM (EDIT INSPECTION) ===========================
@production_batch_qc_form_bp.get("/inspections/<int:inspection_id>/form")
@login_required
def initialize_form(inspection_id):

    row = db.session.execute(
        db.select(
            models.ProductionBatchQC,
            models.User.username,
            models.Worker.first_name,
            models.Worker.last_name
        ).join(
            models.User,
            models.ProductionBatchQC.inspected_by_user_id == models.User.id
        ).join(
            models.Worker,
            models.User.worker_id == models.Worker.id
        ).where(
            models.ProductionBatchQC.id == inspection_id
        )
    ).one_or_none()

    if row is None:
        abort(404)

    inspection = row[0]  # ProductionBatchQC entity is the first selected item
    inspector_username = row[1]
    inspector_first_name = row[2]
    inspector_last_name = row[3]

    # Batch and purchase order context are derived from the inspection.
    batch = db.session.get(models.ProductionBatch, inspection.production_batch_id)
    if batch is None:
        abort(404)

    po_items = load_po_items_for_batch(batch)
    workers = load_active_workers()
    garment_jobs = load_garment_jobs_for_batch(batch)
    rejections = load_rejections_for_inspection(inspection.id)

    # Garment type image for the batch summary (batch.image falls back to it).
    garment_type_image = db.session.scalar(
        db.select(models.GarmentType.image).where(
            models.GarmentType.id == batch.garment_type_id
        )
    )


    return render_template(
        "production-batch-qc-form.html",
        batch=batch,
        inspection=inspection,
        inspector_username=inspector_username,
        inspector_first_name=inspector_first_name,
        inspector_last_name=inspector_last_name,
        rejections=rejections,
        po_items=po_items,
        workers=workers,
        garment_jobs=garment_jobs,
        garment_type_image=garment_type_image
    )

#=========================== SAVE INSPECTION (NEW) ===========================
@production_batch_qc_form_bp.post(
    "/production_batch/<int:production_batch_id>/inspections/new"
)
@login_required
def save_new_inspection(production_batch_id):
    """Insert the inspection and bulk insert its submitted rejections."""
    batch = db.session.get(models.ProductionBatch, production_batch_id)
    if batch is None:
        abort(404)

    list_url = url_for(
        "production_batch_qc.list_production_batch_qc",
        production_batch_id=production_batch_id,
    )

    # --- Inspection field validation ---
    raw_stage = (request.form.get("stage") or "").strip()
    raw_po_item_id = (request.form.get("purchase_order_item_id") or "").strip()
    raw_quantity = (request.form.get("quantity") or "").strip()
    notes = (request.form.get("notes") or "").strip() or None

    if raw_stage not in ("Internal", "External"):
        flash("A valid stage is required.", "danger")
        return redirect(list_url)

    try:
        purchase_order_item_id = int(raw_po_item_id)
        quantity = int(raw_quantity)
    except ValueError:
        flash("A valid color — size line and quantity are required.", "danger")
        return redirect(list_url)

    po_item = db.session.get(models.PurchaseOrderItem, purchase_order_item_id)
    if (
        po_item is None
        or po_item.purchase_order_id != batch.purchase_order_id
        or quantity < 1
        or quantity > po_item.quantity
    ):
        flash("The color — size line or quantity is invalid for this batch.", "danger")
        return redirect(list_url)

    if notes and len(notes) > 255:
        flash("Notes cannot exceed 255 characters.", "danger")
        return redirect(list_url)

    # --- Submitted rejections (bulk insert payload, may be empty) ---
    try:
        submitted_rejections = json.loads(request.form.get("new_rejections", "[]"))
    except (TypeError, json.JSONDecodeError):
        flash("The rejections could not be read. Please try again.", "danger")
        return redirect(list_url)

    if not isinstance(submitted_rejections, list):
        flash("The rejections could not be read. Please try again.", "danger")
        return redirect(list_url)

    # Validate each rejection before creating anything.
    validated_rejections = []
    for index, rejection_data in enumerate(submitted_rejections, start=1):
        if not isinstance(rejection_data, dict):
            flash(f"Rejection {index} is invalid.", "danger")
            return redirect(list_url)

        raw_worker_id = str(rejection_data.get("worker_id") or "").strip()
        raw_garment_job_id = str(rejection_data.get("garment_job_id") or "").strip()
        raw_rejection_quantity = str(rejection_data.get("quantity") or "").strip()
        rejection_notes = str(rejection_data.get("notes") or "").strip() or None

        if not raw_worker_id or not raw_garment_job_id or not raw_rejection_quantity:
            flash(
                f"Rejection {index} needs a worker, job, and quantity.", "danger"
            )
            return redirect(list_url)

        try:
            worker_id = int(raw_worker_id)
            garment_job_id = int(raw_garment_job_id)
            rejection_quantity = int(raw_rejection_quantity)
        except ValueError:
            flash(f"Rejection {index} has an invalid worker, job, or quantity.", "danger")
            return redirect(list_url)

        if db.session.get(models.Worker, worker_id) is None:
            flash(f"Rejection {index} has an invalid worker.", "danger")
            return redirect(list_url)

        garment_job = db.session.get(models.GarmentJob, garment_job_id)
        if (
            garment_job is None
            or garment_job.garment_type_id != batch.garment_type_id
        ):
            flash(f"Rejection {index} has an invalid job for this batch.", "danger")
            return redirect(list_url)

        if rejection_quantity < 1:
            flash(f"Rejection {index} quantity must be at least 1.", "danger")
            return redirect(list_url)

        if rejection_notes and len(rejection_notes) > 255:
            flash(f"Rejection {index} notes cannot exceed 255 characters.", "danger")
            return redirect(list_url)

        validated_rejections.append(
            {
                "worker_id": worker_id,
                "garment_job_id": garment_job_id,
                "quantity": rejection_quantity,
                "notes": rejection_notes,
            }
        )

    # Rejection quantities may not exceed the inspected quantity.
    total_rejected = sum(r["quantity"] for r in validated_rejections)
    if total_rejected > quantity:
        flash(
            "The total rejected quantity cannot exceed the inspected quantity.",
            "danger",
        )
        return redirect(list_url)

    # --- Insert as a single transaction ---
    # The codes embed the row ids, so rows are flushed first to get their
    # database-assigned ids, then their codes are set — all before commit.
    inspection = models.ProductionBatchQC(
        production_batch_id=batch.id,
        inspected_by_user_id=current_user.id,
        purchase_order_item_id=purchase_order_item_id,
        stage=raw_stage,
        type="Initial",
        quantity=quantity,
        notes=notes,
        inspected_at=datetime.now(),
    )
    db.session.add(inspection)
    db.session.flush()  # assigns inspection.id

    inspection_code = build_inspection_code(inspection.id)
    inspection.code = inspection_code

    new_rejections = []
    for rejection_data in validated_rejections:
        new_rejections.append(models.ProductionBatchQCRejections(
            production_batch_qc_id=inspection.id,
            worker_id=rejection_data["worker_id"],
            garment_job_id=rejection_data["garment_job_id"],
            quantity=rejection_data["quantity"],
            notes=rejection_data["notes"],
        ))
    db.session.add_all(new_rejections)
    db.session.flush()  # assigns each rejection.id

    for rejection in new_rejections:
        rejection.code = build_rejection_code(rejection.id)

    try:
        db.session.add_all(new_rejections)
        write_audit_log(
            db=db,
            record=inspection,
            action="CREATE",
            old_values=None,
            new_values=snapshot_record(inspection),
            change_summary=f"Inspection {inspection_code} added to batch {batch.code}",
        )
        for rejection in new_rejections:
            write_audit_log(
                db=db,
                record=rejection,
                action="CREATE",
                old_values=None,
                new_values=snapshot_record(rejection),
                change_summary=f"Rejection {rejection.code} added to inspection {inspection_code}",
            )
        db.session.commit()
        flash("Inspection saved successfully.", "success")
    except IntegrityError as error:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error saving inspection for batch %s", production_batch_id
        )
        flash(
            "Could not save the inspection because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to save inspection for batch %s", production_batch_id
        )
        flash("Could not save the inspection.", "danger")

    return redirect(list_url)


#=========================== VOID REJECTION ===========================
@production_batch_qc_form_bp.post(
    "/inspections/<int:inspection_id>/rejections/<int:rejection_id>/void"
)
@login_required
def void_rejection(inspection_id, rejection_id):
    """Mark a persisted rejection as voided with the reason from the modal."""
    inspection = db.session.get(models.ProductionBatchQC, inspection_id)
    if inspection is None:
        abort(404)

    rejection = db.session.execute(
        db.select(models.ProductionBatchQCRejections).where(
            models.ProductionBatchQCRejections.id == rejection_id,
            models.ProductionBatchQCRejections.production_batch_qc_id == inspection_id,
        )
    ).scalar_one_or_none()
    if rejection is None:
        abort(404)

    # A voided rejection cannot be voided again.
    if rejection.voided_at is not None:
        flash("This rejection has already been voided.", "danger")
        return redirect(
            url_for(
                "production_batch_qc_form.initialize_form",
                inspection_id=inspection_id,
            )
        )

    raw_void_reason = (request.form.get("void_reason") or "").strip()
    if not raw_void_reason:
        flash("A void reason is required.", "danger")
        return redirect(
            url_for(
                "production_batch_qc_form.initialize_form",
                inspection_id=inspection_id,
            )
        )
    if len(raw_void_reason) > 255:
        flash("The void reason cannot exceed 255 characters.", "danger")
        return redirect(
            url_for(
                "production_batch_qc_form.initialize_form",
                inspection_id=inspection_id,
            )
        )

    form_url = url_for(
        "production_batch_qc_form.initialize_form", inspection_id=inspection_id
    )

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
            change_summary=f"Rejection {rejection.code} voided on inspection {inspection.code}",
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

    return redirect(form_url)
