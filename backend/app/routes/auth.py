from datetime import datetime, timezone

import re

from flask import Blueprint, jsonify, request
from flask import current_app
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token as google_id_token
from flask_jwt_extended import (
    create_access_token,
    get_jwt,
    get_jwt_identity,
    jwt_required,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import RevokedToken, User


auth_bp = Blueprint("auth", __name__)
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _validated_name(value):
    return value.strip() if isinstance(value, str) else ""


@auth_bp.post("/register")
def register():
    data = _json_body()
    if data is None:
        return jsonify(error="invalid_request", message="A JSON object is required."), 400

    name = _validated_name(data.get("name"))
    email = data.get("email")
    password = data.get("password")
    if not name or len(name) > 100:
        return jsonify(error="invalid_name", message="Name must be between 1 and 100 characters."), 400
    if not isinstance(email, str) or len(email.strip()) > 254 or not EMAIL_PATTERN.fullmatch(email.strip()):
        return jsonify(error="invalid_email", message="Provide a valid email address."), 400
    if not isinstance(password, str) or len(password) < 12 or len(password) > 128:
        return jsonify(error="weak_password", message="Password must be between 12 and 128 characters."), 400

    normalized_email = email.strip().lower()
    user = User(
        name=name,
        email=normalized_email,
        password_hash=generate_password_hash(password),
    )
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(error="email_in_use", message="An account with that email already exists."), 409

    return jsonify(user=user.to_dict()), 201


@auth_bp.post("/login")
def login():
    data = _json_body()
    if data is None:
        return jsonify(error="invalid_request", message="A JSON object is required."), 400
    email = data.get("email")
    password = data.get("password")
    if not isinstance(email, str) or not isinstance(password, str) or len(password) > 128:
        return jsonify(error="invalid_credentials", message="Email or password is incorrect."), 401

    user = db.session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or user.password_hash is None or not check_password_hash(user.password_hash, password):
        return jsonify(error="invalid_credentials", message="Email or password is incorrect."), 401
    if user.status == "Blocked":
        return jsonify(error="account_blocked", message="This account has been blocked by an administrator."), 403
        return jsonify(error="invalid_credentials", message="Email or password is incorrect."), 401

    token = create_access_token(identity=str(user.id))
    return jsonify(access_token=token, token_type="Bearer", user=user.to_dict()), 200


@auth_bp.post("/google")
def google_login():
    client_id = current_app.config.get("GOOGLE_CLIENT_ID")
    if not client_id:
        return jsonify(error="google_sign_in_unavailable", message="Google sign-in is not configured."), 503

    data = _json_body()
    credential = data.get("credential") if data else None
    if not isinstance(credential, str) or not credential or len(credential) > 16384:
        return jsonify(error="invalid_google_credential", message="A valid Google credential is required."), 400

    try:
        claims = google_id_token.verify_oauth2_token(
            credential,
            GoogleRequest(),
            client_id,
        )
    except (GoogleAuthError, ValueError):
        return jsonify(error="invalid_google_credential", message="Google could not verify this sign-in. Please try again."), 401

    subject = claims.get("sub")
    email = claims.get("email")
    if (
        not isinstance(subject, str)
        or not subject
        or len(subject) > 255
        or not isinstance(email, str)
        or len(email.strip()) > 254
        or not EMAIL_PATTERN.fullmatch(email.strip())
        or claims.get("email_verified") is not True
    ):
        return jsonify(error="unverified_google_account", message="Use a Google account with a verified email address."), 401

    normalized_email = email.strip().lower()
    user = db.session.scalar(select(User).where(User.google_sub == subject))
    is_new_user = False
    if user is None:
        user = db.session.scalar(select(User).where(User.email == normalized_email))
        if user is not None and user.google_sub not in {None, subject}:
            return jsonify(error="google_account_conflict", message="This email is already linked to another Google account."), 409
        if user is None:
            is_new_user = True
            display_name = claims.get("name")
            if not isinstance(display_name, str) or not display_name.strip():
                display_name = normalized_email.split("@", 1)[0] or "Google user"
            user = User(
                name=display_name.strip()[:100],
                email=normalized_email,
                password_hash=None,
                google_sub=subject,
            )
            db.session.add(user)
        else:
            user.google_sub = subject

        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return jsonify(error="google_account_conflict", message="This Google account could not be linked. Please sign in with your existing account."), 409

    token = create_access_token(identity=str(user.id))
    return jsonify(
        access_token=token,
        token_type="Bearer",
        user=user.to_dict(),
        is_new_user=is_new_user,
    ), 200


@auth_bp.post("/logout")
@jwt_required()
def logout():
    token = get_jwt()
    db.session.add(
        RevokedToken(
            jti=token["jti"],
            user_id=int(get_jwt_identity()),
            expires_at=datetime.fromtimestamp(token["exp"], tz=timezone.utc),
        )
    )
    db.session.commit()
    return jsonify(message="Successfully logged out."), 200


@auth_bp.get("/me")
@jwt_required()
def get_profile():
    user = db.session.get(User, int(get_jwt_identity()))
    if user is None:
        return jsonify(error="user_not_found", message="User account no longer exists."), 404
    return jsonify(user=user.to_dict())


@auth_bp.patch("/me")
@jwt_required()
def update_profile():
    data = _json_body()
    if data is None:
        return jsonify(error="invalid_request", message="A JSON object is required."), 400
    allowed_fields = {"name", "email"}
    if not data or set(data) - allowed_fields:
        return jsonify(error="invalid_fields", message="Only name and email can be updated."), 400

    user = db.session.get(User, int(get_jwt_identity()))
    if user is None:
        return jsonify(error="user_not_found", message="User account no longer exists."), 404
    if "name" in data:
        name = _validated_name(data["name"])
        if not name or len(name) > 100:
            return jsonify(error="invalid_name", message="Name must be between 1 and 100 characters."), 400
        user.name = name
    if "email" in data:
        email = data["email"]
        if not isinstance(email, str) or len(email.strip()) > 254 or not EMAIL_PATTERN.fullmatch(email.strip()):
            return jsonify(error="invalid_email", message="Provide a valid email address."), 400
        user.email = email.strip().lower()

    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(error="email_in_use", message="An account with that email already exists."), 409
    return jsonify(user=user.to_dict())


@auth_bp.post("/change-password")
@jwt_required()
def change_password():
    data = _json_body()
    if data is None:
        return jsonify(error="invalid_request", message="A JSON object is required."), 400
    current_password = data.get("current_password")
    new_password = data.get("new_password")
    if (
        not isinstance(current_password, str)
        or not isinstance(new_password, str)
        or len(current_password) > 128
    ):
        return jsonify(error="invalid_request", message="Current and new passwords are required."), 400
    if len(new_password) < 12 or len(new_password) > 128:
        return jsonify(error="weak_password", message="Password must be between 12 and 128 characters."), 400

    user = db.session.get(User, int(get_jwt_identity()))
    if user is None:
        return jsonify(error="user_not_found", message="User account no longer exists."), 404
    if user.password_hash is None:
        return jsonify(
            error="password_not_set",
            message="This account does not have a password yet. Use the set-password endpoint.",
        ), 409
    if not check_password_hash(user.password_hash, current_password):
        return jsonify(error="invalid_password", message="Current password is incorrect."), 400
    user.password_hash = generate_password_hash(new_password)
    db.session.commit()
    return jsonify(message="Password updated successfully.")


@auth_bp.post("/set-password")
@jwt_required()
def set_password():
    data = _json_body()
    if data is None:
        return jsonify(error="invalid_request", message="A JSON object is required."), 400
    password = data.get("new_password")
    if not isinstance(password, str) or len(password) < 12 or len(password) > 128:
        return jsonify(error="weak_password", message="Password must be between 12 and 128 characters."), 400

    user = db.session.get(User, int(get_jwt_identity()))
    if user is None:
        return jsonify(error="user_not_found", message="User account no longer exists."), 404
    if user.google_sub is None or user.password_hash is not None:
        return jsonify(error="password_already_set", message="This account already has a password. Use the change-password endpoint."), 409
    user.password_hash = generate_password_hash(password)
    db.session.commit()
    return jsonify(message="Password set successfully.")
