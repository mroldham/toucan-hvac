from sqlalchemy import inspect, text

SERVICE_JOB_COLUMNS = {
    "notes": "TEXT",
    "work_performed": "TEXT",
    "equipment_id": "INTEGER",
    "service_at": "TIMESTAMP",
    "completed_at": "TIMESTAMP",
    "updated_at": "TIMESTAMP",
    "created_by_user_id": "INTEGER"
}

SERVICE_PHOTO_COLUMNS = {
    "uploaded_at": "TIMESTAMP",
    "captured_at": "TIMESTAMP",
    "latitude": "FLOAT",
    "longitude": "FLOAT",
    "uploaded_by_user_id": "INTEGER"
}


def ensure_service_history_schema(connection):
    added = []

    for table, columns in (
        ("service_job", SERVICE_JOB_COLUMNS),
        ("service_job_photo", SERVICE_PHOTO_COLUMNS)
    ):
        existing = {
            column["name"]
            for column in inspect(connection).get_columns(table)
        }

        for name, definition in columns.items():
            if name not in existing:
                connection.execute(text(
                    f'ALTER TABLE "{table}" '
                    f'ADD COLUMN "{name}" {definition}'
                ))
                added.append(f"{table}.{name}")

    return added
