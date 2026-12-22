# Project context

## Overview

The Garments Production Tracking System is a Flask application for managing garment orders from customer setup through production, quality control (QC), delivery and completion. Refer to the database schema as the `garment_propduction_tracking` database schema. PostgreSQL tables in the ORM use the `public` schema.

## Code map

- `app.py` initializes Flask, Flask-Login, SQLAlchemy and CSRF protection, registers blueprints, and handles login, logout, password changes, the dashboard and database health checks.
- `src/extensions.py` configures the PostgreSQL connection and shared extensions. `src/models.py` contains live ORM models. `src/models_snap.py` contains completion snapshot models, imported at startup for registration.
- `src/routes/` contains feature blueprints. Master data covers users, workers, worker classes, customers, contacts, garment types and garment jobs. Order, production batch, QC, delivery and completion routes are split by workflow.
- `src/audit.py` provides JSON-compatible record snapshots and audit log writes. Audit writes join the caller's transaction and do not commit. `src/form_helpers.py` provides shared validated save/delete helpers for simple records.
- `templates/` contains Jinja pages and shared fragments. Page scripts live in `static/js/page-*.js`, with shared styles in `static/css/styles.css`. The UI uses AdminLTE, Bootstrap and Tabulator, with several dependencies loaded from CDNs.

## Workflow

- Purchase order editing is governed by `get_purchase_order_status_group` in `src/routes/purchase_order_form.py`. Drafted, Received and Planned allow full edits. In-production allows partial edits. Canceled and Completed are locked.
- Production batches are created from order item groups. QC routes support initial inspections, reinspection, rejection jobs and void requests. Delivery routes support initial deliveries, rejections, redelivery and voiding.
- The purchase order list computes progress from live records and reads completed orders from snapshot tables. Effective quantities exclude canceled batches; inspect the query filters when changing progress calculations.
- `src/routes/purchase_order_completion.py` allows Managers to complete In-production orders. Completion changes status and writes order, item, batch, QC and delivery snapshots in one transaction, flushing in dependency order. Completed rows are intended to remain frozen.
- Use the existing audit helpers for mutations and preserve transaction boundaries. For workflow changes, check server-side validation alongside the corresponding template and page script.

## Local setup and database

- Use a virtual environment and configure `.env` from `.env.example`. Required variables are `FLASK_SECRET_KEY`, `DB_HOST`, `DB_NAME`, `DB_USER` and `DB_PASSWORD`. `DB_PORT` defaults to 5432. Never commit credentials.
- Start with `python app.py`. The app runs with debug mode when launched directly. The `/health/db` endpoint checks connectivity.
- `requirements.txt` currently omits runtime dependencies imported by the app, including Flask, Flask-SQLAlchemy, Flask-Login, Flask-WTF and psycopg. Verify the environment before running.

## Model to Database Table Name
| Model | Table |
| :--- | :--- |
| AuditLog | audit_logs |
| Attachment | attachments |
| User | users |
| WorkerClass | worker_classes |
| Worker | workers |
| Customer | customers |
| CustomerContact | customer_contacts |
| GarmentType | garment_types |
| GarmentJob | garment_jobs |
| PurchaseOrder | purchase_order |
| PurchaseOrderItem | purchase_order_items |
| ProductionBatch | production_batch |
| ProductionBatchQC | production_batch_qc |
| ProductionBatchQCRejections | production_batch_qc_rejections |
| PurchaseOrderDelivery | purchase_order_delivery |
| PurchaseOrderDeliveryItems | purchase_order_delivery_items |
| PurchaseOrderDeliveryRejections | purchase_order_delivery_rejections |
| ProductionBatchQCRejectionJobs | production_batch_qc_rejection_jobs |
| PurchaseOrderSnap | purchase_order_snap |
| PurchaseOrderItemSnap | purchase_order_items_snap |
| ProductionBatchSnap | production_batch_snap |
| ProductionBatchQCSnap | production_batch_qc_snap |
| ProductionBatchQCRejectionSnap | production_batch_qc_rejections_snap |
| ProductionBatchQCRejectionJobSnap | production_batch_qc_rejection_jobs_snap |
| PurchaseOrderDeliverySnap | purchase_order_delivery_snap |
| PurchaseOrderDeliveryItemSnap | purchase_order_delivery_items_snap |
| PurchaseOrderDeliveryRejectionSnap | purchase_order_delivery_rejections_snap |


## Working conventions

- Keep route registration in `src/routes/__init__.py` and `app.py` in sync when adding blueprints.
- Preserve existing user changes and avoid modifying local exports or secrets.
- No automated test suite was found in the project. Validate changes with targeted checks and use a safe database for workflow testing.
- `PROJECT_CONTEXT.md` and `local/` are ignored by the current `.gitignore`. Changes to ignored files do not appear in ordinary Git status.
