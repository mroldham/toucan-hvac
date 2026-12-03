import json

from sqlalchemy import text

from .photos import linked_photos
from .scanner import photograph_hash

from pathlib import Path


COMPONENT_FIELDS = {
    "general": ("model_number", "serial_number"),
    "condenser": ("condenser_model", "condenser_serial"),
    "furnace": ("furnace_model", "furnace_serial"),
    "evaporator": ("evaporator_model", "evaporator_serial"),
    "air_handler": ("air_handler_model", "air_handler_serial"),
    "heat_pump": ("condenser_model", "condenser_serial")
}


def review_fields(unit, component, detected):

    if component not in COMPONENT_FIELDS:
        return []

    model, serial = COMPONENT_FIELDS[component]

    mapping = {
        model: "model_number",
        serial: "serial_number",
        "refrigerant_type": "refrigerant_type"
    }

    results = []

    for target, source in mapping.items():

        existing = unit.get(target) or ""
        suggested = detected.get(source) or ""

        results.append({
            "field": target,
            "label": target.replace("_", " ").title(),
            "existing": existing,
            "suggested": suggested,
            "conflict": bool(
                existing
                and suggested
                and existing != suggested
            )
        })

    return results


def approve_scan(
    db,
    upload_folder,
    equipment_id,
    scan_id,
    approved_values,
    expected_values,
    user_id,
    overwrite_confirmed=False,
    expected_component=None
):

    if not approved_values:
        raise ValueError("Select at least one field")

    try:

        scan = db.session.execute(text("""
            SELECT *
            FROM equipment_nameplate_scans
            WHERE id = :scan_id
            AND equipment_id = :equipment_id
        """), {
            "scan_id": scan_id,
            "equipment_id": equipment_id
        }).mappings().first()

        if scan is None:
            raise LookupError("Scan not found")

        if scan["review_status"] != "pending":
            raise ValueError("This scan has already been reviewed")

        unit = db.session.execute(text("""
            SELECT *
            FROM equipment
            WHERE id = :equipment_id
        """), {
            "equipment_id": equipment_id
        }).mappings().first()

        if unit is None:
            raise LookupError("Equipment not found")

        root = Path(upload_folder).resolve()

        links = linked_photos(
            db, equipment_id, root
        )

        link = next(
            (
                record for record in links
                if record["photo_category"] == scan["photo_category"]
                and record["photo_id"] == scan["photo_id"]
            ),
            None
        )

        if link is None:
            raise ValueError("Photograph association no longer exists")

        if (
            expected_component is not None
            and link["component"] != expected_component
        ):
            raise ValueError(
                "Photograph classification changed. "
                "Reload before approving."
            )

        photo = link["photo"]

        if not photo["available"]:
            raise ValueError("Original photograph unavailable")

        path = root / photo["filename"]

        if path.resolve().parent != root:
            raise ValueError("Invalid photograph path")

        if photograph_hash(path) != scan["photograph_sha256"]:
            raise ValueError("Photograph changed after recognition")

        if photo.get("rotation", 0) != scan["rotation"]:
            raise ValueError("Photograph orientation changed")

        fields = review_fields(
            dict(unit),
            link["component"],
            json.loads(scan["result_json"])
        )

        allowed = {
            field["field"]: field
            for field in fields
        }

        changes = {}

        audit = {}

        for field, value in approved_values.items():

            if field not in allowed:
                raise ValueError("Invalid equipment field")

            if not isinstance(value, str):
                raise ValueError("Invalid equipment value")

            value = value.strip()

            maximum = (
                50 if field == "refrigerant_type"
                else 120
            )

            if not value or len(value) > maximum:
                raise ValueError("Invalid equipment field length")

            existing = unit.get(field) or ""

            if field not in expected_values:
                raise ValueError("Missing original field value")

            if existing != expected_values[field]:
                raise ValueError(
                    "Equipment information changed. "
                    "Reload before approving."
                )

            if (
                existing
                and existing != value
                and overwrite_confirmed is not True
            ):
                raise ValueError(
                    "Confirm replacement of existing information"
                )

            changes[field] = value

            audit[field] = {
                "previous": existing,
                "approved": value
            }

        assignments = ", ".join(
            field + " = :" + field
            for field in changes
        )

        conditions = [
            "id = :equipment_id"
        ]

        parameters = dict(changes)
        parameters["equipment_id"] = equipment_id

        for field in changes:

            conditions.append(
                "COALESCE(" + field + ", '') = :old_" + field
            )

            parameters["old_" + field] = (
                expected_values[field]
            )

        updated = db.session.execute(
            text(
                "UPDATE equipment SET " + assignments
                + " WHERE " + " AND ".join(conditions)
            ),
            parameters
        )

        if updated.rowcount != 1:
            raise ValueError("Equipment information changed")

        reviewed = db.session.execute(text("""
            UPDATE equipment_nameplate_scans
            SET review_status = 'approved',
                reviewed_at = CURRENT_TIMESTAMP,
                reviewed_by = :user_id,
                approved_fields_json = :approved_json
            WHERE id = :scan_id
            AND equipment_id = :equipment_id
            AND review_status = 'pending'
        """), {
            "scan_id": scan_id,
            "equipment_id": equipment_id,
            "user_id": user_id,
            "approved_json": json.dumps(audit)
        })

        if reviewed.rowcount != 1:
            raise ValueError("Scan review status changed")

        db.session.commit()

        return audit

    except Exception:
        db.session.rollback()
        raise
