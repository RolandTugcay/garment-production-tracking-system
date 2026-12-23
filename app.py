import os

from dotenv import load_dotenv
load_dotenv()

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import or_, text

from src.extensions import database_url, db, login_manager
import src.routes as routes
import src.models as models
import src.models_snap as models_snap  # Register snapshot tables with SQLAlchemy.

app = Flask(__name__)

secret_key = os.getenv("FLASK_SECRET_KEY")
if not secret_key:
    raise RuntimeError("Set FLASK_SECRET_KEY in your environment or .env file.")

app.config["SECRET_KEY"] = secret_key
app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)
login_manager.init_app(app)
csrf = CSRFProtect(app)

app.register_blueprint(routes.dashboard_bp)
app.register_blueprint(routes.worker_classes_bp)
app.register_blueprint(routes.workers_bp)
app.register_blueprint(routes.users_bp)
app.register_blueprint(routes.customers_bp)
app.register_blueprint(routes.customer_contacts_bp)
app.register_blueprint(routes.garment_types_bp)
app.register_blueprint(routes.garment_jobs_bp)
app.register_blueprint(routes.purchase_orders_bp)
app.register_blueprint(routes.purchase_order_completion_bp)
app.register_blueprint(routes.purchase_order_form_bp)
app.register_blueprint(routes.production_batch_bp)
app.register_blueprint(routes.production_batch_qc_bp)
app.register_blueprint(routes.production_batch_qc_form_bp)
app.register_blueprint(routes.purchase_order_delivery_bp)
app.register_blueprint(routes.purchase_order_delivery_form_bp)
app.register_blueprint(routes.purchase_order_delivery_rejection_bp)

#=========================== LOGIN ===========================
@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(models.User, int(user_id))
    except (TypeError, ValueError):
        return None


@app.context_processor
def inject_navbar_profile():
    # Load the linked worker and worker-class name for the navbar.
    navbar_worker = None

    if current_user.is_authenticated and current_user.worker_id is not None:
        navbar_worker = db.session.execute(
            db.select(
                models.Worker.first_name,
                models.Worker.last_name,
                models.WorkerClass.name.label("class_name"),
            )
            .join(
                models.WorkerClass,
                models.Worker.worker_class_id == models.WorkerClass.id,
            )
            .where(models.Worker.id == current_user.worker_id)
        ).one_or_none()

    return {"navbar_worker": navbar_worker}


#=========================== LOGIN VALIDATION ===========================
@app.route("/", methods=["GET", "POST"])
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.dashboard"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        user = models.User.query.filter_by(username=username, status='Active').first()

        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for("dashboard.dashboard"))

        flash("Invalid username or password.", "danger")

    return render_template("index.html")


#=========================== LOGOUT ===========================
@app.post("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("index"))


#=========================== FORGOT PASSWORD ===========================
@app.post("/forgot-password")
def forgot_password():
    username = (request.form.get("username") or "").strip()
    user = models.User.query.filter_by(username=username).first()

    if user:
        # Check if the user is active
        if user.status != 'Active':
            flash("User is not active. Please contact the administrator.", "danger")
        else:
            # Set the reset_password flag to True
            user.reset_password = True
            db.session.commit()

            flash("Password reset requested. Please contact the administrator.", "success")
    else:
        flash("User not found.", "danger")

    return redirect(url_for("index"))


#=========================== CHANGE PASSWORD ===========================
@app.post("/change-password")
@login_required
def change_password():
    old_password = (request.form.get("old_password") or "").strip()
    new_password = (request.form.get("new_password") or "").strip()
    is_valid_password = current_user.check_password(old_password)

    if not old_password or not new_password:
        flash("Old password and new password are required.", "danger")
        return redirect(url_for("dashboard.dashboard"))

    if new_password and len(new_password) < 8:
        flash("New password must be at least 8 characters.", "danger")
        return redirect(url_for("dashboard.dashboard"))

    if not is_valid_password:
        flash("Old password is incorrect.", "danger")
        return redirect(url_for("dashboard.dashboard"))

    else:
        if old_password == new_password:
            flash("No changes were made.", "info")
            return redirect(url_for("dashboard.dashboard"))
        else:
            try:
                current_user.set_password(new_password)
                db.session.commit()

                flash("Password changed successfully.", "success")
                return redirect(url_for("dashboard.dashboard"))
            except Exception as e:
                db.session.rollback()
                app.logger.error(f"Error changing password: {e}")
                flash("An error occurred while changing the password. Please try again.", "danger")
                return redirect(url_for("dashboard.dashboard"))
        

#=========================== /HEALTH/DB ===========================
@app.get("/health/db")
def check_database():
    try:
        with db.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return jsonify(status="connected"), 200

    except Exception:
        app.logger.exception("Database health failed")
        return jsonify(status="error", message="Database connection failed"), 503

if __name__ == "__main__":
    app.run(debug=True)

