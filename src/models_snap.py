"""Read-only historical models for the purchase-order snapshot tables.

IDs are copied from the live records. Master-data IDs intentionally have no
foreign keys to live tables. Relationships are for reading snapshot records.
"""

from src.extensions import db


class PurchaseOrderSnap(db.Model):
    __tablename__ = "purchase_order_snap"
    __table_args__ = {"schema": "public"}

    purchase_order_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    customer_id = db.Column(db.Integer)
    customer_code = db.Column(db.String(20))
    customer_name = db.Column(db.String(150))
    created_by_user_id = db.Column(db.Integer)
    created_by = db.Column(db.String(101))
    po_number = db.Column(db.String(50))
    order_date = db.Column(db.Date)
    due_date = db.Column(db.Date)
    status = db.Column(db.String(30), nullable=False)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=False), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=False), nullable=False)
    completed_at = db.Column(db.DateTime(timezone=False))
    completed_by_user_id = db.Column(db.Integer)
    completed_by = db.Column(db.String(101))
    snapshotted_at = db.Column(
        db.DateTime(timezone=True), nullable=False,
        server_default=db.func.current_timestamp(),
    )


class PurchaseOrderItemSnap(db.Model):
    __tablename__ = "purchase_order_items_snap"
    __table_args__ = (
        db.UniqueConstraint("purchase_order_id", "purchase_order_item_id"),
        {"schema": "public"},
    )

    purchase_order_item_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    purchase_order_id = db.Column(
        db.Integer, db.ForeignKey("public.purchase_order_snap.purchase_order_id"), nullable=False,
    )
    garment_type_id = db.Column(db.Integer, nullable=False)
    garment_type_code = db.Column(db.String(20))
    garment_type_name = db.Column(db.String(50))
    code = db.Column(db.String(50), nullable=False)
    style_name = db.Column(db.String(100), nullable=False)
    color = db.Column(db.String(50), nullable=False)
    size = db.Column(db.String(20), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(db.Numeric(10, 2))
    created_at = db.Column(db.DateTime(timezone=False), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=False), nullable=False)
    brand = db.Column(db.String(50), nullable=False)

    purchase_order = db.relationship("PurchaseOrderSnap", viewonly=True)


class ProductionBatchSnap(db.Model):
    __tablename__ = "production_batch_snap"
    __table_args__ = (
        db.UniqueConstraint("purchase_order_id", "production_batch_id"),
        {"schema": "public"},
    )

    production_batch_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    purchase_order_id = db.Column(
        db.Integer, db.ForeignKey("public.purchase_order_snap.purchase_order_id"), nullable=False,
    )
    garment_type_id = db.Column(db.Integer, nullable=False)
    garment_type_code = db.Column(db.String(20))
    garment_type_name = db.Column(db.String(50))
    created_by_user_id = db.Column(db.Integer, nullable=False)
    created_by = db.Column(db.String(101))
    code = db.Column(db.String(50))
    item_code = db.Column(db.String(50), nullable=False)
    style_name = db.Column(db.String(100), nullable=False)
    created_at = db.Column(db.DateTime(timezone=False), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=False), nullable=False)
    status = db.Column(db.String(20), nullable=False)
    brand = db.Column(db.String(50), nullable=False)
    image = db.Column(db.String(255))

    purchase_order = db.relationship("PurchaseOrderSnap", viewonly=True)


class ProductionBatchQCSnap(db.Model):
    __tablename__ = "production_batch_qc_snap"
    __table_args__ = (
        db.UniqueConstraint("purchase_order_id", "production_batch_qc_id"),
        db.ForeignKeyConstraint(
            ["purchase_order_id", "production_batch_id"],
            ["public.production_batch_snap.purchase_order_id", "public.production_batch_snap.production_batch_id"],
        ),
        db.ForeignKeyConstraint(
            ["purchase_order_id", "purchase_order_item_id"],
            ["public.purchase_order_items_snap.purchase_order_id", "public.purchase_order_items_snap.purchase_order_item_id"],
        ),
        db.ForeignKeyConstraint(
            ["purchase_order_id", "reinspection_qc_id"],
            ["public.production_batch_qc_snap.purchase_order_id", "public.production_batch_qc_snap.production_batch_qc_id"],
            deferrable=True, initially="DEFERRED",
        ),
        {"schema": "public"},
    )

    production_batch_qc_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    purchase_order_id = db.Column(db.Integer, nullable=False)
    production_batch_id = db.Column(db.Integer, nullable=False)
    inspected_by_user_id = db.Column(db.Integer, nullable=False)
    inspected_by = db.Column(db.String(101))
    voided_by_user_id = db.Column(db.Integer)
    voided_by = db.Column(db.String(101))
    purchase_order_item_id = db.Column(db.Integer, nullable=False)
    reinspection_qc_id = db.Column(db.Integer)
    code = db.Column(db.String(50))
    stage = db.Column(db.String(20), nullable=False)
    type = db.Column(db.String(20), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    inspected_at = db.Column(db.DateTime(timezone=False), nullable=False)
    voided_at = db.Column(db.DateTime(timezone=False))
    void_reason = db.Column(db.String(255))
    notes = db.Column(db.String(255))
    void_request_by_user_id = db.Column(db.Integer)
    void_request_by = db.Column(db.String(101))
    void_request_reason = db.Column(db.String(255))
    void_requested_at = db.Column(db.DateTime(timezone=False))

    production_batch = db.relationship("ProductionBatchSnap", viewonly=True)
    purchase_order_item = db.relationship("PurchaseOrderItemSnap", viewonly=True)
    reinspection_qc = db.relationship(
        "ProductionBatchQCSnap", viewonly=True,
        remote_side=lambda: [ProductionBatchQCSnap.purchase_order_id, ProductionBatchQCSnap.production_batch_qc_id],
        foreign_keys=lambda: [ProductionBatchQCSnap.purchase_order_id, ProductionBatchQCSnap.reinspection_qc_id],
    )


class ProductionBatchQCRejectionSnap(db.Model):
    __tablename__ = "production_batch_qc_rejections_snap"
    __table_args__ = (
        db.UniqueConstraint("purchase_order_id", "production_batch_qc_rejection_id"),
        db.ForeignKeyConstraint(
            ["purchase_order_id", "production_batch_qc_id"],
            ["public.production_batch_qc_snap.purchase_order_id", "public.production_batch_qc_snap.production_batch_qc_id"],
        ),
        {"schema": "public"},
    )

    production_batch_qc_rejection_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    purchase_order_id = db.Column(db.Integer, nullable=False)
    production_batch_qc_id = db.Column(db.Integer, nullable=False)
    voided_by_user_id = db.Column(db.Integer)
    voided_by = db.Column(db.String(101))
    code = db.Column(db.String(50))
    quantity = db.Column(db.Integer, nullable=False)
    notes = db.Column(db.String(255))
    voided_at = db.Column(db.DateTime(timezone=False))
    void_reason = db.Column(db.String(255))
    void_request_by_user_id = db.Column(db.Integer)
    void_request_by = db.Column(db.String(101))
    void_request_reason = db.Column(db.String(255))
    void_requested_at = db.Column(db.DateTime(timezone=False))

    production_batch_qc = db.relationship("ProductionBatchQCSnap", viewonly=True)


class ProductionBatchQCRejectionJobSnap(db.Model):
    __tablename__ = "production_batch_qc_rejection_jobs_snap"
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["purchase_order_id", "rejection_id"],
            ["public.production_batch_qc_rejections_snap.purchase_order_id", "public.production_batch_qc_rejections_snap.production_batch_qc_rejection_id"],
        ),
        {"schema": "public"},
    )

    production_batch_qc_rejection_job_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    purchase_order_id = db.Column(db.Integer, nullable=False)
    rejection_id = db.Column(db.Integer, nullable=False)
    garment_job_id = db.Column(db.Integer, nullable=False)
    garment_job_name = db.Column(db.String(100))
    garment_job_sequence_number = db.Column(db.Integer)
    worker_id = db.Column(db.Integer, nullable=False)
    worker_code = db.Column(db.String(20))
    worker_name = db.Column(db.String(101))
    reason = db.Column(db.String(50))
    void_request_by_user_id = db.Column(db.Integer)
    void_request_by = db.Column(db.String(101))
    voided_by_user_id = db.Column(db.Integer)
    voided_by = db.Column(db.String(101))
    void_requested_at = db.Column(db.DateTime(timezone=False))
    voided_at = db.Column(db.DateTime(timezone=False))
    void_request_reason = db.Column(db.String(255))
    void_reason = db.Column(db.String(255))

    rejection = db.relationship("ProductionBatchQCRejectionSnap", viewonly=True)


class PurchaseOrderDeliverySnap(db.Model):
    __tablename__ = "purchase_order_delivery_snap"
    __table_args__ = (
        db.UniqueConstraint("purchase_order_id", "purchase_order_delivery_id"),
        db.ForeignKeyConstraint(
            ["purchase_order_id", "redelivery_id"],
            ["public.purchase_order_delivery_snap.purchase_order_id", "public.purchase_order_delivery_snap.purchase_order_delivery_id"],
            deferrable=True, initially="DEFERRED",
        ),
        {"schema": "public"},
    )

    purchase_order_delivery_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    purchase_order_id = db.Column(
        db.Integer, db.ForeignKey("public.purchase_order_snap.purchase_order_id"), nullable=False,
    )
    delivery_date = db.Column(db.Date, nullable=False)
    code = db.Column(db.String(100))
    notes = db.Column(db.Text)
    created_by_user_id = db.Column(db.Integer)
    created_by = db.Column(db.String(101))
    created_at = db.Column(db.DateTime(timezone=False), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=False), nullable=False)
    voided_at = db.Column(db.DateTime(timezone=False))
    voided_by_user_id = db.Column(db.Integer)
    voided_by = db.Column(db.String(101))
    void_reason = db.Column(db.Text)
    status = db.Column(db.String(50))
    redelivery_id = db.Column(db.Integer)
    type = db.Column(db.String(50), nullable=False)

    purchase_order = db.relationship("PurchaseOrderSnap", viewonly=True)
    redelivery = db.relationship(
        "PurchaseOrderDeliverySnap", viewonly=True,
        remote_side=lambda: [PurchaseOrderDeliverySnap.purchase_order_id, PurchaseOrderDeliverySnap.purchase_order_delivery_id],
        foreign_keys=lambda: [PurchaseOrderDeliverySnap.purchase_order_id, PurchaseOrderDeliverySnap.redelivery_id],
    )


class PurchaseOrderDeliveryItemSnap(db.Model):
    __tablename__ = "purchase_order_delivery_items_snap"
    __table_args__ = (
        db.UniqueConstraint("purchase_order_id", "purchase_order_delivery_item_id"),
        db.ForeignKeyConstraint(
            ["purchase_order_id", "purchase_order_delivery_id"],
            ["public.purchase_order_delivery_snap.purchase_order_id", "public.purchase_order_delivery_snap.purchase_order_delivery_id"],
        ),
        db.ForeignKeyConstraint(
            ["purchase_order_id", "purchase_order_item_id"],
            ["public.purchase_order_items_snap.purchase_order_id", "public.purchase_order_items_snap.purchase_order_item_id"],
        ),
        {"schema": "public"},
    )

    purchase_order_delivery_item_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    purchase_order_id = db.Column(db.Integer, nullable=False)
    purchase_order_delivery_id = db.Column(db.Integer, nullable=False)
    purchase_order_item_id = db.Column(db.Integer, nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime(timezone=False), nullable=False)

    delivery = db.relationship("PurchaseOrderDeliverySnap", viewonly=True)
    purchase_order_item = db.relationship("PurchaseOrderItemSnap", viewonly=True)


class PurchaseOrderDeliveryRejectionSnap(db.Model):
    __tablename__ = "purchase_order_delivery_rejections_snap"
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["purchase_order_id", "purchase_order_delivery_item_id"],
            ["public.purchase_order_delivery_items_snap.purchase_order_id", "public.purchase_order_delivery_items_snap.purchase_order_delivery_item_id"],
        ),
        {"schema": "public"},
    )

    purchase_order_delivery_rejection_id = db.Column(db.Integer, primary_key=True, autoincrement=False)
    purchase_order_id = db.Column(db.Integer, nullable=False)
    purchase_order_delivery_item_id = db.Column(db.Integer, nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(255), nullable=False)
    created_by_user_id = db.Column(db.Integer)
    created_by = db.Column(db.String(101))
    created_at = db.Column(db.DateTime(timezone=False), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=False), nullable=False)
    voided_at = db.Column(db.DateTime(timezone=False))
    voided_by_user_id = db.Column(db.Integer)
    voided_by = db.Column(db.String(101))
    void_reason = db.Column(db.Text)
    code = db.Column(db.String(50))

    delivery_item = db.relationship("PurchaseOrderDeliveryItemSnap", viewonly=True)
