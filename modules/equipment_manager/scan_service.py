import fcntl
import hashlib
import json
import tempfile

from pathlib import Path
from contextlib import contextmanager

from .photos import linked_photos
from .scanner import (
    photograph_hash,
    scan_equipment_nameplate
)
from .ai_nameplate import MODEL
from .scan_history import (
    SCANNER_VERSION,
    scan_history_available,
    find_cached_scan,
    save_scan
)


@contextmanager
def scan_lock(upload_folder, key):

    directory = Path(upload_folder).resolve().parent
    directory = directory / "nameplate_locks"

    directory.mkdir(
        mode=0o700,
        parents=True,
        exist_ok=True
    )

    digest = hashlib.sha256(
        key.encode("utf-8")
    ).hexdigest()

    lock_path = directory / (digest + ".lock")

    with lock_path.open("a+b") as lock:

        try:
            fcntl.flock(
                lock.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )
        except BlockingIOError:
            raise RuntimeError(
                "This photograph is already being scanned. "
                "Please wait and try again."
            )

        try:
            yield
        finally:
            fcntl.flock(
                lock.fileno(),
                fcntl.LOCK_UN
            )


def run_linked_scan(
    db,
    upload_folder,
    equipment_id,
    category,
    photo_id,
    user_id,
    engine="ocr",
    paid_scan_approved=False
):

    if engine not in {"ocr", "ai"}:
        raise ValueError("Invalid recognition engine")

    if not scan_history_available(db):
        raise RuntimeError(
            "Nameplate scanner database is not initialized"
        )

    root = Path(upload_folder).resolve()

    def get_link():

        links = linked_photos(
            db, equipment_id, root
        )

        return next(
            (
                record for record in links
                if record["photo_category"] == category
                and record["photo_id"] == photo_id
            ),
            None
        )

    link = get_link()

    if link is None:
        raise ValueError(
            "Photograph is not assigned to this equipment"
        )

    photo = link["photo"]

    if not photo["available"]:
        raise FileNotFoundError(
            "Photograph is unavailable"
        )

    path = root / photo["filename"]

    if path.resolve().parent != root:
        raise ValueError("Invalid photograph path")

    rotation = photo.get("rotation", 0)

    fingerprint = photograph_hash(path)

    model = MODEL if engine == "ai" else "tesseract"

    key = json.dumps([
        equipment_id,
        category,
        photo_id,
        fingerprint,
        rotation,
        engine,
        model,
        SCANNER_VERSION
    ])

    db.session.rollback()

    with scan_lock(root, key):

        link = get_link()

        if link is None:
            raise ValueError(
                "Photograph association no longer exists"
            )

        current_photo = link["photo"]

        if (
            not current_photo["available"]
            or current_photo["filename"] != photo["filename"]
            or current_photo.get("rotation", 0) != rotation
        ):
            raise ValueError(
                "Photograph changed. Please reload and try again."
            )

        if photograph_hash(path) != fingerprint:
            raise ValueError(
                "Photograph contents changed"
            )

        cached = find_cached_scan(
            db,
            equipment_id,
            category,
            photo_id,
            fingerprint,
            rotation,
            engine,
            model
        )

        if cached is not None:
            return cached

        if engine == "ai" and paid_scan_approved is not True:
            raise PermissionError(
                "Paid AI recognition requires approval"
            )

        # Release database transactions before recognition.
        db.session.rollback()

        # Scan a private temporary snapshot of the source.
        with tempfile.TemporaryDirectory() as folder:

            snapshot = Path(folder) / path.name
            snapshot.write_bytes(path.read_bytes())

            if photograph_hash(snapshot) != fingerprint:
                raise RuntimeError(
                    "Photograph changed during preparation"
                )

            result = scan_equipment_nameplate(
                snapshot,
                engine=engine,
                rotation=rotation,
                paid_scan_approved=paid_scan_approved
            )

        if result["photograph_sha256"] != fingerprint:
            raise RuntimeError(
                "Recognition source could not be verified"
            )

        scan_id = save_scan(
            db,
            equipment_id,
            category,
            photo_id,
            result,
            user_id
        )

        result["id"] = scan_id
        result["reused"] = False
        result["review_status"] = "pending"

        return result
