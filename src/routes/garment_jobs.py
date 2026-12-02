from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, jsonify, redirect, request, url_for, render_template
from flask_login import login_required
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db

garment_jobs_bp = Blueprint("garment_jobs", __name__)


#========================== REQUEST DATA ===========================
def request_data():
    payload = request.get_json(silent=True)
    if isinstance(payload, dict):
        return payload
    return request.form.to_dict()


#========================== LOCK GARMENT TYPES ===========================
# Lock garment type rows so all sequence changes for each type are serialized.
def lock_garment_types(garment_type_ids):
    for garment_type_id in sorted(set(garment_type_ids)):
        locked_id = db.session.execute(
            db.select(models.GarmentType.id)
            .where(models.GarmentType.id == garment_type_id)
            .with_for_update()
        ).scalar_one_or_none()
        if locked_id is None:
            return False
    return True


#========================== GARMENT JOB SEQUENCE COMPACTION ===========================
# Reassign a garment type's sequence to 1..N without colliding with the unique constraint.
def compact_garment_job_sequence(
    garment_jobs,
    *,
    exclude_audit_ids=(),
    old_values_by_id=None,
):
    garment_jobs = list(garment_jobs)
    excluded_ids = set(exclude_audit_ids)
    if old_values_by_id is None:
        old_values_by_id = {
            garment_job.id: snapshot_record(garment_job)
            for garment_job in garment_jobs
        }

    # Move each current value to a unique temporary negative value first.
    for garment_job in garment_jobs:
        temporary_sequence = -garment_job.id
        if garment_job.sequence_number != temporary_sequence:
            garment_job.sequence_number = temporary_sequence
            db.session.flush()

    # Assign the final contiguous sequence after all old values have been cleared.
    for sequence_number, garment_job in enumerate(garment_jobs, start=1):
        if garment_job.sequence_number != sequence_number:
            garment_job.sequence_number = sequence_number
            db.session.flush()

    # Update timestamps and audit every existing job whose sequence changed.
    for garment_job in garment_jobs:
        if garment_job.id in excluded_ids:
            continue
        old_values = old_values_by_id[garment_job.id]
        if old_values["sequence_number"] == garment_job.sequence_number:
            continue

        garment_job.updated_at = func.current_timestamp()
        db.session.flush()
        db.session.refresh(garment_job)
        write_audit_log(
            db=db,
            record=garment_job,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(garment_job),
            change_summary=(
                f"Garment job {garment_job.id} sequence adjusted to "
                f"{garment_job.sequence_number}"
            ),
        )


#========================== GARMENT JOBS: RETRIEVE FOR TYPE ===========================
# Load jobs for one type in their current sequence order.
def get_garment_jobs_for_type(garment_type_id):
    return db.session.execute(
        db.select(models.GarmentJob)
        .where(models.GarmentJob.garment_type_id == garment_type_id)
        .order_by(
            models.GarmentJob.sequence_number.asc(),
            models.GarmentJob.id.asc(),
        )
        .execution_options(populate_existing=True)
    ).scalars().all()


#=========================== SEND ERROR RESPONSE ===========================
def mutation_error(message, status_code, garment_type_id=None, garment_type_name=None):
    if request.method == "POST" and not request.is_json:
        flash(message, "danger")
        return redirect(
            url_for(
                "garment_jobs.list_garment_jobs",
                garment_type_id=garment_type_id,
                garment_type_name=garment_type_name
            )
        )
    return jsonify(error=message), status_code


#=========================== SEND SUCCESSFUL MUTATION RESPONSE ===========================
def mutation_success(message, *, garment_job=None, status_code=200, garment_type_id=None, garment_type_name=None):
    if request.method == "POST" and not request.is_json:
        flash(message, "success")
        return redirect(
            url_for("garment_jobs.list_garment_jobs", garment_type_id=garment_type_id, garment_type_name=garment_type_name)
        )

    response = {"message": message}

    if garment_job is not None:
        response["garment_job"] = serialize_garment_job(garment_job)

    if garment_type_id is not None:
        response["garment_type_id"] = garment_type_id
    if garment_type_name is not None:
        response["garment_type_name"] = garment_type_name

    return jsonify(response), status_code


#=========================== GARMENT JOB DATA VALIDATION ===========================
def read_garment_job_data(payload, *, existing=None, partial=False):
    values = {}

    def submitted_value(field_name):
        if field_name in payload:
            return payload[field_name]
        if existing is not None and partial:
            return getattr(existing, field_name)
        return None

    # Validate the required garment type foreign key.
    raw_garment_type_id = submitted_value("garment_type_id")
    if isinstance(raw_garment_type_id, bool):
        return None, "garment_type_id must be a valid integer."
    try:
        if isinstance(raw_garment_type_id, float) and not raw_garment_type_id.is_integer():
            raise ValueError
        garment_type_id = (
            int(raw_garment_type_id)
            if raw_garment_type_id not in (None, "")
            else None
        )
    except (TypeError, ValueError):
        return None, "garment_type_id must be a valid integer."

    if garment_type_id is None:
        return None, "garment_type_id is required."
    if db.session.get(models.GarmentType, garment_type_id) is None:
        return None, "The selected garment type does not exist."
    values["garment_type_id"] = garment_type_id

    # Validate the required text name against its VARCHAR(100) column.
    raw_name = submitted_value("name")
    if not isinstance(raw_name, str):
        return None, "Name must be text."
    name = raw_name.strip()
    if not name:
        return None, "Name is required."
    if len(name) > 100:
        return None, "Name must be 100 characters or fewer."
    values["name"] = name

    # sequence_number is required and stored as an SQL integer.
    raw_sequence = submitted_value("sequence_number")
    if raw_sequence in (None, ""):
        return None, "Sequence number is required."
    if isinstance(raw_sequence, bool):
        return None, "Sequence number must be an integer."
    try:
        sequence_number = int(raw_sequence)
    except (TypeError, ValueError):
        return None, "Sequence number must be an integer."
    if isinstance(raw_sequence, float) and not raw_sequence.is_integer():
        return None, "Sequence number must be an integer."
    if not -(2**31) <= sequence_number <= (2**31 - 1):
        return None, "Sequence number is outside the allowed integer range."
    values["sequence_number"] = sequence_number

    # rate_per_unit is NUMERIC(10, 2), non-null, and defaults to zero on create.
    raw_rate = submitted_value("rate_per_unit")
    if raw_rate in (None, ""):
        if existing is not None and partial:
            raw_rate = existing.rate_per_unit
        else:
            raw_rate = "0"
    if isinstance(raw_rate, bool):
        return None, "Rate per unit must be a valid number."
    try:
        rate_per_unit = Decimal(str(raw_rate).strip())
    except (InvalidOperation, ValueError):
        return None, "Rate per unit must be a valid number."

    if not rate_per_unit.is_finite():
        return None, "Rate per unit must be a finite number."
    if abs(rate_per_unit) >= Decimal("100000000"):
        return None, "Rate per unit must fit NUMERIC(10, 2)."
    try:
        rounded_rate = rate_per_unit.quantize(Decimal("0.01"))
    except InvalidOperation:
        return None, "Rate per unit must fit NUMERIC(10, 2)."
    if rounded_rate != rate_per_unit:
        return None, "Rate per unit can have no more than 2 decimal places."
    values["rate_per_unit"] = rounded_rate

    # The SQL description column is TEXT, so accept text without a VARCHAR limit.
    raw_description = submitted_value("description")
    if raw_description is not None and not isinstance(raw_description, str):
        return None, "Description must be text."
    values["description"] = raw_description.strip() or None if isinstance(raw_description, str) else None

    return values, None

#=========================== GARMENT JOB SERIALIZATION ===========================
def serialize_garment_job(garment_job):
    garment_type = db.session.get(models.GarmentType, garment_job.garment_type_id)
    return {
        "id": garment_job.id,
        "garment_type_id": garment_job.garment_type_id,
        "garment_type_name": garment_type.name if garment_type else None,
        "name": garment_job.name,
        "sequence_number": garment_job.sequence_number,
        "rate_per_unit": str(garment_job.rate_per_unit),
        "description": garment_job.description,
        "created_at": garment_job.created_at.isoformat() if garment_job.created_at else None,
        "updated_at": garment_job.updated_at.isoformat() if garment_job.updated_at else None,
    }

#=========================== GARMENT JOBS: LIST, SORT, PAGINATE ===========================
@garment_jobs_bp.get("/garment-jobs")
@login_required
def list_garment_jobs():
    garment_type_id = request.args.get("garment_type_id", type=int)
    garment_type = (
        db.session.get(models.GarmentType, garment_type_id)
        if garment_type_id is not None
        else None
    )
    if garment_type_id is not None and garment_type is None:
        return jsonify(error="Garment type not found."), 404
    garment_type_name = garment_type.name if garment_type else None
    statement = db.select(models.GarmentJob)
    if garment_type_id is not None:
        statement = statement.where(
            models.GarmentJob.garment_type_id == garment_type_id
        )
    statement = statement.order_by(
        models.GarmentJob.sequence_number.asc().nulls_last(),
        models.GarmentJob.id.asc(),
    )
 
    # Retrieve a paginated garment jobs result set.
    pagination = db.paginate(
        statement,
        page=request.args.get("page", 1, type=int),
        per_page=20,
        max_per_page=20,
    )

    # Send garment jobs records and page controls to the template.
    return render_template(
        "garment-jobs.html",
        garment_jobs=pagination.items,
        pagination=pagination,
        garment_type_id=garment_type_id,
        garment_type_name=garment_type_name,
    )


#==================== GARMENT JOBS: REORDER ====================
# Persist the reordered rows on the current page and audit changed sequence values.
@garment_jobs_bp.post("/garment-jobs/reorder")
@login_required
def reorder_garment_jobs():
    garment_type_id = request.args.get("garment_type_id", type=int)
    page = request.args.get("page", 1, type=int)
    if garment_type_id is None or page is None or page < 1:
        return mutation_error("A valid garment type and page are required.", 400)

    garment_type = db.session.get(models.GarmentType, garment_type_id)
    if garment_type is None:
        return mutation_error("Garment type not found.", 404)

    if not lock_garment_types([garment_type_id]):
        return mutation_error("Garment type not found.", 404)

    # Re-read jobs after acquiring the type lock so the submitted order is current.
    all_jobs = get_garment_jobs_for_type(garment_type_id)
    per_page = 20
    start_index = (page - 1) * per_page
    page_jobs = all_jobs[start_index : start_index + per_page]
    if not page_jobs:
        return mutation_error("There are no garment jobs on that page.", 400, garment_type_id)

    try:
        submitted_ids = [int(value) for value in request.form.getlist("ordered_job_ids")]
    except (TypeError, ValueError):
        return mutation_error("The submitted garment job order is invalid.", 400, garment_type_id)

    expected_ids = {job.id for job in page_jobs}
    if len(submitted_ids) != len(set(submitted_ids)) or set(submitted_ids) != expected_ids:
        return mutation_error("The submitted garment job order is stale or incomplete. Reload and try again.", 409, garment_type_id)

    jobs_by_id = {job.id: job for job in page_jobs}
    reordered_page_jobs = [jobs_by_id[job_id] for job_id in submitted_ids]
    if submitted_ids == [job.id for job in page_jobs]:
        flash("No sequence changes were made.", "info")
        return redirect(url_for("garment_jobs.list_garment_jobs", garment_type_id=garment_type_id, page=page))

    old_values_by_id = {job.id: snapshot_record(job) for job in all_jobs}
    reordered_all_jobs = (
        all_jobs[:start_index]
        + reordered_page_jobs
        + all_jobs[start_index + len(page_jobs) :]
    )
    try:
        compact_garment_job_sequence(
            reordered_all_jobs,
            old_values_by_id=old_values_by_id,
        )
        db.session.commit()
        flash("Garment job sequence updated successfully.", "success")
        return redirect(url_for("garment_jobs.list_garment_jobs", garment_type_id=garment_type_id, page=page))
    except IntegrityError:
        db.session.rollback()
        return mutation_error("Could not update the garment job sequence.", 409, garment_type_id)

#==================== GARMENT JOB: CREATE ====================
# Create a garment_job and its audit row in the same transaction.
@garment_jobs_bp.post("/garment-jobs")
@login_required
def create_garment_job():
    payload = request_data()
    if not request.is_json:
        # Browser form submissions use the garment type selected on the parent page.
        garment_type_id = request.args.get("garment_type_id", type=int)
        if garment_type_id is None:
            return mutation_error("A garment type is required.", 400)
        payload["garment_type_id"] = garment_type_id

    values, error = read_garment_job_data(payload)
    if error:
        return mutation_error(error, 400)

    garment_type_id = values["garment_type_id"]
    garment_type = db.session.get(models.GarmentType, garment_type_id)
    garment_type_name = garment_type.name if garment_type else None
    
    if not lock_garment_types([garment_type_id]):
        return mutation_error("The selected garment type does not exist.", 404)

    existing_jobs = get_garment_jobs_for_type(garment_type_id)
    old_values_by_id = {
        existing_job.id: snapshot_record(existing_job)
        for existing_job in existing_jobs
    }
    requested_sequence = values["sequence_number"]
    if not 1 <= requested_sequence <= len(existing_jobs) + 1:
        return mutation_error(
            f"Sequence number must be between 1 and {len(existing_jobs) + 1}.",
            400,
            garment_type_id=garment_type_id,
            garment_type_name=garment_type_name
        )

    try:
        # Clear the old positions before inserting at the requested position.
        for existing_job in existing_jobs:
            existing_job.sequence_number = -existing_job.id
            db.session.flush()

        garment_job = models.GarmentJob(**values)
        db.session.add(garment_job)
        db.session.flush()

        # Move the new row to a temporary unique value before compacting the group.
        garment_job.sequence_number = -garment_job.id
        db.session.flush()

        ordered_jobs = list(existing_jobs)
        ordered_jobs.insert(requested_sequence - 1, garment_job)
        compact_garment_job_sequence(
            ordered_jobs,
            exclude_audit_ids={garment_job.id},
            old_values_by_id=old_values_by_id,
        )

        db.session.refresh(garment_job)
        write_audit_log(
            db=db,
            record=garment_job,
            action="CREATE",
            new_values=snapshot_record(garment_job),
            change_summary=f"Garment job {garment_job.id} created",
        )
        db.session.commit()
        return mutation_success(
            message="Garment job added successfully.",
            garment_job=garment_job,
            status_code=201,
            garment_type_id=garment_type_id,
            garment_type_name=garment_type_name
        )
    
    except IntegrityError:
        db.session.rollback()
        return mutation_error(
            message="Could not create the Garment job.", 
            status_code=409,
            garment_type_id=garment_type_id,
            garment_type_name=garment_type_name
        )


#=========================== GARMENT JOB: UPDATE ==========================
# Update a garment_job; PATCH may send only changed fields, while PUT validates the full record.
@garment_jobs_bp.route(
    "/garment-jobs/<int:garment_job_id>/edit",
    methods=["POST"],
    endpoint="edit_garment_job",
)
@garment_jobs_bp.route(
    "/garment-jobs/<int:garment_job_id>", methods=["PUT", "PATCH"]
)
@login_required
def update_garment_job(garment_job_id):
    garment_job = db.session.get(models.GarmentJob, garment_job_id)
    if garment_job is None:
        return jsonify(error="Garment job not found."), 404

    payload = request_data()
    form_submission = request.method == "POST" and not request.is_json
    if form_submission:
        # The browser modal edits the job within its existing garment type.
        payload["garment_type_id"] = garment_job.garment_type_id

    old_garment_type_id = garment_job.garment_type_id
    old_garment_type = db.session.get(models.GarmentType, old_garment_type_id)
    garment_type_name = old_garment_type.name if old_garment_type else None
    partial = request.method in {"PATCH", "POST"}
    if request.method == "PUT":
        required_fields = (
            "garment_type_id",
            "name",
            "sequence_number",
            "rate_per_unit",
        )
        missing = [field for field in required_fields if field not in payload]
        if missing:
            return mutation_error("PUT requires all garment job fields.", 400)

    values, error = read_garment_job_data(
        payload,
        existing=garment_job,
        partial=partial,
    )
    if error:
        return mutation_error(error, 400, garment_type_id=garment_job.garment_type_id, garment_type_name=garment_type_name)

    new_garment_type_id = values["garment_type_id"]
    if not lock_garment_types(
        [old_garment_type_id, new_garment_type_id]
    ):
        return mutation_error(
            "The selected garment type does not exist.",
            404,
            garment_type_id=garment_type_id,
            garment_type_name=garment_type_name
        )

    # Refresh and lock the job after acquiring its parent type locks.
    db.session.expire(garment_job)
    garment_job = db.session.execute(
        db.select(models.GarmentJob)
        .where(models.GarmentJob.id == garment_job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if garment_job is None:
        return jsonify(error="Garment job not found."), 404
    if garment_job.garment_type_id != old_garment_type_id:
        return mutation_error(
            "The garment job changed while the request was processing. Please try again.",
            409,
            garment_type_id=garment_type_id,
            garment_type_name=garment_type_name
        )

    # Re-read omitted PATCH/POST fields against the freshly locked row.
    values, error = read_garment_job_data(
        payload,
        existing=garment_job,
        partial=partial,
    )
    if error:
        return mutation_error(
            error,
            400,
            garment_type_id=garment_type_id,
            garment_type_name=garment_type_name
        )
    new_garment_type_id = values["garment_type_id"]
    new_garment_type = db.session.get(models.GarmentType, new_garment_type_id)
    new_garment_type_name = new_garment_type.name if new_garment_type else None
    changed_values = {
        field: value
        for field, value in values.items()
        if getattr(garment_job, field) != value
    }
    if not changed_values:
        if form_submission:
            flash("No changes were made.", "info")
            return redirect(
                url_for(
                    "garment_jobs.list_garment_jobs",
                    garment_type_id=garment_job.garment_type_id,
                )
            )
        return jsonify(
            message="No changes were made.",
            garment_job=serialize_garment_job(garment_job),
        ), 200

    old_order = [
        job
        for job in get_garment_jobs_for_type(old_garment_type_id)
        if job.id != garment_job.id
    ]
    if old_garment_type_id == new_garment_type_id:
        new_order = list(old_order)
        max_sequence = len(old_order) + 1
    else:
        new_order = get_garment_jobs_for_type(new_garment_type_id)
        max_sequence = len(new_order) + 1

    requested_sequence = values["sequence_number"]
    if not 1 <= requested_sequence <= max_sequence:
        return mutation_error(
            f"Sequence number must be between 1 and {max_sequence}.",
            400,
            garment_type_id=old_garment_type_id,
            garment_type_name=garment_type_name
        )

    new_order.insert(requested_sequence - 1, garment_job)
    old_values = snapshot_record(garment_job)
    try:
        for field, value in changed_values.items():
            if field not in {"garment_type_id", "sequence_number"}:
                setattr(garment_job, field, value)

        garment_job.updated_at = func.current_timestamp()

        # Move the job out of the way before compacting either affected sequence.
        garment_job.sequence_number = -garment_job.id
        db.session.flush()
        garment_job.garment_type_id = new_garment_type_id
        db.session.flush()

        if old_garment_type_id != new_garment_type_id:
            compact_garment_job_sequence(old_order)
        compact_garment_job_sequence(
            new_order,
            exclude_audit_ids={garment_job.id},
        )

        db.session.flush()
        db.session.refresh(garment_job)
        write_audit_log(
            db=db,
            record=garment_job,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(garment_job),
            change_summary=f"Garment job {garment_job.id} updated",
        )
        db.session.commit()
        return mutation_success(
            message="Garment job updated successfully.", 
            garment_job=garment_job,
            garment_type_id=new_garment_type_id,
            garment_type_name=new_garment_type_name)
    
    except IntegrityError:
        db.session.rollback()
        return mutation_error(
            message="Could not update the Garment job.", 
            status_code=409,
            garment_type_id=old_garment_type_id,
            garment_type_name=garment_type_name)


#==================== GARMENT JOB: DELETE ====================
# Delete a garment_job and record the deletion in the audit log.
@garment_jobs_bp.route(
    "/garment-jobs/<int:garment_job_id>/delete",
    methods=["POST"],
    endpoint="delete_garment_job_form",
)
@garment_jobs_bp.delete("/garment-jobs/<int:garment_job_id>")
@login_required
def delete_garment_job(garment_job_id):
    garment_job = db.session.get(models.GarmentJob, garment_job_id)
    if garment_job is None:
        return mutation_error("Garment job not found.", 404)

    garment_type_id = garment_job.garment_type_id
    garment_type = db.session.get(models.GarmentType, garment_type_id)
    garment_type_name = garment_type.name if garment_type else None

    if not lock_garment_types([garment_type_id]):
        return mutation_error("Garment job not found.", 404)

    # Refresh after waiting for the type lock in case another request changed it.
    db.session.expire(garment_job)
    garment_job = db.session.execute(
        db.select(models.GarmentJob)
        .where(models.GarmentJob.id == garment_job_id)
        .with_for_update()
    ).scalar_one_or_none()
    if garment_job is None:
        return mutation_error("Garment job not found.", 404)
    if garment_job.garment_type_id != garment_type_id:
        return mutation_error(
            "The garment job changed while the request was processing. Please try again.",
            409,
            garment_type_id=garment_type_id,
            garment_type_name=garment_type_name
        )

    ordered_jobs = get_garment_jobs_for_type(garment_type_id)
    old_values = snapshot_record(garment_job)
    try:
        db.session.delete(garment_job)
        db.session.flush()

        # Close the deleted job's sequence gap.
        remaining_jobs = [
            job for job in ordered_jobs if job.id != garment_job_id
        ]
        compact_garment_job_sequence(remaining_jobs)

        write_audit_log(
            db=db,
            record=garment_job,
            action="DELETE",
            old_values=old_values,
            change_summary=f"Garment job {garment_job.id} deleted",
        )
        db.session.commit()
        return mutation_success(
            message="Garment job deleted successfully.",
            garment_type_id=garment_type_id,
            garment_type_name=garment_type_name)
    except IntegrityError:
        db.session.rollback()
        return mutation_error(
            message="Could not delete the Garment job.", 
            status_code=409,
            garment_type_id=garment_type_id,
            garment_type_name=garment_type_name)
