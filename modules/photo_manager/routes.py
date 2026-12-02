from flask import Blueprint, current_app, render_template
from flask import request
from .search import search_photos
from .maps import build_photo_markers
from .restoration import restore_photo
from pathlib import Path
from PIL import Image

from flask import abort, flash, redirect, url_for
from sqlalchemy import inspect
from .editing import (
    csrf_token, valid_csrf, get_photo,
    get_rotation, save_edit
)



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

        view = request.args.get("view", "gallery")

        if view not in {"gallery", "map"}:
            view = "gallery"

        markers = []
        without_location = 0

        if view == "map":
            markers, without_location = build_photo_markers(results)

        return render_template(
            "photo_manager.html",
            user=current_user(),
            photos=results[start:start + page_size],
            filters=filters,
            total=total,
            page=page,
            pages=pages,
            view=view,
            markers=markers,
            without_location=without_location
        )

    @bp.route("/<category>/<int:photo_id>/edit",
              methods=["GET", "POST"])
    @login_required
    @admin_required
    def edit_photo(category, photo_id):

        if not inspect(db.engine).has_table("photo_edit_settings"):
            abort(503, description="Photo editing setup incomplete.")

        photo = get_photo(db, category, photo_id)

        if photo is None:
            abort(404)

        if request.method == "POST":

            if not valid_csrf(request.form.get("csrf_token")):
                abort(403)

            try:
                rotation = int(request.form.get("rotation", "0"))
                caption = request.form.get("caption", "").strip()

                save_edit(
                    db, category, photo_id,
                    rotation, caption, current_user().id
                )

            except (ValueError, LookupError):
                flash("Invalid photograph editing settings.")
                return redirect(url_for(
                    "photo_manager.edit_photo",
                    category=category,
                    photo_id=photo_id
                ))

            flash("Photograph changes saved.")

            return redirect(url_for(
                "photo_manager.edit_photo",
                category=category,
                photo_id=photo_id
            ))

        return render_template(
            "photo_editor.html",
            user=current_user(),
            photo=photo,
            category=category,
            rotation=get_rotation(db, category, photo_id),
            csrf=csrf_token()
        )

    @bp.route("/<category>/<int:photo_id>/restore",
              methods=["GET", "POST"])
    @login_required
    @admin_required
    def restore_missing_photo(category, photo_id):

        photo = get_photo(db, category, photo_id)

        if photo is None:
            abort(404)

        root = Path(current_app.config["UPLOAD_FOLDER"])
        filename = photo["filename"] or ""

        if not filename or Path(filename).name != filename:
            abort(400)

        if (root / filename).exists():
            flash("This photograph already exists. Restoration refused.")
            return redirect(url_for("photo_manager.gallery"))

        if request.method == "POST":
            if not valid_csrf(request.form.get("csrf_token")):
                abort(403)

            selected = request.files.get("photo")

            if not selected or not selected.filename:
                flash("Please select a photograph.")

            elif request.form.get("confirmed") != "yes":
                flash("Please confirm that this is the correct photograph.")

            else:
                try:
                    restore_photo(
                        db, root, category,
                        photo_id, selected
                    )

                except (ValueError, LookupError, OSError,
                        Image.DecompressionBombError,
                        Image.DecompressionBombWarning):

                    current_app.logger.exception(
                        "Photo restoration failed: category=%s record=%s extension=%s content_type=%s",
                        category,
                        photo_id,
                        Path(selected.filename).suffix.lower(),
                        selected.mimetype
                    )

                    flash(
                        "Unable to restore the selected photograph. "
                        "Diagnostic information recorded."
                    )

                else:
                    flash("Photograph successfully restored.")

                    return redirect(url_for(
                        "photo_manager.gallery"
                    ))

        return render_template(
            "photo_restore.html",
            user=current_user(),
            photo=photo,
            category=category,
            csrf=csrf_token()
        )


    @bp.get("/<category>/<int:photo_id>/view")
    @login_required
    @admin_required
    def view_photo(category, photo_id):
        from .viewer import find_photo, find_original

        filters = {
            "q": request.args.get("q", "")[:200],
            "location": request.args.get("location", "")[:200],
            "category": request.args.get("category_filter", "all"),
            "availability": "available",
            "date_type": request.args.get("date_type", "taken"),
            "date_from": request.args.get("date_from", "")[:10],
            "date_to": request.args.get("date_to", "")[:10]
        }

        root = Path(current_app.config["UPLOAD_FOLDER"])

        results = search_photos(db, root, filters)

        selection = find_photo(results, category, photo_id)

        if selection is None:
            abort(404)

        photo = selection["photo"]

        navigation = dict(filters)
        navigation["category_filter"] = navigation.pop("category")
        navigation.pop("availability", None)

        def viewer_url(record):
            if record is None:
                return None

            return url_for(
                "photo_manager.view_photo",
                category=record["category"],
                photo_id=record["id"],
                page=request.args.get("page", 1, type=int),
                **navigation
            )

        return render_template(
            "photo_view.html",
            user=current_user(),
            title=photo["caption"] or "Photograph",
            subtitle=" - ".join(
                value for value in (
                    photo["customer_name"],
                    photo.get("property_name"),
                    photo.get("address")
                ) if value
            ),
            photo_url=url_for(
                "uploaded_photo",
                filename=photo["filename"]
            ),
            caption=photo["caption"],
            latitude=photo["latitude"],
            longitude=photo["longitude"],
            rotation=photo["rotation"],
            date_taken=photo["date_taken"],
            uploaded_date=photo["uploaded_date"],
            photo_position=selection["position"],
            photo_total=selection["total"],
            previous_url=viewer_url(selection["previous"]),
            next_url=viewer_url(selection["next"]),
            edit_url=url_for(
                "photo_manager.edit_photo",
                category=category,
                photo_id=photo_id
            ),
            original_url=url_for(
                "photo_manager.download_original",
                category=category,
                photo_id=photo_id
            ) if find_original(root, photo["filename"]) else None,
            back_url=url_for(
                "photo_manager.gallery",
                page=request.args.get("page", 1, type=int),
                **filters
            )
        )

    @bp.get("/<category>/<int:photo_id>/original")
    @login_required
    @admin_required
    def download_original(category, photo_id):
        from flask import send_file
        from .viewer import find_original

        photo = get_photo(db, category, photo_id)

        if photo is None:
            abort(404)

        original = find_original(
            current_app.config["UPLOAD_FOLDER"],
            photo["filename"]
        )

        if original is None:
            abort(404)

        response = send_file(
            original,
            as_attachment=True,
            download_name=original.name,
            conditional=False
        )

        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"

        return response

    return bp
