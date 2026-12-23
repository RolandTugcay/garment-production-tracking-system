from src.routes.dashboard import dashboard_bp
from src.routes.worker_classes import worker_classes_bp
from src.routes.workers import workers_bp
from src.routes.users import users_bp
from src.routes.customers import customers_bp
from src.routes.customer_contacts import customer_contacts_bp
from src.routes.garment_types import garment_types_bp
from src.routes.garment_jobs import garment_jobs_bp
from src.routes.purchase_orders import purchase_orders_bp
from src.routes.purchase_order_completion import purchase_order_completion_bp
from src.routes.purchase_order_form import purchase_order_form_bp
from src.routes.production_batch import production_batch_bp
from src.routes.production_batch_qc import production_batch_qc_bp
from src.routes.production_batch_qc_form import production_batch_qc_form_bp
from src.routes.purchase_order_delivery import purchase_order_delivery_bp
from src.routes.purchase_order_delivery_form import purchase_order_delivery_form_bp
from src.routes.purchase_order_delivery_rejection import purchase_order_delivery_rejection_bp
from src.routes.dashboard import dashboard_bp

__all__ = [
    "dashboard_bp",
    "worker_classes_bp",
    "workers_bp",
    "users_bp",
    "customers_bp",
    "customer_contacts_bp",
    "garment_types_bp",
    "garment_jobs_bp",
    "purchase_orders_bp",
    "purchase_order_completion_bp",
    "purchase_order_form_bp",
    "production_batch_bp",
    "production_batch_qc_bp",
    "production_batch_qc_form_bp",
    "purchase_order_delivery_bp",
    "purchase_order_delivery_form_bp",
    "purchase_order_delivery_rejection_bp",
    "dashboard_bp",
]