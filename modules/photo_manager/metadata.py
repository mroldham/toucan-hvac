from datetime import datetime
from math import isfinite
from PIL import Image
from pillow_heif import register_heif_opener

register_heif_opener()


def extract_metadata(filepath):
    result = {
        "latitude": None,
        "longitude": None,
        "date_taken": None
    }

    with Image.open(filepath) as image:
        exif = image.getexif()

        # Original photograph capture date
        date_value = exif.get(36867)

        if not date_value:
            date_value = exif.get_ifd(34665).get(36867)

        if date_value:
            try:
                result["date_taken"] = datetime.strptime(
                    str(date_value),
                    "%Y:%m:%d %H:%M:%S"
                ).isoformat()
            except (ValueError, TypeError):
                pass

        # GPS location
        gps = exif.get_ifd(34853)

        def coordinate(values, reference):
            if not values or not reference:
                return None

            if isinstance(reference, bytes):
                reference = reference.decode("ascii")

            reference = reference.strip().upper()

            if reference not in {"N", "S", "E", "W"}:
                return None

            degrees, minutes, seconds = map(float, values)

            value = degrees + minutes / 60 + seconds / 3600

            if reference in {"S", "W"}:
                value = -value

            return value if isfinite(value) else None

        try:
            latitude = coordinate(gps.get(2), gps.get(1))
            longitude = coordinate(gps.get(4), gps.get(3))

            if (
                latitude is not None
                and longitude is not None
                and -90 <= latitude <= 90
                and -180 <= longitude <= 180
            ):
                result["latitude"] = latitude
                result["longitude"] = longitude

        except (ValueError, TypeError, ZeroDivisionError):
            pass

    return result


def extract_gps_coordinates(filepath):
    try:
        metadata = extract_metadata(filepath)
        return metadata["latitude"], metadata["longitude"]
    except Exception:
        return None, None
