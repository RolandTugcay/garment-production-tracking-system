from src.extensions import db
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from sqlalchemy import text, Computed, BigInteger, Identity, Index, UniqueConstraint, Numeric

#===================== AUDIT_LOGS =====================
class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    __table_args__ = (
        Index(
            "ix_audit_logs_record_history",
            "table_name",
            "record_id",
            "action_date",
        ),
        Index(
            "ix_audit_logs_action_user_date",
            "action_by_user_id",
            "action_date",
        ),
        {"schema": "public"},
    )

    id = db.Column(
        BigInteger,
        Identity(always=False),
        primary_key=True,
    )

    action_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("public.users.id"),
        nullable=True,
    )

    table_name = db.Column(db.String(100), nullable=False)
    record_id = db.Column(db.String(100), nullable=False)
    action = db.Column(db.String(20), nullable=False)
    action_date = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    old_values = db.Column(db.JSON)
    new_values = db.Column(db.JSON)
    change_summary = db.Column(db.String(500))
    request_id = db.Column(db.String(100))

#===================== ATTACHMENTS =====================
class Attachment(db.Model):
    __tablename__ = "attachments"
    __table_args__ = {"schema": "public"}

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    uploaded_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_attachments_uploaded_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    entity_name = db.Column(db.String(50), nullable=False)
    entity_record_id = db.Column(db.Integer, nullable=False)
    file_name = db.Column(db.String(255), nullable=False)
    storage_path = db.Column(db.String(500), nullable=False)
    content_type = db.Column(db.String(100))
    file_size_bytes = db.Column(BigInteger)

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    def __repr__(self):
        return f"<Attachment {self.id}: {self.file_name}>"

#===================== USERS =====================
class User(UserMixin, db.Model):
    __tablename__ = "users"
    __table_args__ = {"schema": "public"}

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    worker_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.workers.id",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        unique=False,
        nullable=True,
    )

    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(50), nullable=False)
    status = db.Column(db.String(50), nullable=False,server_default="Active")
    reset_password = db.Column(db.Boolean, nullable=False,server_default=text("false"))

    created_at = db.Column(db.DateTime(timezone=False),nullable=False,server_default=db.func.current_timestamp(),)
    updated_at = db.Column(db.DateTime(timezone=False),nullable=False,server_default=db.func.current_timestamp(),)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

#===================== WORKER_CLASSES =====================
class WorkerClass(db.Model):
    __tablename__ = "worker_classes"
    __table_args__ = {"schema": "public"}

    id = db.Column(db.Integer,Identity(always=False),primary_key=True,)
    code = db.Column(db.String(20), nullable=False, unique=True)
    name = db.Column(db.String(50), nullable=False, unique=True)
    description = db.Column(db.Text)
    status = db.Column(db.String(20), nullable=False, server_default='Active')

    created_at = db.Column(db.DateTime(timezone=False),nullable=False,server_default=db.func.current_timestamp(),)
    updated_at = db.Column(db.DateTime(timezone=False),nullable=False,server_default=db.func.current_timestamp(),)

    def __repr__(self):
        return f"<WorkerClass {self.code}: {self.name}>"

#===================== WORKERS =====================
class Worker(db.Model):
    __tablename__ = "workers"
    __table_args__ = {"schema": "public"}

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    first_name = db.Column(db.String(50), nullable=False)
    last_name = db.Column(db.String(50), nullable=False)
    phone = db.Column(db.String(30))
    email = db.Column(db.String(254), unique=True)
    hire_date = db.Column(db.Date)
    status = db.Column(db.String(20), nullable=False, server_default='Active')
    notes = db.Column(db.Text)
    address = db.Column(db.String(500))

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    code = db.Column(
        db.String(20),
        Computed("'W-' || lpad(id::text, 4, '0')", persisted=True),
        nullable=False,
        unique=True,
    )

    worker_class_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.worker_classes.id",
            onupdate="CASCADE",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    def __repr__(self):
        return f"<Worker {self.code}: {self.first_name} {self.last_name}>"

#===================== CUSTOMERS =====================
class Customer(db.Model):
    __tablename__ = "customers"
    __table_args__ = {"schema": "public"}

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    code = db.Column(db.String(20), nullable=False, unique=True)
    name = db.Column(db.String(150), nullable=False)
    status = db.Column(
        db.String(20),
        nullable=False,
        server_default="Active",
    )
    address = db.Column(db.Text)
    notes = db.Column(db.Text)

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    def __repr__(self):
        return f"<Customer {self.code}: {self.name}>"

#===================== CUSTOMER CONTACTS =====================
class CustomerContact(db.Model):
    __tablename__ = "customer_contacts"

    __table_args__ = (
        Index(
            "uq_customer_contacts_one_primary_per_customer",
            "customer_id",
            unique=True,
            postgresql_where=text("is_primary = 'Yes' AND customer_id IS NOT NULL"),
        ),
        {"schema": "public"},
    )

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    customer_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.customers.id",
            name="fk_customer_contacts_customer",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=True,
    )

    first_name = db.Column(db.String(100), nullable=False)
    last_name = db.Column(db.String(100), nullable=False)
    position = db.Column(db.String(100))
    phone = db.Column(db.String(30), nullable=False)
    email = db.Column(db.String(254))

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    is_primary = db.Column(
        db.String(20),
        nullable=False,
        server_default='No',
    )

    def __repr__(self):
        return (
            f"<CustomerContact {self.id}: "
            f"{self.first_name} {self.last_name}>"
        )


#===================== GARMENT TYPES =====================
class GarmentType(db.Model):
    __tablename__ = "garment_types"
    __table_args__ = {"schema": "public"}

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    name = db.Column(db.String(50), nullable=False,unique=True)
    code = db.Column(db.String(10),nullable=False,unique=True)
    status = db.Column(db.String(20), nullable=False,server_default="Active")
    description = db.Column(db.Text)
    image = db.Column(db.String(255))

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    def __repr__(self):
        return f"<GarmentType {self.code}: {self.name}>"


#===================== GARMENT JOB TEMPLATES =====================
class GarmentJob(db.Model):
    __tablename__ = "garment_jobs"

    __table_args__ = (
        UniqueConstraint(
            "garment_type_id",
            "name",
            name="uq_garment_job_templates_type_name",
        ),
        UniqueConstraint(
            "garment_type_id",
            "sequence_number",
            name="uq_garment_job_templates_type_seq_num",
        ),
        {"schema": "public"},
    )

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    garment_type_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.garment_types.id",
            name="fk_garment_job_templates_type",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    name = db.Column(db.String(100), nullable=False)
    sequence_number = db.Column(db.Integer, nullable=False)
    rate_per_unit = db.Column(
        Numeric(10, 2),
        nullable=False,
        server_default="0",
    )
    
    description = db.Column(db.Text())

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    def __repr__(self):
        return f"<GarmentJob {self.id}: {self.name}>"
    

#===================== PURCHASE ORDER =====================
class PurchaseOrder(db.Model):
    __tablename__ = "purchase_order"
    __table_args__ = (
        UniqueConstraint("po_number", name="uq_po_number"),
        {"schema": "public"},
    )

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    customer_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.customers.id",
            name="fk_purchase_order_customer",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=True,
    )

    created_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_purchase_order_created_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=True,
    )

    po_number = db.Column(db.String(50), nullable=True)
    order_date = db.Column(db.Date, nullable=True)
    due_date = db.Column(db.Date, nullable=True)
    
    status = db.Column(
        db.String(30),
        nullable=False,
        server_default="Drafted",
    )

    notes = db.Column(db.Text)

    completed_at = db.Column(db.DateTime(timezone=False))
    completed_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_purchase_order_completed_by",
            ondelete="NO ACTION",
            onupdate="NO ACTION",
        ),
    )

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    def __repr__(self):
        return f"<PurchaseOrder {self.po_number}>"


#===================== PURCHASE ORDER ITEMS =====================
class PurchaseOrderItem(db.Model):
    __tablename__ = "purchase_order_items"
    __table_args__ = {"schema": "public"}

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    purchase_order_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.purchase_order.id",
            name="fk_purchase_order_items_order",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    garment_type_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.garment_types.id",
            name="fk_purchase_order_items_garment_type",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    code = db.Column(db.String(50), nullable=False)
    brand = db.Column(db.String(50), nullable=False)
    style_name = db.Column(db.String(100), nullable=False)
    color = db.Column(db.String(50), nullable=False)
    size = db.Column(db.String(20), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(Numeric(10, 2))

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    def __repr__(self):
        return f"<PurchaseOrderItem {self.code}: {self.style_name}>"


#===================== PRODUCTION BATCHES =====================
class ProductionBatch(db.Model):
    __tablename__ = "production_batch"
    __table_args__ = (
        UniqueConstraint("code", name="production_batch_code_key"),
        {"schema": "public"},
    )

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    purchase_order_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.purchase_order.id",
            name="fk_production_batch_purchase_order",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    garment_type_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.garment_types.id",
            name="fk_production_batch_garment_type",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    created_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_production_batch_created_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    code = db.Column(db.String(50))
    brand = db.Column(db.String(50), nullable=False)
    item_code = db.Column(db.String(50), nullable=False)
    style_name = db.Column(db.String(100), nullable=False)
    image = db.Column(db.String(255))

    status = db.Column(
        db.String(20),
        nullable=False,
        server_default="Planned",
    )

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    def __repr__(self):
        return f"<ProductionBatch {self.code}>"


#===================== PRODUCTION BATCH QC =====================
class ProductionBatchQC(db.Model):
    __tablename__ = "production_batch_qc"
    __table_args__ = (
        UniqueConstraint("code", name="production_batch_qc_code_key"),
        {"schema": "public"},
    )

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    production_batch_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.production_batch.id",
            name="fk_production_batch_qc_production_batch",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    inspected_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_production_batch_qc_inspected_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    void_request_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_production_batch_qc_void_request_by_user_id",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
    )

    voided_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_production_batch_qc_voided_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
    )

    purchase_order_item_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.purchase_order_items.id",
            name="fk_production_batch_qc_purchase_order_item",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    reinspection_qc_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.production_batch_qc.id",
            name="fk_production_batch_qc_reinspection_qc_id",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
    )

    code = db.Column(db.String(50))

    stage = db.Column(
        db.String(20),
        nullable=False,
        server_default="Internal",
    )

    type = db.Column(db.String(20), nullable=False, server_default="Initial",)
    quantity = db.Column(db.Integer, nullable=False)
    notes = db.Column(db.String(255))

    inspected_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    void_requested_at = db.Column(
        db.DateTime(timezone=False),
    )

    voided_at = db.Column(
        db.DateTime(timezone=False),
    )

    void_request_reason = db.Column(db.String(255))
    void_reason = db.Column(db.Text)

    def __repr__(self):
        return f"<ProductionBatchQC {self.code}>"


#===================== PRODUCTION BATCH QC REJECTIONS =====================
class ProductionBatchQCRejections(db.Model):
    __tablename__ = "production_batch_qc_rejections"
    __table_args__ = (
        UniqueConstraint("code", name="production_batch_qc_rejections_code_key"),
        {"schema": "public"},
    )

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    production_batch_qc_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.production_batch_qc.id",
            name="fk_production_batch_qc_rejections_qc_id",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    void_request_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_production_batch_qc_rejections_void_request_by_user_id",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
    )

    voided_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_production_batch_rejections_voided_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
    )

    code = db.Column(db.String(50))
    quantity = db.Column(db.Integer, nullable=False)
    notes = db.Column(db.String(255))

    void_requested_at = db.Column(
        db.DateTime(timezone=False),
    )
    
    voided_at = db.Column(
        db.DateTime(timezone=False),
    )

    void_request_reason = db.Column(db.String(255))
    void_reason = db.Column(db.String(255))

    # Job assignments belonging to this rejection. Declared so the save
    # routes can build job rows with rejection=<rejection> before the
    # rejection's id is flushed, and so voiding a rejection cascades.
    jobs = db.relationship(
        "ProductionBatchQCRejectionJobs",
        back_populates="rejection",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<ProductionBatchQCRejections {self.code}>"


#===================== PURCHASE ORDER DELIVERY =====================
class PurchaseOrderDelivery(db.Model):
    __tablename__ = "purchase_order_delivery"
    __table_args__ = (
        db.CheckConstraint(
            "(voided_at IS NULL AND voided_by_user_id IS NULL AND void_reason IS NULL) "
            "OR (voided_at IS NOT NULL AND voided_by_user_id IS NOT NULL "
            "AND NULLIF(btrim(void_reason), '') IS NOT NULL)",
            name="ck_purchase_order_delivery_void_reason_when_voided",
        ),
        {"schema": "public"},
    )

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    purchase_order_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.purchase_order.id",
            name="fk_purchase_order_delivery_order",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    redelivery_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.purchase_order_delivery.id",
            name="fk_purchase_order_redelivery_id",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=True,
    )

    created_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_purchase_order_delivery_created_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=True,
    )

    voided_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_purchase_order_delivery_voided_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=True,
    )

    code = db.Column(db.String(100))
    type = db.Column(db.String(50), nullable=False, server_default="Initial")
    
    delivery_date = db.Column(
        db.Date,
        nullable=False,
        server_default=db.func.current_date(),
    )
    notes = db.Column(db.Text)

    status = db.Column(
        db.String(50),
        nullable=True,
        server_default="Completed",
    )

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    voided_at = db.Column(db.DateTime(timezone=False))
    void_reason = db.Column(db.Text)

    def __repr__(self):
        return f"<PurchaseOrderDelivery {self.code}>"


#===================== PURCHASE ORDER DELIVERY ITEMS =====================
class PurchaseOrderDeliveryItems(db.Model):
    __tablename__ = "purchase_order_delivery_items"
    __table_args__ = (
        UniqueConstraint(
            "purchase_order_delivery_id",
            "purchase_order_item_id",
            name="uq_purchase_order_delivery_items_delivery_po_item",
        ),
        db.CheckConstraint(
            "quantity > 0",
            name="ck_purchase_order_delivery_items_quantity_positive",
        ),
        {"schema": "public"},
    )

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    purchase_order_delivery_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.purchase_order_delivery.id",
            name="fk_purchase_order_delivery_items_delivery",
            onupdate="NO ACTION",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    purchase_order_item_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.purchase_order_items.id",
            name="fk_purchase_order_delivery_items_po_item",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    quantity = db.Column(db.Integer, nullable=False)

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    def __repr__(self):
        return f"<PurchaseOrderDeliveryItems {self.id}>"


#===================== PURCHASE ORDER DELIVERY REJECTIONS =====================
class PurchaseOrderDeliveryRejections(db.Model):
    __tablename__ = "purchase_order_delivery_rejections"
    __table_args__ = (
        db.CheckConstraint(
            "quantity > 0",
            name="ck_purchase_order_delivery_rejections_quantity_positive",
        ),
        db.CheckConstraint(
            "(voided_at IS NULL AND voided_by_user_id IS NULL AND void_reason IS NULL) "
            "OR (voided_at IS NOT NULL AND voided_by_user_id IS NOT NULL "
            "AND NULLIF(btrim(void_reason), '') IS NOT NULL)",
            name="ck_purchase_order_delivery_rejections_void_reason_when_voided",
        ),
        {"schema": "public"},
    )

    id = db.Column(
        db.Integer,
        Identity(always=False),
        primary_key=True,
    )

    purchase_order_delivery_item_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.purchase_order_delivery_items.id",
            name="fk_purchase_order_delivery_rejections_delivery_item",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    created_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_purchase_order_delivery_rejections_created_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=True,
    )

    voided_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_purchase_order_delivery_rejections_voided_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=True,
    )

    code = db.Column(db.String(50))
    quantity = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(255), nullable=False)

    created_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=False),
        nullable=False,
        server_default=db.func.current_timestamp(),
    )

    voided_at = db.Column(db.DateTime(timezone=False))
    void_reason = db.Column(db.Text)

    def __repr__(self):
        return f"<PurchaseOrderDeliveryRejections {self.id}>"


#===================== PRODUCTION BATCH QC REJECTION JOBS =====================
class ProductionBatchQCRejectionJobs(db.Model):
    __tablename__ = "production_batch_qc_rejection_jobs"
    __table_args__ = {"schema": "public"}

    id = db.Column(db.Integer, Identity(always=False), primary_key=True)

    rejection_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.production_batch_qc_rejections.id",
            name="fk_qc_rejection_jobs_rejection",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    garment_job_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.garment_jobs.id",
            name="fk_qc_rejection_jobs_garment_job",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    worker_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.workers.id",
            name="fk_qc_rejection_jobs_worker",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
        nullable=False,
    )

    reason = db.Column(db.String(50))

    void_request_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_qc_rejection_jobs_void_request_by_user_id",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
    )

    voided_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "public.users.id",
            name="fk_qc_rejection_jobs_voided_by",
            onupdate="NO ACTION",
            ondelete="NO ACTION",
        ),
    )

    void_requested_at = db.Column(
        db.DateTime(timezone=False),
    )

    voided_at = db.Column(
        db.DateTime(timezone=False),
    )

    void_request_reason = db.Column(db.String(255))
    void_reason = db.Column(db.String(255))

    rejection = db.relationship(
        "ProductionBatchQCRejections",
        back_populates="jobs",
    )

    def __repr__(self):
        return f"<ProductionBatchQCRejectionJobs {self.id}>"
