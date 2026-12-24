#=========================== IMPORTS AND DEPENDENCIES ===========================
from flask import (
    Blueprint,
    render_template,
)
from flask_login import current_user, login_required

from src.extensions import db
from src.sql.dashboard_kpi import (
    OPEN_POS_COUNT,
    UNITS_IN_PRODUCTION,
    INSPECTED_THIS_MONTH,
    DELIVERED_THIS_MONTH,
)

from src.sql.dashboard_needs_attention import NEEDS_ATTENTION
from src.sql.dashboard_charts import PROD_OVERVIEW, BATCH_PROGRESS, PO_STATUS_DIST, BACTH_STATUS_DIST


#=========================== BLUEPRINT ===========================
dashboard_bp = Blueprint("dashboard", __name__)


#=========================== DASHBOARD ===========================
@dashboard_bp.get("/dashboard")
@login_required
def dashboard():
    # Unauthenticated users are already redirected to login by login_required;
    # current_user is available here for future role-based dashboard filtering.
    _ = current_user

    # Each KPI query returns a single scalar value.
    open_pos = db.session.execute(OPEN_POS_COUNT).scalar() or 0
    units_in_production = db.session.execute(UNITS_IN_PRODUCTION).scalar() or 0
    inspected_this_month = db.session.execute(INSPECTED_THIS_MONTH).scalar() or 0
    delivered_this_month = db.session.execute(DELIVERED_THIS_MONTH).scalar() or 0

    # Needs Attention is a multi-row result; mappings() gives dict-like rows
    # so the template can access item.name_, item.reference_line_1, etc.
    needs_attention = db.session.execute(NEEDS_ATTENTION).mappings().all()

    # Production Overview - returns multiple rows (one per day)
    prod_overview = [dict(row) for row in db.session.execute(PROD_OVERVIEW).mappings().all()]

    # Batch Progress - returns multiple rows
    batch_progress = db.session.execute(BATCH_PROGRESS).mappings().all()

    # Purchase Order Status Distribution
    po_status_dist = [dict(row) for row in db.session.execute(PO_STATUS_DIST).mappings().all()]

    # Batch Status Distribution
    batch_status_dist = [dict(row) for row in db.session.execute(BACTH_STATUS_DIST).mappings().all()]

    return render_template(
        "dashboard.html",
        open_pos=open_pos,
        units_in_production=units_in_production,
        inspected_this_month=inspected_this_month,
        delivered_this_month=delivered_this_month,
        needs_attention=needs_attention,
        prod_overview=prod_overview,
        batch_progress=batch_progress,
        po_status_dist=po_status_dist,
        batch_status_dist=batch_status_dist,
    )
