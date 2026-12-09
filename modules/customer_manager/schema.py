from sqlalchemy import inspect, text

CUSTOMER_COLUMNS = {
    "company_name": "VARCHAR(150)",
    "secondary_phone": "VARCHAR(50)",
    "notes": "TEXT"
}

PROPERTY_COLUMNS = {
    "access_instructions": "TEXT",
    "notes": "TEXT"
}


def ensure_customer_information_schema(connection):
    added = []

    for table, columns in (
        ("customer", CUSTOMER_COLUMNS),
        ("property", PROPERTY_COLUMNS)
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
