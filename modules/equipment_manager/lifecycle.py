from datetime import datetime, timezone
from sqlalchemy import text, inspect


VALID_STATUSES = {
    "active",
    "inactive",
    "retired",
    "archived"
}


def lifecycle_available(db):
    return inspect(db.engine).has_table(
        "equipment_lifecycle"
    )


def get_lifecycle(db, equipment_id):

    row = db.session.execute(
        text("""
            SELECT *
            FROM equipment_lifecycle
            WHERE equipment_id = :equipment_id
        """),
        {"equipment_id": equipment_id}
    ).mappings().first()

    if row:
        return dict(row)

    return {
        "equipment_id": equipment_id,
        "status": "active",
        "installed_on": None,
        "retired_on": None,
        "retirement_reason": None,
        "replacement_equipment_id": None
    }


def archive_equipment(db, equipment_id, user_id):

    exists = db.session.execute(
        text("""
            SELECT id FROM equipment
            WHERE id = :equipment_id
        """),
        {"equipment_id": equipment_id}
    ).scalar()

    if exists is None:
        raise LookupError("Equipment not found")

    current = get_lifecycle(db, equipment_id)

    if current["status"] == "retired":
        raise ValueError(
            "Retired equipment history must be preserved"
        )

    if current["status"] == "archived":
        return

    try:
        db.session.execute(
            text("""
                INSERT INTO equipment_lifecycle (
                    equipment_id,
                    status,
                    updated_at,
                    updated_by
                )
                VALUES (
                    :equipment_id,
                    'archived',
                    :updated_at,
                    :updated_by
                )
                ON CONFLICT(equipment_id)
                DO UPDATE SET
                    status = 'archived',
                    updated_at = excluded.updated_at,
                    updated_by = excluded.updated_by
                WHERE equipment_lifecycle.status != 'retired'
            """),
            {
                "equipment_id": equipment_id,
                "updated_at": datetime.now(timezone.utc),
                "updated_by": user_id
            }
        )

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise


def restore_equipment(db, equipment_id, user_id):

    current = get_lifecycle(db, equipment_id)

    if current["status"] != "archived":
        raise ValueError(
            "Only archived equipment can be restored"
        )

    try:
        result = db.session.execute(
            text("""
                UPDATE equipment_lifecycle
                SET status = 'active',
                    updated_at = :updated_at,
                    updated_by = :updated_by
                WHERE equipment_id = :equipment_id
                AND status = 'archived'
            """),
            {
                "equipment_id": equipment_id,
                "updated_at": datetime.now(timezone.utc),
                "updated_by": user_id
            }
        )

        if result.rowcount != 1:
            raise ValueError("Equipment status changed")

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise


def get_lifecycle_statuses(db):
    if not lifecycle_available(db):
        return {}

    rows = db.session.execute(text("""
        SELECT equipment_id, status
        FROM equipment_lifecycle
    """)).mappings()

    return {
        row["equipment_id"]: row["status"]
        for row in rows
    }


def equipment_status(unit, statuses):
    if unit.id in statuses:
        return statuses[unit.id]

    if "[ARCHIVED]" in (unit.notes or ""):
        return "archived"

    return "active"


def split_equipment(db, units):
    statuses = get_lifecycle_statuses(db)

    active = []
    historical = []

    for unit in units:
        status = equipment_status(unit, statuses)

        if status == "active":
            active.append(unit)
        else:
            historical.append({
                "unit": unit,
                "status": status
            })

    return active, historical


def filter_equipment(db, units, status="active"):
    statuses = get_lifecycle_statuses(db)

    if status == "all":
        return list(units)

    if status == "history":
        return [
            unit for unit in units
            if equipment_status(unit, statuses) != "active"
        ]

    if status not in VALID_STATUSES:
        raise ValueError("Invalid equipment status filter")

    return [
        unit for unit in units
        if equipment_status(unit, statuses) == status
    ]
