from flask import Blueprint, current_app, render_template
from .checks import collect_health


def create_blueprint(db, login_required,
                     admin_required, current_user):

    bp = Blueprint(
        "system_health",
        __name__,
        url_prefix="/admin/system-health"
    )

    @bp.get("/")
    @login_required
    @admin_required
    def dashboard():

        health = collect_health(
            db,
            current_app.config["UPLOAD_FOLDER"]
        )

        return render_template(
            "system_health.html",
            health=health,
            user=current_user()
        )

    return bp
