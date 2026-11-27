import unittest

from app import create_app
from app.extensions import db
from app.models import ParkingRate


class PaymentModuleTestCase(unittest.TestCase):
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

    def _seed_rates(self):
        result = self.app.test_cli_runner().invoke(args=["seed-rates"])
        self.assertEqual(result.exit_code, 0, result.output)
        return result

    def test_payment_page_and_assets_use_parkease_theme(self):
        page = self.client.get("/payments")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"ParkEase", page.data)
        self.assertIn(b"site.css", page.data)
        self.assertIn(b"payment.css", page.data)
        self.assertNotIn(b"fonts.googleapis.com", page.data)
        self.assertNotIn(b"Parkside", page.data)
        self.assertEqual(page.headers["X-Content-Type-Options"], "nosniff")

        for path, expected in (
            ("/static/css/payment.css", b"var(--blue)"),
            ("/static/js/payment.js", b"/api/payment/simulate"),
        ):
            asset = self.client.get(path)
            try:
                self.assertEqual(asset.status_code, 200)
                self.assertIn(expected, asset.data)
            finally:
                asset.close()

    def test_seed_rates_cli_is_idempotent_and_rates_api_works(self):
        first = self._seed_rates()
        self.assertIn("Added 3 parking rate(s).", first.output)
        second = self._seed_rates()
        self.assertIn("Added 0 parking rate(s).", second.output)

        listed = self.client.get("/api/payment/rates")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual([r["vehicle_type"] for r in listed.json], ["bike", "car", "suv"])

        created = self.client.post(
            "/api/payment/rates",
            json={"vehicle_type": "ev", "rate_per_hour": 25, "max_daily_rate": 180},
        )
        self.assertEqual(created.status_code, 201)
        duplicate = self.client.post(
            "/api/payment/rates",
            json={"vehicle_type": "ev", "rate_per_hour": 25},
        )
        self.assertEqual(duplicate.status_code, 409)

    def test_fee_calculation_rounds_up_and_applies_daily_cap(self):
        self._seed_rates()

        # 2h 15m -> 3 billed hours at 20/hr = 60
        short = self.client.post(
            "/api/payment/calculate-fee",
            json={
                "vehicle_type": "car",
                "entry_time": "2026-08-22T09:00:00",
                "exit_time": "2026-08-22T11:15:00",
            },
        )
        self.assertEqual(short.status_code, 200)
        self.assertEqual(short.json["billed_hours"], 3.0)
        self.assertEqual(short.json["amount"], 60.0)

        # 10h within same day -> 10 * 20 = 200, capped at max_daily_rate 150
        same_day_cap = self.client.post(
            "/api/payment/calculate-fee",
            json={
                "vehicle_type": "car",
                "entry_time": "2026-08-22T08:00:00",
                "exit_time": "2026-08-22T18:00:00",
            },
        )
        self.assertEqual(same_day_cap.status_code, 200)
        self.assertEqual(same_day_cap.json["amount"], 150.0)

        # Invalid time range
        invalid = self.client.post(
            "/api/payment/calculate-fee",
            json={
                "vehicle_type": "car",
                "entry_time": "2026-08-22T12:00:00",
                "exit_time": "2026-08-22T11:00:00",
            },
        )
        self.assertEqual(invalid.status_code, 400)

    def test_payment_lifecycle_fail_retry_receipt_history_and_refund(self):
        self._seed_rates()

        failed = self.client.post(
            "/api/payment/simulate",
            json={
                "booking_id": 101,
                "user_id": 55,
                "vehicle_type": "car",
                "entry_time": "2026-08-22T09:00:00",
                "exit_time": "2026-08-22T11:30:00",
                "payment_method": "simulated_upi",
                "force_result": "fail",
            },
        )
        self.assertEqual(failed.status_code, 402)
        self.assertEqual(failed.json["payment_status"], "failed")
        self.assertIsNone(failed.json["receipt_number"])
        failed_txn = failed.json["transaction_id"]

        no_receipt = self.client.get(f"/api/payment/receipt/{failed_txn}")
        self.assertEqual(no_receipt.status_code, 400)

        retried = self.client.post(
            f"/api/payment/retry/{failed_txn}",
            json={"force_result": "success"},
        )
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(retried.json["payment_status"], "success")
        self.assertIsNotNone(retried.json["receipt_number"])
        txn = retried.json["transaction_id"]
        self.assertNotEqual(txn, failed_txn)

        status = self.client.get(f"/api/payment/status/{txn}")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json["payment_status"], "success")

        receipt = self.client.get(f"/api/payment/receipt/{txn}")
        self.assertEqual(receipt.status_code, 200)
        self.assertEqual(receipt.json["amount"], 60.0)

        history = self.client.get("/api/payment/history/55?status=success")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(len(history.json), 1)

        refunded = self.client.post(f"/api/payment/refund/{txn}")
        self.assertEqual(refunded.status_code, 200)
        self.assertEqual(refunded.json["payment_status"], "refunded")

        cannot_retry_refund = self.client.post(
            f"/api/payment/retry/{txn}", json={"force_result": "success"}
        )
        self.assertEqual(cannot_retry_refund.status_code, 400)


if __name__ == "__main__":
    unittest.main()
