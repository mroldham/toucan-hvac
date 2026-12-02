from math import isfinite


def build_photo_markers(photos):
    markers = []
    without_location = 0

    for photo in photos:
        try:
            latitude = float(photo["latitude"])
            longitude = float(photo["longitude"])

            if not (
                isfinite(latitude)
                and isfinite(longitude)
                and -90 <= latitude <= 90
                and -180 <= longitude <= 180
            ):
                raise ValueError("Invalid coordinates")

        except (TypeError, ValueError, KeyError):
            without_location += 1
            continue

        markers.append({
            "id": photo["id"],
            "category": photo["category"],
            "latitude": latitude,
            "longitude": longitude,
            "filename": photo["filename"],
            "caption": photo["caption"] or "Photograph",
            "customer_name": photo["customer_name"],
            "customer_id": photo["customer_id"],
            "property_id": photo["property_id"],
            "property_name": photo["property_name"],
            "address": photo["address"],
            "date_taken": photo["date_taken"],
            "available": photo["available"],
            "rotation": photo.get("rotation", 0)
        })

    return markers, without_location
