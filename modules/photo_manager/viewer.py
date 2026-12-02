from pathlib import Path


def available_photos(results):
    return [
        photo for photo in results
        if photo.get("available")
    ]


def find_photo(results, category, photo_id):
    photos = available_photos(results)

    for index, photo in enumerate(photos):
        if (
            photo["category"] == category
            and photo["id"] == photo_id
        ):
            return {
                "photo": photo,
                "position": index + 1,
                "total": len(photos),
                "previous": photos[index - 1] if index > 0 else None,
                "next": (
                    photos[index + 1]
                    if index + 1 < len(photos)
                    else None
                )
            }

    return None


def find_original(upload_folder, filename):
    root = Path(upload_folder).resolve()

    if not filename or Path(filename).name != filename:
        return None

    preview = root / filename
    originals = root / "originals"

    for extension in (".heic", ".heif", ".mpo"):
        candidate = originals / (
            Path(filename).stem + extension
        )

        if (
            candidate.is_file()
            and candidate.resolve().parent == originals
        ):
            return candidate

    if preview.is_file() and preview.resolve().parent == root:
        return preview

    return None
