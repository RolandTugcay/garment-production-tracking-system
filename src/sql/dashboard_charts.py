from sqlalchemy import text

PROD_OVERVIEW = text("""
    WITH prod_overview_cte AS (
    SELECT
            TO_CHAR(qc.inspected_at, 'YYYY-MM-DD') AS date,
            SUM(qc.quantity) AS inspected,
            COALESCE(SUM(r.rejected), 0) AS rejected,
            SUM(qc.quantity) - COALESCE(SUM(r.rejected), 0) AS passed
        FROM public.production_batch_qc qc
        LEFT JOIN (
            SELECT
                r.production_batch_qc_id,
                SUM(r.quantity) AS rejected
            FROM public.production_batch_qc_rejections r
            INNER JOIN public.production_batch_qc qc2
                ON qc2.id = r.production_batch_qc_id
            WHERE qc2.type = 'Initial'
            AND qc2.voided_at IS NULL
            AND r.voided_at IS NULL
            GROUP BY r.production_batch_qc_id
        ) r ON r.production_batch_qc_id = qc.id
        WHERE qc.type IN ('Initial', 'Reinspection')
        AND qc.voided_at IS NULL
        GROUP BY qc.inspected_at
        ORDER BY qc.inspected_at
    )

    SELECT 
        date, 
        SUM(inspected) AS inspected,
        SUM(rejected) AS rejected,
        SUM(passed) AS passed
    FROM prod_overview_cte
    GROUP BY date ORDER BY date DESC;
""")


BATCH_PROGRESS = text("""
    WITH item_cte AS (
    SELECT 
        b.code AS batch_code, 
        g.name AS garment_type,
        pitm.brand, 
        pitm.code AS item_code,
        pitm.color,
        SUM(pitm.quantity) AS quantity
    FROM production_batch AS b
    INNER JOIN purchase_order_items AS pitm
        ON b.brand = pitm.brand AND b.item_code = pitm.code AND b.style_name = pitm.style_name
    INNER JOIN garment_types AS g
        ON pitm.garment_type_id = g.id
    WHERE b.status not in ('Completed','Canceled')
    GROUP BY b.code, g.name, pitm.brand, pitm.code, pitm.color
    ),	
    inspected_cte AS (
    SELECT 
        b.code AS batch_code, 
        g.name AS garment_type,
        pitm.brand, 
        pitm.code AS item_code,
        pitm.color,
        SUM(qc.quantity) AS inspected
    FROM production_batch_qc AS qc
    INNER JOIN production_batch AS b
        ON qc.production_batch_id = b.id
    INNER JOIN purchase_order_items AS pitm
        ON qc.purchase_order_item_id = pitm.id
    INNER JOIN garment_types AS g
        ON pitm.garment_type_id = g.id
    WHERE type = 'Initial' 
        AND voided_at IS NULL
        AND b.status not in ('Completed','Canceled')
    GROUP BY b.code, g.name, pitm.brand, pitm.code, pitm.color
    )

    SELECT 
        itm.*, 
        COALESCE(ins.inspected,0) AS inspected,
        CASE
            WHEN COALESCE(itm.quantity, 0) = 0
            OR COALESCE(ins.inspected, 0) = 0 THEN 0
            ELSE ROUND(
                ins.inspected::numeric / itm.quantity * 100
            )::integer
        END AS progress_pct
    FROM item_cte AS itm
    LEFT JOIN inspected_cte AS ins
    ON itm.batch_code = ins.batch_code
        AND itm.garment_type = ins.garment_type
        AND itm.brand = ins.brand
        AND itm.item_code = ins.item_code
        AND itm.color = ins.color;
""")


PO_STATUS_DIST = text("""
    SELECT
        status,
        COUNT(id) AS "count"
    FROM purchase_order
    GROUP BY status;
""")

BACTH_STATUS_DIST = text("""
    SELECT 
        status,
        COUNT(id) AS "count"
    FROM production_batch
    GROUP BY status;
""")