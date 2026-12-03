from flask import (
    Blueprint, current_app, render_template,
    request, redirect, url_for, abort, flash
)
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .photos import linked_photos

from .scan_review import review_fields, approve_scan
from .scanner import photograph_hash
from pathlib import Path

from .scanner import scanner_availability
from .scan_service import run_linked_scan
from .scan_history import (
    scan_history_available,
    get_scan_history
)

from modules.photo_manager.editing import (
    csrf_token, valid_csrf
)


def create_scanner_blueprint(
    db, login_required, admin_required, current_user
):

    bp = Blueprint(
        "nameplate_scanner",
        __name__
    )

    @bp.route(
        "/equipment/<int:equipment_id>/scan/"
        "<category>/<int:photo_id>",
        methods=["GET", "POST"]
    )
    @login_required
    @admin_required
    def scan_photo(equipment_id, category, photo_id):

        if not scan_history_available(db):
            abort(503)

        if category not in {
            "customer_photo", "property_photo"
        }:
            abort(404)

        unit = db.session.execute(text("""
            SELECT *
            FROM equipment
            WHERE id = :id
        """), {"id": equipment_id}).mappings().first()

        if unit is None:
            abort(404)

        root = current_app.config["UPLOAD_FOLDER"]

        links = linked_photos(
            db, equipment_id, root
        )

        record = next(
            (
                link for link in links
                if link["photo_category"] == category
                and link["photo_id"] == photo_id
            ),
            None
        )

        if record is None:
            abort(404)

        if not record["photo"]["available"]:
            abort(404)

        if request.method == "POST":

            if not valid_csrf(
                request.form.get("csrf_token")
            ):
                abort(403)

            action = request.form.get("action", "scan")

            if action == "approve":

                try:
                    scan_id = int(request.form.get("scan_id", ""))

                    if request.form.get("expected_component") != record["component"]:
                        raise ValueError(
                            "Photograph classification changed. "
                            "Reload before approving."
                        )

                    scan = db.session.execute(text("""
                        SELECT id
                        FROM equipment_nameplate_scans
                        WHERE id = :scan_id
                        AND equipment_id = :equipment_id
                        AND photo_category = :category
                        AND photo_id = :photo_id
                    """), {
                        "scan_id": scan_id,
                        "equipment_id": equipment_id,
                        "category": category,
                        "photo_id": photo_id
                    }).scalar()

                    if scan is None:
                        raise ValueError("Invalid scan selection")

                    selected_fields = request.form.getlist(
                        "approved_field"
                    )

                    values = {
                        field: request.form.get("value_" + field, "")
                        for field in selected_fields
                    }

                    expected = {
                        field: request.form.get("expected_" + field, "")
                        for field in selected_fields
                    }

                    approved = approve_scan(
                        db,
                        root,
                        equipment_id,
                        scan_id,
                        values,
                        expected,
                        current_user().id,
                        overwrite_confirmed=(
                            request.form.get("overwrite_confirmed")
                            == "yes"
                        ),
                        expected_component=record["component"]
                    )

                    flash(
                        f"{len(approved)} approved equipment "
                        "fields saved successfully."
                    )

                except (ValueError, LookupError, OSError) as error:
                    db.session.rollback()
                    flash(str(error))

                except SQLAlchemyError:
                    db.session.rollback()
                    current_app.logger.exception(
                        "Nameplate approval failed"
                    )
                    flash("Approval unsuccessful. No changes saved.")

                return redirect(url_for(
                    "nameplate_scanner.scan_photo",
                    equipment_id=equipment_id,
                    category=category,
                    photo_id=photo_id,
                    scan_id=request.form.get("scan_id")
                ))

            if action != "scan":
                abort(400)

            engine = request.form.get("engine", "ocr")

            approved = (
                request.form.get("paid_scan_approved")
                == "yes"
            )

            try:

                result = run_linked_scan(
                    db,
                    root,
                    equipment_id,
                    category,
                    photo_id,
                    current_user().id,
                    engine=engine,
                    paid_scan_approved=approved
                )

                if result.get("reused"):
                    flash(
                        "Previous scan reused. "
                        "No additional API request made."
                    )
                else:
                    flash(
                        "Recognition complete. "
                        "Review all extracted information."
                    )

                return redirect(url_for(
                    "nameplate_scanner.scan_photo",
                    equipment_id=equipment_id,
                    category=category,
                    photo_id=photo_id,
                    scan_id=result["id"]
                ))

            except (
                ValueError,
                PermissionError,
                RuntimeError,
                OSError
            ):

                db.session.rollback()

                flash(
                    "Recognition could not be completed. "
                    "Check scanner availability and try again."
                )

            except SQLAlchemyError:

                db.session.rollback()

                current_app.logger.exception(
                    "Nameplate scan storage failed"
                )

                flash(
                    "Recognition results could not be saved. "
                    "Check API usage before repeating a paid scan."
                )

            except Exception as error:

                db.session.rollback()

                current_app.logger.warning(
                    "Nameplate recognition failed: %s",
                    type(error).__name__
                )

                flash(
                    "Recognition service unavailable. "
                    "Check API usage before repeating a paid scan."
                )

            return redirect(url_for(
                "nameplate_scanner.scan_photo",
                equipment_id=equipment_id,
                category=category,
                photo_id=photo_id
            ))

        history = [
            scan for scan in get_scan_history(
                db, equipment_id
            )
            if scan["photo_category"] == category
            and scan["photo_id"] == photo_id
        ]

        selected_id = request.args.get(
            "scan_id", type=int
        )

        selected = next(
            (
                scan for scan in history
                if scan["id"] == selected_id
            ),
            history[0] if history else None
        )

        approval_fields = []
        source_changed = False

        if selected is not None:

            source_path = Path(root) / record["photo"]["filename"]

            source_changed = (
                photograph_hash(source_path)
                != selected["photograph_sha256"]
                or record["photo"].get("rotation", 0)
                != selected["rotation"]
            )

            if (
                selected["review_status"] == "pending"
                and not source_changed
            ):
                approval_fields = review_fields(
                    dict(unit),
                    record["component"],
                    selected["fields"]
                )

        return render_template(
            "equipment_nameplate_scan.html",
            unit=dict(unit),
            record=record,
            photo=record["photo"],
            availability=scanner_availability(),
            history=history,
            selected=selected,
            approval_fields=approval_fields,
            source_changed=source_changed,

            csrf=csrf_token(),
            user=current_user()
        )

    return bp
