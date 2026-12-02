from pathlib import Path
from datetime import datetime
from sqlalchemy import inspect, text
from .metadata import extract_metadata


def search_photos(db, upload_folder, filters):
    root = Path(upload_folder)
    engine = db.engine
    tables = set(inspect(engine).get_table_names())

    queries = {
        "customer_photo": """
            SELECT ph.id, ph.filename, ph.caption,
                   ph.latitude, ph.longitude, ph.uploaded_at,
                   c.id AS customer_id,
                   c.first_name, c.last_name,
                   NULL AS property_id,
                   NULL AS property_name,
                   c.mailing_address AS address
            FROM customer_photo ph
            JOIN customer c ON c.id = ph.customer_id
        """,
        "property_photo": """
            SELECT ph.id, ph.filename, ph.caption,
                   ph.latitude, ph.longitude, ph.uploaded_at,
                   c.id AS customer_id,
                   c.first_name, c.last_name,
                   p.id AS property_id,
                   p.property_name, p.address
            FROM property_photo ph
            JOIN property p ON p.id = ph.property_id
            JOIN customer c ON c.id = p.customer_id
        """
    }

    rows = []

    with engine.connect() as connection:
        for category, query in queries.items():
            if category not in tables:
                continue

            for row in connection.execute(text(query)).mappings():
                photo = dict(row)
                photo["category"] = category
                rows.append(photo)

    rotations = {}

    if "photo_edit_settings" in tables:
        with engine.connect() as connection:
            settings = connection.execute(text("""
                SELECT photo_category, photo_id, rotation
                FROM photo_edit_settings
            """)).mappings()

            rotations = {
                (row["photo_category"], row["photo_id"]):
                row["rotation"]
                for row in settings
            }

    query = filters.get("q", "").strip().casefold()
    location = filters.get("location", "").strip().casefold()
    availability = filters.get("availability", "all")
    category = filters.get("category", "all")
    date_from = filters.get("date_from", "")
    date_to = filters.get("date_to", "")
    date_type = filters.get("date_type", "taken")

    results = []

    for photo in rows:
        rotation = rotations.get(
            (photo["category"], photo["id"]), 0
        )

        photo["rotation"] = (
            rotation if rotation in {0, 90, 180, 270}
            else 0
        )

        if category != "all" and photo["category"] != category:
            continue

        photo["customer_name"] = (
            f'{photo["first_name"]} {photo["last_name"]}'
        )

        searchable = " ".join(
            str(photo.get(field) or "")
            for field in (
                "customer_name", "property_name",
                "address", "caption", "filename"
            )
        ).casefold()

        if query and not all(
            term in searchable for term in query.split()
        ):
            continue

        if location and location not in (
            photo.get("address") or ""
        ).casefold():
            continue

        filename = photo.get("filename") or ""

        valid = bool(
            filename and Path(filename).name == filename
        )

        path = root / filename

        photo["available"] = valid and path.is_file()
        photo["date_taken"] = None

        if availability == "available" and not photo["available"]:
            continue

        if availability == "missing" and photo["available"]:
            continue

        if photo["available"]:
            try:
                metadata = extract_metadata(path)

                photo["date_taken"] = metadata["date_taken"]

                if photo["latitude"] is None:
                    photo["latitude"] = metadata["latitude"]

                if photo["longitude"] is None:
                    photo["longitude"] = metadata["longitude"]

            except Exception:
                pass

        uploaded = photo.get("uploaded_at")

        photo["uploaded_date"] = (
            str(uploaded)[:10] if uploaded else None
        )

        selected = (
            photo["date_taken"]
            if date_type == "taken"
            else photo["uploaded_date"]
        )

        selected_date = selected[:10] if selected else None

        if date_from and (
            not selected_date or selected_date < date_from
        ):
            continue

        if date_to and (
            not selected_date or selected_date > date_to
        ):
            continue

        results.append(photo)

    results.sort(
        key=lambda p: (
            str(p.get("uploaded_at") or ""),
            p["id"]
        ),
        reverse=True
    )

    return results
