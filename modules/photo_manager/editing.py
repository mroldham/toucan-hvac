from sqlalchemy import text
from datetime import datetime, timezone
import secrets
import hmac

from flask import session


PHOTO_TABLES = {
    "customer_photo": "customer_photo",
    "property_photo": "property_photo"
}

VALID_ROTATIONS = {0, 90, 180, 270}


def csrf_token():
    if not session.get("photo_csrf_token"):
        session["photo_csrf_token"] = secrets.token_hex(32)

    return session["photo_csrf_token"]


def valid_csrf(token):
    expected = session.get("photo_csrf_token", "")

    return bool(
        expected
        and token
        and hmac.compare_digest(expected, token)
    )


def get_photo(db, category, photo_id):
    table = PHOTO_TABLES.get(category)

    if table is None:
        return None

    row = db.session.execute(
        text(f"""
            SELECT id, filename, caption
            FROM {table}
            WHERE id = :photo_id
        """),
        {"photo_id": photo_id}
    ).mappings().first()

    return dict(row) if row else None


def get_rotation(db, category, photo_id):
    rotation = db.session.execute(
        text("""
            SELECT rotation
            FROM photo_edit_settings
            WHERE photo_category = :category
            AND photo_id = :photo_id
        """),
        {
            "category": category,
            "photo_id": photo_id
        }
    ).scalar()

    return rotation if rotation in VALID_ROTATIONS else 0


def save_edit(db, category, photo_id, rotation,
              caption, user_id):

    table = PHOTO_TABLES.get(category)

    if table is None:
        raise ValueError("Invalid photograph category")

    if rotation not in VALID_ROTATIONS:
        raise ValueError("Invalid photograph rotation")

    if len(caption) > 255:
        raise ValueError("Caption must be 255 characters or fewer")

    if not get_photo(db, category, photo_id):
        raise LookupError("Photograph not found")

    try:
        db.session.execute(
            text(f"""
                UPDATE {table}
                SET caption = :caption
                WHERE id = :photo_id
            """),
            {
                "caption": caption,
                "photo_id": photo_id
            }
        )

        db.session.execute(
            text("""
                INSERT INTO photo_edit_settings
                (
                    photo_category,
                    photo_id,
                    rotation,
                    updated_at,
                    updated_by
                )
                VALUES
                (
                    :category,
                    :photo_id,
                    :rotation,
                    :updated_at,
                    :updated_by
                )
                ON CONFLICT(photo_category, photo_id)
                DO UPDATE SET
                    rotation = excluded.rotation,
                    updated_at = excluded.updated_at,
                    updated_by = excluded.updated_by
            """),
            {
                "category": category,
                "photo_id": photo_id,
                "rotation": rotation,
                "updated_at": datetime.now(timezone.utc),
                "updated_by": user_id
            }
        )

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise
