from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import secrets

import click
from flask import Flask, jsonify, render_template
from flask_jwt_extended import get_jwt
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError
from werkzeug.security import generate_password_hash

from app.config import Config, build_database_uri, is_vercel_runtime
from app.extensions import db, jwt, migrate
from app.models import (
    Booking,
    ParkingLocation,
    ParkingRate,
    ParkingSlot,
    Payment,
    RevokedToken,
    User,
    WorkspaceSetting,
)
from app.routes.admin import admin_bp
from app.routes.auth import EMAIL_PATTERN, auth_bp
from app.routes.bookings import booking_bp
from app.routes.parking import parking_bp
from app.routes.payment import payment_bp
from app.routes.users import users_bp
from app.services.admin_service import seed_admin_demo
from app.services.payment_service import seed_default_rates


APP_DIR = Path(__file__).resolve().parent


def create_app(test_config=None):
    app = Flask(
        __name__,
        template_folder=str(APP_DIR / "templates"),
        static_folder=str(APP_DIR / "static"),
    )
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    elif is_vercel_runtime():
        app.config["SQLALCHEMY_DATABASE_URI"] = build_database_uri()
        app.config["SECRET_KEY"] = os.getenv("SECRET_KEY") or app.config.get("SECRET_KEY")
        app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY") or app.config.get("JWT_SECRET_KEY")

    secret_key = app.config.get("SECRET_KEY")
    jwt_secret_key = app.config.get("JWT_SECRET_KEY")
    invalid_keys = (
        not isinstance(secret_key, str)
        or len(secret_key) < 32
        or not isinstance(jwt_secret_key, str)
        or len(jwt_secret_key) < 32
        or secret_key == jwt_secret_key
    )
    if invalid_keys:
        if is_vercel_runtime() and not test_config:
            seed = os.getenv("VERCEL_DEPLOYMENT_ID") or secrets.token_hex(32)
            app.config["SECRET_KEY"] = hashlib.sha256(f"{seed}:session".encode()).hexdigest()
            app.config["JWT_SECRET_KEY"] = hashlib.sha256(f"{seed}:jwt".encode()).hexdigest()
            app.logger.warning(
                "SECRET_KEY/JWT_SECRET_KEY not configured on Vercel; using deployment-derived fallback keys."
            )
        else:
            raise RuntimeError(
                "Set distinct SECRET_KEY and JWT_SECRET_KEY values of at least 32 characters."
            )

    db.init_app(app)
    jwt.init_app(app)
    migrate.init_app(app, db)

    @app.errorhandler(OperationalError)
    def handle_database_error(error):
        db.session.rollback()
        original_error = getattr(error, "orig", None)
        error_args = getattr(original_error, "args", ())
        error_code = error_args[0] if error_args and isinstance(error_args[0], int) else None
        if error_code in {2002, 2003, 2005, 2013}:
            message = (
                "MySQL is unavailable. Start the MySQL80 service and verify DB_HOST and DB_PORT."
            )
        elif error_code in {1045, 1049}:
            message = (
                "MySQL rejected the configured credentials or database. Check DB_USER, DB_PASSWORD, and DB_NAME."
            )
        elif error_code in {1054, 1146}:
            message = (
                "The database schema is missing or out of date. Run the Flask database upgrade migration."
            )
        else:
            message = (
                "A database operation failed. Check MySQL availability, credentials, and migrations."
            )
        app.logger.error("Database operation failed (driver code %s).", error_code or "unknown")
        return jsonify(error="database_unavailable", message=message), 503

    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(users_bp, url_prefix="/api")
    app.register_blueprint(payment_bp, url_prefix="/api/payment")
    app.register_blueprint(admin_bp, url_prefix="/api/admin")
    app.register_blueprint(parking_bp, url_prefix="/api/parking")
    app.register_blueprint(booking_bp, url_prefix="/api/bookings")

    @jwt.token_in_blocklist_loader
    def is_token_revoked(_jwt_header, jwt_payload):
        return db.session.scalar(
            select(RevokedToken.id).where(RevokedToken.jti == jwt_payload["jti"])
        ) is not None

    @jwt.unauthorized_loader
    def missing_token(reason):
        return jsonify(error="authorization_required", message=reason), 401

    @jwt.invalid_token_loader
    def invalid_token(reason):
        return jsonify(error="invalid_token", message=reason), 401

    @jwt.expired_token_loader
    def expired_token(_jwt_header, _jwt_payload):
        return jsonify(error="token_expired", message="The access token has expired."), 401

    @app.cli.command("create-admin")
    @click.argument("email")
    @click.argument("name")
    @click.password_option()
    def create_admin(email, name, password):
        """Create the initial administrator account."""
        normalized_email = email.strip().lower()
        if not normalized_email or len(normalized_email) > 254 or not EMAIL_PATTERN.fullmatch(normalized_email):
            raise click.ClickException("Provide a valid email address.")
        normalized_name = name.strip()
        if not normalized_name or len(normalized_name) > 100:
            raise click.ClickException("Name must be between 1 and 100 characters.")
        if not password or len(password) < 12 or len(password) > 128:
            raise click.ClickException("Password must be between 12 and 128 characters.")
        if db.session.scalar(select(User.id).where(User.email == normalized_email)):
            raise click.ClickException("A user with that email already exists.")
        admin = User(
            name=normalized_name,
            email=normalized_email,
            password_hash=generate_password_hash(password),
            role="admin",
        )
        db.session.add(admin)
        db.session.commit()
        click.echo(f"Administrator created: {admin.email}")

    @app.cli.command("cleanup-token-revocations")
    def cleanup_token_revocations():
        """Delete expired JWT revocation records."""
        now = datetime.now(timezone.utc)
        result = db.session.execute(
            delete(RevokedToken).where(RevokedToken.expires_at <= now)
        )
        db.session.commit()
        click.echo(f"Removed {result.rowcount} expired token revocation record(s).")

    @app.cli.command("seed-rates")
    def seed_rates():
        """Populate default parking rate cards."""
        added = seed_default_rates()
        click.echo(f"Added {added} parking rate(s).")

    @app.cli.command("seed-admin-demo")
    def seed_admin_demo_command():
        """Seed sample parking facilities, slots, bookings, payments, and settings."""
        counts = seed_admin_demo()
        click.echo(
            "Seeded "
            f"{counts['locations']} location(s), {counts['slots']} slot(s), "
            f"{counts['users']} customer(s), {counts['bookings']} booking(s), "
            f"{counts['payments']} payment(s)."
        )

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'self'; object-src 'none'; "
            "script-src 'self' https://accounts.google.com/gsi/client; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self' https://accounts.google.com/gsi/; "
            "frame-src https://accounts.google.com/gsi/ https://accounts.google.com/; "
            "form-action 'self'; frame-ancestors 'none'",
        )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Cross-Origin-Opener-Policy", "same-origin-allow-popups"
        )
        return response

    @app.route("/")
    def home():
        return render_template(
            "index.html",
            google_client_id=app.config.get("GOOGLE_CLIENT_ID") or "",
        )

    @app.get("/privacy")
    def privacy():
        return render_template(
            "privacy.html",
            google_client_id=app.config.get("GOOGLE_CLIENT_ID") or "",
        )

    @app.get("/terms")
    def terms():
        return render_template(
            "terms.html",
            google_client_id=app.config.get("GOOGLE_CLIENT_ID") or "",
        )

    @app.get("/payments")
    def payments():
        return render_template(
            "payment_dashboard.html",
            google_client_id=app.config.get("GOOGLE_CLIENT_ID") or "",
        )

    @app.get("/parking")
    def parking_search():
        return render_template(
            "parking_search.html",
            google_client_id=app.config.get("GOOGLE_CLIENT_ID") or "",
        )

    @app.get("/book")
    def book_parking():
        return render_template(
            "booking_desk.html",
            google_client_id=app.config.get("GOOGLE_CLIENT_ID") or "",
        )

    @app.get("/admin")
    def admin_console():
        return render_template(
            "admin_dashboard.html",
            google_client_id=app.config.get("GOOGLE_CLIENT_ID") or "",
        )

    @app.get("/api/health")
    def health():
        db.session.execute(select(User.id).limit(1))
        return {"status": "ok", "database": "ok"}

    if not test_config and is_vercel_runtime():
        db_uri = str(app.config.get("SQLALCHEMY_DATABASE_URI") or "")
        if db_uri.startswith("sqlite:///"):
            db_file = Path(db_uri.removeprefix("sqlite:///"))
            def _ensure_vercel_sqlite():
                if db_file.exists() and getattr(app, '_vercel_db_ready', False):
                    return
                db.create_all()
                seed_default_rates()
                seed_admin_demo()
                app._vercel_db_ready = True

            with app.app_context():
                _ensure_vercel_sqlite()

            @app.before_request
            def ensure_vercel_db_on_request():
                _ensure_vercel_sqlite()

    return app
