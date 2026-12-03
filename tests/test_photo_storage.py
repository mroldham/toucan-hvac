import os
import sys
import shutil
import socket
import tempfile
import secrets
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]


class PhotoStorageTests(unittest.TestCase):

    def test_application_storage(self):
        with tempfile.TemporaryDirectory(
            prefix="toucan_test_"
        ) as temp:

            root = Path(temp)
            database = root / "test.db"

            shutil.copy2(PROJECT / "app.py", root / "app.py")
            shutil.copytree(PROJECT / "templates", root / "templates")

            shutil.copytree(
                PROJECT / "modules",
                root / "modules"
            )

            uploads = root / "static" / "uploads"
            uploads.mkdir(parents=True)

            shutil.copy2(
                PROJECT / "static/style.css",
                root / "static/style.css"
            )

            environment = {
                "HOME": str(Path.home()),
                "DATABASE_URL": "sqlite:///" + str(database),
                "SECRET_KEY": secrets.token_hex(32),
                "RENDER": "false"
            }

            def blocked(*args, **kwargs):
                raise RuntimeError("External network access blocked")

            previous_cwd = Path.cwd()

            try:
                os.chdir(root)
                sys.path.insert(0, str(root))

                with patch.dict(os.environ, environment, clear=True), \
                     patch.object(socket.socket, "connect", blocked), \
                     patch.object(socket.socket, "connect_ex", blocked):

                    from app import app, db, User
                    from PIL import Image

                    app.config["TESTING"] = True

                    with app.app_context():
                        self.assertEqual(
                            Path(db.engine.url.database), database
                        )

                        self.assertEqual(
                            Path(app.config["UPLOAD_FOLDER"]), uploads
                        )

                        db.create_all()

                        user = User(
                            name="Toucan Test User",
                            email="test@example.invalid",
                            role="admin"
                        )

                        user.set_password(secrets.token_hex(32))
                        db.session.add(user)
                        db.session.commit()

                        user_id = user.id

                        photo = uploads / "test.jpg"
                        Image.new("RGB", (100, 100), "blue").save(photo)

                        with app.test_client() as client:

                            response = client.get("/uploads/test.jpg")
                            self.assertEqual(response.status_code, 302)
                            print("PASS: Anonymous access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get("/uploads/test.jpg")
                            self.assertEqual(response.status_code, 200)
                            self.assertEqual(response.data, photo.read_bytes())
                            response.close()
                            print("PASS: Authenticated photo retrieval")

                            response = client.get("/uploads/missing.jpg")
                            self.assertEqual(response.status_code, 404)
                            print("PASS: Missing photo handling")

                            response = client.get("/static/style.css")
                            self.assertEqual(response.status_code, 200)
                            response.close()
                            print("PASS: Stylesheet available")

                        from app import Customer, CustomerPhoto
                        from app import Property, PropertyPhoto, customers

                        customer = Customer(
                            first_name="Test",
                            last_name="Customer"
                        )
                        db.session.add(customer)
                        db.session.flush()

                        prop = Property(
                            customer_id=customer.id,
                            property_name="Test Property",
                            address="Test Address"
                        )
                        db.session.add(prop)
                        db.session.flush()

                        db.session.add_all([
                            CustomerPhoto(
                                customer_id=customer.id,
                                filename="test.jpg"
                            ),
                            PropertyPhoto(
                                property_id=prop.id,
                                filename="test.jpg"
                            ),
                            PropertyPhoto(
                                property_id=prop.id,
                                filename="missing.jpg"
                            )
                        ])
                        db.session.commit()

                        with app.test_request_context("/customers"):
                            from flask import session
                            session["user_id"] = user_id

                            with patch(
                                "app.render_template",
                                side_effect=lambda *a, **kw: kw
                            ):
                                result = customers()

                            self.assertEqual(
                                result["photo_counts"][customer.id], 3
                            )
                            self.assertEqual(
                                result["missing_photo_counts"][customer.id], 1
                            )

                        print("PASS: Combined customer and property photo count")
                        print("PASS: Accurate missing photo count")

                        from app import Equipment, customer_detail

                        equipment = Equipment(
                            property_id=prop.id,
                            unit_name="Test HVAC System",
                            heat_type="gas",
                            filter_size="20x25x1"
                        )
                        db.session.add(equipment)

                        archived_prop = Property(
                            customer_id=customer.id,
                            property_name="Archived Test Property",
                            address="Test Address",
                            archived=True
                        )
                        db.session.add(archived_prop)
                        db.session.commit()

                        with app.test_request_context(
                            f"/customers/{customer.id}"
                        ):
                            session["user_id"] = user_id

                            with patch(
                                "app.render_template",
                                side_effect=lambda *a, **kw: kw
                            ):
                                result = customer_detail(customer.id)

                            self.assertEqual(
                                len(result["equipment_by_property"][prop.id]),
                                1
                            )

                            self.assertIn(
                                prop.id,
                                [p.id for p in result["properties"]]
                            )

                            self.assertNotIn(
                                archived_prop.id,
                                [p.id for p in result["properties"]]
                            )

                        print("PASS: Customer equipment summary")
                        print("PASS: Archived properties excluded")

                        from app import ToucanInvoice, ServiceJob

                        other = Customer(
                            first_name="Other",
                            last_name="Customer"
                        )
                        technician = User(
                            name="Test Technician",
                            email="tech@example.invalid",
                            role="tech"
                        )
                        technician.set_password(secrets.token_hex(32))

                        db.session.add_all([other, technician])
                        db.session.flush()

                        invoice = ToucanInvoice(
                            customer_id=customer.id,
                            property_id=prop.id,
                            invoice_number="TEST-001",
                            total=250.00
                        )

                        other_invoice = ToucanInvoice(
                            customer_id=other.id,
                            invoice_number="TEST-002",
                            total=500.00
                        )

                        assigned_job = ServiceJob(
                            customer_id=customer.id,
                            property_id=prop.id,
                            description="Test assigned job",
                            technician=technician.name
                        )

                        unassigned_job = ServiceJob(
                            customer_id=customer.id,
                            description="Test other job",
                            technician="Other Technician"
                        )

                        db.session.add_all([
                            invoice,
                            other_invoice,
                            assigned_job,
                            unassigned_job
                        ])

                        db.session.commit()

                        with app.test_request_context(
                            f"/customers/{customer.id}"
                        ):
                            session["user_id"] = user_id

                            with patch(
                                "app.render_template",
                                side_effect=lambda *a, **kw: kw
                            ):
                                result = customer_detail(customer.id)

                            self.assertEqual(
                                [i.id for i in result["invoices"]],
                                [invoice.id]
                            )
                            self.assertEqual(
                                len(result["jobs"]), 2
                            )
                            self.assertTrue(result["is_admin"])

                        print("PASS: Correct customer invoice history")
                        print("PASS: Correct customer service history")
                        print("PASS: Other customer invoices excluded")

                        with app.test_request_context(
                            f"/customers/{customer.id}"
                        ):
                            session["user_id"] = technician.id

                            with patch(
                                "app.render_template",
                                side_effect=lambda *a, **kw: kw
                            ):
                                result = customer_detail(customer.id)

                            self.assertEqual(result["invoices"], [])
                            self.assertEqual(result["vip"], {})
                            self.assertFalse(result["is_admin"])
                            self.assertEqual(
                                [j.id for j in result["jobs"]],
                                [assigned_job.id]
                            )

                        print("PASS: Technician financial restrictions")
                        print("PASS: Technician assigned job filtering")

                        from modules.system_health.checks import collect_health

                        health = collect_health(
                            db, app.config["UPLOAD_FOLDER"]
                        )

                        self.assertEqual(health["integrity"], "OK")
                        self.assertEqual(health["counts"]["Customers"], 2)
                        self.assertEqual(health["counts"]["Invoices"], 2)
                        self.assertEqual(health["counts"]["Equipment"], 1)
                        self.assertEqual(health["total_photos"], 3)
                        self.assertEqual(health["available_photos"], 2)
                        self.assertEqual(len(health["missing"]), 1)
                        self.assertEqual(len(health["duplicates"]), 0)

                        print("PASS: System Health database integrity")
                        print("PASS: System Health business record counts")
                        print("PASS: System Health photograph audit")

                        duplicate = Property(
                            customer_id=customer.id,
                            property_name="Duplicate Test Property",
                            address=prop.address,
                            archived=False
                        )

                        db.session.add(duplicate)
                        db.session.commit()

                        health = collect_health(
                            db, app.config["UPLOAD_FOLDER"]
                        )

                        self.assertEqual(len(health["duplicates"]), 1)

                        print("PASS: System Health duplicate detection")

                        with app.test_client() as client:
                            response = client.get("/admin/system-health/")
                            self.assertEqual(response.status_code, 302)

                            print("PASS: Anonymous dashboard access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = technician.id

                            response = client.get("/admin/system-health/")
                            self.assertIn(response.status_code, [302, 403])

                            print("PASS: Technician dashboard access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get("/admin/system-health/")
                            self.assertEqual(response.status_code, 200)
                            self.assertIn(
                                b"Toucan System Health", response.data
                            )

                            print("PASS: Administrator dashboard rendering")

                        self.assertEqual(
                            health["duplicate_customers"], []
                        )

                        first = Customer(
                            first_name="Sample",
                            last_name="Duplicate",
                            phone="(936) 555-0100",
                            email="sample@example.invalid"
                        )

                        second = Customer(
                            first_name=" SAMPLE ",
                            last_name="duplicate",
                            phone="+1 936-555-0100",
                            email="SAMPLE@example.invalid"
                        )

                        db.session.add_all([first, second])
                        db.session.commit()

                        health = collect_health(
                            db, app.config["UPLOAD_FOLDER"]
                        )

                        matches = [
                            group for group in health["duplicate_customers"]
                            if {c["id"] for c in group["customers"]}
                            == {first.id, second.id}
                        ]

                        self.assertEqual(len(matches), 1)
                        self.assertEqual(matches[0]["confidence"], "High")

                        self.assertEqual(
                            set(matches[0]["reasons"]),
                            {
                                "Matching name",
                                "Matching phone",
                                "Matching email"
                            }
                        )

                        print("PASS: Duplicate customer detection")
                        print("PASS: Name normalization")
                        print("PASS: Phone normalization")
                        print("PASS: Email normalization")
                        print("PASS: Duplicate confidence classification")

                        import io

                        for category, owner_id, model, owner_field in [
                            ("properties", prop.id,
                             PropertyPhoto, "property_id"),
                            ("customers", customer.id,
                             CustomerPhoto, "customer_id")
                        ]:
                            stream = io.BytesIO()
                            Image.new(
                                "RGB", (800, 600), "turquoise"
                            ).save(stream, format="HEIF")

                            original_bytes = stream.getvalue()

                            before = model.query.filter_by(
                                **{owner_field: owner_id}
                            ).count()

                            with app.test_client() as client:
                                with client.session_transaction() as session:
                                    session["user_id"] = user_id

                                response = client.post(
                                    f"/{category}/{owner_id}/photos/upload",
                                    data={
                                        "caption": "HEIC integration test",
                                        "photos": [
                                            (io.BytesIO(original_bytes),
                                             "IMG_TEST.HEIC"),
                                            (io.BytesIO(b"Invalid image"),
                                             "invalid.jpg"),
                                            (io.BytesIO(b"Unsupported file"),
                                             "notes.txt")
                                        ]
                                    },
                                    content_type="multipart/form-data"
                                )

                                self.assertEqual(
                                    response.status_code, 302
                                )

                                records = model.query.filter_by(
                                    **{owner_field: owner_id}
                                )

                                self.assertEqual(
                                    records.count(), before + 1
                                )

                                record = records.order_by(
                                    model.id.desc()
                                ).first()

                                self.assertEqual(
                                    record.caption,
                                    "HEIC integration test"
                                )

                                self.assertTrue(
                                    record.filename.endswith(".jpg")
                                )

                                original = uploads / "originals" / (
                                    Path(record.filename).stem + ".heic"
                                )

                                self.assertEqual(
                                    original.read_bytes(),
                                    original_bytes
                                )

                                response = client.get(
                                    "/uploads/" + record.filename
                                )

                                self.assertEqual(
                                    response.status_code, 200
                                )

                                with Image.open(
                                    io.BytesIO(response.data)
                                ) as image:
                                    self.assertEqual(
                                        image.format, "JPEG"
                                    )

                                response.close()

                            print(
                                f"PASS: {category} HEIC upload"
                            )
                            print(
                                f"PASS: {category} original preserved"
                            )
                            print(
                                f"PASS: {category} invalid files rejected"
                            )
                            print(
                                f"PASS: {category} photograph retrieval"
                            )

                        from modules.photo_manager.search import search_photos

                        def search(**filters):
                            return search_photos(
                                db,
                                app.config["UPLOAD_FOLDER"],
                                filters
                            )

                        photos_found = search(q="Test Customer")
                        self.assertTrue(photos_found)

                        self.assertTrue(all(
                            p["customer_id"] == customer.id
                            for p in photos_found
                        ))

                        print("PASS: Photo Manager customer search")

                        matches = search(
                            location="Test Address",
                            category="property_photo"
                        )

                        self.assertTrue(matches)
                        self.assertTrue(all(
                            p["property_id"] == prop.id
                            for p in matches
                        ))

                        print("PASS: Photo Manager location search")

                        matches = search(q="HEIC integration test")
                        self.assertEqual(len(matches), 2)

                        print("PASS: Photo Manager caption search")

                        missing = search(availability="missing")
                        self.assertEqual(len(missing), 1)
                        self.assertEqual(
                            missing[0]["filename"], "missing.jpg"
                        )

                        print("PASS: Photo Manager missing photo filter")

                        available = search(availability="available")
                        self.assertTrue(available)
                        self.assertTrue(all(
                            p["available"] for p in available
                        ))

                        print("PASS: Photo Manager available photo filter")

                        from datetime import datetime

                        today = datetime.utcnow().date().isoformat()

                        matches = search(
                            date_type="uploaded",
                            date_from=today,
                            date_to=today
                        )

                        self.assertTrue(matches)

                        print("PASS: Photo Manager upload date search")

                        from PIL import Image
                        dated_image = uploads / "dated_test.jpg"
                        image = Image.new("RGB", (100, 100), "blue")
                        exif = image.getexif()
                        exif[36867] = "2020:05:15 10:30:00"
                        image.save(dated_image, exif=exif.tobytes())

                        db.session.add(PropertyPhoto(
                            property_id=prop.id,
                            filename=dated_image.name,
                            caption="Capture date test"
                        ))
                        db.session.commit()

                        matches = search(
                            date_type="taken",
                            date_from="2020-05-15",
                            date_to="2020-05-15"
                        )

                        self.assertEqual(len(matches), 1)
                        self.assertEqual(
                            matches[0]["filename"],
                            dated_image.name
                        )

                        print("PASS: Photo Manager original capture date search")

                        with app.test_client() as client:
                            response = client.get("/admin/photos/")
                            self.assertEqual(response.status_code, 302)

                            print("PASS: Anonymous gallery access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = technician.id

                            response = client.get("/admin/photos/")
                            self.assertIn(response.status_code, [302, 403])

                            print("PASS: Technician gallery access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get("/admin/photos/")
                            self.assertEqual(response.status_code, 200)
                            self.assertIn(
                                b"Toucan Photo Manager",
                                response.data
                            )

                            print("PASS: Administrator gallery rendering")

                        from modules.photo_manager.maps import build_photo_markers

                        samples = search()
                        located = dict(samples[0])
                        located["latitude"] = 30.05
                        located["longitude"] = -94.80

                        unknown = dict(located)
                        unknown["latitude"] = None

                        invalid = dict(located)
                        invalid["latitude"] = 999

                        markers, without_location = build_photo_markers(
                            [located, unknown, invalid]
                        )

                        self.assertEqual(len(markers), 1)
                        self.assertEqual(without_location, 2)
                        self.assertEqual(markers[0]["latitude"], 30.05)
                        self.assertEqual(markers[0]["longitude"], -94.80)

                        print("PASS: Photo Map GPS markers")
                        print("PASS: Missing GPS coordinates handled")
                        print("PASS: Invalid GPS coordinates rejected")

                        gps_record = PropertyPhoto(
                            property_id=prop.id,
                            filename=dated_image.name,
                            caption="Photo Map GPS test",
                            latitude=30.05,
                            longitude=-94.80
                        )

                        db.session.add(gps_record)
                        db.session.commit()

                        with app.test_client() as client:
                            response = client.get(
                                "/admin/photos/?view=map"
                            )
                            self.assertEqual(response.status_code, 302)

                            print("PASS: Anonymous map access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = technician.id

                            response = client.get(
                                "/admin/photos/?view=map"
                            )
                            self.assertIn(
                                response.status_code, [302, 403]
                            )

                            print("PASS: Technician map access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get(
                                "/admin/photos/?view=map&q=Photo+Map+GPS+test"
                            )

                            self.assertEqual(response.status_code, 200)
                            self.assertIn(
                                b"toucan-photo-map", response.data
                            )
                            self.assertIn(b"30.05", response.data)
                            self.assertIn(
                                b"Photo Map GPS test", response.data
                            )
                            self.assertNotIn(
                                b"HEIC integration test", response.data
                            )

                            print("PASS: Administrator map rendering")
                            print("PASS: Map search filters")

                        import hashlib
                        import importlib.util
                        from alembic.migration import MigrationContext
                        from alembic.operations import Operations
                        from sqlalchemy import text

                        migration = PROJECT / (
                            "migrations/versions/"
                            "8b2e61f4c901_photo_edit_settings.py"
                        )

                        spec = importlib.util.spec_from_file_location(
                            "photo_edit_migration", migration
                        )

                        module = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(module)

                        technician_id = technician.id

                        db.session.commit()
                        db.session.remove()

                        with db.engine.begin() as connection:
                            context = MigrationContext.configure(connection)

                            with Operations.context(context):
                                module.upgrade()

                        photo_record = PropertyPhoto.query.filter_by(
                            caption="Capture date test"
                        ).first()

                        photo_id = photo_record.id
                        original_caption = photo_record.caption

                        original_hash = hashlib.sha256(
                            dated_image.read_bytes()
                        ).hexdigest()

                        edit_url = (
                            f"/admin/photos/property_photo/{photo_id}/edit"
                        )

                        with app.test_client() as client:

                            response = client.get(edit_url)
                            self.assertEqual(response.status_code, 302)

                            print("PASS: Anonymous photo editing blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = technician_id

                            response = client.get(edit_url)
                            self.assertIn(
                                response.status_code, [302, 403]
                            )

                            print("PASS: Technician photo editing blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get(edit_url)
                            self.assertEqual(response.status_code, 200)

                            response = client.post(edit_url, data={
                                "rotation": "90",
                                "caption": "Unauthorized change"
                            })

                            self.assertEqual(response.status_code, 403)

                            db.session.expire_all()

                            self.assertEqual(
                                db.session.get(
                                    PropertyPhoto, photo_id
                                ).caption,
                                original_caption
                            )

                            print("PASS: CSRF protection")

                            with client.session_transaction() as session:
                                token = session["photo_csrf_token"]

                            response = client.post(edit_url, data={
                                "csrf_token": token,
                                "rotation": "90",
                                "caption": "Updated equipment label"
                            })

                            self.assertEqual(response.status_code, 302)

                            db.session.expire_all()

                            self.assertEqual(
                                db.session.get(
                                    PropertyPhoto, photo_id
                                ).caption,
                                "Updated equipment label"
                            )

                            from modules.photo_manager.editing import get_rotation

                            self.assertEqual(
                                get_rotation(
                                    db, "property_photo", photo_id
                                ),
                                90
                            )

                            print("PASS: Caption editing")
                            print("PASS: Rotation settings saved")

                            matches = search(q="Updated equipment label")

                            self.assertEqual(len(matches), 1)
                            self.assertEqual(matches[0]["rotation"], 90)

                            print("PASS: Saved rotation in gallery")

                            response = client.post(edit_url, data={
                                "csrf_token": token,
                                "rotation": "45",
                                "caption": "Invalid rotation"
                            })

                            self.assertEqual(response.status_code, 302)

                            self.assertEqual(
                                get_rotation(
                                    db, "property_photo", photo_id
                                ),
                                90
                            )

                            print("PASS: Invalid rotation rejected")

                            response = client.post(edit_url, data={
                                "csrf_token": token,
                                "rotation": "0",
                                "caption": "Updated equipment label"
                            })

                            self.assertEqual(response.status_code, 302)

                            self.assertEqual(
                                get_rotation(
                                    db, "property_photo", photo_id
                                ),
                                0
                            )

                            print("PASS: Original orientation restored")

                        self.assertEqual(
                            hashlib.sha256(
                                dated_image.read_bytes()
                            ).hexdigest(),
                            original_hash
                        )

                        print("PASS: Original photograph unchanged")

                        from modules.photo_manager.editing import save_edit

                        save_edit(
                            db, "property_photo", photo_id,
                            90, "Updated equipment label", user_id
                        )

                        record = db.session.get(PropertyPhoto, photo_id)
                        owner_id = record.property_id

                        with app.test_client() as client:
                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            for url in [
                                f"/property-photos/{photo_id}",
                                f"/properties/{owner_id}",
                                "/admin/photos/?q=Updated+equipment+label"
                            ]:
                                response = client.get(url)
                                self.assertEqual(response.status_code, 200)
                                self.assertIn(b"rotate(90deg)", response.data)

                        print("PASS: Shared orientation across all three views")

                        save_edit(
                            db, "property_photo", photo_id,
                            0, "Updated equipment label", user_id
                        )

                        self.assertEqual(
                            hashlib.sha256(
                                dated_image.read_bytes()
                            ).hexdigest(),
                            original_hash
                        )

                        print("PASS: Original image preserved across all views")

                        missing_record = PropertyPhoto.query.filter_by(
                            filename="missing.jpg"
                        ).first()

                        self.assertIsNotNone(missing_record)

                        missing_id = missing_record.id
                        original_caption = missing_record.caption
                        original_date = missing_record.uploaded_at
                        original_property = missing_record.property_id
                        count_before = PropertyPhoto.query.count()

                        restore_url = (
                            f"/admin/photos/property_photo/{missing_id}/restore"
                        )

                        stream = io.BytesIO()
                        Image.new(
                            "RGB", (800, 600), "turquoise"
                        ).save(stream, format="HEIF")

                        contents = stream.getvalue()

                        with app.test_client() as client:
                            response = client.get(restore_url)
                            self.assertEqual(response.status_code, 302)

                            print("PASS: Anonymous restoration blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = technician_id

                            response = client.get(restore_url)
                            self.assertIn(response.status_code, [302, 403])

                            print("PASS: Technician restoration blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get(restore_url)
                            self.assertEqual(response.status_code, 200)
                            self.assertIn(
                                b"Restore Missing Photograph",
                                response.data
                            )

                            print("PASS: Restoration page rendering")

                            response = client.post(
                                restore_url,
                                data={
                                    "confirmed": "yes",
                                    "photo": (
                                        io.BytesIO(contents),
                                        "recovered.HEIC"
                                    )
                                },
                                content_type="multipart/form-data"
                            )

                            self.assertEqual(response.status_code, 403)

                            print("PASS: Restoration CSRF protection")

                            with client.session_transaction() as session:
                                token = session["photo_csrf_token"]

                            response = client.post(
                                restore_url,
                                data={
                                    "csrf_token": token,
                                    "confirmed": "yes",
                                    "photo": (
                                        io.BytesIO(b"invalid image"),
                                        "invalid.jpg"
                                    )
                                },
                                content_type="multipart/form-data"
                            )

                            db.session.expire_all()

                            self.assertEqual(
                                db.session.get(
                                    PropertyPhoto, missing_id
                                ).filename,
                                "missing.jpg"
                            )

                            print("PASS: Invalid restoration rejected")

                            response = client.post(
                                restore_url,
                                data={
                                    "csrf_token": token,
                                    "photo": (
                                        io.BytesIO(contents),
                                        "recovered.HEIC"
                                    )
                                },
                                content_type="multipart/form-data"
                            )

                            db.session.expire_all()

                            self.assertEqual(
                                db.session.get(
                                    PropertyPhoto, missing_id
                                ).filename,
                                "missing.jpg"
                            )

                            print("PASS: Explicit confirmation required")

                            response = client.post(
                                restore_url,
                                data={
                                    "csrf_token": token,
                                    "confirmed": "yes",
                                    "photo": (
                                        io.BytesIO(contents),
                                        "recovered.HEIC"
                                    )
                                },
                                content_type="multipart/form-data"
                            )

                            self.assertEqual(response.status_code, 302)

                            db.session.expire_all()

                            restored = db.session.get(
                                PropertyPhoto, missing_id
                            )

                            self.assertEqual(restored.id, missing_id)
                            self.assertEqual(
                                restored.caption, original_caption
                            )
                            self.assertEqual(
                                restored.uploaded_at, original_date
                            )
                            self.assertEqual(
                                restored.property_id, original_property
                            )
                            self.assertEqual(
                                PropertyPhoto.query.count(), count_before
                            )

                            filename = restored.filename

                            self.assertNotEqual(filename, "missing.jpg")
                            self.assertTrue((uploads / filename).is_file())

                            original = uploads / "originals" / (
                                Path(filename).stem + ".heic"
                            )

                            self.assertEqual(
                                original.read_bytes(), contents
                            )

                            print("PASS: Missing photograph restored")
                            print("PASS: Original record and caption preserved")
                            print("PASS: Historical upload date preserved")
                            print("PASS: No duplicate photograph records")
                            print("PASS: Original HEIC preserved")

                            files_before = {
                                p.relative_to(uploads)
                                for p in uploads.rglob("*")
                                if p.is_file()
                            }

                            response = client.post(
                                restore_url,
                                data={
                                    "csrf_token": token,
                                    "confirmed": "yes",
                                    "photo": (
                                        io.BytesIO(contents),
                                        "duplicate.HEIC"
                                    )
                                },
                                content_type="multipart/form-data"
                            )

                            db.session.expire_all()

                            self.assertEqual(
                                db.session.get(
                                    PropertyPhoto, missing_id
                                ).filename,
                                filename
                            )

                            self.assertEqual(
                                files_before,
                                {
                                    p.relative_to(uploads)
                                    for p in uploads.rglob("*")
                                    if p.is_file()
                                }
                            )

                            self.assertEqual(
                                PropertyPhoto.query.count(), count_before
                            )

                            print("PASS: Repeat restoration prevented")

                        self.assertFalse(search(availability="missing"))

                        print("PASS: Restored photograph removed from missing list")


                        view_url = (
                            f"/admin/photos/property_photo/{missing_id}/view"
                        )

                        download_url = (
                            f"/admin/photos/property_photo/{missing_id}/original"
                        )

                        with app.test_client() as client:

                            for url in (view_url, download_url):
                                response = client.get(url)
                                self.assertIn(
                                    response.status_code, [302, 401, 403]
                                )

                            print("PASS: Anonymous viewer and download access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = technician_id

                            for url in (view_url, download_url):
                                response = client.get(url)
                                self.assertIn(
                                    response.status_code, [302, 403]
                                )

                            print("PASS: Technician admin routes blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get(view_url)
                            self.assertEqual(response.status_code, 200)

                            for label in (
                                b"viewerPhoto",
                                b"Download Original",
                                b"Download Displayed Photo",
                                b"Date taken:",
                                b"Full Screen"
                            ):
                                self.assertIn(label, response.data)

                            print("PASS: Administrator advanced viewer rendering")

                            response = client.get(download_url)

                            self.assertEqual(response.status_code, 200)
                            self.assertEqual(response.data, contents)

                            self.assertIn(
                                "attachment",
                                response.headers.get(
                                    "Content-Disposition", ""
                                )
                            )

                            self.assertEqual(
                                response.headers.get("Cache-Control"),
                                "private, no-store"
                            )

                            response.close()

                            print("PASS: Original HEIC downloaded byte-for-byte")
                            print("PASS: Private download headers")

                            response = client.get(
                                f"/admin/photos/invalid/{missing_id}/original"
                            )

                            self.assertEqual(response.status_code, 404)

                            print("PASS: Invalid photograph category rejected")

                            response = client.get(
                                "/admin/photos/property_photo/999999/original"
                            )

                            self.assertEqual(response.status_code, 404)

                            print("PASS: Nonexistent photograph download rejected")

                            response = client.get(
                                f"/admin/photos/property_photo/{photo_id}/view",
                                query_string={
                                    "q": "Updated equipment label"
                                }
                            )

                            self.assertEqual(response.status_code, 200)
                            self.assertIn(
                                b"Photograph 1 of 1", response.data
                            )

                            print("PASS: Viewer respects search filters")

                        self.assertEqual(
                            original.read_bytes(), contents
                        )

                        print("PASS: Original photograph unchanged after download")

                        # Equipment lifecycle integration tests
                        from modules.equipment_manager.lifecycle import (
                            get_lifecycle
                        )
                        from sqlalchemy import text
                        import importlib.util

                        migration_path = (
                            Path(__file__).resolve().parents[1]
                            / "migrations" / "versions"
                            / "b74e92c135a0_equipment_photo_intelligence.py"
                        )

                        spec = importlib.util.spec_from_file_location(
                            "equipment_lifecycle_migration",
                            migration_path
                        )

                        module = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(module)

                        db.session.commit()
                        db.session.remove()

                        with db.engine.begin() as connection:
                            context = MigrationContext.configure(connection)

                            with Operations.context(context):
                                module.upgrade()

                        unit = Equipment.query.first()
                        self.assertIsNotNone(unit)

                        equipment_id = unit.id
                        property_id = unit.property_id

                        original_record = tuple(db.session.execute(
                            text("SELECT * FROM equipment WHERE id = :id"),
                            {"id": equipment_id}
                        ).one())

                        detail_url = f"/equipment/{equipment_id}"
                        archive_url = detail_url + "/archive"
                        restore_url = detail_url + "/restore"
                        replace_url = detail_url + "/replace"
                        delete_url = detail_url + "/delete"
                        monitor_url = "/monitoring/platform/install/wizard"

                        with app.test_client() as client:

                            for url in (replace_url, monitor_url):
                                response = client.get(url)
                                self.assertIn(
                                    response.status_code, [302, 401, 403]
                                )

                            print("PASS: Anonymous lifecycle access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = technician_id

                            for url in (replace_url, monitor_url, delete_url):
                                response = client.get(url)
                                self.assertIn(response.status_code, [302, 403])

                            for url in (archive_url, restore_url):
                                response = client.post(url)
                                self.assertIn(response.status_code, [302, 403])

                            print("PASS: Technician lifecycle modifications blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get(detail_url)
                            self.assertEqual(response.status_code, 200)
                            self.assertIn(b"Equipment Lifecycle", response.data)

                            print("PASS: Equipment lifecycle panel rendered")

                            response = client.get(replace_url)
                            self.assertEqual(response.status_code, 200)

                            print("PASS: Equipment replacement form rendered")

                            with client.session_transaction() as session:
                                lifecycle_token = session["photo_csrf_token"]

                            response = client.post(archive_url)
                            self.assertEqual(response.status_code, 403)

                            print("PASS: Equipment lifecycle CSRF protection")

                            response = client.post(archive_url, data={
                                "csrf_token": lifecycle_token
                            })

                            self.assertEqual(response.status_code, 302)
                            self.assertEqual(
                                get_lifecycle(db, equipment_id)["status"],
                                "archived"
                            )

                            print("PASS: Equipment archived through website")

                            response = client.get(
                                f"/properties/{property_id}"
                            )

                            self.assertEqual(response.status_code, 200)
                            self.assertIn(b"Equipment History", response.data)

                            print("PASS: Archived equipment history rendered")

                            response = client.post(restore_url, data={
                                "csrf_token": lifecycle_token
                            })

                            self.assertEqual(response.status_code, 302)
                            self.assertEqual(
                                get_lifecycle(db, equipment_id)["status"],
                                "active"
                            )

                            print("PASS: Equipment restored through website")

                            response = client.get(delete_url)
                            self.assertEqual(response.status_code, 302)

                            self.assertEqual(
                                tuple(db.session.execute(
                                    text("SELECT * FROM equipment WHERE id = :id"),
                                    {"id": equipment_id}
                                ).one()),
                                original_record
                            )

                            print("PASS: Permanent equipment deletion prevented")

                            for url in (
                                "/equipment?status=active",
                                "/equipment?status=history",
                                "/reports/equipment?status=all",
                                "/reports/filters"
                            ):
                                response = client.get(url)
                                self.assertEqual(response.status_code, 200)

                            print("PASS: Equipment directory and reports rendered")

                            response = client.get(
                                "/monitoring/platform/install"
                            )

                            self.assertEqual(response.status_code, 302)

                            print("PASS: Legacy monitor installation redirected")

                            response = client.get(monitor_url)
                            self.assertEqual(response.status_code, 200)

                            print("PASS: Protected monitor wizard rendered")

                            response = client.post(monitor_url)
                            self.assertEqual(response.status_code, 403)

                            print("PASS: Monitor installation CSRF protection")

                            replacement_data = {
                                "csrf_token": lifecycle_token,
                                "confirmed": "yes",
                                "unit_name": "Lifecycle Test Replacement",
                                "heat_type": "Gas",
                                "filter_size": "20x25x4",
                                "refrigerant_type": "R-454B",
                                "model_number": "TEST-NEW-MODEL",
                                "serial_number": "TEST-NEW-SERIAL",
                                "installed_on": "2026-12-02",
                                "retired_on": "2026-12-02",
                                "retirement_reason": "Regression test replacement"
                            }

                            before = Equipment.query.count()

                            unconfirmed = dict(replacement_data)
                            unconfirmed.pop("confirmed")

                            response = client.post(
                                replace_url,
                                data=unconfirmed
                            )

                            self.assertEqual(Equipment.query.count(), before)

                            self.assertEqual(
                                get_lifecycle(db, equipment_id)["status"],
                                "active"
                            )

                            print("PASS: Replacement requires confirmation")

                            response = client.post(
                                replace_url,
                                data=replacement_data
                            )

                            self.assertEqual(response.status_code, 302)

                            old_lifecycle = get_lifecycle(db, equipment_id)

                            self.assertEqual(
                                old_lifecycle["status"], "retired"
                            )

                            new_id = old_lifecycle["replacement_equipment_id"]

                            self.assertIsNotNone(new_id)
                            self.assertNotEqual(new_id, equipment_id)

                            self.assertEqual(
                                get_lifecycle(db, new_id)["status"], "active"
                            )

                            self.assertEqual(
                                Equipment.query.count(), before + 1
                            )

                            new_unit = db.session.get(Equipment, new_id)

                            self.assertEqual(
                                new_unit.property_id, property_id
                            )

                            self.assertEqual(
                                new_unit.model_number, "TEST-NEW-MODEL"
                            )

                            print("PASS: Website replacement workflow successful")

                            self.assertEqual(
                                tuple(db.session.execute(
                                    text("SELECT * FROM equipment WHERE id = :id"),
                                    {"id": equipment_id}
                                ).one()),
                                original_record
                            )

                            print("PASS: Original equipment preserved after replacement")

                            response = client.post(
                                replace_url,
                                data=replacement_data
                            )

                            self.assertEqual(
                                Equipment.query.count(), before + 1
                            )

                            print("PASS: Duplicate website replacement prevented")

                            monitor_data = {
                                "csrf_token": lifecycle_token,
                                "device_uid": "LIFECYCLE-TEST-MONITOR",
                                "device_name": "Test Monitor",
                                "property_id": str(property_id),
                                "equipment_id": str(equipment_id)
                            }

                            response = client.post(
                                monitor_url,
                                data=monitor_data
                            )

                            self.assertEqual(response.status_code, 302)

                            device_count = db.session.execute(
                                text("""
                                    SELECT COUNT(*)
                                    FROM monitoring_device
                                    WHERE device_uid = :uid
                                """),
                                {"uid": "LIFECYCLE-TEST-MONITOR"}
                            ).scalar()

                            self.assertEqual(device_count, 0)

                            print("PASS: Monitor assignment to retired equipment rejected")

                            monitor_data["equipment_id"] = str(new_id)
                            monitor_data["property_id"] = "999999"

                            response = client.post(
                                monitor_url,
                                data=monitor_data
                            )

                            self.assertEqual(response.status_code, 302)

                            device_count = db.session.execute(
                                text("""
                                    SELECT COUNT(*)
                                    FROM monitoring_device
                                    WHERE device_uid = :uid
                                """),
                                {"uid": "LIFECYCLE-TEST-MONITOR"}
                            ).scalar()

                            self.assertEqual(device_count, 0)

                            print("PASS: Invalid monitor property assignment rejected")

                            # Equipment photograph integration tests

                            from modules.equipment_manager.photos import (
                                eligible_photos,
                                linked_photos
                            )

                            target = next(
                                (
                                    candidate
                                    for candidate in Equipment.query.all()
                                    if eligible_photos(
                                        db, candidate.id, uploads
                                    )
                                ),
                                None
                            )

                            self.assertIsNotNone(target)

                            target_id = target.id

                            candidates = eligible_photos(
                                db, target_id, uploads
                            )

                            selected = next(
                                p for p in candidates
                                if p["available"]
                            )

                            assignment_url = (
                                f"/equipment/{target_id}/photos"
                            )

                            data = {
                                "csrf_token": lifecycle_token,
                                "action": "link",
                                "photo_category": selected["category"],
                                "photo_id": str(selected["id"]),
                                "component": "condenser",
                                "photo_type": "nameplate"
                            }

                            photo_path = uploads / selected["filename"]
                            original_bytes = photo_path.read_bytes()

                            with client.session_transaction() as session:
                                session.pop("user_id", None)

                            response = client.get(assignment_url)
                            self.assertIn(
                                response.status_code, [302, 401, 403]
                            )

                            print("PASS: Anonymous equipment photo access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = technician_id

                            for response in (
                                client.get(assignment_url),
                                client.post(assignment_url, data=data)
                            ):
                                self.assertIn(
                                    response.status_code, [302, 403]
                                )

                            self.assertFalse(
                                linked_photos(db, target_id, uploads)
                            )

                            print("PASS: Technician photograph assignments blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get(assignment_url)
                            self.assertEqual(response.status_code, 200)
                            self.assertIn(
                                b"Assign to Equipment", response.data
                            )

                            print("PASS: Photograph assignment page rendered")

                            response = client.post(
                                assignment_url,
                                data={"action": "link"}
                            )

                            self.assertEqual(response.status_code, 403)

                            print("PASS: Equipment photograph CSRF protection")

                            response = client.post(
                                assignment_url, data=data
                            )

                            self.assertEqual(response.status_code, 302)

                            links = linked_photos(
                                db, target_id, uploads
                            )

                            self.assertEqual(len(links), 1)
                            self.assertEqual(
                                links[0]["component"], "condenser"
                            )
                            self.assertEqual(
                                links[0]["photo_type"], "nameplate"
                            )

                            print("PASS: Photograph assigned through website")

                            response = client.get(
                                f"/equipment/{target_id}"
                            )

                            self.assertEqual(response.status_code, 200)
                            self.assertIn(
                                b"Equipment Photographs", response.data
                            )
                            self.assertIn(
                                b"Nameplate", response.data
                            )

                            print("PASS: Linked photograph displayed on equipment page")

                            data["photo_type"] = "inspection"

                            client.post(assignment_url, data=data)

                            links = linked_photos(
                                db, target_id, uploads
                            )

                            self.assertEqual(len(links), 1)
                            self.assertEqual(
                                links[0]["photo_type"], "inspection"
                            )

                            print("PASS: Reclassification without duplication")

                            link_id = links[0]["id"]

                            response = client.post(
                                assignment_url,
                                data={
                                    "csrf_token": lifecycle_token,
                                    "action": "unlink",
                                    "link_id": str(link_id)
                                }
                            )

                            self.assertEqual(response.status_code, 302)

                            self.assertFalse(
                                linked_photos(db, target_id, uploads)
                            )

                            self.assertEqual(
                                photo_path.read_bytes(),
                                original_bytes
                            )

                            print("PASS: Photograph association removed")
                            print("PASS: Original photograph preserved after removal")

                            # Nameplate scanner integration tests

                            from modules.equipment_manager.photos import link_photo
                            from modules.equipment_manager.scanner import photograph_hash
                            from modules.equipment_manager.scan_history import (
                                get_scan_history
                            )

                            migration_path = (
                                Path(__file__).resolve().parents[1]
                                / "migrations" / "versions"
                                / "c93f71a204b5_nameplate_scans.py"
                            )

                            spec = importlib.util.spec_from_file_location(
                                "nameplate_integration_migration",
                                migration_path
                            )

                            module = importlib.util.module_from_spec(spec)
                            spec.loader.exec_module(module)

                            db.session.commit()
                            db.session.remove()

                            with db.engine.begin() as connection:
                                context = MigrationContext.configure(connection)

                                with Operations.context(context):
                                    module.upgrade()

                            link_photo(
                                db,
                                target_id,
                                selected["category"],
                                selected["id"],
                                "condenser",
                                "nameplate",
                                user_id
                            )

                            scanner_url = (
                                f"/equipment/{target_id}/scan/"
                                f"{selected['category']}/{selected['id']}"
                            )

                            def simulated_recognition(
                                filepath,
                                engine="ocr",
                                rotation=0,
                                paid_scan_approved=False
                            ):
                                return {
                                    "engine": engine,
                                    "model": (
                                        "tesseract" if engine == "ocr"
                                        else "gpt-6-luna"
                                    ),
                                    "photograph_sha256": photograph_hash(filepath),
                                    "rotation": rotation,
                                    "elapsed_seconds": 0.5,
                                    "input_tokens": 0,
                                    "output_tokens": 0,
                                    "fields": {
                                        "manufacturer": "Trane",
                                        "model_number": "OCR-TEST-MODEL",
                                        "serial_number": "OCR-TEST-SERIAL",
                                        "refrigerant_type": None
                                    },
                                    "requires_review": True
                                }

                            with client.session_transaction() as session:
                                session.pop("user_id", None)

                            response = client.get(scanner_url)

                            self.assertIn(
                                response.status_code, [302, 401, 403]
                            )

                            print("PASS: Anonymous scanner access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = technician_id

                            response = client.get(scanner_url)

                            self.assertIn(response.status_code, [302, 403])

                            print("PASS: Unauthorized technician scanner access blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            response = client.get(scanner_url)

                            self.assertEqual(response.status_code, 200)
                            self.assertIn(
                                b"Toucan Nameplate Scanner",
                                response.data
                            )

                            print("PASS: Nameplate scanner page rendered")

                            response = client.post(
                                scanner_url,
                                data={"engine": "ocr"}
                            )

                            self.assertEqual(response.status_code, 403)

                            print("PASS: Scanner CSRF protection")

                            before_scan = dict(db.session.execute(
                                text("SELECT * FROM equipment WHERE id = :id"),
                                {"id": target_id}
                            ).mappings().one())

                            with patch(
                                "modules.equipment_manager.scan_service."
                                "scan_equipment_nameplate",
                                side_effect=simulated_recognition
                            ) as recognition_mock:

                                response = client.post(
                                    scanner_url,
                                    data={
                                        "csrf_token": lifecycle_token,
                                        "engine": "ai"
                                    }
                                )

                                self.assertEqual(recognition_mock.call_count, 0)

                                print("PASS: Unapproved paid website scan blocked")

                                response = client.post(
                                    scanner_url,
                                    data={
                                        "csrf_token": lifecycle_token,
                                        "engine": "ocr"
                                    }
                                )

                                self.assertEqual(response.status_code, 302)
                                self.assertEqual(recognition_mock.call_count, 1)

                                scans = get_scan_history(db, target_id)

                                self.assertEqual(len(scans), 1)

                                scan_id = scans[0]["id"]

                                print("PASS: Website OCR recognition recorded")

                                response = client.post(
                                    scanner_url,
                                    data={
                                        "csrf_token": lifecycle_token,
                                        "engine": "ocr"
                                    }
                                )

                                self.assertEqual(recognition_mock.call_count, 1)

                                print("PASS: Website cached scan reused")

                            after_scan = dict(db.session.execute(
                                text("SELECT * FROM equipment WHERE id = :id"),
                                {"id": target_id}
                            ).mappings().one())

                            self.assertEqual(before_scan, after_scan)

                            print("PASS: Recognition alone does not modify equipment")

                            response = client.get(
                                scanner_url + f"?scan_id={scan_id}"
                            )

                            self.assertEqual(response.status_code, 200)
                            self.assertIn(b"Save Approved Fields", response.data)

                            print("PASS: Editable review interface rendered")

                            approval_data = {
                                "csrf_token": lifecycle_token,
                                "action": "approve",
                                "scan_id": str(scan_id),
                                "expected_component": "condenser",
                                "approved_field": [
                                    "condenser_model",
                                    "condenser_serial"
                                ],
                                "value_condenser_model": "CORRECTED-TEST-MODEL",
                                "value_condenser_serial": "CORRECTED-TEST-SERIAL",
                                "expected_condenser_model": (
                                    before_scan["condenser_model"] or ""
                                ),
                                "expected_condenser_serial": (
                                    before_scan["condenser_serial"] or ""
                                ),
                                "overwrite_confirmed": "yes"
                            }

                            with client.session_transaction() as session:
                                session["user_id"] = technician_id

                            response = client.post(
                                scanner_url,
                                data=approval_data
                            )

                            self.assertIn(response.status_code, [302, 403])

                            self.assertEqual(
                                dict(db.session.execute(
                                    text("SELECT * FROM equipment WHERE id = :id"),
                                    {"id": target_id}
                                ).mappings().one()),
                                before_scan
                            )

                            print("PASS: Technician equipment approval blocked")

                            with client.session_transaction() as session:
                                session["user_id"] = user_id

                            stale = dict(approval_data)
                            stale["expected_component"] = "furnace"

                            client.post(scanner_url, data=stale)

                            self.assertEqual(
                                dict(db.session.execute(
                                    text("SELECT * FROM equipment WHERE id = :id"),
                                    {"id": target_id}
                                ).mappings().one()),
                                before_scan
                            )

                            print("PASS: Stale component classification rejected")

                            response = client.post(
                                scanner_url,
                                data=approval_data
                            )

                            self.assertEqual(response.status_code, 302)

                            after_approval = dict(db.session.execute(
                                text("SELECT * FROM equipment WHERE id = :id"),
                                {"id": target_id}
                            ).mappings().one())

                            self.assertEqual(
                                after_approval["condenser_model"],
                                "CORRECTED-TEST-MODEL"
                            )

                            self.assertEqual(
                                after_approval["condenser_serial"],
                                "CORRECTED-TEST-SERIAL"
                            )

                            for field in before_scan:
                                if field not in {
                                    "condenser_model",
                                    "condenser_serial"
                                }:
                                    self.assertEqual(
                                        before_scan[field],
                                        after_approval[field]
                                    )

                            self.assertEqual(
                                get_scan_history(db, target_id)[0]["review_status"],
                                "approved"
                            )

                            print("PASS: Website-approved equipment fields saved")
                            print("PASS: Unapproved equipment specifications preserved")
                            print("PASS: Scan approval history retained")

                            self.assertEqual(
                                photo_path.read_bytes(),
                                original_bytes
                            )

                            print("PASS: Original photograph preserved throughout scanning")




                        db.session.remove()
                        db.engine.dispose()

            finally:
                os.chdir(previous_cwd)
                sys.path.remove(str(root))


if __name__ == "__main__":
    unittest.main(verbosity=2)
