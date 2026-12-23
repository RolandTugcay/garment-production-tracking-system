import json

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    send_from_directory,
    request,
    url_for,
)

from flask_login import current_user, login_required
from pathlib import Path
from datetime import datetime
from sqlalchemy import and_, func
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

def respond_save_failure(message, form_url):
    """On a failed inspection save: AJAX posts get a JSON error so the page
    stays put with user inputs intact; normal posts re-render the form."""
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify({"ok": False, "message": message}), 400
    flash(message, "danger")
    return redirect(form_url)

def respond_save_success(message, target_url):
    """On a successful inspection save: flash the message (it renders as a
    toast on the redirected page via toast-message.html), then hand AJAX
    posts the redirect target as JSON (fetch cannot use Location headers
    directly) or redirect normal posts."""
    flash(message, "success")
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify({"ok": True, "message": message, "redirect_url": target_url})
    return redirect(target_url)

#=========================== FORM CONTEXT HELPERS ===========================
#Purchase order items
def load_po_items_for_batch(batch):
    """Return aggregated purchase order items for the batch's PO with voided_at IS NULL in WHERE."""
    if not batch or batch.purchase_order_id is None:
        return []

    inspected_expr = func.coalesce(
        func.sum(models.ProductionBatchQC.quantity),
        0,
    )
    inspected_qty = inspected_expr.label("inspected_qty")
    rem_qty = (
        models.PurchaseOrderItem.quantity - inspected_expr
    ).label("rem_qty")

    stmt = (
        db.select(
            models.PurchaseOrderItem.id,
            models.PurchaseOrderItem.style_name,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.size,
            models.PurchaseOrderItem.quantity.label("po_item_qty"),
            inspected_qty,
            rem_qty,
        )
        .select_from(models.ProductionBatch)
        .join(
            models.PurchaseOrderItem,
            (models.ProductionBatch.purchase_order_id
            == models.PurchaseOrderItem.purchase_order_id)
            & (models.ProductionBatch.item_code == models.PurchaseOrderItem.code),
        )
        .outerjoin(
            models.ProductionBatchQC,
            (models.ProductionBatchQC.purchase_order_item_id
            == models.PurchaseOrderItem.id)
            & (models.ProductionBatchQC.voided_at.is_(None))
            & (models.ProductionBatchQC.type == "Initial"),
        )
        .where(
            models.PurchaseOrderItem.purchase_order_id == batch.purchase_order_id,
            models.ProductionBatch.id == batch.id,
        )
        .group_by(
            models.PurchaseOrderItem.id,
            models.PurchaseOrderItem.style_name,
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.code,
            models.PurchaseOrderItem.size,
            models.PurchaseOrderItem.quantity,
        )
        .order_by(
            models.PurchaseOrderItem.color,
            models.PurchaseOrderItem.size,
        )
    )

    return db.session.execute(stmt).all()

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

# All rejections (voided and non-voided) for the inspection being edited,
# each with its saved job assignments (ProductionBatchQCRejectionJobs).
def load_rejections_for_inspection(inspection_id):
    voided_by_user = aliased(models.User)
    voided_by_worker = aliased(models.Worker)
    void_request_by_user = aliased(models.User)
    void_request_by_worker = aliased(models.Worker)
    rows = db.session.execute(
        db.select(
            models.ProductionBatchQCRejections,
            voided_by_user.username.label('voided_username'),
            voided_by_worker.first_name.label('voided_by_first_name'),
            voided_by_worker.last_name.label('voided_by_last_name'),
            void_request_by_user.username.label('void_request_username'),
            void_request_by_worker.first_name.label('void_request_by_first_name'),
            void_request_by_worker.last_name.label('void_request_by_last_name'),
        ).outerjoin(
            voided_by_user,
            models.ProductionBatchQCRejections.voided_by_user_id == voided_by_user.id
        ).outerjoin(
            voided_by_worker,
            voided_by_user.worker_id == voided_by_worker.id
        ).outerjoin(
            void_request_by_user,
            models.ProductionBatchQCRejections.void_request_by_user_id == void_request_by_user.id
        ).outerjoin(
            void_request_by_worker,
            void_request_by_user.worker_id == void_request_by_worker.id
        ).where(
            models.ProductionBatchQCRejections.production_batch_qc_id == inspection_id,
        ).order_by(
            models.ProductionBatchQCRejections.id.asc(),
        )
    ).all()

    # Flatten into dicts so the template can access voided fields directly
    result = []
    for row in rows:
        rejection, voided_username, voided_first_name, voided_last_name, void_request_username, void_request_first_name, void_request_last_name = row
        result.append({
            "rejection": rejection,
            "jobs": load_rejection_jobs(rejection.id),
            "voided_username": voided_username,
            "voided_by_first_name": voided_first_name,
            "voided_by_last_name": voided_last_name,
            "void_request_username": void_request_username,
            "void_request_by_first_name": void_request_first_name,
            "void_request_by_last_name": void_request_last_name,
        })
    return result


def load_rejection_jobs(rejection_id):
    """Saved job assignments for one rejection, with worker/job display data
    and void attribution flattened per assignment."""
    voided_by_user = aliased(models.User)
    voided_by_worker = aliased(models.Worker)
    void_request_by_user = aliased(models.User)
    void_request_by_worker = aliased(models.Worker)
    rows = db.session.execute(
        db.select(
            models.ProductionBatchQCRejectionJobs,
            models.Worker,
            models.WorkerClass.code.label("worker_class_code"),
            models.GarmentJob,
            voided_by_user.username.label('voided_username'),
            voided_by_worker.first_name.label('voided_by_first_name'),
            voided_by_worker.last_name.label('voided_by_last_name'),
            void_request_by_user.username.label('void_request_username'),
            void_request_by_worker.first_name.label('void_request_by_first_name'),
            void_request_by_worker.last_name.label('void_request_by_last_name'),
        ).join(
            models.Worker,
            models.ProductionBatchQCRejectionJobs.worker_id == models.Worker.id
        ).join(
            models.WorkerClass,
            models.Worker.worker_class_id == models.WorkerClass.id
        ).join(
            models.GarmentJob,
            models.ProductionBatchQCRejectionJobs.garment_job_id == models.GarmentJob.id
        ).outerjoin(
            voided_by_user,
            models.ProductionBatchQCRejectionJobs.voided_by_user_id == voided_by_user.id
        ).outerjoin(
            voided_by_worker,
            voided_by_user.worker_id == voided_by_worker.id
        ).outerjoin(
            void_request_by_user,
            models.ProductionBatchQCRejectionJobs.void_request_by_user_id == void_request_by_user.id
        ).outerjoin(
            void_request_by_worker,
            void_request_by_user.worker_id == void_request_by_worker.id
        ).where(
            models.ProductionBatchQCRejectionJobs.rejection_id == rejection_id,
        ).order_by(
            models.ProductionBatchQCRejectionJobs.id.asc(),
        )
    ).all()

    jobs = []
    for row in rows:
        (job, worker, worker_class_code, garment_job,
         voided_username, voided_first_name, voided_last_name,
         void_request_username, void_request_first_name, void_request_last_name) = row
        jobs.append({
            "job": job,
            "worker": worker,
            "worker_class_code": worker_class_code,
            "garment_job": garment_job,
            "voided_username": voided_username,
            "voided_by_first_name": voided_first_name,
            "voided_by_last_name": voided_last_name,
            "void_request_username": void_request_username,
            "void_request_by_first_name": void_request_first_name,
            "void_request_by_last_name": void_request_last_name,
        })
    return jobs


def get_parent_inspection_rejection_workers_and_jobs(inspection_id):
    """Return unique (worker, garment_job) pairs from an inspection's open
    (non-voided) rejections' job assignments, for the reinspection form."""
    rows = db.session.execute(
        db.select(
            models.ProductionBatchQCRejectionJobs.worker_id,
            models.ProductionBatchQCRejectionJobs.garment_job_id,
            models.Worker,
            models.GarmentJob,
            models.WorkerClass.code.label("worker_class_code"),
        ).join(
            models.ProductionBatchQCRejections,
            models.ProductionBatchQCRejectionJobs.rejection_id == models.ProductionBatchQCRejections.id
        ).join(
            models.Worker,
            models.ProductionBatchQCRejectionJobs.worker_id == models.Worker.id
        ).join(
            models.GarmentJob,
            models.ProductionBatchQCRejectionJobs.garment_job_id == models.GarmentJob.id
        ).join(
            models.WorkerClass,
            models.Worker.worker_class_id == models.WorkerClass.id
        ).where(
            models.ProductionBatchQCRejections.production_batch_qc_id == inspection_id,
            models.ProductionBatchQCRejections.voided_at.is_(None),
        ).order_by(
            models.Worker.code.asc(),
            models.GarmentJob.sequence_number.asc(),
        )
    ).all()

    # Deduplicate by (worker_id, garment_job_id)
    seen = set()
    workers = []
    garment_jobs = []
    for worker_id, garment_job_id, worker, garment_job, worker_class_code in rows:
        key = (worker_id, garment_job_id)
        if key in seen:
            continue
        seen.add(key)
        workers.append((worker, worker_class_code))
        garment_jobs.append(garment_job)
    return workers, garment_jobs


#=========================== REJECTIONS PAYLOAD VALIDATION ===========================
def validate_rejections_payload(batch):
    """Parse and validate the submitted new_rejections JSON payload.

    Returns (validated_rejections, None) on success, or (None, error_message)
    when the payload is unreadable or one of the rejections fails validation.
    """
    try:
        submitted_rejections = json.loads(request.form.get("new_rejections", "[]"))
    except (TypeError, json.JSONDecodeError):
        return None, "The rejections could not be read. Please try again."

    if not isinstance(submitted_rejections, list):
        return None, "The rejections could not be read. Please try again."

    validated_rejections = []
    for index, rejection_data in enumerate(submitted_rejections, start=1):
        if not isinstance(rejection_data, dict):
            return None, f"Rejection {index} is invalid."

        raw_rejection_quantity = str(rejection_data.get("quantity") or "").strip()
        rejection_notes = str(rejection_data.get("notes") or "").strip() or None
        assignments = rejection_data.get("jobs") or []

        if not isinstance(assignments, list):
            return None, f"Rejection {index} has an invalid job assignment list."

        try:
            rejection_quantity = int(raw_rejection_quantity)
        except ValueError:
            return None, f"Rejection {index} has an invalid quantity."

        if rejection_quantity < 1:
            return None, f"Rejection {index} quantity must be at least 1."

        if rejection_notes and len(rejection_notes) > 255:
            return None, f"Rejection {index} notes cannot exceed 255 characters."

        # A rejection must have at least one job assignment.
        if not assignments:
            return None, f"Rejection {index} requires at least one job assignment."

        validated_assignments = []
        for job_index, assignment in enumerate(assignments, start=1):
            if not isinstance(assignment, dict):
                return None, f"Rejection {index} job assignment {job_index} is invalid."

            raw_worker_id = str(assignment.get("worker_id") or "").strip()
            raw_garment_job_id = str(assignment.get("garment_job_id") or "").strip()
            reason = str(assignment.get("reason") or "").strip() or None

            if not raw_worker_id or not raw_garment_job_id:
                return None, (
                    f"Rejection {index} job assignment {job_index} "
                    "needs a worker and a job."
                )

            try:
                worker_id = int(raw_worker_id)
                garment_job_id = int(raw_garment_job_id)
            except ValueError:
                return None, (
                    f"Rejection {index} job assignment {job_index} "
                    "has an invalid worker or job."
                )

            if db.session.get(models.Worker, worker_id) is None:
                return None, (
                    f"Rejection {index} job assignment {job_index} "
                    "has an invalid worker."
                )

            garment_job = db.session.get(models.GarmentJob, garment_job_id)
            if (
                garment_job is None
                or garment_job.garment_type_id != batch.garment_type_id
            ):
                return None, (
                    f"Rejection {index} job assignment {job_index} "
                    "has an invalid job for this batch."
                )

            if reason and len(reason) > 50:
                return None, (
                    f"Rejection {index} job assignment {job_index} reason "
                    "cannot exceed 50 characters."
                )

            validated_assignments.append(
                {
                    "worker_id": worker_id,
                    "garment_job_id": garment_job_id,
                    "reason": reason,
                }
            )

        validated_rejections.append(
            {
                "quantity": rejection_quantity,
                "notes": rejection_notes,
                "jobs": validated_assignments,
            }
        )

    return validated_rejections, None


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

    # Failure returns stay on the form (inputs retained); success renders the
    # saved inspection's own form page.
    form_url = url_for(
        "production_batch_qc_form.new_production_batch_qc_form",
        production_batch_id=production_batch_id,
    )

    # --- Inspection field validation ---
    raw_po_item_id = (request.form.get("purchase_order_item_id") or "").strip()
    raw_quantity = (request.form.get("quantity") or "").strip()
    notes = (request.form.get("notes") or "").strip() or None

    try:
        purchase_order_item_id = int(raw_po_item_id)
        quantity = int(raw_quantity)
    except ValueError:
        return respond_save_failure(
            "A valid color — size line and quantity are required.", form_url
        )

    po_item = db.session.get(models.PurchaseOrderItem, purchase_order_item_id)
    if (
        po_item is None
        or po_item.purchase_order_id != batch.purchase_order_id
        or quantity < 1
        or quantity > po_item.quantity
    ):
        return respond_save_failure(
            "The color — size line or quantity is invalid for this batch.", form_url
        )

    if notes and len(notes) > 255:
        return respond_save_failure(
            "Notes cannot exceed 255 characters.", form_url
        )

    # --- Submitted rejections (bulk insert payload, may be empty) ---
    validated_rejections, rejection_error = validate_rejections_payload(batch)
    if rejection_error is not None:
        return respond_save_failure(rejection_error, form_url)

    # Rejection quantities may not exceed the inspected quantity.
    total_rejected = sum(r["quantity"] for r in validated_rejections)
    if total_rejected > quantity:
        return respond_save_failure(
            "The total rejected quantity cannot exceed the inspected quantity.",
            form_url,
        )

    # --- Insert as a single transaction ---
    # The codes embed the row ids, so rows are flushed first to get their
    # database-assigned ids, then their codes are set — all before commit.
    inspection = models.ProductionBatchQC(
        production_batch_id=batch.id,
        inspected_by_user_id=current_user.id,
        purchase_order_item_id=purchase_order_item_id,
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
    new_rejection_jobs = []
    for rejection_data in validated_rejections:
        rejection = models.ProductionBatchQCRejections(
            production_batch_qc_id=inspection.id,
            quantity=rejection_data["quantity"],
            notes=rejection_data["notes"],
        )
        new_rejections.append(rejection)
        for job_data in rejection_data["jobs"]:
            new_rejection_jobs.append(models.ProductionBatchQCRejectionJobs(
                rejection=rejection,
                worker_id=job_data["worker_id"],
                garment_job_id=job_data["garment_job_id"],
                reason=job_data["reason"],
            ))
    db.session.add_all(new_rejections)
    db.session.flush()  # assigns each rejection.id

    for rejection in new_rejections:
        rejection.code = build_rejection_code(rejection.id)

    if new_rejection_jobs:
        db.session.add_all(new_rejection_jobs)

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
        for rejection_job in new_rejection_jobs:
            write_audit_log(
                db=db,
                record=rejection_job,
                action="CREATE",
                old_values=None,
                new_values=snapshot_record(rejection_job),
                change_summary=f"Job assignment added to rejection {rejection_job.rejection.code}",
            )
        db.session.commit()
        return respond_save_success(
            "Inspection saved successfully.",
            url_for(
                "production_batch_qc_form.initialize_form",
                inspection_id=inspection.id,
            ),
        )
    except IntegrityError as error:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error saving inspection for batch %s", production_batch_id
        )
        return respond_save_failure(
            "Could not save the inspection because a database constraint was violated.",
            form_url,
        )
    except Exception as error:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to save inspection for batch %s: %s", production_batch_id, error
        )
        return respond_save_failure(f"Could not save the inspection: {error}", form_url)


#=========================== REINSPECTION HELPERS ===========================
def get_open_rejected_quantity(inspection_id):
    """Total non-voided rejected quantity for an inspection."""
    return db.session.scalar(
        db.select(
            func.coalesce(func.sum(models.ProductionBatchQCRejections.quantity), 0)
        ).where(
            models.ProductionBatchQCRejections.production_batch_qc_id == inspection_id,
            models.ProductionBatchQCRejections.voided_at.is_(None),
        )
    )


def redirect_for_batch(batch):
    return url_for(
        "production_batch_qc.list_production_batch_qc",
        production_batch_id=batch.id,
    )


def clear_parent_reinspection_link(inspection):
    """When a re-inspection is voided, clear the parent's reinspection_qc_id
    so the parent's open rejections can be re-inspected again. Updates the
    parent and writes its audit log; returns the parent (or None if the
    voided inspection is not a re-inspection)."""
    parent = db.session.scalar(
        db.select(models.ProductionBatchQC).where(
            models.ProductionBatchQC.reinspection_qc_id == inspection.id
        )
    )
    if parent is None:
        return None

    parent_old_values = snapshot_record(parent)
    parent.reinspection_qc_id = None
    write_audit_log(
        db=db,
        record=parent,
        action="UPDATE",
        old_values=parent_old_values,
        new_values=snapshot_record(parent),
        change_summary=(
            f"Reinspection {inspection.code} of inspection {parent.code} voided;"
            f" inspection {parent.code} can be re-inspected again"
        ),
    )
    return parent


#=========================== REINSPECTION (FORM) ===========================
@production_batch_qc_form_bp.get("/inspections/<int:inspection_id>/reinspect")
@login_required
def reinspect_form(inspection_id):
    """Render the QC form as a re-inspection of the given inspection.

    The form behaves like a new inspection with control changes: the PO item
    is locked to the parent's color — size line, and the quantity is locked to
    the parent's open (non-voided) rejected quantity.
    """
    parent = db.session.get(models.ProductionBatchQC, inspection_id)
    if parent is None:
        abort(404)

    batch = db.session.get(models.ProductionBatch, parent.production_batch_id)
    if batch is None:
        abort(404)

    list_url = redirect_for_batch(batch)

    # A voided inspection cannot be re-inspected.
    if parent.voided_at is not None:
        flash("A voided inspection cannot be re-inspected.", "danger")
        return redirect(list_url)

    # An inspection can only be re-inspected once.
    if parent.reinspection_qc_id is not None:
        flash("This inspection has already been re-inspected.", "danger")
        return redirect(list_url)

    rejected_qty = get_open_rejected_quantity(parent.id)
    if rejected_qty < 1:
        flash("This inspection has no open rejections to re-inspect.", "danger")
        return redirect(list_url)

    po_items = load_po_items_for_batch(batch)

    # For reinspection, limit workers and garment jobs to those used in the
    # parent inspection's open (non-voided) rejections.
    reinspection_workers, reinspection_garment_jobs = get_parent_inspection_rejection_workers_and_jobs(parent.id)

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
        reinspection={
            "parent": parent,
            "po_item_id": parent.purchase_order_item_id,
            "rejected_qty": rejected_qty,
        },
        po_items=po_items,
        workers=reinspection_workers,
        garment_jobs=reinspection_garment_jobs,
        garment_type_image=garment_type_image,
    )


#=========================== REINSPECTION (SAVE) ===========================
@production_batch_qc_form_bp.post("/inspections/<int:inspection_id>/reinspect")
@login_required
def save_reinspection(inspection_id):
    """Insert the re-inspection with its submitted rejections and link it to
    the parent inspection via reinspection_qc_id."""
    parent = db.session.get(models.ProductionBatchQC, inspection_id)
    if parent is None:
        abort(404)

    batch = db.session.get(models.ProductionBatch, parent.production_batch_id)
    if batch is None:
        abort(404)

    list_url = redirect_for_batch(batch)

    # Failure returns stay on the reinspection form (inputs retained); success
    # renders the saved re-inspection's own form page.
    form_url = url_for(
        "production_batch_qc_form.reinspect_form", inspection_id=parent.id
    )

    # A voided inspection cannot be re-inspected.
    if parent.voided_at is not None:
        flash("A voided inspection cannot be re-inspected.", "danger")
        return redirect(list_url)

    # An inspection can only be re-inspected once.
    if parent.reinspection_qc_id is not None:
        flash("This inspection has already been re-inspected.", "danger")
        return redirect(list_url)

    rejected_qty = get_open_rejected_quantity(parent.id)
    if rejected_qty < 1:
        flash("This inspection has no open rejections to re-inspect.", "danger")
        return redirect(list_url)

    # --- Inspection field validation ---
    notes = (request.form.get("notes") or "").strip() or None

    if notes and len(notes) > 255:
        return respond_save_failure(
            "Notes cannot exceed 255 characters.", form_url
        )

    # The PO item and quantity are fixed by the parent inspection (their form
    # fields are disabled and therefore not submitted): the re-inspection
    # covers the parent's color — size line and its open rejected quantity.
    purchase_order_item_id = parent.purchase_order_item_id
    quantity = rejected_qty

    # --- Submitted rejections (bulk insert payload, may be empty) ---
    validated_rejections, rejection_error = validate_rejections_payload(batch)
    if rejection_error is not None:
        return respond_save_failure(rejection_error, form_url)

    # Rejection quantities may not exceed the re-inspected quantity.
    total_rejected = sum(r["quantity"] for r in validated_rejections)
    if total_rejected > quantity:
        return respond_save_failure(
            "The total rejected quantity cannot exceed the re-inspected quantity.",
            form_url,
        )

    # --- Insert as a single transaction ---
    # The codes embed the row ids, so rows are flushed first to get their
    # database-assigned ids, then their codes are set — all before commit.
    inspection = models.ProductionBatchQC(
        production_batch_id=batch.id,
        inspected_by_user_id=current_user.id,
        purchase_order_item_id=purchase_order_item_id,
        type="Reinspection",
        quantity=quantity,
        notes=notes,
        inspected_at=datetime.now(),
    )
    db.session.add(inspection)
    db.session.flush()  # assigns inspection.id

    inspection_code = build_inspection_code(inspection.id)
    inspection.code = inspection_code

    new_rejections = []
    new_rejection_jobs = []
    for rejection_data in validated_rejections:
        rejection = models.ProductionBatchQCRejections(
            production_batch_qc_id=inspection.id,
            quantity=rejection_data["quantity"],
            notes=rejection_data["notes"],
        )
        new_rejections.append(rejection)
        for job_data in rejection_data["jobs"]:
            new_rejection_jobs.append(models.ProductionBatchQCRejectionJobs(
                rejection=rejection,
                worker_id=job_data["worker_id"],
                garment_job_id=job_data["garment_job_id"],
                reason=job_data["reason"],
            ))
    db.session.add_all(new_rejections)
    db.session.flush()  # assigns each rejection.id

    for rejection in new_rejections:
        rejection.code = build_rejection_code(rejection.id)

    if new_rejection_jobs:
        db.session.add_all(new_rejection_jobs)

    try:
        # Link the parent inspection to this re-inspection.
        parent_old_values = snapshot_record(parent)
        parent.reinspection_qc_id = inspection.id
        write_audit_log(
            db=db,
            record=parent,
            action="UPDATE",
            old_values=parent_old_values,
            new_values=snapshot_record(parent),
            change_summary=f"Inspection {parent.code} re-inspected by {inspection_code}",
        )

        write_audit_log(
            db=db,
            record=inspection,
            action="CREATE",
            old_values=None,
            new_values=snapshot_record(inspection),
            change_summary=f"Reinspection {inspection_code} added to batch {batch.code}",
        )
        for rejection in new_rejections:
            write_audit_log(
                db=db,
                record=rejection,
                action="CREATE",
                old_values=None,
                new_values=snapshot_record(rejection),
                change_summary=f"Rejection {rejection.code} added to reinspection {inspection_code}",
            )
        for rejection_job in new_rejection_jobs:
            write_audit_log(
                db=db,
                record=rejection_job,
                action="CREATE",
                old_values=None,
                new_values=snapshot_record(rejection_job),
                change_summary=f"Job assignment added to rejection {rejection_job.rejection.code}",
            )
        db.session.commit()
        return respond_save_success(
            "Reinspection saved successfully.",
            url_for(
                "production_batch_qc_form.initialize_form",
                inspection_id=inspection.id,
            ),
        )
    except IntegrityError as error:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error saving reinspection of inspection %s", inspection_id
        )
        return respond_save_failure(
            "Could not save the reinspection because a database constraint was violated.",
            form_url,
        )
    except Exception as error:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to save reinspection of inspection %s: %s", inspection_id, error
        )
        return respond_save_failure(f"Could not save the reinspection: {error}", form_url)


#=========================== ADD REJECTIONS TO EXISTING INSPECTION ===========================
@production_batch_qc_form_bp.post(
    "/inspections/<int:inspection_id>/add-rejections"
)
@login_required
def add_rejections(inspection_id):
    """Inspector-only: append new rejections (with job assignments) to a saved,
    not-yet-reinspected inspection. Validates quantity cap and ownership."""
    inspection = db.session.get(models.ProductionBatchQC, inspection_id)
    if inspection is None:
        abort(404)

    # Only the inspector can add rejections to their own inspection.
    if inspection.inspected_by_user_id != current_user.id:
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "message": "You can only add rejections to your own inspections."}), 403
        flash("You can only add rejections to your own inspections.", "danger")
        return redirect(url_for("production_batch_qc_form.initialize_form", inspection_id=inspection_id))

    # Inspection must not have been re-inspected yet.
    if inspection.reinspection_qc_id is not None:
        form_url = url_for("production_batch_qc_form.initialize_form", inspection_id=inspection_id)
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "message": "This inspection has already been re-inspected; no further rejections can be added."}), 400
        flash("This inspection has already been re-inspected; no further rejections can be added.", "danger")
        return redirect(form_url)

    # Also prevent adding if inspection is voided (though voiding stays unchanged).
    if inspection.voided_at is not None:
        form_url = url_for("production_batch_qc_form.initialize_form", inspection_id=inspection_id)
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "message": "A voided inspection cannot have rejections added."}), 400
        flash("A voided inspection cannot have rejections added.", "danger")
        return redirect(form_url)

    batch = db.session.get(models.ProductionBatch, inspection.production_batch_id)
    if batch is None:
        abort(404)

    form_url = url_for("production_batch_qc_form.initialize_form", inspection_id=inspection_id)

    # Parse and validate submitted rejections payload.
    validated_rejections, rejection_error = validate_rejections_payload(batch)
    if rejection_error is not None:
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "message": rejection_error}), 400
        return respond_save_failure(rejection_error, form_url)

    # Quantity cap: total new rejections cannot exceed remaining open quantity.
    open_rejected = get_open_rejected_quantity(inspection.id)
    available = inspection.quantity - open_rejected
    total_new = sum(r["quantity"] for r in validated_rejections)
    if total_new > available:
        msg = f"The total rejected quantity cannot exceed the available quantity ({available})."
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "message": msg}), 400
        return respond_save_failure(msg, form_url)

    # Insert as a single transaction.
    new_rejections = []
    new_rejection_jobs = []
    for rejection_data in validated_rejections:
        rejection = models.ProductionBatchQCRejections(
            production_batch_qc_id=inspection.id,
            quantity=rejection_data["quantity"],
            notes=rejection_data["notes"],
        )
        new_rejections.append(rejection)
        for job_data in rejection_data["jobs"]:
            new_rejection_jobs.append(models.ProductionBatchQCRejectionJobs(
                rejection=rejection,
                worker_id=job_data["worker_id"],
                garment_job_id=job_data["garment_job_id"],
                reason=job_data["reason"],
            ))
    db.session.add_all(new_rejections)
    db.session.flush()  # assigns each rejection.id

    for rejection in new_rejections:
        rejection.code = build_rejection_code(rejection.id)

    if new_rejection_jobs:
        db.session.add_all(new_rejection_jobs)

    try:
        write_audit_log(
            db=db,
            record=inspection,
            action="UPDATE",
            old_values=snapshot_record(inspection),
            new_values=snapshot_record(inspection),
            change_summary=f"Added {len(new_rejections)} rejection(s) to inspection {inspection.code}",
        )
        for rejection in new_rejections:
            write_audit_log(
                db=db,
                record=rejection,
                action="CREATE",
                old_values=None,
                new_values=snapshot_record(rejection),
                change_summary=f"Rejection {rejection.code} added to inspection {inspection.code}",
            )
        for rejection_job in new_rejection_jobs:
            write_audit_log(
                db=db,
                record=rejection_job,
                action="CREATE",
                old_values=None,
                new_values=snapshot_record(rejection_job),
                change_summary=f"Job assignment added to rejection {rejection_job.rejection.code}",
            )
        db.session.commit()

        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({
                "ok": True,
                "message": f"Added {len(new_rejections)} rejection(s) successfully.",
                "redirect_url": url_for("production_batch_qc_form.initialize_form", inspection_id=inspection.id)
            })
        flash(f"Added {len(new_rejections)} rejection(s) successfully.", "success")
        return redirect(url_for("production_batch_qc_form.initialize_form", inspection_id=inspection.id))

    except IntegrityError as error:
        db.session.rollback()
        current_app.logger.exception("Integrity error adding rejections to inspection %s", inspection_id)
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "message": "Could not add rejections because a database constraint was violated."}), 400
        return respond_save_failure("Could not add rejections because a database constraint was violated.", form_url)
    except Exception as error:
        db.session.rollback()
        current_app.logger.exception("Failed to add rejections to inspection %s: %s", inspection_id, error)
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "message": f"Could not add rejections: {error}"}), 400
        return respond_save_failure(f"Could not add rejections: {error}", form_url)


#=========================== VOID REJECTION: REQUEST (ROLE "USER") / DIRECT VOID (MANAGER OWN) ===========================
@production_batch_qc_form_bp.post(
    "/inspections/<int:inspection_id>/rejections/<int:rejection_id>/request-void"
)
@login_required
def request_void_rejection(inspection_id, rejection_id):
    """Role "User": flag a persisted rejection for void approval by a Manager.
    Role "Manager" on their own inspection: void directly (no pending state)."""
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

    form_url = url_for(
        "production_batch_qc_form.initialize_form", inspection_id=inspection_id
    )

    # A voided rejection cannot be requested for voiding.
    if rejection.voided_at is not None:
        flash("This rejection has already been voided.", "danger")
        return redirect(form_url)

    # Users may only request voids on their own inspections.
    if current_user.role == "User" and inspection.inspected_by_user_id != current_user.id:
        flash("You can only request a void on your own inspections.", "danger")
        return redirect(form_url)

    # Managers can only void their own inspections directly; they cannot
    # request voids on other users' inspections.
    if current_user.role == "Manager" and inspection.inspected_by_user_id != current_user.id:
        flash("Managers can only void their own inspections directly.", "danger")
        return redirect(form_url)

    # An inspection that already has a re-inspection cannot be void-requested.
    if inspection.reinspection_qc_id is not None:
        flash("This inspection has already been re-inspected and cannot be voided.", "danger")
        return redirect(form_url)

    # A pending request cannot be duplicated.
    if rejection.void_request_by_user_id is not None:
        flash("A void request for this rejection is already pending approval.", "danger")
        return redirect(form_url)

    raw_void_request_reason = (request.form.get("void_request_reason") or "").strip()
    if not raw_void_request_reason:
        flash("A void request reason is required.", "danger")
        return redirect(form_url)
    if len(raw_void_request_reason) > 255:
        flash("The void request reason cannot exceed 255 characters.", "danger")
        return redirect(form_url)

    # All job assignments linked to this rejection (cascade targets).
    job_assignments = db.session.execute(
        db.select(models.ProductionBatchQCRejectionJobs).where(
            models.ProductionBatchQCRejectionJobs.rejection_id == rejection.id
        )
    ).scalars().all()

    try:
        old_values = snapshot_record(rejection)

        if current_user.role == "Manager":
            # Manager on their own inspection: void directly — the cascade
            # voids every linked job assignment with the same reason.
            rejection.voided_by_user_id = current_user.id
            rejection.voided_at = datetime.now()
            rejection.void_reason = raw_void_request_reason
            for job in job_assignments:
                job.voided_by_user_id = current_user.id
                job.voided_at = datetime.now()
                job.void_reason = raw_void_request_reason
                job.void_request_by_user_id = None
                job.void_request_reason = None
                job.void_requested_at = None
                write_audit_log(
                    db=db,
                    record=job,
                    action="UPDATE",
                    old_values=snapshot_record(job),
                    new_values=None,
                    change_summary=f"Job assignment {job.id} voided (cascade from rejection {rejection.code})",
                )
            write_audit_log(
                db=db,
                record=rejection,
                action="UPDATE",
                old_values=old_values,
                new_values=snapshot_record(rejection),
                change_summary=f"Rejection {rejection.code} voided by manager on inspection {inspection.code}",
            )
            db.session.commit()
            flash("Rejection voided successfully.", "success")
        else:
            # User: create void request for manager approval
            rejection.void_request_by_user_id = current_user.id
            rejection.void_request_reason = raw_void_request_reason
            rejection.void_requested_at = datetime.now()
            write_audit_log(
                db=db,
                record=rejection,
                action="UPDATE",
                old_values=old_values,
                new_values=snapshot_record(rejection),
                change_summary=f"Void requested for rejection {rejection.code} on inspection {inspection.code}",
            )
            db.session.commit()
            flash("Void request submitted. A manager will need to approve it.", "success")

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error requesting void for rejection %s", rejection_id
        )
        flash(
            "Could not submit the void request because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to request void for rejection %s", rejection_id
        )
        flash("Could not submit the void request.", "danger")

    return redirect(form_url)


#=========================== VOID REJECTION: APPROVE (ROLE "MANAGER") ===========================
@production_batch_qc_form_bp.post(
    "/inspections/<int:inspection_id>/rejections/<int:rejection_id>/void"
)
@login_required
def void_rejection(inspection_id, rejection_id):
    """Role "Manager": approve a pending void request, or void a rejection on
    their own inspection directly — in both cases mark the rejection as
    voided with the reason from the modal."""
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

    # Only Managers approve; a void request must be pending.
    if current_user.role != "Manager":
        flash("Only a manager can approve a void request.", "danger")
        return redirect(
            url_for(
                "production_batch_qc_form.initialize_form",
                inspection_id=inspection_id,
            )
        )

    # A void request must be pending — except for a Manager voiding a
    # rejection on their own inspection directly (the front end POSTs there
    # without a prior request).
    manager_own_direct_void = (
        current_user.role == "Manager"
        and rejection.void_request_by_user_id is None
        and inspection.inspected_by_user_id == current_user.id
    )
    if rejection.void_request_by_user_id is None and not manager_own_direct_void:
        flash("No void request is pending for this rejection.", "danger")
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

    # All job assignments linked to this rejection (cascade targets).
    job_assignments = db.session.execute(
        db.select(models.ProductionBatchQCRejectionJobs).where(
            models.ProductionBatchQCRejectionJobs.rejection_id == rejection.id
        )
    ).scalars().all()

    try:
        old_values = snapshot_record(rejection)
        rejection.voided_by_user_id = current_user.id
        rejection.voided_at = datetime.now()
        rejection.void_reason = raw_void_reason
        for job in job_assignments:
            job.voided_by_user_id = current_user.id
            job.voided_at = datetime.now()
            job.void_reason = raw_void_reason
            job.void_request_by_user_id = None
            job.void_request_reason = None
            job.void_requested_at = None
            write_audit_log(
                db=db,
                record=job,
                action="UPDATE",
                old_values=snapshot_record(job),
                new_values=None,
                change_summary=f"Job assignment {job.id} voided (cascade from rejection {rejection.code})",
            )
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


#=========================== VOID REJECTION: REJECT (ROLE "MANAGER") ===========================
@production_batch_qc_form_bp.post(
    "/inspections/<int:inspection_id>/rejections/<int:rejection_id>/reject-void"
)
@login_required
def reject_void_rejection(inspection_id, rejection_id):
    """Role "Manager": reject a pending void request — clear the request
    fields and return the rejection to its active state."""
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

    # A voided rejection cannot have its void request rejected (it's already voided).
    if rejection.voided_at is not None:
        flash("This rejection has already been voided.", "danger")
        return redirect(
            url_for(
                "production_batch_qc_form.initialize_form",
                inspection_id=inspection_id,
            )
        )

    # Only Managers can reject void requests.
    if current_user.role != "Manager":
        flash("Only a manager can reject a void request.", "danger")
        return redirect(
            url_for(
                "production_batch_qc_form.initialize_form",
                inspection_id=inspection_id,
            )
        )

    # A void request must be pending to be rejected.
    if rejection.void_request_by_user_id is None:
        flash("No void request is pending for this rejection.", "danger")
        return redirect(
            url_for(
                "production_batch_qc_form.initialize_form",
                inspection_id=inspection_id,
            )
        )

    form_url = url_for(
        "production_batch_qc_form.initialize_form", inspection_id=inspection_id
    )

    # All job assignments linked to this rejection (cascade targets).
    job_assignments = db.session.execute(
        db.select(models.ProductionBatchQCRejectionJobs).where(
            models.ProductionBatchQCRejectionJobs.rejection_id == rejection.id
        )
    ).scalars().all()

    try:
        old_values = snapshot_record(rejection)
        rejection.void_request_by_user_id = None
        rejection.void_request_reason = None
        rejection.void_requested_at = None
        for job in job_assignments:
            job.void_request_by_user_id = None
            job.void_request_reason = None
            job.void_requested_at = None
            write_audit_log(
                db=db,
                record=job,
                action="UPDATE",
                old_values=snapshot_record(job),
                new_values=None,
                change_summary=f"Void request cleared (cascade from rejection {rejection.code})",
            )
        write_audit_log(
            db=db,
            record=rejection,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(rejection),
            change_summary=f"Void request rejected for rejection {rejection.code} on inspection {inspection.code}",
        )
        db.session.commit()
        flash("Void request rejected. The rejection remains active.", "success")

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error rejecting void request for rejection %s", rejection_id
        )
        flash(
            "Could not reject the void request because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to reject void request for rejection %s", rejection_id
        )
        flash("Could not reject the void request.", "danger")

    return redirect(form_url)


#=========================== VOID JOB ASSIGNMENT: REQUEST / DIRECT VOID ===========================
def _load_rejection_job(inspection_id, job_id):
    """Fetch a saved job assignment and verify it belongs to the inspection."""
    return db.session.execute(
        db.select(models.ProductionBatchQCRejectionJobs)
        .join(
            models.ProductionBatchQCRejections,
            models.ProductionBatchQCRejectionJobs.rejection_id == models.ProductionBatchQCRejections.id,
        ).where(
            models.ProductionBatchQCRejectionJobs.id == job_id,
            models.ProductionBatchQCRejections.production_batch_qc_id == inspection_id,
        )
    ).scalar_one_or_none()


def _cascade_void_rejection_if_all_jobs_voided(rejection_job, user_id, void_reason):
    """When every job assignment of a rejection is voided, void the parent
    rejection too (same transaction, no commit). Returns True when the parent
    was voided by this call."""
    rejection = db.session.get(
        models.ProductionBatchQCRejections, rejection_job.rejection_id
    )
    if rejection is None or rejection.voided_at is not None:
        return False

    remaining = db.session.scalar(
        db.select(func.count(models.ProductionBatchQCRejectionJobs.id)).where(
            models.ProductionBatchQCRejectionJobs.rejection_id == rejection.id,
            models.ProductionBatchQCRejectionJobs.voided_at.is_(None),
        )
    )
    if remaining and remaining > 0:
        return False

    old_values = snapshot_record(rejection)
    rejection.voided_by_user_id = user_id
    rejection.voided_at = datetime.now()
    rejection.void_reason = void_reason
    write_audit_log(
        db=db,
        record=rejection,
        action="UPDATE",
        old_values=old_values,
        new_values=snapshot_record(rejection),
        change_summary=(
            f"Rejection {rejection.code} voided (all job assignments voided)"
        ),
    )
    return True


@production_batch_qc_form_bp.post(
    "/inspections/<int:inspection_id>/rejection-jobs/<int:job_id>/request-void"
)
@login_required
def request_void_rejection_job(inspection_id, job_id):
    """Role "User": flag a persisted job assignment for void approval by a
    Manager. Role "Manager" on their own inspection: void directly."""
    inspection = db.session.get(models.ProductionBatchQC, inspection_id)
    if inspection is None:
        abort(404)

    rejection_job = _load_rejection_job(inspection_id, job_id)
    if rejection_job is None:
        abort(404)

    form_url = url_for(
        "production_batch_qc_form.initialize_form", inspection_id=inspection_id
    )

    if rejection_job.voided_at is not None:
        flash("This job assignment has already been voided.", "danger")
        return redirect(form_url)

    if current_user.role == "User" and inspection.inspected_by_user_id != current_user.id:
        flash("You can only request a void on your own inspections.", "danger")
        return redirect(form_url)

    if current_user.role == "Manager" and inspection.inspected_by_user_id != current_user.id:
        flash("Managers can only void their own inspections directly.", "danger")
        return redirect(form_url)

    if rejection_job.void_request_by_user_id is not None:
        flash("A void request for this job assignment is already pending approval.", "danger")
        return redirect(form_url)

    raw_void_request_reason = (request.form.get("void_request_reason") or "").strip()
    if not raw_void_request_reason:
        flash("A void request reason is required.", "danger")
        return redirect(form_url)
    if len(raw_void_request_reason) > 255:
        flash("The void request reason cannot exceed 255 characters.", "danger")
        return redirect(form_url)

    try:
        old_values = snapshot_record(rejection_job)

        if current_user.role == "Manager":
            rejection_job.voided_by_user_id = current_user.id
            rejection_job.voided_at = datetime.now()
            rejection_job.void_reason = raw_void_request_reason
            write_audit_log(
                db=db,
                record=rejection_job,
                action="UPDATE",
                old_values=old_values,
                new_values=snapshot_record(rejection_job),
                change_summary=f"Job assignment {rejection_job.id} voided by manager on inspection {inspection.code}",
            )
            parent_voided = _cascade_void_rejection_if_all_jobs_voided(
                rejection_job, current_user.id, raw_void_request_reason
            )
            db.session.commit()
            flash("Job assignment voided successfully.", "success")
            if parent_voided:
                flash(
                    "All job assignments are voided — the parent rejection was voided too.",
                    "info",
                )
        else:
            rejection_job.void_request_by_user_id = current_user.id
            rejection_job.void_request_reason = raw_void_request_reason
            rejection_job.void_requested_at = datetime.now()
            write_audit_log(
                db=db,
                record=rejection_job,
                action="UPDATE",
                old_values=old_values,
                new_values=snapshot_record(rejection_job),
                change_summary=f"Void requested for job assignment {rejection_job.id} on inspection {inspection.code}",
            )
            db.session.commit()
            flash("Void request submitted. A manager will need to approve it.", "success")

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error requesting void for job assignment %s", job_id
        )
        flash(
            "Could not submit the void request because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to request void for job assignment %s", job_id
        )
        flash("Could not submit the void request.", "danger")

    return redirect(form_url)


@production_batch_qc_form_bp.post(
    "/inspections/<int:inspection_id>/rejection-jobs/<int:job_id>/void"
)
@login_required
def void_rejection_job(inspection_id, job_id):
    """Role "Manager": approve a pending void request on a job assignment, or
    void one on their own inspection directly."""
    inspection = db.session.get(models.ProductionBatchQC, inspection_id)
    if inspection is None:
        abort(404)

    rejection_job = _load_rejection_job(inspection_id, job_id)
    if rejection_job is None:
        abort(404)

    form_url = url_for(
        "production_batch_qc_form.initialize_form", inspection_id=inspection_id
    )

    if rejection_job.voided_at is not None:
        flash("This job assignment has already been voided.", "danger")
        return redirect(form_url)

    if current_user.role != "Manager":
        flash("Only a manager can approve a void request.", "danger")
        return redirect(form_url)

    manager_own_direct_void = (
        current_user.role == "Manager"
        and rejection_job.void_request_by_user_id is None
        and inspection.inspected_by_user_id == current_user.id
    )
    if rejection_job.void_request_by_user_id is None and not manager_own_direct_void:
        flash("No void request is pending for this job assignment.", "danger")
        return redirect(form_url)

    raw_void_reason = (request.form.get("void_reason") or "").strip()
    if not raw_void_reason:
        flash("A void reason is required.", "danger")
        return redirect(form_url)
    if len(raw_void_reason) > 255:
        flash("The void reason cannot exceed 255 characters.", "danger")
        return redirect(form_url)

    try:
        old_values = snapshot_record(rejection_job)
        rejection_job.voided_by_user_id = current_user.id
        rejection_job.voided_at = datetime.now()
        rejection_job.void_reason = raw_void_reason
        write_audit_log(
            db=db,
            record=rejection_job,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(rejection_job),
            change_summary=f"Job assignment {rejection_job.id} voided on inspection {inspection.code}",
        )
        parent_voided = _cascade_void_rejection_if_all_jobs_voided(
            rejection_job, current_user.id, raw_void_reason
        )
        db.session.commit()
        flash("Job assignment voided successfully.", "success")
        if parent_voided:
            flash(
                "All job assignments are voided — the parent rejection was voided too.",
                "info",
            )

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error voiding job assignment %s", job_id
        )
        flash(
            "Could not void the job assignment because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to void job assignment %s", job_id)
        flash("Could not void the job assignment.", "danger")

    return redirect(form_url)


@production_batch_qc_form_bp.post(
    "/inspections/<int:inspection_id>/rejection-jobs/<int:job_id>/reject-void"
)
@login_required
def reject_void_rejection_job(inspection_id, job_id):
    """Role "Manager": reject a pending void request on a job assignment."""
    inspection = db.session.get(models.ProductionBatchQC, inspection_id)
    if inspection is None:
        abort(404)

    rejection_job = _load_rejection_job(inspection_id, job_id)
    if rejection_job is None:
        abort(404)

    form_url = url_for(
        "production_batch_qc_form.initialize_form", inspection_id=inspection_id
    )

    if rejection_job.voided_at is not None:
        flash("This job assignment has already been voided.", "danger")
        return redirect(form_url)

    if current_user.role != "Manager":
        flash("Only a manager can reject a void request.", "danger")
        return redirect(form_url)

    if rejection_job.void_request_by_user_id is None:
        flash("No void request is pending for this job assignment.", "danger")
        return redirect(form_url)

    try:
        old_values = snapshot_record(rejection_job)
        rejection_job.void_request_by_user_id = None
        rejection_job.void_request_reason = None
        rejection_job.void_requested_at = None
        write_audit_log(
            db=db,
            record=rejection_job,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(rejection_job),
            change_summary=f"Void request rejected for job assignment {rejection_job.id} on inspection {inspection.code}",
        )
        db.session.commit()
        flash("Void request rejected. The job assignment remains active.", "success")

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error rejecting void request for job assignment %s", job_id
        )
        flash(
            "Could not reject the void request because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to reject void request for job assignment %s", job_id
        )
        flash("Could not reject the void request.", "danger")

    return redirect(form_url)


#=========================== VOID INSPECTION ===========================
@production_batch_qc_form_bp.post("/inspections/<int:inspection_id>/request-void")
@login_required
def request_void_inspection(inspection_id):
    """Role "User": flag an inspection for void approval by a Manager.
    Role "Manager" on their own inspection: void directly (no pending state)."""
    inspection = db.session.get(models.ProductionBatchQC, inspection_id)
    if inspection is None:
        abort(404)

    batch = db.session.get(models.ProductionBatch, inspection.production_batch_id)
    if batch is None:
        abort(404)

    list_url = url_for(
        "production_batch_qc.list_production_batch_qc",
        production_batch_id=batch.id,
    )

    # A voided inspection cannot be requested for voiding.
    if inspection.voided_at is not None:
        flash("This inspection has already been voided.", "danger")
        return redirect(list_url)

    # Users may only request voids on their own inspections.
    if current_user.role == "User" and inspection.inspected_by_user_id != current_user.id:
        flash("You can only request a void on your own inspections.", "danger")
        return redirect(list_url)

    # Managers can only void their own inspections directly; they cannot
    # request voids on other users' inspections.
    if current_user.role == "Manager" and inspection.inspected_by_user_id != current_user.id:
        flash("Managers can only void their own inspections directly.", "danger")
        return redirect(list_url)

    # An inspection that already has a re-inspection cannot be void-requested.
    if inspection.reinspection_qc_id is not None:
        flash("This inspection has already been re-inspected and cannot be voided.", "danger")
        return redirect(list_url)

    # A pending request cannot be duplicated (only relevant for Users).
    if inspection.void_request_by_user_id is not None:
        flash("A void request for this inspection is already pending approval.", "danger")
        return redirect(list_url)

    raw_void_request_reason = (request.form.get("void_request_reason") or "").strip()
    if not raw_void_request_reason:
        flash("A void request reason is required.", "danger")
        return redirect(list_url)
    if len(raw_void_request_reason) > 255:
        flash("The void request reason cannot exceed 255 characters.", "danger")
        return redirect(list_url)

    try:
        old_values = snapshot_record(inspection)

        if current_user.role == "Manager":
            # Manager on their own inspection: void directly (cascades to rejections)
            inspection.voided_by_user_id = current_user.id
            inspection.voided_at = datetime.now()
            inspection.void_reason = raw_void_request_reason
            write_audit_log(
                db=db,
                record=inspection,
                action="UPDATE",
                old_values=old_values,
                new_values=snapshot_record(inspection),
                change_summary=f"Inspection {inspection.code} voided by manager on batch {batch.code}",
            )

            # If this voided inspection is itself a re-inspection, clear the
            # parent's link so the parent can be re-inspected again.
            clear_parent_reinspection_link(inspection)

            # Cascade: void every rejection on this inspection that is not already voided.
            open_rejections = db.session.scalars(
                db.select(models.ProductionBatchQCRejections).where(
                    models.ProductionBatchQCRejections.production_batch_qc_id == inspection.id,
                    models.ProductionBatchQCRejections.voided_at.is_(None),
                )
            ).all()

            for rejection in open_rejections:
                rejection_old_values = snapshot_record(rejection)
                rejection.voided_by_user_id = current_user.id
                rejection.voided_at = inspection.voided_at
                rejection.void_reason = raw_void_request_reason
                write_audit_log(
                    db=db,
                    record=rejection,
                    action="UPDATE",
                    old_values=rejection_old_values,
                    new_values=snapshot_record(rejection),
                    change_summary=(
                        f"Rejection {rejection.code} voided with inspection {inspection.code}"
                    ),
                )

            db.session.commit()
            flash("Inspection voided successfully.", "success")
        else:
            # User: create void request for manager approval
            inspection.void_request_by_user_id = current_user.id
            inspection.void_request_reason = raw_void_request_reason
            inspection.void_requested_at = datetime.now()
            write_audit_log(
                db=db,
                record=inspection,
                action="UPDATE",
                old_values=old_values,
                new_values=snapshot_record(inspection),
                change_summary=f"Void requested for inspection {inspection.code} on batch {batch.code}",
            )
            db.session.commit()
            flash("Void request submitted. A manager will need to approve it.", "success")

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error requesting void for inspection %s", inspection_id
        )
        flash(
            "Could not submit the void request because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to request void for inspection %s", inspection_id
        )
        flash("Could not submit the void request.", "danger")

    return redirect(list_url)


@production_batch_qc_form_bp.post("/inspections/<int:inspection_id>/void")
@login_required
def void_inspection(inspection_id):
    """Role "Manager": approve a pending void request, or void their own
    inspection directly — in both cases mark the inspection, and all of its
    non-voided rejections, as voided."""
    inspection = db.session.get(models.ProductionBatchQC, inspection_id)
    if inspection is None:
        abort(404)

    batch = db.session.get(models.ProductionBatch, inspection.production_batch_id)
    if batch is None:
        abort(404)

    list_url = url_for(
        "production_batch_qc.list_production_batch_qc",
        production_batch_id=batch.id,
    )

    # A voided inspection cannot be voided again.
    if inspection.voided_at is not None:
        flash("This inspection has already been voided.", "danger")
        return redirect(list_url)

    # Only Managers approve; a void request must be pending.
    if current_user.role != "Manager":
        flash("Only a manager can approve a void request.", "danger")
        return redirect(list_url)

    # A void request must be pending — except for a Manager voiding their own
    # inspection directly (the front end POSTs there without a prior request).
    manager_own_direct_void = (
        current_user.role == "Manager"
        and inspection.void_request_by_user_id is None
        and inspection.inspected_by_user_id == current_user.id
    )
    if inspection.void_request_by_user_id is None and not manager_own_direct_void:
        flash("No void request is pending for this inspection.", "danger")
        return redirect(list_url)

    raw_void_reason = (request.form.get("void_reason") or "").strip()
    if not raw_void_reason:
        flash("A void reason is required.", "danger")
        return redirect(list_url)
    if len(raw_void_reason) > 255:
        flash("The void reason cannot exceed 255 characters.", "danger")
        return redirect(list_url)

    try:
        old_values = snapshot_record(inspection)
        inspection.voided_by_user_id = current_user.id
        inspection.voided_at = datetime.now()
        inspection.void_reason = raw_void_reason
        write_audit_log(
            db=db,
            record=inspection,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(inspection),
            change_summary=f"Inspection {inspection.code} voided on batch {batch.code}",
        )

        # If this voided inspection is itself a re-inspection, clear the
        # parent's link so the parent can be re-inspected again.
        clear_parent_reinspection_link(inspection)

        # Cascade: void every rejection on this inspection that is not already voided.
        open_rejections = db.session.scalars(
            db.select(models.ProductionBatchQCRejections).where(
                models.ProductionBatchQCRejections.production_batch_qc_id == inspection.id,
                models.ProductionBatchQCRejections.voided_at.is_(None),
            )
        ).all()

        for rejection in open_rejections:
            rejection_old_values = snapshot_record(rejection)
            rejection.voided_by_user_id = current_user.id
            rejection.voided_at = inspection.voided_at
            rejection.void_reason = raw_void_reason
            write_audit_log(
                db=db,
                record=rejection,
                action="UPDATE",
                old_values=rejection_old_values,
                new_values=snapshot_record(rejection),
                change_summary=(
                    f"Rejection {rejection.code} voided with inspection {inspection.code}"
                ),
            )

        db.session.commit()
        flash("Inspection voided successfully.", "success")

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error voiding inspection %s", inspection_id
        )
        flash(
            "Could not void the inspection because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed to void inspection %s", inspection_id)
        flash("Could not void the inspection.", "danger")

    return redirect(list_url)


#=========================== VOID INSPECTION: REJECT (ROLE "MANAGER") ===========================
@production_batch_qc_form_bp.post("/inspections/<int:inspection_id>/reject-void")
@login_required
def reject_void_inspection(inspection_id):
    """Role "Manager": reject a pending void request — clear the request
    fields and return the inspection to its active state."""
    inspection = db.session.get(models.ProductionBatchQC, inspection_id)
    if inspection is None:
        abort(404)

    batch = db.session.get(models.ProductionBatch, inspection.production_batch_id)
    if batch is None:
        abort(404)

    list_url = url_for(
        "production_batch_qc.list_production_batch_qc",
        production_batch_id=batch.id,
    )

    # A voided inspection cannot have its void request rejected (it's already voided).
    if inspection.voided_at is not None:
        flash("This inspection has already been voided.", "danger")
        return redirect(list_url)

    # Only Managers can reject void requests.
    if current_user.role != "Manager":
        flash("Only a manager can reject a void request.", "danger")
        return redirect(list_url)

    # A void request must be pending to be rejected.
    if inspection.void_request_by_user_id is None:
        flash("No void request is pending for this inspection.", "danger")
        return redirect(list_url)

    try:
        old_values = snapshot_record(inspection)
        inspection.void_request_by_user_id = None
        inspection.void_request_reason = None
        inspection.void_requested_at = None
        write_audit_log(
            db=db,
            record=inspection,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(inspection),
            change_summary=f"Void request rejected for inspection {inspection.code} on batch {batch.code}",
        )
        db.session.commit()
        flash("Void request rejected. The inspection remains active.", "success")

    except IntegrityError:
        db.session.rollback()
        current_app.logger.exception(
            "Integrity error rejecting void request for inspection %s", inspection_id
        )
        flash(
            "Could not reject the void request because a database constraint was violated.",
            "danger",
        )
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Failed to reject void request for inspection %s", inspection_id
        )
        flash("Could not reject the void request.", "danger")

    return redirect(list_url)
