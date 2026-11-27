from datetime import date, timedelta
import unittest

from app import create_app
from app.extensions import db
from app.models import ParkingLocation, ParkingSlot, User


class BookingFlowTestCase(unittest.TestCase):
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
            user = User(name="Driver One", email="driver@example.com", password_hash="x")
            loc = ParkingLocation(
                name="Central Plaza Parking",
                address="MG Road",
                city="Pune",
                total_slots=2,
                hourly_rate=40.0,
                status="Active",
            )
            db.session.add_all([user, loc])
            db.session.flush()
            slot = ParkingSlot(
                location_id=loc.id,
                slot_code="A-001",
                vehicle_type="Car",
                status="Available",
            )
            db.session.add(slot)
            db.session.commit()
            self.user_id = user.id
            self.location_id = loc.id
            self.slot_id = slot.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()

    def test_booking_page_and_assets_match_parkease_theme_and_csp(self):
        page = self.client.get("/book")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"ParkEase", page.data)
        self.assertIn(b"site.css", page.data)
        self.assertIn(b"booking.css", page.data)
        self.assertNotIn(b"fonts.googleapis.com", page.data)
        self.assertEqual(page.headers["X-Content-Type-Options"], "nosniff")

        for path, expected in (
            ("/static/css/booking.css", b"var(--blue)"),
            ("/static/js/booking.js", b"/api/bookings/check-availability"),
        ):
            asset = self.client.get(path)
            try:
                self.assertEqual(asset.status_code, 200)
                self.assertIn(expected, asset.data)
            finally:
                asset.close()

    def test_check_create_conflict_my_status_and_cancel_booking(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        payload = {
            "user_id": self.user_id,
            "parking_location_id": self.location_id,
            "slot_id": self.slot_id,
            "booking_date": tomorrow,
            "start_time": "10:00",
            "end_time": "12:00",
        }

        avail = self.client.post("/api/bookings/check-availability", json=payload)
        self.assertEqual(avail.status_code, 200)
        self.assertTrue(avail.json["available"])

        created = self.client.post("/api/bookings", json=payload)
        self.assertEqual(created.status_code, 201)
        booking_code = created.json["booking_id"]
        self.assertTrue(booking_code.startswith("PK-"))
        self.assertEqual(created.json["booking"]["total_amount"], 80.0)

        # Overlapping booking must be rejected with 409
        conflict = self.client.post("/api/bookings", json=payload)
        self.assertEqual(conflict.status_code, 409)

        avail_after = self.client.post("/api/bookings/check-availability", json=payload)
        self.assertEqual(avail_after.status_code, 200)
        self.assertFalse(avail_after.json["available"])

        mine = self.client.get(f"/api/bookings/my?user_id={self.user_id}")
        self.assertEqual(mine.status_code, 200)
        self.assertEqual(mine.json["count"], 1)

        fetched = self.client.get(f"/api/bookings/{booking_code}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json["booking"]["booking_id"], booking_code)

        status = self.client.get(f"/api/bookings/{booking_code}/status")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json["status"], "Confirmed")

        cancelled = self.client.put(f"/api/bookings/{booking_code}/cancel")
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json["booking"]["status"], "Cancelled")

        # After cancellation, slot is available again
        avail_reopened = self.client.post("/api/bookings/check-availability", json=payload)
        self.assertTrue(avail_reopened.json["available"])


if __name__ == "__main__":
    unittest.main()
