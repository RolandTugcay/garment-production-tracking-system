#=========================== IMPORTS AND DEPENDENCIES ===========================
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import func

import src.models as models
import src.models_snap as models_snap
from src.audit import snapshot_record, write_audit_log
from src.extensions import db


#=========================== BLUEPRINT AND CONSTANTS ===========================
purchase_order_completion_bp = Blueprint("purchase_order_completion", __name__)

# User roles allowed to complete a purchase order.
PO_COMPLETION_ALLOWED_ROLES = ("Manager",)


#=========================== USER NAME RESOLUTION ===========================
def _load_display_names():
    """Return {user_id: display_name} resolving users through workers.

    Display name is 'CODE: First Last' when a worker is linked, otherwise
    the username is used as a fallback. Frozen at completion time.
    """
    rows = db.session.execute(
        db.select(
            models.User.id,
            models.User.username,
            models.Worker.code,
            models.Worker.first_name,
            models.Worker.last_name,
        )
        .outerjoin(
            models.Worker,
            models.User.worker_id == models.Worker.id,
        )
    ).all()

    display_names = {}
    for user_id, username, worker_code, first_name, last_name in rows:
        if first_name or last_name:
            display_names[user_id] = f"{worker_code}: {first_name} {last_name}"
        else:
            display_names[user_id] = username
    return display_names


#=========================== MASTER DATA LOOKUPS ===========================
def _load_garment_type_lookup():
    """Return {garment_type_id: (id, code, name)} for frozen name columns."""
    garment_types = db.session.execute(
        db.select(models.GarmentType)
    ).scalars().all()
    return {
        garment_type.id: (garment_type.id, garment_type.code, garment_type.name)
        for garment_type in garment_types
    }


#=========================== SNAPSHOT BUILDERS ===========================
def _snapshot_purchase_order(purchase_order, customer, display_names):
    return models_snap.PurchaseOrderSnap(
        purchase_order_id=purchase_order.id,
        customer_id=purchase_order.customer_id,
        customer_code=customer.code if customer else None,
        customer_name=customer.name if customer else None,
        created_by_user_id=purchase_order.created_by_user_id,
        created_by=display_names.get(purchase_order.created_by_user_id),
        po_number=purchase_order.po_number,
        order_date=purchase_order.order_date,
        due_date=purchase_order.due_date,
        status=purchase_order.status,
        notes=purchase_order.notes,
        created_at=purchase_order.created_at,
        updated_at=purchase_order.updated_at,
        completed_at=purchase_order.completed_at,
        completed_by_user_id=purchase_order.completed_by_user_id,
        completed_by=display_names.get(purchase_order.completed_by_user_id),
    )


def _snapshot_items(purchase_order_id, garment_type_lookup):
    """Snapshot PO line items. Returns ({item_id: item_snap}, item_rows)."""
    items = db.session.execute(
        db.select(models.PurchaseOrderItem).where(
            models.PurchaseOrderItem.purchase_order_id == purchase_order_id
        )
    ).scalars().all()

    item_snaps = {}
    item_rows = []
    for item in items:
        _, garment_type_code, garment_type_name = garment_type_lookup[item.garment_type_id]
        snap = models_snap.PurchaseOrderItemSnap(
            purchase_order_item_id=item.id,
            purchase_order_id=item.purchase_order_id,
            garment_type_id=item.garment_type_id,
            garment_type_code=garment_type_code,
            garment_type_name=garment_type_name,
            code=item.code,
            style_name=item.style_name,
            color=item.color,
            size=item.size,
            quantity=item.quantity,
            unit_price=item.unit_price,
            created_at=item.created_at,
            updated_at=item.updated_at,
            brand=item.brand,
        )
        item_snaps[item.id] = snap
        item_rows.append(snap)
    return item_snaps, item_rows


def _snapshot_batches(batches, garment_type_lookup, display_names):
    """Snapshot production batches. Returns ({batch_id: batch_snap}, batch_rows).

    `batches` are the live batch objects after their statuses were set to
    Completed, so the snapshots freeze the final state.
    """
    batch_snaps = {}
    batch_rows = []
    for batch in batches:
        _, garment_type_code, garment_type_name = garment_type_lookup[batch.garment_type_id]
        snap = models_snap.ProductionBatchSnap(
            production_batch_id=batch.id,
            purchase_order_id=batch.purchase_order_id,
            garment_type_id=batch.garment_type_id,
            garment_type_code=garment_type_code,
            garment_type_name=garment_type_name,
            created_by_user_id=batch.created_by_user_id,
            created_by=display_names.get(batch.created_by_user_id),
            code=batch.code,
            item_code=batch.item_code,
            style_name=batch.style_name,
            created_at=batch.created_at,
            updated_at=batch.updated_at,
            status=batch.status,
            brand=batch.brand,
            image=batch.image,
        )
        batch_snaps[batch.id] = snap
        batch_rows.append(snap)
    return batch_snaps, batch_rows


def _snapshot_qc(purchase_order_id, batch_snaps, display_names):
    """Snapshot QC inspections, rejections, and rejection jobs.

    Returns ({qc_id: qc_snap}, qc_rows, rejection_rows, job_rows).
    QC rows are ordered so non-reinspections precede reinspections; the
    reinspection_qc_id FK is deferred so either order is accepted by the
    database, but explicit ordering documents the dependency.
    """
    qc_records = db.session.execute(
        db.select(models.ProductionBatchQC)
        .join(
            models.ProductionBatch,
            models.ProductionBatch.id == models.ProductionBatchQC.production_batch_id,
        )
        .where(models.ProductionBatch.purchase_order_id == purchase_order_id)
    ).scalars().all()

    # Rejections grouped by qc_id.
    qc_ids = [qc.id for qc in qc_records]
    rejections_by_qc_id = {}
    rejection_jobs_by_rejection_id = {}
    rejections = []
    if qc_ids:
        rejections = db.session.execute(
            db.select(models.ProductionBatchQCRejections).where(
                models.ProductionBatchQCRejections.production_batch_qc_id.in_(qc_ids)
            )
        ).scalars().all()
        for rejection in rejections:
            rejections_by_qc_id.setdefault(rejection.production_batch_qc_id, []).append(rejection)

        rejection_ids = [rejection.id for rejection in rejections]
        if rejection_ids:
            jobs = db.session.execute(
                db.select(models.ProductionBatchQCRejectionJobs).where(
                    models.ProductionBatchQCRejectionJobs.rejection_id.in_(rejection_ids)
                )
            ).scalars().all()
            for job in jobs:
                rejection_jobs_by_rejection_id.setdefault(job.rejection_id, []).append(job)

    # Frozen master data for rejection jobs.
    workers = db.session.execute(db.select(models.Worker)).scalars().all()
    worker_lookup = {
        worker.id: (worker.code, f"{worker.first_name} {worker.last_name}")
        for worker in workers
    }
    garment_jobs = db.session.execute(db.select(models.GarmentJob)).scalars().all()
    garment_job_lookup = {
        garment_job.id: (garment_job.name, garment_job.sequence_number)
        for garment_job in garment_jobs
    }

    qc_snaps = {}
    qc_rows = []
    rejection_rows = []
    job_rows = []

    # Sort: non-reinspections first, then reinspections (self-FK dependency).
    ordered_qc = sorted(
        qc_records,
        key=lambda qc: (qc.reinspection_qc_id is not None, qc.id),
    )

    for qc in ordered_qc:
        purchase_order_id = batch_snaps[qc.production_batch_id].purchase_order_id
        snap = models_snap.ProductionBatchQCSnap(
            production_batch_qc_id=qc.id,
            purchase_order_id=purchase_order_id,
            production_batch_id=qc.production_batch_id,
            inspected_by_user_id=qc.inspected_by_user_id,
            inspected_by=display_names.get(qc.inspected_by_user_id),
            voided_by_user_id=qc.voided_by_user_id,
            voided_by=display_names.get(qc.voided_by_user_id),
            purchase_order_item_id=qc.purchase_order_item_id,
            reinspection_qc_id=qc.reinspection_qc_id,
            code=qc.code,
            stage=qc.stage,
            type=qc.type,
            quantity=qc.quantity,
            inspected_at=qc.inspected_at,
            voided_at=qc.voided_at,
            void_reason=qc.void_reason,
            notes=qc.notes,
            void_request_by_user_id=qc.void_request_by_user_id,
            void_request_by=display_names.get(qc.void_request_by_user_id),
            void_requested_at=qc.void_requested_at,
        )
        qc_snaps[qc.id] = snap
        qc_rows.append(snap)

        for rejection in rejections_by_qc_id.get(qc.id, []):
            rejection_rows.append(models_snap.ProductionBatchQCRejectionSnap(
                production_batch_qc_rejection_id=rejection.id,
                purchase_order_id=purchase_order_id,
                production_batch_qc_id=rejection.production_batch_qc_id,
                voided_by_user_id=rejection.voided_by_user_id,
                voided_by=display_names.get(rejection.voided_by_user_id),
                code=rejection.code,
                quantity=rejection.quantity,
                notes=rejection.notes,
                voided_at=rejection.voided_at,
                void_reason=rejection.void_reason,
                void_request_by_user_id=rejection.void_request_by_user_id,
                void_request_by=display_names.get(rejection.void_request_by_user_id),
                void_requested_at=rejection.void_requested_at,
            ))

            for job in rejection_jobs_by_rejection_id.get(rejection.id, []):
                worker_code, worker_name = worker_lookup.get(job.worker_id, (None, None))
                garment_job_name, garment_job_sequence_number = garment_job_lookup.get(
                    job.garment_job_id, (None, None),
                )
                job_rows.append(models_snap.ProductionBatchQCRejectionJobSnap(
                    production_batch_qc_rejection_job_id=job.id,
                    purchase_order_id=purchase_order_id,
                    rejection_id=job.rejection_id,
                    garment_job_id=job.garment_job_id,
                    garment_job_name=garment_job_name,
                    garment_job_sequence_number=garment_job_sequence_number,
                    worker_id=job.worker_id,
                    worker_code=worker_code,
                    worker_name=worker_name,
                    reason=job.reason,
                    void_request_by_user_id=job.void_request_by_user_id,
                    void_request_by=display_names.get(job.void_request_by_user_id),
                    voided_by_user_id=job.voided_by_user_id,
                    voided_by=display_names.get(job.voided_by_user_id),
                    void_requested_at=job.void_requested_at,
                    voided_at=job.voided_at,
                    void_request_reason=job.void_request_reason,
                    void_reason=job.void_reason,
                ))

    return qc_snaps, qc_rows, rejection_rows, job_rows


def _snapshot_deliveries(purchase_order_id, display_names):
    """Snapshot deliveries, delivery items, and delivery rejections.

    Returns (delivery_rows, delivery_item_rows, delivery_rejection_rows).
    Rows are ordered so Initial deliveries precede Redeliveries (the
    redelivery_id FK is deferred, but explicit ordering documents the
    dependency).
    """
    deliveries = db.session.execute(
        db.select(models.PurchaseOrderDelivery).where(
            models.PurchaseOrderDelivery.purchase_order_id == purchase_order_id
        )
    ).scalars().all()

    delivery_rows = []
    delivery_item_rows = []
    delivery_rejection_rows = []

    # Sort: Initial deliveries first, then redeliveries (self-FK dependency).
    ordered_deliveries = sorted(
        deliveries,
        key=lambda delivery: (delivery.redelivery_id is not None, delivery.id),
    )

    for delivery in ordered_deliveries:
        delivery_rows.append(models_snap.PurchaseOrderDeliverySnap(
            purchase_order_delivery_id=delivery.id,
            purchase_order_id=delivery.purchase_order_id,
            delivery_date=delivery.delivery_date,
            code=delivery.code,
            notes=delivery.notes,
            created_by_user_id=delivery.created_by_user_id,
            created_by=display_names.get(delivery.created_by_user_id),
            created_at=delivery.created_at,
            updated_at=delivery.updated_at,
            voided_at=delivery.voided_at,
            voided_by_user_id=delivery.voided_by_user_id,
            voided_by=display_names.get(delivery.voided_by_user_id),
            void_reason=delivery.void_reason,
            status=delivery.status,
            redelivery_id=delivery.redelivery_id,
            type=delivery.type,
        ))

        delivery_items = db.session.execute(
            db.select(models.PurchaseOrderDeliveryItems).where(
                models.PurchaseOrderDeliveryItems.purchase_order_delivery_id == delivery.id
            )
        ).scalars().all()

        for delivery_item in delivery_items:
            # The live delivery-items table has no purchase_order_id column;
            # the snap table's composite FK requires it, so take it from the
            # parent delivery (delivery items always belong to the same PO).
            delivery_item_rows.append(models_snap.PurchaseOrderDeliveryItemSnap(
                purchase_order_delivery_item_id=delivery_item.id,
                purchase_order_id=delivery.purchase_order_id,
                purchase_order_delivery_id=delivery_item.purchase_order_delivery_id,
                purchase_order_item_id=delivery_item.purchase_order_item_id,
                quantity=delivery_item.quantity,
                created_at=delivery_item.created_at,
            ))

            delivery_rejections = db.session.execute(
                db.select(models.PurchaseOrderDeliveryRejections).where(
                    models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id == delivery_item.id
                )
            ).scalars().all()

            for delivery_rejection in delivery_rejections:
                delivery_rejection_rows.append(models_snap.PurchaseOrderDeliveryRejectionSnap(
                    purchase_order_delivery_rejection_id=delivery_rejection.id,
                    purchase_order_id=delivery.purchase_order_id,
                    purchase_order_delivery_item_id=delivery_rejection.purchase_order_delivery_item_id,
                    quantity=delivery_rejection.quantity,
                    reason=delivery_rejection.reason,
                    created_by_user_id=delivery_rejection.created_by_user_id,
                    created_by=display_names.get(delivery_rejection.created_by_user_id),
                    created_at=delivery_rejection.created_at,
                    updated_at=delivery_rejection.updated_at,
                    voided_at=delivery_rejection.voided_at,
                    voided_by_user_id=delivery_rejection.voided_by_user_id,
                    voided_by=display_names.get(delivery_rejection.voided_by_user_id),
                    void_reason=delivery_rejection.void_reason,
                    code=delivery_rejection.code,
                ))

    return delivery_rows, delivery_item_rows, delivery_rejection_rows


#=========================== COMPLETION HELPER ===========================
def complete_purchase_order(purchase_order_id):
    """Complete a purchase order: update status and insert snapshots.

    Returns (purchase_order, error_message). error_message is None on
    success. Performs all work in one transaction; any failure rolls back
    the status change and every snapshot insert.
    """
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        return None, "Purchase order not found."

    # Safeguard: only In-production purchase orders may be completed.
    if (purchase_order.status or "").strip().casefold() != "in-production":
        return purchase_order, "Only In-production purchase orders can be completed."

    # Idempotency guard: one snapshot per completed purchase order.
    existing_snap = db.session.execute(
        db.select(models_snap.PurchaseOrderSnap.purchase_order_id).where(
            models_snap.PurchaseOrderSnap.purchase_order_id == purchase_order_id
        )
    ).scalar_one_or_none()
    if existing_snap is not None:
        return purchase_order, "This purchase order has already been completed."

    # Master data lookups for frozen names (snapshot tables have no FKs to
    # live master data).
    garment_type_lookup = _load_garment_type_lookup()
    display_names = _load_display_names()
    customer = None
    if purchase_order.customer_id is not None:
        customer = db.session.get(models.Customer, purchase_order.customer_id)

    #========= Apply status updates BEFORE building the order snapshot =========#
    # The order snapshot must freeze the Completed state, so the status,
    # completed_at, and completed_by_user_id are set first.
    old_values = snapshot_record(purchase_order)
    purchase_order.status = "Completed"
    purchase_order.completed_at = datetime.now()
    purchase_order.completed_by_user_id = current_user.id
    purchase_order.updated_at = datetime.now()

    # All batches of the PO share its final status; set before snapshotting
    # so the batch snapshots freeze the Completed state too.
    batches = db.session.execute(
        db.select(models.ProductionBatch).where(
            models.ProductionBatch.purchase_order_id == purchase_order_id
        )
    ).scalars().all()
    for batch in batches:
        batch.status = "Completed"
        batch.updated_at = datetime.now()

    #========= Build all snapshot objects in memory =========#
    order_snap = _snapshot_purchase_order(purchase_order, customer, display_names)

    _, item_rows = _snapshot_items(purchase_order_id, garment_type_lookup)
    batch_snaps, batch_rows = _snapshot_batches(
        batches, garment_type_lookup, display_names,
    )
    _, qc_rows, rejection_rows, job_rows = _snapshot_qc(
        purchase_order_id, batch_snaps, display_names,
    )
    delivery_rows, delivery_item_rows, delivery_rejection_rows = _snapshot_deliveries(
        purchase_order_id, display_names,
    )

    try:
        #========= Insert snapshots in topological order =========#
        # 1. Purchase order snapshot (root).
        db.session.add(order_snap)
        db.session.flush()

        # 2. Independent children of the order snapshot.
        db.session.add_all(item_rows)
        db.session.add_all(batch_rows)
        db.session.flush()

        # 3. QC chain, one flush per level. The snap relationships are
        # viewonly=True so SQLAlchemy's unit of work does NOT order these
        # tables against each other; without intermediate flushes the job
        # rows can be emitted before their rejection rows exist and the
        # composite FKs reject them.
        db.session.add_all(qc_rows)
        db.session.flush()

        db.session.add_all(rejection_rows)
        db.session.flush()

        db.session.add_all(job_rows)
        db.session.flush()

        # 4. Delivery chain, same one-flush-per-level rule: deliveries
        # (redeliveries ordered after their parents), then items, then
        # rejections.
        db.session.add_all(delivery_rows)
        db.session.flush()

        db.session.add_all(delivery_item_rows)
        db.session.flush()

        db.session.add_all(delivery_rejection_rows)
        db.session.flush()

        # One audit log row for the whole completion.
        write_audit_log(
            db=db,
            record=purchase_order,
            action="COMPLETE",
            old_values=old_values,
            new_values=snapshot_record(purchase_order),
            change_summary=(
                f"Purchase order {purchase_order.po_number} completed and snapshotted"
            ),
        )

        db.session.commit()
        return purchase_order, None
    except Exception:
        db.session.rollback()
        raise


#=========================== COMPLETE MODAL SUMMARY ===========================
@purchase_order_completion_bp.get("/purchase_order/<int:purchase_order_id>/complete/summary")
@login_required
def complete_summary(purchase_order_id):
    """JSON summary for the completion modal (id=modal-complete-purchase-order).

    The template populates table id=complete-po-summary-table from this
    payload. The delivered figure is the same value the 100% complete
    button visibility check already uses.
    """
    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    customer = None
    if purchase_order.customer_id is not None:
        customer = db.session.get(models.Customer, purchase_order.customer_id)

    ordered_quantity = db.session.execute(
        db.select(func.coalesce(func.sum(models.PurchaseOrderItem.quantity), 0)).where(
            models.PurchaseOrderItem.purchase_order_id == purchase_order_id
        )
    ).scalar_one()

    delivered_quantity = db.session.execute(
        db.select(func.coalesce(func.sum(models.PurchaseOrderDeliveryItems.quantity), 0))
        .select_from(models.PurchaseOrderDelivery)
        .join(
            models.PurchaseOrderDeliveryItems,
            models.PurchaseOrderDelivery.id == models.PurchaseOrderDeliveryItems.purchase_order_delivery_id,
        )
        .where(
            models.PurchaseOrderDelivery.purchase_order_id == purchase_order_id,
            models.PurchaseOrderDelivery.voided_at.is_(None),
            models.PurchaseOrderDelivery.type == "Initial",
        )
    ).scalar_one()

    # Pending rejections: rejection quantities on deliveries that have no
    # redelivery yet (delivery.redelivery_id IS NULL). Voided rejections are
    # excluded because they no longer count as pending.
    pending_rejections_quantity = db.session.execute(
        db.select(func.coalesce(func.sum(models.PurchaseOrderDeliveryRejections.quantity), 0))
        .select_from(models.PurchaseOrderDeliveryRejections)
        .join(
            models.PurchaseOrderDeliveryItems,
            models.PurchaseOrderDeliveryItems.id == models.PurchaseOrderDeliveryRejections.purchase_order_delivery_item_id,
        )
        .join(
            models.PurchaseOrderDelivery,
            models.PurchaseOrderDelivery.id == models.PurchaseOrderDeliveryItems.purchase_order_delivery_id,
        )
        .where(
            models.PurchaseOrderDelivery.purchase_order_id == purchase_order_id,
            models.PurchaseOrderDelivery.redelivery_id.is_(None),
            models.PurchaseOrderDeliveryRejections.voided_at.is_(None),
        )
    ).scalar_one()

    return jsonify(
        po_number=purchase_order.po_number,
        customer_name=customer.name if customer else "",
        ordered_quantity=int(ordered_quantity),
        delivered_quantity=int(delivered_quantity),
        pending_rejections_quantity=int(pending_rejections_quantity),
    )


#=========================== COMPLETE SUBMIT ===========================
@purchase_order_completion_bp.post("/purchase_order/<int:purchase_order_id>/complete")
@login_required
def complete(purchase_order_id):
    """Mark a purchase order as Completed and snapshot it."""
    # Safeguard: only Managers may complete a purchase order, even if the
    # POST is crafted outside the UI.
    if current_user.role not in PO_COMPLETION_ALLOWED_ROLES:
        if request.accept_mimetypes.best == "application/json":
            return jsonify(success=False, error="You do not have permission to complete a purchase order."), 403
        flash("You do not have permission to complete a purchase order.", "danger")
        return redirect(url_for("purchase_orders.list_purchase_orders"))

    purchase_order = db.session.get(models.PurchaseOrder, purchase_order_id)
    if purchase_order is None:
        abort(404)

    try:
        purchase_order, error = complete_purchase_order(purchase_order_id)
    except Exception:
        from flask import current_app
        current_app.logger.exception("Failed to complete purchase order %s", purchase_order_id)
        if request.accept_mimetypes.best == "application/json":
            # Include the server error so the caller's console/network tab
            # shows what actually failed instead of a bare redirect.
            import sys
            detail = f"{sys.exc_info()[0].__name__}: {sys.exc_info()[1]}"
            return jsonify(success=False, error="Could not complete the purchase order.", detail=detail), 500
        flash("Could not complete the purchase order.", "danger")
        return redirect(url_for("purchase_orders.list_purchase_orders"))

    if error:
        if request.accept_mimetypes.best == "application/json":
            return jsonify(success=False, error=error), 400
        flash(error, "danger")
        return redirect(url_for("purchase_orders.list_purchase_orders"))

    if request.accept_mimetypes.best == "application/json":
        return jsonify(
            success=True,
            message=f"Purchase order {purchase_order.po_number} completed successfully.",
            status=purchase_order.status,
        )

    flash(
        f"Purchase order {purchase_order.po_number} completed successfully.",
        "success",
    )
    return redirect(url_for("purchase_orders.list_purchase_orders"))
