from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4
import tempfile
import shutil
import os
import warnings

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from werkzeug.utils import secure_filename

register_heif_opener()

SUPPORTED_FORMATS = {
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "png": "PNG",
    "gif": "GIF",
    "webp": "WEBP",
    "heic": "HEIF",
    "heif": "HEIF",
    "mpo": "MPO"
}


def save_photo(file_storage, prefix, upload_folder, gps_reader):
    extension = Path(file_storage.filename).suffix.lower().lstrip(".")

    if extension not in SUPPORTED_FORMATS:
        raise ValueError("Unsupported photograph format")

    root = Path(upload_folder)
    root.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
    stem = secure_filename(f"{prefix}_{timestamp}_{uuid4().hex[:12]}")

    with tempfile.TemporaryDirectory(dir=root) as temp:
        temporary = Path(temp)
        original = temporary / f"original.{extension}"
        file_storage.save(original)

        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            with Image.open(original) as image:
                detected_format = image.format

                canonical_extensions = {
                    "JPEG": "jpg",
                    "PNG": "png",
                    "GIF": "gif",
                    "WEBP": "webp",
                    "HEIF": "heic", "MPO": "mpo"
                }

                if detected_format not in canonical_extensions:
                    raise ValueError(
                        f"Unsupported image contents: detected format={image.format!r}"
                    )

                if detected_format != SUPPORTED_FORMATS[extension]:
                    extension = canonical_extensions[detected_format]

                image.verify()

            with Image.open(original) as image:
                image.load()

                latitude, longitude = gps_reader(str(original))

                if extension in {"heic", "heif", "mpo"}:
                    preview = temporary / "preview.jpg"

                    exif = image.getexif()
                    converted = ImageOps.exif_transpose(image).convert("RGB")

                    # Orientation has already been applied to the preview.
                    exif.pop(274, None)

                    converted.save(
                        preview,
                        format="JPEG",
                        quality=95,
                        exif=exif.tobytes()
                    )

                    originals = root / "originals"
                    originals.mkdir(exist_ok=True)

                    original_target = originals / f"{stem}.{extension}"
                    filename = f"{stem}.jpg"

                    shutil.copyfile(original, original_target)
                    os.replace(preview, root / filename)

                else:
                    filename = f"{stem}.{extension}"
                    os.replace(original, root / filename)

    return filename, latitude, longitude
