from datetime import datetime, timezone
from sqlalchemy import text

from .lifecycle import get_lifecycle


EQUIPMENT_FIELDS = (
    "unit_name",
    "heat_type",
    "filter_size",
    "refrigerant_type",
    "model_number",
    "serial_number",
    "furnace_model",
    "furnace_serial",
    "evaporator_model",
    "evaporator_serial",
    "condenser_model",
    "condenser_serial",
    "air_handler_model",
    "air_handler_serial",
    "notes"
)


def replace_system(db, equipment_id, values, user_id,
                   installed_on=None,
                   retired_on=None,
                   reason="Equipment replaced"):

    if not values.get("unit_name", "").strip():
        raise ValueError("New equipment name is required")

    if len(reason) > 255:
        raise ValueError("Retirement reason is too long")

    today = datetime.now(timezone.utc).date()

    installed_on = installed_on or today
    retired_on = retired_on or today

    try:
        old = db.session.execute(
            text("""
                SELECT id, property_id
                FROM equipment
                WHERE id = :equipment_id
            """),
            {"equipment_id": equipment_id}
        ).mappings().first()

        if old is None:
            raise LookupError("Equipment not found")

        lifecycle = get_lifecycle(db, equipment_id)

        if lifecycle["status"] != "active":
            raise ValueError(
                "Only active equipment can be replaced"
            )

        now = datetime.now(timezone.utc)

        result = db.session.execute(
            text("""
                INSERT INTO equipment_lifecycle (
                    equipment_id, status,
                    retired_on, retirement_reason,
                    updated_at, updated_by
                )
                VALUES (
                    :equipment_id, 'retired',
                    :retired_on, :reason,
                    :updated_at, :updated_by
                )
                ON CONFLICT(equipment_id)
                DO UPDATE SET
                    status = 'retired',
                    retired_on = excluded.retired_on,
                    retirement_reason = excluded.retirement_reason,
                    updated_at = excluded.updated_at,
                    updated_by = excluded.updated_by
                WHERE equipment_lifecycle.status = 'active'
                AND equipment_lifecycle.replacement_equipment_id IS NULL
            """),
            {
                "equipment_id": equipment_id,
                "retired_on": retired_on,
                "reason": reason,
                "updated_at": now,
                "updated_by": user_id
            }
        )

        if result.rowcount != 1:
            raise ValueError("Equipment cannot be replaced")

        parameters = {
            field: values.get(field)
            for field in EQUIPMENT_FIELDS
        }

        parameters["unit_name"] = (
            parameters["unit_name"].strip()
        )

        parameters["property_id"] = old["property_id"]

        fields = ("property_id",) + EQUIPMENT_FIELDS

        result = db.session.execute(
            text(
                "INSERT INTO equipment ("
                + ", ".join(fields)
                + ") VALUES ("
                + ", ".join(":" + field for field in fields)
                + ")"
            ),
            parameters
        )

        new_id = result.lastrowid

        db.session.execute(
            text("""
                INSERT INTO equipment_lifecycle (
                    equipment_id,
                    status,
                    installed_on,
                    updated_at,
                    updated_by
                )
                VALUES (
                    :equipment_id,
                    'active',
                    :installed_on,
                    :updated_at,
                    :updated_by
                )
            """),
            {
                "equipment_id": new_id,
                "installed_on": installed_on,
                "updated_at": now,
                "updated_by": user_id
            }
        )

        db.session.execute(
            text("""
                UPDATE equipment_lifecycle
                SET replacement_equipment_id = :new_id
                WHERE equipment_id = :old_id
            """),
            {
                "new_id": new_id,
                "old_id": equipment_id
            }
        )

        db.session.commit()

        return new_id

    except Exception:
        db.session.rollback()
        raise
