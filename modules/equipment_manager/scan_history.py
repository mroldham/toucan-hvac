import json

from sqlalchemy import text, inspect

SCANNER_VERSION = "1.0"


def scan_history_available(db):
    return inspect(db.engine).has_table(
        "equipment_nameplate_scans"
    )


def find_cached_scan(
    db,
    equipment_id,
    category,
    photo_id,
    photograph_sha256,
    rotation,
    engine,
    model
):

    row = db.session.execute(text("""
        SELECT *
        FROM equipment_nameplate_scans
        WHERE equipment_id = :equipment_id
        AND photo_category = :category
        AND photo_id = :photo_id
        AND photograph_sha256 = :photograph_sha256
        AND rotation = :rotation
        AND engine = :engine
        AND model = :model
        AND scanner_version = :scanner_version
        AND review_status != 'rejected'
        ORDER BY id DESC
        LIMIT 1
    """), {
        "equipment_id": equipment_id,
        "category": category,
        "photo_id": photo_id,
        "photograph_sha256": photograph_sha256,
        "rotation": rotation,
        "engine": engine,
        "model": model,
        "scanner_version": SCANNER_VERSION
    }).mappings().first()

    if row is None:
        return None

    record = dict(row)
    record["fields"] = json.loads(record["result_json"])
    record["reused"] = True
    record["additional_api_cost"] = 0

    return record


def save_scan(
    db,
    equipment_id,
    category,
    photo_id,
    result,
    user_id
):

    if category not in {
        "customer_photo",
        "property_photo"
    }:
        raise ValueError("Invalid photograph category")

    if result["engine"] not in {"ocr", "ai"}:
        raise ValueError("Invalid recognition engine")

    # Only accept photographs assigned to this equipment.
    linked = db.session.execute(text("""
        SELECT id
        FROM equipment_photo_links
        WHERE equipment_id = :equipment_id
        AND photo_category = :category
        AND photo_id = :photo_id
    """), {
        "equipment_id": equipment_id,
        "category": category,
        "photo_id": photo_id
    }).scalar()

    if linked is None:
        raise ValueError(
            "Photograph is not assigned to this equipment"
        )

    try:

        record = db.session.execute(text("""
            INSERT INTO equipment_nameplate_scans (
                equipment_id,
                photo_category,
                photo_id,
                photograph_sha256,
                rotation,
                engine,
                model,
                scanner_version,
                result_json,
                raw_text,
                elapsed_seconds,
                input_tokens,
                output_tokens,
                usage_json,
                estimated_cost_usd,
                created_by
            )
            VALUES (
                :equipment_id,
                :category,
                :photo_id,
                :photograph_sha256,
                :rotation,
                :engine,
                :model,
                :scanner_version,
                :result_json,
                :raw_text,
                :elapsed_seconds,
                :input_tokens,
                :output_tokens,
                :usage_json,
                :estimated_cost_usd,
                :created_by
            )
        """), {
            "equipment_id": equipment_id,
            "category": category,
            "photo_id": photo_id,
            "photograph_sha256": result["photograph_sha256"],
            "rotation": result.get("rotation", 0),
            "engine": result["engine"],
            "model": result["model"],
            "scanner_version": SCANNER_VERSION,
            "result_json": json.dumps(result["fields"]),
            "raw_text": result.get("raw_text"),
            "elapsed_seconds": result.get("elapsed_seconds"),
            "input_tokens": result.get("input_tokens", 0),
            "output_tokens": result.get("output_tokens", 0),
            "usage_json": json.dumps(result.get("usage", {})),
            "estimated_cost_usd": (
                0 if result["engine"] == "ocr"
                else result.get("estimated_cost_usd")
            ),
            "created_by": user_id
        })

        scan_id = record.lastrowid

        db.session.commit()

        return scan_id

    except Exception:
        db.session.rollback()
        raise


def get_scan_history(db, equipment_id):

    if not scan_history_available(db):
        return []

    rows = db.session.execute(text("""
        SELECT *
        FROM equipment_nameplate_scans
        WHERE equipment_id = :equipment_id
        ORDER BY created_at DESC, id DESC
    """), {
        "equipment_id": equipment_id
    }).mappings()

    results = []

    for row in rows:
        record = dict(row)
        record["fields"] = json.loads(
            record["result_json"]
        )
        results.append(record)

    return results


def scan_usage_summary(db):

    if not scan_history_available(db):
        return {}

    rows = db.session.execute(text("""
        SELECT
            COUNT(*) AS total_scans,

            COALESCE(SUM(
                CASE WHEN engine = 'ocr'
                THEN 1 ELSE 0 END
            ), 0) AS free_scans,

            COALESCE(SUM(
                CASE WHEN engine = 'ai'
                THEN 1 ELSE 0 END
            ), 0) AS paid_scans,

            COALESCE(SUM(
                CASE WHEN review_status = 'pending'
                THEN 1 ELSE 0 END
            ), 0) AS pending_reviews,

            COALESCE(SUM(input_tokens), 0)
                AS input_tokens,

            COALESCE(SUM(output_tokens), 0)
                AS output_tokens,

            COALESCE(SUM(estimated_cost_usd), 0)
                AS estimated_cost_usd,

            COALESCE(SUM(
                CASE WHEN engine = 'ai'
                AND estimated_cost_usd IS NULL
                THEN 1 ELSE 0 END
            ), 0) AS unpriced_scans

        FROM equipment_nameplate_scans

        WHERE created_at >= date('now', 'start of month')
    """)).mappings().one()

    return dict(rows)
