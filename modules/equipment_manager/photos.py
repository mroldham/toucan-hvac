from sqlalchemy import text, inspect
from pathlib import Path

COMPONENTS = (
    "general",
    "condenser",
    "furnace",
    "evaporator",
    "air_handler",
    "heat_pump",
    "ductwork",
    "thermostat",
    "electrical",
    "toucan_monitor"
)

PHOTO_TYPES = (
    "general",
    "nameplate",
    "installation",
    "repair",
    "inspection",
    "maintenance",
    "before",
    "after",
    "damage",
    "warranty"
)

PHOTO_CATEGORIES = {
    "customer_photo",
    "property_photo"
}


def photo_links_available(db):
    return inspect(db.engine).has_table(
        "equipment_photo_links"
    )


def eligible_photos(db, equipment_id, upload_folder):

    unit = db.session.execute(text("""
        SELECT e.id, e.property_id, p.customer_id
        FROM equipment e
        JOIN property p ON p.id = e.property_id
        WHERE e.id = :equipment_id
    """), {
        "equipment_id": equipment_id
    }).mappings().first()

    if unit is None:
        raise LookupError("Equipment not found")

    rotations = {}

    if inspect(db.engine).has_table("photo_edit_settings"):
        rows = db.session.execute(text("""
            SELECT photo_category, photo_id, rotation
            FROM photo_edit_settings
        """)).mappings()

        rotations = {
            (row["photo_category"], row["photo_id"]): row["rotation"]
            for row in rows
        }

    root = Path(upload_folder).resolve()
    photos = []

    queries = (
        (
            "property_photo",
            "property_id",
            unit["property_id"]
        ),
        (
            "customer_photo",
            "customer_id",
            unit["customer_id"]
        )
    )

    for category, owner_column, owner_id in queries:

        rows = db.session.execute(text(f"""
            SELECT id, filename, caption, uploaded_at
            FROM {category}
            WHERE {owner_column} = :owner_id
            ORDER BY uploaded_at DESC, id DESC
        """), {
            "owner_id": owner_id
        }).mappings()

        for row in rows:

            photo = dict(row)
            photo["category"] = category

            rotation = rotations.get(
                (category, photo["id"]), 0
            )

            photo["rotation"] = (
                rotation if rotation in {0, 90, 180, 270}
                else 0
            )


            filename = photo["filename"] or ""
            path = root / filename

            photo["available"] = bool(
                filename
                and Path(filename).name == filename
                and path.is_file()
                and path.resolve().parent == root
            )

            photos.append(photo)

    return photos


def link_photo(db, equipment_id, category, photo_id,
               component, photo_type, user_id):

    if category not in PHOTO_CATEGORIES:
        raise ValueError("Invalid photograph category")

    if component not in COMPONENTS:
        raise ValueError("Invalid equipment component")

    if photo_type not in PHOTO_TYPES:
        raise ValueError("Invalid photograph classification")

    try:
        unit = db.session.execute(text("""
            SELECT e.property_id, p.customer_id
            FROM equipment e
            JOIN property p ON p.id = e.property_id
            WHERE e.id = :equipment_id
        """), {
            "equipment_id": equipment_id
        }).mappings().first()

        if unit is None:
            raise LookupError("Equipment not found")

        owner_column = (
            "property_id"
            if category == "property_photo"
            else "customer_id"
        )

        photo = db.session.execute(text(f"""
            SELECT id
            FROM {category}
            WHERE id = :photo_id
            AND {owner_column} = :owner_id
        """), {
            "photo_id": photo_id,
            "owner_id": unit[owner_column]
        }).scalar()

        if photo is None:
            raise ValueError(
                "Photograph does not belong to this property or customer"
            )

        db.session.execute(text("""
            INSERT INTO equipment_photo_links (
                equipment_id,
                photo_category,
                photo_id,
                component,
                photo_type,
                assigned_by
            )
            VALUES (
                :equipment_id,
                :category,
                :photo_id,
                :component,
                :photo_type,
                :user_id
            )
            ON CONFLICT (
                equipment_id,
                photo_category,
                photo_id
            )
            DO UPDATE SET
                component = excluded.component,
                photo_type = excluded.photo_type
        """), {
            "equipment_id": equipment_id,
            "category": category,
            "photo_id": photo_id,
            "component": component,
            "photo_type": photo_type,
            "user_id": user_id
        })

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise


def unlink_photo(db, equipment_id, link_id):

    try:
        result = db.session.execute(text("""
            DELETE FROM equipment_photo_links
            WHERE id = :link_id
            AND equipment_id = :equipment_id
        """), {
            "link_id": link_id,
            "equipment_id": equipment_id
        })

        if result.rowcount != 1:
            raise LookupError("Photograph association not found")

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise


def linked_photos(db, equipment_id, upload_folder):

    if not photo_links_available(db):
        return []

    candidates = {
        (photo["category"], photo["id"]): photo
        for photo in eligible_photos(
            db, equipment_id, upload_folder
        )
    }

    rows = db.session.execute(text("""
        SELECT *
        FROM equipment_photo_links
        WHERE equipment_id = :equipment_id
        ORDER BY component, photo_type, id DESC
    """), {
        "equipment_id": equipment_id
    }).mappings()

    results = []

    for row in rows:
        record = dict(row)

        photo = candidates.get((
            record["photo_category"],
            record["photo_id"]
        ))

        if photo is not None:
            record["photo"] = photo
            results.append(record)

    return results
