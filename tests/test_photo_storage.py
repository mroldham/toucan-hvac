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

                        db.session.remove()
                        db.engine.dispose()

            finally:
                os.chdir(previous_cwd)
                sys.path.remove(str(root))


if __name__ == "__main__":
    unittest.main(verbosity=2)
