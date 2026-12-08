from flask import Blueprint, render_template
from .activity import recent_activity


def create_blueprint(login_required, admin_required, current_user):
    bp = Blueprint(
        "security_manager",
        __name__,
        url_prefix="/admin/security"
    )

    @bp.get("/")
    @login_required
    @admin_required
    def dashboard():
        events, counts = recent_activity()

        return render_template(
            "security_center.html",
            events=events,
            counts=counts,
            user=current_user()
        )

    return bp
