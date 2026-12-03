from pathlib import Path
from time import perf_counter
import hashlib
import shutil
import os
import importlib.util

from .nameplate import scan_nameplate
from .ai_nameplate import scan_nameplate_ai, ai_available


def configure_private_ocr():
    root = Path(__file__).resolve().parents[2]

    executable = root / ".toucan_ocr" / "bin" / "tesseract"

    if executable.is_file() and os.access(executable, os.X_OK):
        directory = str(executable.parent)

        entries = os.environ.get("PATH", "").split(os.pathsep)

        if directory not in entries:
            os.environ["PATH"] = (
                directory + os.pathsep
                + os.environ.get("PATH", "")
            )


configure_private_ocr()


def ocr_available():
    return (
        shutil.which("tesseract") is not None
        and importlib.util.find_spec("pytesseract") is not None
    )


def scanner_availability():
    return {
        "ocr": ocr_available(),
        "ai": ai_available()
    }


def photograph_hash(filepath):
    digest = hashlib.sha256()

    with Path(filepath).open("rb") as file:
        for chunk in iter(lambda: file.read(65536), b""):
            digest.update(chunk)

    return digest.hexdigest()


def scan_equipment_nameplate(
    filepath,
    engine="ocr",
    rotation=0,
    paid_scan_approved=False
):

    path = Path(filepath)

    if not path.is_file():
        raise FileNotFoundError("Photograph not found")

    if engine not in {"ocr", "ai"}:
        raise ValueError("Invalid recognition engine")

    if rotation not in {0, 90, 180, 270}:
        raise ValueError("Invalid image rotation")

    if engine == "ai" and paid_scan_approved is not True:
        raise PermissionError(
            "Paid AI recognition requires explicit approval"
        )

    original_hash = photograph_hash(path)
    started = perf_counter()

    if engine == "ocr":

        if not ocr_available():
            raise RuntimeError(
                "Local OCR is not available"
            )

        result = scan_nameplate(
            path,
            rotation=rotation
        )

        fields = {
            "manufacturer": result.get("manufacturer"),
            "model_number": result.get("model_number"),
            "serial_number": result.get("serial_number"),
            "refrigerant_type": result.get("refrigerant_type"),
            "voltage": result.get("voltage"),
            "amperage": result.get("amperage"),
            "capacity": result.get("capacity"),
            "additional_markings": None,
            "uncertain_characters": []
        }

        output = {
            "engine": "ocr",
            "model": "tesseract",
            "elapsed_seconds": round(
                perf_counter() - started, 2
            ),
            "input_tokens": 0,
            "output_tokens": 0,
            "api_fee": 0,
            "fields": fields,
            "raw_text": result.get("raw_text", ""),
            "requires_review": True
        }

    else:

        if not ai_available():
            raise RuntimeError(
                "AI recognition is not configured"
            )

        output = scan_nameplate_ai(
            path,
            rotation=rotation
        )

    if photograph_hash(path) != original_hash:
        raise RuntimeError(
            "Original photograph changed during recognition"
        )

    fields = output["fields"]

    missing = [
        field for field in (
            "model_number",
            "serial_number"
        )
        if not fields.get(field)
    ]

    output["photograph_sha256"] = original_hash
    output["rotation"] = rotation
    output["missing_identifiers"] = missing

    output["identifiers_present"] = not missing

    output["suggest_ai"] = (
        engine == "ocr" and bool(missing)
    )

    # Recognition results never constitute verified data.
    output["requires_review"] = True

    return output
