import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from pymysql.err import OperationalError as MySQLDriverOperationalError
from sqlalchemy.exc import OperationalError as SQLAlchemyOperationalError
from werkzeug.security import generate_password_hash

from app import create_app
from app.extensions import db
from app.models import Booking, RevokedToken, User


class UserManagementTestCase(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key-with-at-least-32-characters",
                "JWT_SECRET_KEY": "test-jwt-secret-key-with-at-least-32-characters",
                "GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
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

    def test_website_pages_and_assets_are_served_with_security_headers(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Create an account", response.data)
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])

        for path, expected in (
            ("/privacy", b"Privacy &amp; storage"),
            ("/terms", b"Draft, not launch-ready legal terms."),
            ("/static/css/site.css", b"--blue: #2856d8"),
            ("/static/js/app.js", b"registration_completed"),
        ):
            with self.subTest(path=path):
                asset = self.client.get(path)
                try:
                    self.assertEqual(asset.status_code, 200)
                    self.assertIn(expected, asset.data)
                    if path == "/static/css/site.css":
                        self.assertIn(b"--blue: #a9c5ff", asset.data)
                        self.assertIn(b"prefers-reduced-motion", asset.data)
                finally:
                    asset.close()

    def test_database_unavailable_is_reported_as_actionable_json(self):
        error = SQLAlchemyOperationalError(
            None,
            None,
            MySQLDriverOperationalError(2003, "connection refused"),
        )
        with self.app.app_context(), patch.object(db.engine, "connect", side_effect=error):
            health = self.client.get("/api/health")
            self.assertEqual(health.status_code, 503)
            self.assertEqual(health.json["error"], "database_unavailable")
            self.assertIn("Start the MySQL80 service", health.json["message"])

            registration = self.register(email="db-check@example.com")
            self.assertEqual(registration.status_code, 503)
            self.assertEqual(registration.json["error"], "database_unavailable")

    def register(self, email="alex@example.com", password="correct-horse-battery"):
        return self.client.post(
            "/api/auth/register",
            json={"name": "Alex User", "email": email, "password": password},
        )

    def login(self, email="alex@example.com", password="correct-horse-battery"):
        response = self.client.post(
            "/api/auth/login", json={"email": email, "password": password}
        )
        return response.json["access_token"]

    def test_registration_hashes_password_and_rejects_duplicate_email(self):
        response = self.register()
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("password_hash", response.json["user"])
        self.assertEqual(self.register(email="ALEX@example.com").status_code, 409)

        with self.app.app_context():
            user = db.session.get(User, response.json["user"]["id"])
            self.assertNotEqual(user.password_hash, "correct-horse-battery")

    def test_create_admin_cli_creates_admin_role(self):
        result = self.app.test_cli_runner().invoke(
            args=["create-admin", "admin@example.com", "ParkEase Admin"],
            input="a-secure-admin-password\na-secure-admin-password\n",
        )
        self.assertEqual(result.exit_code, 0, result.output)
        with self.app.app_context():
            admin = db.session.scalar(
                db.select(User).where(User.email == "admin@example.com")
            )
            self.assertEqual(admin.role, "admin")

    @patch("app.routes.auth.google_id_token.verify_oauth2_token")
    def test_google_sign_in_creates_account_and_allows_setting_password(self, verify_token):
        verify_token.return_value = {
            "sub": "google-user-123",
            "email": "google@example.com",
            "email_verified": True,
            "name": "Google User",
        }
        response = self.client.post(
            "/api/auth/google", json={"credential": "verified-id-token"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["is_new_user"])
        self.assertFalse(response.json["user"]["has_password"])
        verify_token.assert_called_once()

        headers = {"Authorization": f"Bearer {response.json['access_token']}"}
        set_password = self.client.post(
            "/api/auth/set-password",
            headers=headers,
            json={"new_password": "a-secure-local-password"},
        )
        self.assertEqual(set_password.status_code, 200)
        login = self.client.post(
            "/api/auth/login",
            json={
                "email": "google@example.com",
                "password": "a-secure-local-password",
            },
        )
        self.assertEqual(login.status_code, 200)
        self.assertTrue(login.json["user"]["has_password"])

    @patch("app.routes.auth.google_id_token.verify_oauth2_token")
    def test_google_sign_in_links_only_a_verified_matching_email(self, verify_token):
        self.register()
        verify_token.return_value = {
            "sub": "google-user-456",
            "email": "alex@example.com",
            "email_verified": True,
            "name": "Alex User",
        }
        response = self.client.post(
            "/api/auth/google", json={"credential": "verified-id-token"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json["is_new_user"])
        self.assertTrue(response.json["user"]["has_password"])

        verify_token.return_value["email_verified"] = False
        denied = self.client.post(
            "/api/auth/google", json={"credential": "unverified-id-token"}
        )
        self.assertEqual(denied.status_code, 401)

    def test_google_sign_in_reports_missing_client_configuration(self):
        self.app.config["GOOGLE_CLIENT_ID"] = ""
        response = self.client.post(
            "/api/auth/google", json={"credential": "verified-id-token"}
        )
        self.assertEqual(response.status_code, 503)

    def test_registration_requires_strong_password(self):
        response = self.register(password="short")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error"], "weak_password")
        self.assertEqual(self.register(password="x" * 129).status_code, 400)

    def test_login_profile_update_and_password_change(self):
        self.register()
        token = self.login()
        headers = {"Authorization": f"Bearer {token}"}

        self.assertEqual(self.client.get("/api/auth/me", headers=headers).status_code, 200)
        updated = self.client.patch(
            "/api/auth/me", headers=headers, json={"name": "Alex Updated"}
        )
        self.assertEqual(updated.json["user"]["name"], "Alex Updated")
        self.assertEqual(
            self.client.post(
                "/api/auth/change-password",
                headers=headers,
                json={
                    "current_password": "correct-horse-battery",
                    "new_password": "a-different-strong-password",
                },
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={
                    "email": "alex@example.com",
                    "password": "a-different-strong-password",
                },
            ).status_code,
            200,
        )

    def test_logout_revokes_access_token(self):
        self.register()
        token = self.login()
        headers = {"Authorization": f"Bearer {token}"}
        self.assertEqual(self.client.post("/api/auth/logout", headers=headers).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers).status_code, 401)

    def test_booking_history_is_scoped_to_authenticated_user(self):
        self.register()
        token = self.login()
        with self.app.app_context():
            user = db.session.scalar(db.select(User).where(User.email == "alex@example.com"))
            db.session.add(
                Booking(
                    user_id=user.id,
                    parking_location="Central Garage",
                    starts_at=datetime.now(timezone.utc),
                    ends_at=datetime.now(timezone.utc) + timedelta(hours=1),
                    status="confirmed",
                )
            )
            db.session.commit()

        response = self.client.get(
            "/api/bookings", headers={"Authorization": f"Bearer {token}"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json["bookings"]), 1)
        self.assertEqual(response.json["bookings"][0]["parking_location"], "Central Garage")
        self.assertNotIn("user_id", response.json["bookings"][0])

    def test_admin_role_changes_are_authorized(self):
        self.register()
        user_token = self.login()
        forbidden = self.client.get(
            "/api/admin/users", headers={"Authorization": f"Bearer {user_token}"}
        )
        self.assertEqual(forbidden.status_code, 403)
        with self.app.app_context():
            admin = User(
                name="Admin",
                email="admin@example.com",
                password_hash=generate_password_hash("admin-password-long"),
                role="admin",
            )
            db.session.add(admin)
            db.session.commit()
        admin_token = self.login("admin@example.com", "admin-password-long")
        invalid_role = self.client.patch(
            "/api/admin/users/1/role",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"role": []},
        )
        self.assertEqual(invalid_role.status_code, 400)
        user_id = self.client.post(
            "/api/auth/login",
            json={"email": "alex@example.com", "password": "correct-horse-battery"},
        ).json["user"]["id"]
        response = self.client.patch(
            f"/api/admin/users/{user_id}/role",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"role": "admin"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["user"]["role"], "admin")

    @patch("app.routes.auth.google_id_token.verify_oauth2_token")
    def test_change_password_rejects_google_only_account_without_crashing(self, verify_token):
        verify_token.return_value = {
            "sub": "google-user-999",
            "email": "google-only@example.com",
            "email_verified": True,
            "name": "Google Only",
        }
        login = self.client.post(
            "/api/auth/google", json={"credential": "verified-id-token"}
        )
        headers = {"Authorization": f"Bearer {login.json['access_token']}"}
        response = self.client.post(
            "/api/auth/change-password",
            headers=headers,
            json={
                "current_password": "not-set-yet-password",
                "new_password": "new-strong-password-123",
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json["error"], "password_not_set")

    def test_cleanup_token_revocations_cli_removes_only_expired_tokens(self):
        self.register()
        with self.app.app_context():
            user = db.session.scalar(db.select(User).where(User.email == "alex@example.com"))
            now = datetime.now(timezone.utc)
            db.session.add_all(
                [
                    RevokedToken(
                        jti="expired-jti",
                        user_id=user.id,
                        expires_at=now - timedelta(minutes=5),
                    ),
                    RevokedToken(
                        jti="active-jti",
                        user_id=user.id,
                        expires_at=now + timedelta(minutes=10),
                    ),
                ]
            )
            db.session.commit()

        result = self.app.test_cli_runner().invoke(args=["cleanup-token-revocations"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Removed 1 expired token revocation record(s).", result.output)
        with self.app.app_context():
            remaining = db.session.scalars(db.select(RevokedToken.jti)).all()
            self.assertEqual(remaining, ["active-jti"])

    def test_create_admin_cli_validates_inputs(self):
        runner = self.app.test_cli_runner()
        bad_email = runner.invoke(
            args=["create-admin", "not-an-email", "ParkEase Admin"],
            input="a-secure-admin-password\na-secure-admin-password\n",
        )
        self.assertNotEqual(bad_email.exit_code, 0)
        blank_name = runner.invoke(
            args=["create-admin", "admin2@example.com", "   "],
            input="a-secure-admin-password\na-secure-admin-password\n",
        )
        self.assertNotEqual(blank_name.exit_code, 0)


if __name__ == "__main__":
    unittest.main()
