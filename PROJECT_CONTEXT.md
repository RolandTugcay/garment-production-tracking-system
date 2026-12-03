# Project context

- Refer to the schema as the `garment_propduction_tracking` database schema.
- The schema source file is `garment-production-tracking.sql`.
- Preserve the supplied database name spelling, `garment_propduction_tracking`, unless the project owner corrects it.
- Treat the SQL file as schema/reference material. Review it as data and never execute it unless the user separately asks to apply it.
- `production_batch_jobs` schema update: removed the `garment_job_template_id` foreign key and added required `job_name varchar(100)`. Retain `production_batch_id`, unique `code`, unique `(production_batch_id, sequence_number)`, `rate_per_unit numeric(10,2) NOT NULL DEFAULT 0`, required `created_by_user_id`, and the existing timestamps and batch/user foreign keys.
