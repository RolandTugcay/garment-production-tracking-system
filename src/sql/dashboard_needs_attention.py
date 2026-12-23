# Needs Attention Query

from sqlalchemy import text


NEEDS_ATTENTION = text("""
    WITH inspection_void_request AS (
    SELECT
        'Inspection Void Request' AS name_,
        'Batch: ' || b.code || ', Inspection: ' || qc.code AS reference_line_1,
        NULL AS reference_line_2,
        COALESCE(w.first_name || ' ' || w.last_name, u.username) AS entity_name,
        qc.void_requested_at AS timestamp_,
        CURRENT_DATE - qc.void_requested_at::date AS days
    FROM production_batch_qc AS qc
    INNER JOIN production_batch AS b
        ON qc.production_batch_id = b.id
    INNER JOIN users AS u
        ON qc.void_request_by_user_id = u.id
    LEFT JOIN workers AS w
        ON u.worker_id = w.id	
    WHERE qc.void_requested_at IS NOT NULL
        AND qc.voided_at IS NULL
    ),

    rejection_void_request AS (
    SELECT
        'Rejection Void Request' AS name_,
        'Batch: ' || b.code || ', Inspection: ' || qc.code || ', Rejection: ' || r.code AS reference_line_1,
        NULL AS reference_line_2,
        COALESCE(w.first_name || ' ' || w.last_name, u.username) AS entity_name,
        r.void_requested_at AS timestamp_,
        CURRENT_DATE - r.void_requested_at::date AS days
    FROM production_batch_qc_rejections AS r
    INNER JOIN production_batch_qc AS qc
        ON r.production_batch_qc_id = qc.id
    INNER JOIN production_batch AS b
        ON qc.production_batch_id = b.id
    INNER JOIN users AS u
        ON r.void_request_by_user_id = u.id
    LEFT JOIN workers AS w
        ON u.worker_id = w.id
    WHERE r.void_requested_at IS NOT NULL
        AND r.voided_at IS NULL
    ),

    job_assn_void_request AS (
    SELECT
        'Job Assignment Void Request' AS name_,
        'Batch: ' || b.code || ', Inspection: ' || qc.code || ', Rejection: ' || r.code AS reference_line_1,
        'Job Assn: ' || w.first_name || ' ' || w.last_name || ' - ' || g.name AS reference_line_2,
        COALESCE(w.first_name || ' ' || w.last_name, u.username) AS entity_name,
        j.void_requested_at AS timestamp_,
        CURRENT_DATE - j.void_requested_at::date AS days
    FROM production_batch_qc_rejection_jobs AS j
    INNER JOIN production_batch_qc_rejections AS r
        ON j.rejection_id = r.id
    INNER JOIN production_batch_qc AS qc
        ON r.production_batch_qc_id = qc.id
    INNER JOIN production_batch AS b
        ON qc.production_batch_id = b.id
    INNER JOIN garment_jobs AS g
        ON j.garment_job_id = g.id
    INNER JOIN users AS u
        ON j.void_request_by_user_id = u.id
    LEFT JOIN workers AS w
        ON u.worker_id = w.id
    WHERE j.void_requested_at IS NOT NULL
        AND j.voided_at IS NULL
    ),

    po_near_due_date AS (
    SELECT
        'PO Near Due Date' AS name_,
        'PO Number: ' || p.po_number AS reference_line_1,
        'Customer: ' || c.code AS reference_line_2,
        NULL AS entity_name,
        p.due_date::date AS timestamp_,
        (p.due_date - CURRENT_DATE)  AS days
    FROM purchase_order AS p
    INNER JOIN customers AS c
        ON p.customer_id = c.id
    WHERE 
        (p.due_date - CURRENT_DATE) <= 7
        AND p.status NOT IN ('Completed','Canceled')
    ),

    po_inspected AS (
    SELECT 
        b.purchase_order_id,
        SUM(qc.quantity) AS inspected
    FROM purchase_order AS po
    INNER JOIN production_batch AS b
        ON po.id = b.purchase_order_id
    INNER JOIN production_batch_qc AS qc
        ON b.id = qc.production_batch_id
    WHERE qc."type" = 'Initial'
        AND qc.voided_at IS NULL
        AND po.status NOT IN ('Completed','Canceled')
    GROUP BY b.purchase_order_id
    ),

    po_delivered AS (
    SELECT 
        po.id AS purchase_order_id,
        SUM(di.quantity) AS delivered
    FROM purchase_order AS po
    INNER JOIN purchase_order_delivery AS d
        ON po.id = d.purchase_order_id
    INNER JOIN purchase_order_delivery_items AS di
        ON d.id = di.purchase_order_delivery_id
    WHERE d.type = 'Initial'
        AND d.voided_at IS NULL
        AND po.status NOT IN ('Completed','Canceled')
    GROUP BY po.id
    ),

    po_completion_ready AS (
    SELECT
        'PO Completion Ready' AS name_,
        'PO Number: ' || po.po_number AS reference_line_1,
        'Customer:' || c.code AS reference_line_2,
        NULL AS entity_name,
        po.due_date::date AS timestamp_,
        (po.due_date - CURRENT_DATE)  AS days
    FROM purchase_order AS po
    INNER JOIN customers AS c
        ON po.customer_id = c.id
    INNER JOIN po_inspected AS ins
        ON po.id = ins.purchase_order_id
    INNER JOIN po_delivered AS del
        ON po.id = del.purchase_order_id
    WHERE po.status NOT IN ('Completed','Canceled')
        AND ins.inspected = 100 AND del.delivered = 100
    ),

    union_cte AS (
    SELECT * FROM inspection_void_request
    UNION 
    SELECT * FROM rejection_void_request
    UNION 
    SELECT * FROM job_assn_void_request
    UNION 
    SELECT * FROM po_near_due_date
    UNION
    SELECT * FROM po_completion_ready
    )

    SELECT * FROM union_cte ORDER BY timestamp_;
""")