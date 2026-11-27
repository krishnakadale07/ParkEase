import unittest

from app import create_app
from app.extensions import db


class ParkingSearchTestCase(unittest.TestCase):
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

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def test_parking_page_and_assets_match_parkease_theme_and_csp(self):
        page = self.client.get("/parking")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"ParkEase", page.data)
        self.assertIn(b"site.css", page.data)
        self.assertIn(b"parking.css", page.data)
        self.assertNotIn(b"fonts.googleapis.com", page.data)
        self.assertEqual(page.headers["X-Content-Type-Options"], "nosniff")

        for path, expected in (
            ("/static/css/parking.css", b"var(--blue)"),
            ("/static/js/parking.js", b"/parking/search"),
        ):
            asset = self.client.get(path)
            try:
                self.assertEqual(asset.status_code, 200)
                self.assertIn(expected, asset.data)
            finally:
                asset.close()

    def test_parking_search_filter_slots_and_availability_share_admin_data(self):
        self.assertEqual(
            self.app.test_cli_runner().invoke(args=["seed-admin-demo"]).exit_code, 0
        )
        self.assertEqual(
            self.app.test_cli_runner().invoke(args=["seed-rates"]).exit_code, 0
        )

        all_locs = self.client.get("/api/parking")
        self.assertEqual(all_locs.status_code, 200)
        self.assertEqual(len(all_locs.json), 4)

        searched = self.client.get("/api/parking/search?q=Hinjawadi")
        self.assertEqual(searched.status_code, 200)
        self.assertEqual(len(searched.json), 1)
        self.assertEqual(searched.json[0]["name"], "Tech Park Garage")

        filtered = self.client.get(
            "/api/parking/filter?max_price=25&available_only=true&vehicle_type=Bike"
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(len(filtered.json), 2)

        bad_filter = self.client.get("/api/parking/filter?max_price=abc")
        self.assertEqual(bad_filter.status_code, 400)

        first_id = all_locs.json[0]["parking_id"]
        details = self.client.get(f"/api/parking/{first_id}")
        self.assertEqual(details.status_code, 200)
        self.assertGreater(len(details.json["slots"]), 0)
        self.assertEqual(len(details.json["rates"]), 3)

        slots = self.client.get(f"/api/parking/{first_id}/slots?status=Available")
        self.assertEqual(slots.status_code, 200)
        self.assertTrue(all(s["status"] == "Available" for s in slots.json))
        self.assertEqual(
            self.client.get(f"/api/parking/{first_id}/slots?status=Bogus").status_code,
            400,
        )

        avail = self.client.get(f"/api/parking/{first_id}/availability")
        self.assertEqual(avail.status_code, 200)
        self.assertEqual(avail.json["total_slots"], all_locs.json[0]["total_slots"])


if __name__ == "__main__":
    unittest.main()
