import unittest

from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import ParkingLocation, ParkingSlot, User


class AdminConsoleTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key-with-at-least-32-characters",
                "JWT_SECRET_KEY": "test-jwt-secret-key-with-at-least-32-characters",
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "SQLALCHEMY_ENGINE_OPTIONS": {},
            }
        )
        self.client = self.app.test_client()
        with self.app.app_context():
            db.create_all()
            db.session.add(
                User(
                    name="Console Admin",
                    email="admin@example.com",
                    password_hash=generate_password_hash("admin-password-long"),
                    role="admin",
                )
            )
            db.session.commit()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def test_admin_page_and_assets_match_parkease_theme_and_csp(self):
        page = self.client.get("/admin")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"ParkEase", page.data)
        self.assertIn(b"site.css", page.data)
        self.assertIn(b"admin.css", page.data)
        self.assertNotIn(b"fonts.googleapis.com", page.data)
        self.assertNotIn(b"cdn.jsdelivr.net", page.data)
        self.assertEqual(page.headers["X-Content-Type-Options"], "nosniff")

        for path, expected in (
            ("/static/css/admin.css", b"var(--blue)"),
            ("/static/js/admin.js", b"/api/admin"),
        ):
            asset = self.client.get(path)
            try:
                self.assertEqual(asset.status_code, 200)
                self.assertIn(expected, asset.data)
            finally:
                asset.close()

    def test_admin_auth_session_and_jwt_access(self):
        self.assertEqual(self.client.get("/api/admin/dashboard").status_code, 401)
        self.assertFalse(self.client.get("/api/admin/me").json["authenticated"])

        # Non-admin JWT rejected
        self.client.post(
            "/api/auth/register",
            json={
                "name": "Regular User",
                "email": "user@example.com",
                "password": "regular-user-password",
            },
        )
        user_token = self.client.post(
            "/api/auth/login",
            json={"email": "user@example.com", "password": "regular-user-password"},
        ).json["access_token"]
        self.assertEqual(
            self.client.get(
                "/api/admin/dashboard",
                headers={"Authorization": f"Bearer {user_token}"},
            ).status_code,
            401,
        )

        # Admin session login
        bad = self.client.post(
            "/api/admin/login",
            json={"email": "admin@example.com", "password": "wrong-password"},
        )
        self.assertEqual(bad.status_code, 401)

        ok = self.client.post(
            "/api/admin/login",
            json={"email": "admin@example.com", "password": "admin-password-long"},
        )
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(self.client.get("/api/admin/me").json["authenticated"])
        self.assertEqual(self.client.get("/api/admin/dashboard").status_code, 200)

        self.assertEqual(self.client.post("/api/admin/logout").status_code, 200)
        self.assertEqual(self.client.get("/api/admin/dashboard").status_code, 401)

        # Admin JWT bearer token also works directly
        admin_token = self.client.post(
            "/api/auth/login",
            json={"email": "admin@example.com", "password": "admin-password-long"},
        ).json["access_token"]
        self.assertEqual(
            self.client.get(
                "/api/admin/dashboard",
                headers={"Authorization": f"Bearer {admin_token}"},
            ).status_code,
            200,
        )

    def test_seed_demo_and_admin_console_operations(self):
        seeded = self.app.test_cli_runner().invoke(args=["seed-admin-demo"])
        self.assertEqual(seeded.exit_code, 0, seeded.output)
        self.assertIn("4 location(s)", seeded.output)

        self.client.post(
            "/api/admin/login",
            json={"email": "admin@example.com", "password": "admin-password-long"},
        )

        dash = self.client.get("/api/admin/dashboard")
        self.assertEqual(dash.status_code, 200)
        self.assertEqual(dash.json["locations"], 4)
        self.assertGreater(dash.json["revenue"], 0)

        # Create, update, and delete location
        created = self.client.post(
            "/api/admin/locations",
            json={
                "name": "Airport Hub",
                "address": "Lohegaon",
                "city": "Pune",
                "total_slots": 5,
                "hourly_rate": 50,
            },
        )
        self.assertEqual(created.status_code, 201)
        loc_id = created.json["id"]

        with self.app.app_context():
            slot_count = db.session.query(ParkingSlot).filter_by(location_id=loc_id).count()
            self.assertEqual(slot_count, 5)

        updated = self.client.put(
            f"/api/admin/locations/{loc_id}",
            json={"name": "Airport Hub T1", "hourly_rate": 60, "status": "Inactive"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(self.client.delete(f"/api/admin/locations/{loc_id}").status_code, 200)

        # Slot status update
        slots = self.client.get("/api/admin/slots").json
        self.assertGreater(len(slots), 0)
        self.assertEqual(
            self.client.patch(
                f"/api/admin/slots/{slots[0]['id']}", json={"status": "Maintenance"}
            ).status_code,
            200,
        )

        # Customer create & block prevents login
        cust = self.client.post(
            "/api/admin/customers",
            json={"name": "Mira Joshi", "email": "mira@example.com", "phone": "9999999999"},
        )
        self.assertEqual(cust.status_code, 201)
        cust_id = cust.json["id"]
        self.assertEqual(
            self.client.patch(
                f"/api/admin/customers/{cust_id}", json={"status": "Blocked"}
            ).status_code,
            200,
        )

        # Bookings, payments, reports, settings
        bookings = self.client.get("/api/admin/bookings").json
        self.assertGreater(len(bookings), 0)
        self.assertEqual(
            self.client.patch(
                f"/api/admin/bookings/{bookings[0]['id']}", json={"status": "Completed"}
            ).status_code,
            200,
        )

        payments = self.client.get("/api/admin/payments").json
        self.assertGreater(len(payments), 0)

        reports = self.client.get("/api/admin/reports").json
        self.assertEqual(len(reports), 4)

        self.assertEqual(
            self.client.put(
                "/api/admin/settings", json={"site_name": "ParkEase Ops", "booking_buffer": "20"}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/admin/settings").json["booking_buffer"], "20"
        )


if __name__ == "__main__":
    unittest.main()
