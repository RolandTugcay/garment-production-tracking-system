#=========================== IMPORTS AND DEPENDENCIES ===========================
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import login_required
from pathlib import Path
from sqlalchemy import String, cast, func, or_
from sqlalchemy.exc import IntegrityError
from uuid import uuid4
from werkzeug.utils import secure_filename

import src.models as models
from src.audit import snapshot_record, write_audit_log
from src.extensions import db


#=========================== BLUEPRINT AND CONSTANTS ===========================
garment_types_bp = Blueprint("garment_types", __name__)

GARMENT_TYPE_STATUSES = {"Active", "Inactive"}
GARMENT_TYPE_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
PROJECT_ROOT = Path(__file__).resolve().parents[2]
GARMENT_TYPE_IMAGE_DIRECTORY = PROJECT_ROOT / "static" / "images" / "garment_icons"
GARMENT_TYPE_UPLOAD_DIRECTORY = PROJECT_ROOT / "static" / "images" / "uploads" / "garment_icons"


def save_garment_type_image(uploaded_file):
    """Validate and store a local JPEG or PNG upload outside the built-in gallery."""
    if uploaded_file is None or not uploaded_file.filename:
        return None, None

    safe_name = secure_filename(uploaded_file.filename)
    extension = Path(safe_name).suffix.lower()
    uploaded_file.stream.seek(0)
    signature = uploaded_file.stream.read(8)
    uploaded_file.stream.seek(0)

    is_png = extension == ".png" and signature == b"\x89PNG\r\n\x1a\n"
    is_jpeg = extension in {".jpg", ".jpeg"} and signature.startswith(b"\xff\xd8\xff")
    if not (is_png or is_jpeg):
        return None, "Choose a valid JPEG or PNG image."

    stored_name = f"{uuid4().hex}{extension}"
    destination = GARMENT_TYPE_UPLOAD_DIRECTORY / stored_name

    try:
        GARMENT_TYPE_UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)
        uploaded_file.save(destination)
    except OSError:
        return None, "The garment type image could not be saved."

    return f"images/uploads/garment_icons/{stored_name}", None


def resolve_garment_type_image(source, default_filename=None, uploaded_file=None):
    """Resolve a selected built-in image or store a local upload."""
    if source == "none":
        return None, None

    if source == "default":
        filename = (default_filename or "").strip()

        # An open gallery with no thumbnail chosen simply means "no image".
        if not filename:
            return None, None

        if (
            not filename
            or Path(filename).name != filename
            or secure_filename(filename) != filename
            or Path(filename).suffix.lower() not in GARMENT_TYPE_IMAGE_EXTENSIONS
            or not (GARMENT_TYPE_IMAGE_DIRECTORY / filename).is_file()
        ):
            return None, "Choose a valid built-in garment type image."
        return f"images/garment_icons/{filename}", None

    if source == "upload":
        if uploaded_file is None or not uploaded_file.filename:
            return None, None
        return save_garment_type_image(uploaded_file)

    return None, "Choose a valid image source."


def remove_garment_type_image(stored_image):
    """Remove an uploaded image without ever deleting a built-in gallery image."""
    if not stored_image:
        return

    static_root = (PROJECT_ROOT / "static").resolve()
    upload_directory = (static_root / "uploads" / "garment_icons").resolve()
    stored_path = Path(stored_image)

    if stored_path.is_absolute():
        resolved_path = stored_path.resolve()
    elif len(stored_path.parts) == 1:
        resolved_path = (upload_directory / stored_path.name).resolve()
    else:
        resolved_path = (static_root / stored_path).resolve()

    if resolved_path.is_relative_to(upload_directory) and resolved_path.is_file():
        try:
            resolved_path.unlink(missing_ok=True)
        except OSError:
            current_app.logger.exception("Could not remove garment type image %s", resolved_path)

#=========================== GARMENT TYPES LIST, SEARCH, SORT, PAGINATE ===========================
@garment_types_bp.get("/garment_types")
@login_required
def list_garment_types():

    # Read and normalize search options from the query string.
    search_query = (request.args.get("q", "", type=str) or "").strip()[:100]
    search_field = (
        request.args.get("search_field", "all_fields", type=str)
        or "all_fields"
    ).strip()

    # Map searchable field names to their database columns.
    search_columns = {
        "code": models.GarmentType.code,
        "name": models.GarmentType.name,
        "description": models.GarmentType.description,
        "created_at": cast(models.GarmentType.created_at, String),
        "updated_at": cast(models.GarmentType.updated_at, String),
    }

    # Fall back to searching all fields if the requested field is invalid.
    if search_field != "all_fields" and search_field not in search_columns:
        search_field = "all_fields"

    # Build the base garment type query.
    statement = db.select(models.GarmentType)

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
        "id": models.GarmentType.id,
        "code": models.GarmentType.code,
        "name": models.GarmentType.name,
        "description": models.GarmentType.description,
        "created_at": models.GarmentType.created_at,
        "updated_at": models.GarmentType.updated_at,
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
    statement = statement.order_by(order_by, models.GarmentType.id.asc())

    # Retrieve a paginated garment type result set.
    pagination = db.paginate(
        statement,
        page=request.args.get("page", 1, type=int),
        per_page=10,
        max_per_page=50,
    )

    # Find which garment_types on this page are referenced by garment job.
    garment_type_ids = [garment_type.id for garment_type in pagination.items]
    used_garment_type_ids = set()

    if garment_type_ids:
        used_garment_type_ids = set(
            db.session.execute(
                db.select(models.GarmentJob.garment_type_id)
                .where(models.GarmentJob.garment_type_id.in_(garment_type_ids))
                .distinct()
            ).scalars()
        )

    # List approved JPEG and PNG files available in the built-in image gallery.
    default_garment_type_images = sorted(
        image_path.name
        for image_path in GARMENT_TYPE_IMAGE_DIRECTORY.iterdir()
        if image_path.is_file()
        and image_path.suffix.lower() in GARMENT_TYPE_IMAGE_EXTENSIONS
    ) if GARMENT_TYPE_IMAGE_DIRECTORY.is_dir() else []

    # Send garment type records and page controls to the template.
    return render_template(
        "garment-types.html",
        garment_types=pagination.items,
        pagination=pagination,
        search_query=search_query,
        search_field=search_field,
        sort_by=sort_by,
        sort_direction=sort_direction,
        used_garment_type_ids=used_garment_type_ids,
        default_garment_type_images=default_garment_type_images,
    )


#=========================== GARMENT TYPES READ AND VALIDATE FORM ===========================
def read_garment_type_form(garment_type_id=None):
    # Read and normalize values submitted by the garment type form.
    code = (request.form.get("code") or "").strip()
    name = (request.form.get("name") or "").strip()
    status = (request.form.get("status") or "").strip()
    description = (request.form.get("description") or "").strip() or None

    # Garment type codes are required only when creating a garment_type.
    if garment_type_id is None:
        if not code:
            return None, "Garment type code is required."
        if len(code) > 10:
            return None, "Garment type code must be 10 characters or fewer."

    # Validate the garment type name.
    if not name:
        return None, "Garment type name is required."
    if len(name) > 50:
        return None, "Garment type name must be 50 characters or fewer."

    # Validate the selected status.
    if status not in GARMENT_TYPE_STATUSES:
        return None, "Select a valid customer status."

    # Check whether another garment type already uses the submitted code.
    if garment_type_id is None:
        code_query = db.select(models.GarmentType.id).where(
            models.GarmentType.code == code
        )
        if db.session.execute(code_query).scalar_one_or_none() is not None:
            return None, "A garment type with this code already exists."

    # Check whether another garment type already uses the submitted code.
    if garment_type_id is None:
        name_query = db.select(models.GarmentType.id).where(
            models.GarmentType.name == name
        )
        if db.session.execute(name_query).scalar_one_or_none() is not None:
            return None, "A garment type with this name already exists."

    # Return the code for creates and editable fields only for updates.
    if garment_type_id is None:
        return {
            "code": code,
            "name": name,
            "status":status,
            "description": description
        }, None

    return {
        "name": name,
        "status":status,
        "description": description
    }, None


#=========================== GARMENT TYPES CREATE ===========================
@garment_types_bp.post("/garment_types")
@login_required
def create_garment_type():
    # Validate and extract submitted garment type values.
    values, error = read_garment_type_form()

    if error:
        flash(error, "danger")
        return redirect(url_for("garment_types.list_garment_types"))

    # Resolve the selected built-in image or validate and store a local upload.
    image_source = (request.form.get("image_source") or "none").strip()
    image_path, image_error = resolve_garment_type_image(
        image_source,
        request.form.get("default_image"),
        request.files.get("image"),
    )
    if image_error:
        flash(image_error, "danger")
        return redirect(url_for("garment_types.list_garment_types"))
    values["image"] = image_path
    uploaded_image_path = image_path if image_source == "upload" else None

    # Construct a garment type model from the validated values.
    garment_type = models.GarmentType(**values)

    try:
        # Insert and refresh the garment type.
        db.session.add(garment_type)
        db.session.flush()
        db.session.refresh(garment_type)

        # Record the CREATE action in the audit log.
        write_audit_log(
            db=db,
            record=garment_type,
            action="CREATE",
            new_values=snapshot_record(garment_type),
            change_summary=f"Garment type {garment_type.code} created",
        )

        # Commit the garment type and audit row together.
        db.session.commit()
        flash("Garment type added successfully.", "success")
    except IntegrityError:
        # Roll back both operations when database constraints fail.
        db.session.rollback()
        if uploaded_image_path:
            remove_garment_type_image(uploaded_image_path)
        flash(
            "Could not save the garment type. Check that the garment type name and code are unique.",
            "danger",
        )

    return redirect(url_for("garment_types.list_garment_types"))


#=========================== GARMENT TYPES EDIT ===========================
@garment_types_bp.post("/garment_types/<int:garment_type_id>/edit")
@login_required
def edit_garment_type(garment_type_id):
    # Load the garment type or return 404 if it does not exist.
    garment_type = db.session.get(models.GarmentType, garment_type_id)
    if garment_type is None:
        abort(404)

    # Validate and extract submitted values.
    values, error = read_garment_type_form(garment_type_id=garment_type_id)

    if error:
        flash(error, "danger")
        return redirect(url_for("garment_types.list_garment_types"))

    # Keep the current image unless a different source was explicitly selected
    # AND a gallery thumbnail or upload file was actually chosen.
    image_source = (request.form.get("image_source") or "keep").strip()
    default_image = (request.form.get("default_image") or "").strip()
    uploaded_image_path = None
    image_untouched = (
        image_source in {"default", "upload"}
        and not default_image
        and not (request.files.get("image") and request.files["image"].filename)
    )
    if image_source != "keep" and not image_untouched:
        new_image_path, image_error = resolve_garment_type_image(
            image_source,
            request.form.get("default_image"),
            request.files.get("image"),
        )
        if image_error:
            flash(image_error, "danger")
            return redirect(url_for("garment_types.list_garment_types"))
        values["image"] = new_image_path
        if image_source == "upload":
            uploaded_image_path = new_image_path

    # Compare editable fields before touching updated_at or writing an audit row.
    changed_values = {
        field: value
        for field, value in values.items()
        if getattr(garment_type, field) != value
    }

    # Stop without changing anything when no editable field is different.
    if not changed_values:
        flash("No changes were made.", "info")
        return redirect(url_for("garment_types.list_garment_types"))

    # Capture the original values for the audit log.
    old_values = snapshot_record(garment_type)
    old_image_path = garment_type.image

    # Apply only the fields that changed.
    for field, value in changed_values.items():
        setattr(garment_type, field, value)

    # Refresh updated_at because the table default only applies on insert.
    garment_type.updated_at = db.func.current_timestamp()

    try:
        # Flush and refresh so audit values include the final database state.
        db.session.flush()
        db.session.refresh(garment_type)

        # Record the UPDATE action with old and new values.
        write_audit_log(
            db=db,
            record=garment_type,
            action="UPDATE",
            old_values=old_values,
            new_values=snapshot_record(garment_type),
            change_summary=f"Garment type {garment_type.code} updated",
        )

        # Commit the garment type update and audit row together.
        db.session.commit()
        if (
            image_source != "keep"
            and not image_untouched
            and old_image_path != values.get("image")
        ):
            remove_garment_type_image(old_image_path)
        flash("Garment type updated successfully.", "success")
    except IntegrityError:
        # Roll back all changes when database constraints fail.
        db.session.rollback()
        if uploaded_image_path:
            remove_garment_type_image(uploaded_image_path)
        flash(
            "Could not update the garment type. Check that the garment type name is unique.",
            "danger",
        )

    return redirect(url_for("garment_types.list_garment_types"))


#=========================== GARMENT TYPES DELETE ===========================
@garment_types_bp.post("/garment_types/<int:garment_type_id>/delete")
@login_required
def delete_garment_type(garment_type_id):
    # Load the garment type or return 404 if it does not exist.
    garment_type = db.session.get(models.GarmentType, garment_type_id)
    if garment_type is None:
        abort(404)

    # Check whether the garment type is referenced by an existing garment job template.
    has_job_templates = db.session.execute(
        db.select(models.GarmentJob.id)
        .where(models.GarmentJob.garment_type_id == garment_type_id)
        .limit(1)
    ).scalar_one_or_none()

    if has_job_templates is not None:
        flash(
            "This garment type has job templates and cannot be deleted.",
            "danger",
        )
        return redirect(url_for("garment_types.list_garment_types"))

    # Capture original values for the DELETE audit row.
    old_values = snapshot_record(garment_type)

    try:
        # Remove the garment type and record the DELETE action.
        db.session.delete(garment_type)

        write_audit_log(
            db=db,
            record=garment_type,
            action="DELETE",
            old_values=old_values,
            change_summary=f"Garment type {garment_type.code} deleted",
        )

        # Commit the deletion and audit row together.
        db.session.commit()
        flash("Garment type deleted successfully.", "success")
    except IntegrityError:
        # Roll back the deletion if it conflicts with database references.
        db.session.rollback()
        flash(
            "This garment type is referenced by another record and cannot be deleted.",
            "danger",
        )

    return redirect(url_for("garment_types.list_garment_types"))
