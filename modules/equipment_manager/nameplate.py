import re
from pathlib import Path

from PIL import Image, ImageOps, ImageEnhance, ImageFilter


MANUFACTURERS = (
    "American Standard",
    "Mitsubishi Electric",
    "Comfortmaker",
    "WeatherKing",
    "International Comfort Products",
    "Carrier",
    "Bryant",
    "Trane",
    "Goodman",
    "Amana",
    "Daikin",
    "Lennox",
    "Rheem",
    "Ruud",
    "York",
    "Coleman",
    "Heil",
    "Tempstar",
    "Maytag",
    "Frigidaire",
    "Nordyne",
    "Nortek",
    "Bosch",
    "Gree",
    "Fujitsu",
    "Samsung",
    "LG",
    "ICP"
)


def parse_nameplate(raw_text):

    text = raw_text.upper()

    def match(pattern):
        found = re.search(pattern, text, re.MULTILINE)

        return found.group(1).strip() if found else None

    manufacturer = None

    for name in MANUFACTURERS:

        if re.search(
            r"\b" + re.escape(name.upper()) + r"\b",
            text
        ):
            manufacturer = name
            break

    model = match(
        r"\bMODEL(?:[ \t]*(?:NUMBER|NO\.?|#))?"
        r"[ \t]*[:#]?[ \t]*\n?[ \t]*"
        r"([A-Z0-9][A-Z0-9./_-]{3,59})\b"
    )

    serial = match(
        r"\bSERIAL(?:[ \t]*(?:NUMBER|NO\.?|#))?"
        r"[ \t]*[:#]?[ \t]*\n?[ \t]*"
        r"([A-Z0-9][A-Z0-9./_-]{3,59})\b"
    )

    refrigerants = set()

    for value in re.findall(
        r"\bR[ \t-]*(454B|410A|407C|134A|404A|32|22|290|600A)\b",
        text
    ):
        refrigerants.add("R-" + value)

    refrigerant = (
        next(iter(refrigerants))
        if len(refrigerants) == 1
        else None
    )

    voltage = match(
        r"\b(?:VOLTAGE|VOLTS?)[ \t]*[:=]?[ \t]*"
        r"(\d{2,3}(?:[ \t]*[/–-][ \t]*\d{2,3})?)\b"
    )

    phase = match(
        r"\b(?:PHASE|PH)[ \t]*[:=]?[ \t]*([13])\b"
    )

    frequency = match(
        r"\b(50|60)[ \t]*HZ\b"
    )

    capacity = match(
        r"\b(\d{2,3}[,]?\d{3})[ \t]*BTU\b"
    )

    capacity = (
        int(capacity.replace(",", ""))
        if capacity else None
    )

    return {
        "manufacturer": manufacturer,
        "model_number": model,
        "serial_number": serial,
        "refrigerant_type": refrigerant,
        "refrigerant_candidates": sorted(refrigerants),
        "voltage": voltage,
        "phase": phase,
        "frequency_hz": int(frequency) if frequency else None,
        "capacity_btu": capacity,
        "raw_text": raw_text
    }


def prepare_image(filepath, rotation=0):

    if rotation not in {0, 90, 180, 270}:
        raise ValueError("Invalid photograph rotation")

    with Image.open(Path(filepath)) as original:

        image = ImageOps.exif_transpose(original)

        if rotation:
            image = image.rotate(-rotation, expand=True)

        image = image.convert("L")

        image.thumbnail((2400, 2400))

        if max(image.size) < 1600:

            factor = 1600 / max(image.size)

            image = image.resize(
                (
                    max(1, int(image.width * factor)),
                    max(1, int(image.height * factor))
                ),
                Image.Resampling.LANCZOS
            )

        image = ImageOps.autocontrast(image, cutoff=1)

        image = ImageEnhance.Contrast(image).enhance(1.3)

        image = image.filter(
            ImageFilter.UnsharpMask(
                radius=2,
                percent=130,
                threshold=3
            )
        )

        return image


def scan_nameplate(filepath, rotation=0):

    import pytesseract

    image = prepare_image(
        filepath,
        rotation=rotation
    )

    raw_text = pytesseract.image_to_string(
        image,
        lang="eng",
        config="--psm 6",
        timeout=30
    )

    return parse_nameplate(raw_text)
