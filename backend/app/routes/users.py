from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import select

from app.extensions import db
from app.models import Booking, User


users_bp = Blueprint("users", __name__)


def _current_user():
    return db.session.get(User, int(get_jwt_identity()))


def _admin_required():
    user = _current_user()
    return user if user is not None and user.role == "admin" else None


@users_bp.get("/bookings")
@jwt_required()
def booking_history():
    user_id = int(get_jwt_identity())
    try:
        page = int(request.args.get("page", "1"))
        per_page = int(request.args.get("per_page", "20"))
    except ValueError:
        return jsonify(error="invalid_pagination", message="page and per_page must be integers."), 400
    if page < 1 or per_page < 1 or per_page > 100:
        return jsonify(error="invalid_pagination", message="page must be positive and per_page must be between 1 and 100."), 400

    query = select(Booking).where(Booking.user_id == user_id).order_by(Booking.created_at.desc())
    pagination = db.paginate(query, page=page, per_page=per_page, error_out=False)
    return jsonify(
        bookings=[booking.to_dict() for booking in pagination.items],
        pagination={
            "page": pagination.page,
            "per_page": pagination.per_page,
            "total": pagination.total,
            "pages": pagination.pages,
        },
    )


@users_bp.get("/admin/users")
@jwt_required()
def list_users():
    if _admin_required() is None:
        return jsonify(error="forbidden", message="Administrator access is required."), 403
    try:
        page = int(request.args.get("page", "1"))
        per_page = int(request.args.get("per_page", "20"))
    except ValueError:
        return jsonify(error="invalid_pagination", message="page and per_page must be integers."), 400
    if page < 1 or per_page < 1 or per_page > 100:
        return jsonify(error="invalid_pagination", message="page must be positive and per_page must be between 1 and 100."), 400
    pagination = db.paginate(
        select(User).order_by(User.created_at.desc()),
        page=page,
        per_page=per_page,
        error_out=False,
    )
    return jsonify(
        users=[user.to_dict() for user in pagination.items],
        pagination={
            "page": pagination.page,
            "per_page": pagination.per_page,
            "total": pagination.total,
            "pages": pagination.pages,
        },
    )


@users_bp.patch("/admin/users/<int:user_id>/role")
@jwt_required()
def update_user_role(user_id):
    if _admin_required() is None:
        return jsonify(error="forbidden", message="Administrator access is required."), 403
    data = request.get_json(silent=True)
    if (
        not isinstance(data, dict)
        or set(data) != {"role"}
        or not isinstance(data["role"], str)
        or data["role"] not in {"user", "admin"}
    ):
        return jsonify(error="invalid_role", message="role must be either 'user' or 'admin'."), 400
    user = db.session.get(User, user_id)
    if user is None:
        return jsonify(error="user_not_found", message="User account was not found."), 404
    user.role = data["role"]
    db.session.commit()
    return jsonify(user=user.to_dict())
