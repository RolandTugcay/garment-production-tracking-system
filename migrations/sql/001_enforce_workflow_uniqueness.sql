-- Apply with psql against the application database.
-- This migration preserves rows. It will stop if existing garment-job rows
-- contain duplicate (garment_type_id, sequence_number) pairs; resolve those
-- duplicates before retrying.
BEGIN;

DROP INDEX IF EXISTS public.uq_customer_contacts_one_primary_per_customer;
CREATE UNIQUE INDEX uq_customer_contacts_one_primary_per_customer
    ON public.customer_contacts (customer_id)
    WHERE is_primary = 'Yes' AND customer_id IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'uq_garment_job_templates_type_seq_num'
          AND conrelid = 'public.garment_job_templates'::regclass
    ) THEN
        ALTER TABLE public.garment_job_templates
            ADD CONSTRAINT uq_garment_job_templates_type_seq_num
            UNIQUE (garment_type_id, sequence_number);
    END IF;
END
$$;

COMMIT;
