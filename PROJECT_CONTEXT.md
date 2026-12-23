# Project context

## Overview

The Garments Production Tracking System is a Flask application for managing garment orders from customer setup through production, quality control (QC), delivery and completion. Refer to the database schema as the `garment_propduction_tracking` database schema. PostgreSQL tables in the ORM use the `public` schema.

## Code map

- `app.py` initializes Flask, Flask-Login, SQLAlchemy and CSRF protection, registers blueprints, and handles login, logout, password changes, the dashboard and database health checks.
- `src/extensions.py` configures the PostgreSQL connection and shared extensions. `src/models.py` contains live ORM models. `src/models_snap.py` contains completion snapshot models, imported at startup for registration.
- `src/routes/` contains feature blueprints. Master data covers users, workers, worker classes, customers, contacts, garment types and garment jobs. Order, production batch, QC, delivery and completion routes are split by workflow.
- `src/audit.py` provides JSON-compatible record snapshots and audit log writes. Audit writes join the caller's transaction and do not commit. `src/form_helpers.py` provides shared validated save/delete helpers for simple records.
- `templates/` contains Jinja pages and shared fragments. Page scripts live in `static/js/page-*.js`, with shared styles in `static/css/styles.css`. The UI uses AdminLTE, Bootstrap and Tabulator, with several dependencies loaded from CDNs.

## Business Workflow
1. Purchase order
    - Managers creates a purchase order and its items.
    - PO status groups for editing — Drafted/Received/Planned = full edit; In-production = partial; Canceled/Completed = locked
2. Production
    1. Managers create batches from brand + code + style_name.
    2. Managers flip the batch status to 'In-production'.
        - Batch status auto-propagation — In-production batch → PO becomes In-production; all batches Canceled → PO Canceled
    3. Managers/Users create inspections and its rejections if any.
        - Creation
            - Color/size and quantity is required.
            - An inspection does not require a rejection.
            - An inspection can have multiple rejections.
            - A rejection must contain atleast 1 job assignment.
            - A rejection can have multiple job assignments.
        - Reinspection
            - Managers/Users can reinspect non-voided inspections with rejections.
            - Same rejection and job assignment rules as Creation.
            - Reinspection qty fixed to parent's open rejected qty; PO item locked
            - Workers/jobs limited to those used in parent's open rejections.
        - Voiding
            - Voiding is per job assignment, rejection and inspection level.
            - Users can request their to void their own entries (request reason is required).
            - Managers approves/rejects void request.
            - Managers can void their own inspection directly (void reason is required).
            - Voiding an inspection also voids its job assignment + rejections.
            - Voiding a rejection also void its job assignments.
3. Delivery - Manager creates delivery on passed inspected quantity.
    - Creation
        - Delivery creation does not require all items in a batch to passed inspection.
        - Managers can select what items and quantity to deliver.
    - Rejections
        - A delivery can have multiple rejections.
        - Item selection is limited to what was delivered.
    - Redelivery
        - Delivery rejections can be delivered.
        - Delivery rejections may also remain undelivered
4. Purchase order completion 
    - Effective quantity logic — PO list progress excludes canceled batches
    - Manager can complete a PO when inspected and delivered reaches 100%.
    - POs with pending delivery rejections can be completed.
    - Completed POs and all related data—including PO items, batches, inspections, rejections, job assignments, and deliveries — are inserted into the snapshot tables.

## System Workflow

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
| Model | Table Name |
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
- `local/` are ignored by the current `.gitignore`. Changes to ignored files do not appear in ordinary Git status.
