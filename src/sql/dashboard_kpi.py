"""
Dashboard KPI Queries — Raw SQL as text() constants.
"""
from sqlalchemy import text

# ============================================================
# 1. OPEN PURCHASE ORDERS
# Count of POs not completed or canceled.
# ============================================================
OPEN_POS_COUNT = text("""
    SELECT COUNT(*) AS open_pos_count
    FROM public.purchase_order
    WHERE LOWER(status) NOT IN ('completed', 'canceled')
""")

# ============================================================
# 2. UNITS IN PRODUCTION
# Sum of PO item quantities that have a non-canceled production batch.
# Uses the same effective-quantity logic as purchase_orders.py:
# inner join on (purchase_order_id, brand, code/item_code, style_name).
# ============================================================
UNITS_IN_PRODUCTION = text("""
    SELECT COALESCE(SUM(pbi.quantity), 0) AS units_in_production
    FROM public.purchase_order_items pbi
    JOIN public.production_batch pb
      ON pbi.purchase_order_id = pb.purchase_order_id
     AND pbi.brand = pb.brand
     AND pbi.code = pb.item_code
     AND pbi.style_name = pb.style_name
    WHERE LOWER(pb.status) = 'in-production';
""")

# ============================================================
# 3. INSPECTED THIS MONTH
# Sum of Initial QC quantities on non-canceled batches,
# non-voided, inspected in the current calendar month.
# ============================================================
INSPECTED_THIS_MONTH = text("""
    SELECT COALESCE(SUM(pbqc.quantity), 0) AS inspected_this_month
    FROM public.production_batch_qc pbqc
    JOIN public.production_batch pb
      ON pbqc.production_batch_id = pb.id
    WHERE pbqc.voided_at IS NULL
      AND pbqc.type = 'Initial'
      AND LOWER(pb.status) != 'canceled'
      AND pbqc.inspected_at >= DATE_TRUNC('month', CURRENT_DATE)
      AND pbqc.inspected_at <  DATE_TRUNC('month', CURRENT_DATE) + INTERVAL '1 month'
""")

# ============================================================
# 4. DELIVERED THIS MONTH
# Sum of Initial delivery item quantities on non-canceled batches,
# non-voided deliveries, delivered in the current calendar month.
# Joins through PO item -> batch to respect effective-quantity grouping.
# ============================================================
DELIVERED_THIS_MONTH = text("""
    SELECT COALESCE(SUM(podi.quantity), 0) AS delivered_this_month
    FROM public.purchase_order_delivery_items podi
    JOIN public.purchase_order_delivery pod
      ON podi.purchase_order_delivery_id = pod.id
    JOIN public.purchase_order_items poi
      ON podi.purchase_order_item_id = poi.id
    JOIN public.production_batch pb
      ON poi.purchase_order_id = pb.purchase_order_id
     AND poi.brand = pb.brand
     AND poi.code = pb.item_code
     AND poi.style_name = pb.style_name
    WHERE pod.voided_at IS NULL
      AND pod.type = 'Initial'
      AND LOWER(pb.status) != 'canceled'
      AND pod.delivery_date >= DATE_TRUNC('month', CURRENT_DATE)
      AND pod.delivery_date <  DATE_TRUNC('month', CURRENT_DATE) + INTERVAL '1 month'
""")

# ============================================================
# Usage example (in a route):
# ------------------------------------------------------------
# from src.sql.dashboard import (
#     OPEN_POS_COUNT,
#     UNITS_IN_PRODUCTION,
#     INSPECTED_THIS_MONTH,
#     DELIVERED_THIS_MONTH,
# )
#
# @app.get("/dashboard")
# @login_required
# def dashboard():
#     open_pos = db.session.execute(OPEN_POS_COUNT).scalar()
#     units_in_prod = db.session.execute(UNITS_IN_PRODUCTION).scalar()
#     inspected = db.session.execute(INSPECTED_THIS_MONTH).scalar()
#     delivered = db.session.execute(DELIVERED_THIS_MONTH).scalar()
#     return render_template("dashboard.html",
#         open_pos=open_pos,
#         units_in_production=units_in_prod,
#         inspected_this_month=inspected,
#         delivered_this_month=delivered,
#     )
# ============================================================