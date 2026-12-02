from flask import Blueprint, current_app, render_template
from flask import request
from .search import search_photos


def create_photo_blueprint(
    db, login_required, admin_required, current_user
):
    bp = Blueprint(
        "photo_manager",
        __name__,
        url_prefix="/admin/photos"
    )

    @bp.get("/")
    @login_required
    @admin_required
    def gallery():

        filters = {
            "q": request.args.get("q", "")[:200],
            "location": request.args.get("location", "")[:200],
            "category": request.args.get("category", "all"),
            "availability": request.args.get("availability", "all"),
            "date_type": request.args.get("date_type", "taken"),
            "date_from": request.args.get("date_from", "")[:10],
            "date_to": request.args.get("date_to", "")[:10]
        }

        results = search_photos(
            db,
            current_app.config["UPLOAD_FOLDER"],
            filters
        )

        page = max(1, request.args.get("page", 1, type=int))
        page_size = 24
        total = len(results)
        pages = max(1, (total + page_size - 1) // page_size)
        page = min(page, pages)

        start = (page - 1) * page_size

        return render_template(
            "photo_manager.html",
            user=current_user(),
            photos=results[start:start + page_size],
            filters=filters,
            total=total,
            page=page,
            pages=pages
        )

    return bp
