import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from werkzeug.datastructures import FileStorage
from modules.photo_manager.formats import save_photo


class PhotoFormatTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def make_image(self, image_format):
        stream = io.BytesIO()

        image = Image.new("RGB", (800, 600), "turquoise")

        exif = image.getexif()
        exif[36867] = "2026:12:01 14:30:00"

        image.save(stream, format=image_format, exif=exif.tobytes())
        return stream.getvalue()

    def upload(self, contents, name):
        return save_photo(
            FileStorage(
                stream=io.BytesIO(contents),
                filename=name
            ),
            "test_property",
            self.root,
            lambda path: (30.057999, -94.795478)
        )

    def test_heic_upload(self):
        contents = self.make_image("HEIF")

        filename, latitude, longitude = self.upload(
            contents, "IMG_1234.HEIC"
        )

        self.assertTrue(filename.endswith(".jpg"))

        original = (
            self.root / "originals"
            / (Path(filename).stem + ".heic")
        )

        self.assertEqual(original.read_bytes(), contents)

        with Image.open(self.root / filename) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (800, 600))
            self.assertEqual(
                image.getexif().get(36867),
                "2026:12:01 14:30:00"
            )

        self.assertEqual(latitude, 30.057999)
        self.assertEqual(longitude, -94.795478)

        print("PASS: HEIC upload and original preservation")
        print("PASS: JPEG preview")
        print("PASS: Capture date metadata preserved")
        print("PASS: GPS coordinate handoff")

    def test_jpeg_upload(self):
        contents = self.make_image("JPEG")

        filename, _, _ = self.upload(
            contents, "existing.jpg"
        )

        self.assertEqual(
            (self.root / filename).read_bytes(),
            contents
        )

        print("PASS: JPEG compatibility")

    def test_unique_names(self):
        contents = self.make_image("JPEG")

        first, _, _ = self.upload(contents, "same.jpg")
        second, _, _ = self.upload(contents, "same.jpg")

        self.assertNotEqual(first, second)

        print("PASS: Unique photo filenames")

    def test_invalid_image(self):
        with self.assertRaises((OSError, ValueError)):
            self.upload(b"Not a photograph", "invalid.jpg")

        self.assertEqual(list(self.root.iterdir()), [])

        print("PASS: Invalid image rejected")

    def test_wrong_extension(self):
        contents = self.make_image("JPEG")

        filename, _, _ = self.upload(
            contents, "wrong.png"
        )

        self.assertTrue(filename.endswith(".jpg"))

        self.assertEqual(
            (self.root / filename).read_bytes(),
            contents
        )

        print("PASS: JPEG with incorrect extension corrected")

    def test_apple_photos_format_mismatch(self):
        contents = self.make_image("HEIF")

        filename, _, _ = self.upload(
            contents, "photo.jpg"
        )

        self.assertTrue(filename.endswith(".jpg"))

        original = (
            self.root / "originals"
            / (Path(filename).stem + ".heic")
        )

        self.assertEqual(original.read_bytes(), contents)

        with Image.open(self.root / filename) as image:
            self.assertEqual(image.format, "JPEG")

        print("PASS: HEIF contents detected despite JPEG extension")
        print("PASS: Original photograph preserved")


if __name__ == "__main__":
    unittest.main(verbosity=2)
