from functools import wraps
import secrets

from flask import Blueprint, jsonify, request, session
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request
from flask_jwt_extended.exceptions import JWTExtendedException
from jwt.exceptions import PyJWTError
from sqlalchemy import case, func, select
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models.booking import Booking
from app.models.parking_location import ParkingLocation
from app.models.parking_slot import ParkingSlot
from app.models.payment import Payment
from app.models.user import User
from app.models.workspace_setting import WorkspaceSetting
from app.routes.auth import EMAIL_PATTERN
from app.services.admin_service import DEFAULT_SETTINGS, ensure_default_settings

admin_bp = Blueprint("admin_bp", __name__)

ALLOWED_LOCATION_STATUSES = {"Active", "Inactive"}
ALLOWED_SLOT_STATUSES = {"Available", "Occupied", "Reserved", "Maintenance"}
ALLOWED_BOOKING_STATUSES = {"Confirmed", "Active", "Completed", "Cancelled"}
ALLOWED_USER_STATUSES = {"Active", "Blocked"}
ALLOWED_SETTING_KEYS = set(DEFAULT_SETTINGS)


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _current_admin():
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        try:
            verify_jwt_in_request(optional=True)
            identity = get_jwt_identity()
            if identity is not None:
                user = db.session.get(User, int(identity))
                if user is not None and user.role == "admin" and user.status == "Active":
                    return user
        except (JWTExtendedException, PyJWTError, ValueError):
            return None

    admin_id = session.get("admin_id")
    if admin_id is not None:
        user = db.session.get(User, int(admin_id))
        if user is not None and user.role == "admin" and user.status == "Active":
            return user
    return None


def admin_login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if _current_admin() is None:
            return jsonify({"error": "Authentication required"}), 401
        return fn(*args, **kwargs)

    return wrapper


def _payment_status_label(status: str) -> str:
    return {
        "success": "Paid",
        "failed": "Failed",
        "pending": "Pending",
        "refunded": "Refunded",
    }.get(status, status.capitalize())


def _payment_method_label(method: str) -> str:
    return {
        "simulated_upi": "UPI",
        "simulated_card": "Card",
        "simulated_cash": "Cash",
    }.get(method, method)


@admin_bp.post("/login")
def admin_login():
    data = _json_body() or {}
    identifier = (data.get("email") or data.get("username") or "").strip().lower()
    password = data.get("password") or ""
    if not isinstance(identifier, str) or not isinstance(password, str) or not identifier:
        return jsonify({"error": "Email and password are required."}), 400

    user = db.session.scalar(
        select(User).where(User.email == identifier, User.role == "admin")
    )
    if (
        user is None
        or user.password_hash is None
        or user.status != "Active"
        or not check_password_hash(user.password_hash, password)
    ):
        return jsonify({"error": "Invalid administrator credentials."}), 401

    session["admin_id"] = user.id
    session["admin_name"] = user.name
    return jsonify({"ok": True, "name": user.name, "email": user.email}), 200


@admin_bp.post("/logout")
def admin_logout():
    session.pop("admin_id", None)
    session.pop("admin_name", None)
    return jsonify({"ok": True}), 200


@admin_bp.get("/me")
def admin_me():
    admin = _current_admin()
    if admin is None:
        return jsonify({"authenticated": False, "name": None}), 200
    return jsonify({"authenticated": True, "name": admin.name, "email": admin.email}), 200


@admin_bp.get("/dashboard")
@admin_login_required
def dashboard():
    total_slots = db.session.scalar(select(func.count(ParkingSlot.id))) or 0
    occupied = (
        db.session.scalar(
            select(func.count(ParkingSlot.id)).where(
                ParkingSlot.status.in_(["Occupied", "Reserved"])
            )
        )
        or 0
    )
    active_locations = (
        db.session.scalar(
            select(func.count(ParkingLocation.id)).where(
                ParkingLocation.status == "Active"
            )
        )
        or 0
    )
    active_users = (
        db.session.scalar(
            select(func.count(User.id)).where(User.status == "Active")
        )
        or 0
    )
    bookings_count = db.session.scalar(select(func.count(Booking.id))) or 0
    active_bookings = (
        db.session.scalar(
            select(func.count(Booking.id)).where(
                Booking.status.in_(["Confirmed", "Active", "confirmed", "active"])
            )
        )
        or 0
    )
    revenue = (
        db.session.scalar(
            select(func.coalesce(func.sum(Payment.amount), 0.0)).where(
                Payment.payment_status == "success"
            )
        )
        or 0.0
    )

    recent_rows = db.session.execute(
        select(
            Booking.id,
            Booking.booking_code,
            User.name.label("user_name"),
            Booking.parking_location.label("location_name"),
            ParkingSlot.slot_code,
            Booking.starts_at,
            Booking.total_amount,
            Booking.status,
        )
        .join(User, User.id == Booking.user_id)
        .outerjoin(ParkingSlot, ParkingSlot.id == Booking.slot_id)
        .order_by(Booking.id.desc())
        .limit(6)
    ).all()

    loc_rows = db.session.execute(
        select(
            ParkingLocation.id,
            ParkingLocation.name,
            ParkingLocation.total_slots,
            func.count(
                case((ParkingSlot.status.in_(["Occupied", "Reserved"]), 1))
            ).label("occupied"),
        )
        .outerjoin(ParkingSlot, ParkingSlot.location_id == ParkingLocation.id)
        .group_by(ParkingLocation.id)
        .order_by(ParkingLocation.id.asc())
    ).all()

    return jsonify(
        {
            "locations": active_locations,
            "slots": total_slots,
            "occupied": occupied,
            "available": max(0, total_slots - occupied),
            "users": active_users,
            "bookings": bookings_count,
            "active_bookings": active_bookings,
            "revenue": round(float(revenue), 2),
            "occupancy": round((occupied / total_slots * 100) if total_slots else 0.0, 1),
            "recent": [
                {
                    "id": row.id,
                    "booking_code": row.booking_code or f"BK-{row.id:04d}",
                    "user_name": row.user_name,
                    "location_name": row.location_name,
                    "slot_code": row.slot_code or "Unassigned",
                    "start_time": row.starts_at.isoformat() if row.starts_at else None,
                    "amount": float(row.total_amount) if row.total_amount is not None else 0.0,
                    "status": row.status,
                }
                for row in recent_rows
            ],
            "locations_summary": [
                {
                    "id": row.id,
                    "name": row.name,
                    "total_slots": row.total_slots,
                    "occupied": row.occupied,
                }
                for row in loc_rows
            ],
        }
    ), 200


@admin_bp.route("/locations", methods=["GET", "POST"])
@admin_login_required
def locations():
    if request.method == "GET":
        rows = db.session.execute(
            select(
                ParkingLocation,
                func.count(ParkingSlot.id).label("slot_count"),
                func.count(case((ParkingSlot.status == "Available", 1))).label(
                    "available_slots"
                ),
            )
            .outerjoin(ParkingSlot, ParkingSlot.location_id == ParkingLocation.id)
            .group_by(ParkingLocation.id)
            .order_by(ParkingLocation.id.desc())
        ).all()
        return jsonify(
            [
                {
                    "id": loc.id,
                    "name": loc.name,
                    "address": loc.address,
                    "city": loc.city,
                    "total_slots": loc.total_slots,
                    "hourly_rate": loc.hourly_rate,
                    "status": loc.status,
                    "created_at": loc.created_at.isoformat(),
                    "slot_count": slot_count,
                    "available_slots": available_slots,
                }
                for loc, slot_count, available_slots in rows
            ]
        ), 200

    data = _json_body() or {}
    required = ["name", "address", "city", "total_slots", "hourly_rate"]
    if any(data.get(field) in (None, "") for field in required):
        return jsonify({"error": "Please complete all required fields"}), 400

    try:
        name = str(data["name"]).strip()
        address = str(data["address"]).strip()
        city = str(data["city"]).strip()
        total_slots = int(data["total_slots"])
        hourly_rate = float(data["hourly_rate"])
        status = str(data.get("status", "Active")).strip()
        if not name or not address or not city:
            raise ValueError("Name, address, and city cannot be empty.")
        if total_slots < 1 or total_slots > 1000:
            raise ValueError("total_slots must be between 1 and 1000.")
        if hourly_rate < 0:
            raise ValueError("hourly_rate cannot be negative.")
        if status not in ALLOWED_LOCATION_STATUSES:
            raise ValueError("Invalid location status.")
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400

    location = ParkingLocation(
        name=name[:120],
        address=address[:255],
        city=city[:80],
        total_slots=total_slots,
        hourly_rate=hourly_rate,
        status=status,
    )
    db.session.add(location)
    db.session.flush()

    prefix = "".join(part[0] for part in name.split()[:2]).upper() or "P"
    for index in range(1, total_slots + 1):
        db.session.add(
            ParkingSlot(
                location_id=location.id,
                slot_code=f"{prefix}-{index:03d}",
                vehicle_type="Car",
                status="Available",
            )
        )
    db.session.commit()
    return jsonify({"ok": True, "id": location.id}), 201


@admin_bp.route("/locations/<int:item_id>", methods=["PUT", "DELETE"])
@admin_login_required
def location_detail(item_id):
    location = db.session.get(ParkingLocation, item_id)
    if location is None:
        return jsonify({"error": "Location not found"}), 404

    if request.method == "DELETE":
        has_bookings = db.session.scalar(
            select(Booking.id)
            .join(ParkingSlot, ParkingSlot.id == Booking.slot_id)
            .where(ParkingSlot.location_id == item_id)
            .limit(1)
        )
        if has_bookings is not None:
            return (
                jsonify(
                    {
                        "error": "This location has bookings and cannot be deleted. Deactivate it instead."
                    }
                ),
                400,
            )
        db.session.delete(location)
        db.session.commit()
        return jsonify({"ok": True}), 200

    data = _json_body() or {}
    try:
        name = str(data.get("name", location.name)).strip()
        address = str(data.get("address", location.address)).strip()
        city = str(data.get("city", location.city)).strip()
        hourly_rate = float(data.get("hourly_rate", location.hourly_rate))
        status = str(data.get("status", location.status)).strip()
        if not name or not address or not city:
            raise ValueError("Name, address, and city cannot be empty.")
        if hourly_rate < 0:
            raise ValueError("hourly_rate cannot be negative.")
        if status not in ALLOWED_LOCATION_STATUSES:
            raise ValueError("Invalid location status.")
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400

    location.name = name[:120]
    location.address = address[:255]
    location.city = city[:80]
    location.hourly_rate = hourly_rate
    location.status = status
    db.session.commit()
    return jsonify({"ok": True}), 200


@admin_bp.get("/slots")
@admin_login_required
def slots():
    rows = db.session.execute(
        select(ParkingSlot, ParkingLocation.name.label("location_name"))
        .join(ParkingLocation, ParkingLocation.id == ParkingSlot.location_id)
        .order_by(ParkingLocation.name.asc(), ParkingSlot.slot_code.asc())
    ).all()
    return jsonify(
        [
            {
                "id": slot.id,
                "location_id": slot.location_id,
                "location_name": location_name,
                "slot_code": slot.slot_code,
                "vehicle_type": slot.vehicle_type,
                "status": slot.status,
            }
            for slot, location_name in rows
        ]
    ), 200


@admin_bp.patch("/slots/<int:item_id>")
@admin_login_required
def slot_update(item_id):
    slot = db.session.get(ParkingSlot, item_id)
    if slot is None:
        return jsonify({"error": "Slot not found"}), 404

    data = _json_body() or {}
    status = data.get("status")
    if status not in ALLOWED_SLOT_STATUSES:
        return jsonify({"error": "Invalid slot status"}), 400

    slot.status = status
    db.session.commit()
    return jsonify({"ok": True}), 200


@admin_bp.route("/customers", methods=["GET", "POST"])
@admin_login_required
def customers():
    if request.method == "GET":
        rows = db.session.scalars(select(User).order_by(User.id.desc())).all()
        return jsonify(
            [
                {
                    "id": user.id,
                    "name": user.name,
                    "email": user.email,
                    "phone": user.phone,
                    "role": user.role,
                    "joined_at": user.created_at.isoformat(),
                    "status": user.status,
                }
                for user in rows
            ]
        ), 200

    data = _json_body() or {}
    name = str(data.get("name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    phone = str(data.get("phone") or "").strip()[:30] or None
    status = str(data.get("status") or "Active").strip()

    if not name or len(name) > 100:
        return jsonify({"error": "Name must be between 1 and 100 characters."}), 400
    if not email or len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        return jsonify({"error": "Provide a valid email address."}), 400
    if status not in ALLOWED_USER_STATUSES:
        return jsonify({"error": "Invalid user status."}), 400
    if db.session.scalar(select(User.id).where(User.email == email)) is not None:
        return jsonify({"error": "An account with that email already exists."}), 409

    user = User(
        name=name,
        email=email,
        phone=phone,
        password_hash=generate_password_hash(secrets.token_urlsafe(24)),
        role="user",
        status=status,
    )
    db.session.add(user)
    db.session.commit()
    return jsonify({"ok": True, "id": user.id}), 201


@admin_bp.patch("/customers/<int:item_id>")
@admin_login_required
def customer_update(item_id):
    user = db.session.get(User, item_id)
    if user is None:
        return jsonify({"error": "User not found"}), 404

    data = _json_body() or {}
    status = data.get("status")
    if status not in ALLOWED_USER_STATUSES:
        return jsonify({"error": "Invalid user status"}), 400
    if user.role == "admin" and status == "Blocked":
        return jsonify({"error": "Administrator accounts cannot be blocked here."}), 400

    user.status = status
    db.session.commit()
    return jsonify({"ok": True}), 200


@admin_bp.get("/bookings")
@admin_login_required
def bookings():
    rows = db.session.execute(
        select(
            Booking,
            User.name.label("user_name"),
            User.email.label("user_email"),
            ParkingSlot.slot_code,
        )
        .join(User, User.id == Booking.user_id)
        .outerjoin(ParkingSlot, ParkingSlot.id == Booking.slot_id)
        .order_by(Booking.id.desc())
    ).all()
    return jsonify(
        [
            {
                "id": booking.id,
                "booking_code": booking.booking_code or f"BK-{booking.id:04d}",
                "user_name": user_name,
                "email": user_email,
                "location_name": booking.parking_location,
                "slot_code": slot_code or "Unassigned",
                "start_time": booking.starts_at.isoformat() if booking.starts_at else None,
                "end_time": booking.ends_at.isoformat() if booking.ends_at else None,
                "amount": (
                    float(booking.total_amount)
                    if booking.total_amount is not None
                    else 0.0
                ),
                "status": booking.status,
            }
            for booking, user_name, user_email, slot_code in rows
        ]
    ), 200


@admin_bp.patch("/bookings/<int:item_id>")
@admin_login_required
def booking_update(item_id):
    booking = db.session.get(Booking, item_id)
    if booking is None:
        return jsonify({"error": "Booking not found"}), 404

    data = _json_body() or {}
    status = data.get("status")
    if status not in ALLOWED_BOOKING_STATUSES:
        return jsonify({"error": "Invalid booking status"}), 400

    booking.status = status
    if booking.slot_id is not None:
        slot = db.session.get(ParkingSlot, booking.slot_id)
        if slot is not None:
            if status in {"Cancelled", "Completed"}:
                slot.status = "Available"
            elif status in {"Confirmed", "Active"}:
                slot.status = "Reserved"
    db.session.commit()
    return jsonify({"ok": True}), 200


@admin_bp.get("/payments")
@admin_login_required
def payments():
    rows = db.session.execute(
        select(
            Payment,
            Booking.booking_code,
            User.name.label("user_name"),
        )
        .outerjoin(Booking, Booking.id == Payment.booking_id)
        .outerjoin(User, User.id == Payment.user_id)
        .order_by(Payment.id.desc())
    ).all()
    return jsonify(
        [
            {
                "id": payment.id,
                "transaction_code": payment.transaction_id,
                "booking_code": booking_code or f"BK-{payment.booking_id:04d}",
                "user_name": user_name or f"User #{payment.user_id}",
                "paid_at": (
                    payment.paid_at.isoformat()
                    if payment.paid_at
                    else payment.created_at.isoformat()
                ),
                "method": _payment_method_label(payment.payment_method),
                "amount": payment.amount,
                "status": _payment_status_label(payment.payment_status),
            }
            for payment, booking_code, user_name in rows
        ]
    ), 200


@admin_bp.get("/reports")
@admin_login_required
def reports():
    rows = db.session.execute(
        select(
            ParkingLocation.id,
            ParkingLocation.name,
            ParkingLocation.city,
            ParkingLocation.total_slots,
            func.count(
                case((ParkingSlot.status.in_(["Occupied", "Reserved"]), 1))
            ).label("occupied"),
            func.count(case((ParkingSlot.status == "Available", 1))).label("available"),
        )
        .outerjoin(ParkingSlot, ParkingSlot.location_id == ParkingLocation.id)
        .group_by(ParkingLocation.id)
        .order_by(ParkingLocation.id.asc())
    ).all()

    rev_rows = db.session.execute(
        select(
            ParkingSlot.location_id,
            func.coalesce(func.sum(Payment.amount), 0.0).label("revenue"),
        )
        .join(Booking, Booking.slot_id == ParkingSlot.id)
        .join(Payment, Payment.booking_id == Booking.id)
        .where(Payment.payment_status == "success")
        .group_by(ParkingSlot.location_id)
    ).all()
    revenue_by_location = {row.location_id: float(row.revenue) for row in rev_rows}

    return jsonify(
        [
            {
                "location": row.name,
                "city": row.city,
                "total_slots": row.total_slots,
                "occupied": row.occupied,
                "available": row.available,
                "revenue": round(revenue_by_location.get(row.id, 0.0), 2),
            }
            for row in rows
        ]
    ), 200


@admin_bp.route("/settings", methods=["GET", "PUT"])
@admin_login_required
def settings():
    ensure_default_settings()
    if request.method == "GET":
        rows = db.session.scalars(select(WorkspaceSetting)).all()
        return jsonify({row.key: row.value for row in rows}), 200

    data = _json_body() or {}
    unknown = set(data) - ALLOWED_SETTING_KEYS
    if unknown:
        return jsonify({"error": f"Unknown settings: {sorted(unknown)}"}), 400

    if "booking_buffer" in data:
        try:
            buf = int(data["booking_buffer"])
            if buf < 0 or buf > 180:
                raise ValueError()
        except (TypeError, ValueError):
            return jsonify({"error": "booking_buffer must be between 0 and 180."}), 400

    for key, value in data.items():
        setting = db.session.get(WorkspaceSetting, key)
        if setting is None:
            db.session.add(WorkspaceSetting(key=key, value=str(value).strip()[:500]))
        else:
            setting.value = str(value).strip()[:500]
    db.session.commit()
    return jsonify({"ok": True}), 200
