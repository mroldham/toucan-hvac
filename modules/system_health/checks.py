from pathlib import Path
from datetime import datetime, timezone
from collections import defaultdict
import os
import shutil
from sqlalchemy import inspect, text


def collect_health(db, upload_folder):
    engine = db.engine
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    counts = {}
    missing = []
    duplicates = []
    total_photos = 0
    available_photos = 0
    uploads = Path(upload_folder)

    record_tables = {
        "Customers": "customer",
        "Properties": "property",
        "Equipment": "equipment",
        "Invoices": "toucan_invoice",
        "Invoice items": "toucan_invoice_item",
        "Service jobs": "service_job",
        "Monitors": "monitoring_device",
        "Sensor readings": "sensor_reading"
    }

    with engine.connect() as connection:

        integrity = "Not checked"

        if engine.dialect.name == "sqlite":
            try:
                result = connection.execute(
                    text("PRAGMA quick_check")
                ).scalars().all()

                integrity = (
                    "OK" if result == ["ok"]
                    else "Review required"
                )
            except Exception:
                integrity = "Check failed"

        for label, table in record_tables.items():
            counts[label] = (
                connection.execute(
                    text(f"SELECT COUNT(*) FROM {table}")
                ).scalar()
                if table in tables else None
            )

        photo_tables = [
            "customer_photo",
            "property_photo",
            "equipment_photo",
            "service_job_photo"
        ]

        for table in photo_tables:
            if table not in tables:
                continue

            rows = connection.execute(
                text(f"SELECT id, filename FROM {table}")
            ).mappings()

            for row in rows:
                total_photos += 1
                filename = row["filename"]

                valid = (
                    filename
                    and Path(filename).name == filename
                    and (uploads / filename).is_file()
                )

                if valid:
                    available_photos += 1
                else:
                    missing.append({
                        "category": table,
                        "id": row["id"],
                        "filename": filename
                    })

        groups = defaultdict(list)

        if "property" in tables:
            rows = connection.execute(text("""
                SELECT id, customer_id, property_name, address
                FROM property
                WHERE archived = 0 OR archived IS NULL
            """)).mappings()

            for row in rows:
                address = " ".join(
                    (row["address"] or "").lower().split()
                ).strip()

                if address:
                    key = (row["customer_id"], address)
                    groups[key].append(dict(row))

        duplicates = [
            group for group in groups.values()
            if len(group) > 1
        ]

    disk = shutil.disk_usage(uploads)

    return {
        "checked_at": datetime.now(timezone.utc),
        "counts": counts,
        "integrity": integrity,
        "database_type": engine.dialect.name,
        "persistent": (
            os.path.ismount("/var/data")
            and uploads.resolve().is_relative_to(
                Path("/var/data")
            )
        ),
        "disk_used_mb": round(disk.used / 1048576, 1),
        "disk_free_mb": round(disk.free / 1048576, 1),
        "disk_percent": round(
            100 * disk.used / disk.total, 1
        ),
        "total_photos": total_photos,
        "available_photos": available_photos,
        "missing": missing,
        "duplicates": duplicates
    }
