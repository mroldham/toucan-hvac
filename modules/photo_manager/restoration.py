from pathlib import Path
from sqlalchemy import text
from .editing import PHOTO_TABLES, get_photo
from .formats import save_photo
from .metadata import extract_gps_coordinates


def restore_photo(db, upload_folder, category,
                  photo_id, file_storage):

    table = PHOTO_TABLES.get(category)

    if table is None:
        raise ValueError("Invalid photograph category")

    photo = get_photo(db, category, photo_id)

    if photo is None:
        raise LookupError("Photograph record not found")

    root = Path(upload_folder)
    old_name = photo["filename"] or ""

    if not old_name or Path(old_name).name != old_name:
        raise ValueError("Invalid existing photograph filename")

    if (root / old_name).exists():
        raise ValueError(
            "Photograph already exists. Restoration refused."
        )

    filename, latitude, longitude = save_photo(
        file_storage,
        f"restored_{category}_{photo_id}",
        root,
        extract_gps_coordinates
    )

    try:
        result = db.session.execute(
            text(f"""
                UPDATE {table}
                SET filename = :new_filename,
                    latitude = COALESCE(:latitude, latitude),
                    longitude = COALESCE(:longitude, longitude)
                WHERE id = :photo_id
                  AND filename = :old_filename
            """),
            {
                "new_filename": filename,
                "latitude": latitude,
                "longitude": longitude,
                "photo_id": photo_id,
                "old_filename": old_name
            }
        )

        if result.rowcount != 1:
            raise RuntimeError(
                "Photograph record changed during restoration."
            )

        db.session.commit()

    except Exception:
        db.session.rollback()

        import logging
        logging.getLogger(__name__).exception(
            "Photo restoration transaction failed. "
            "Retained recovery file for reconciliation: %s",
            filename
        )

        raise

    return filename
