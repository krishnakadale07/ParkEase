from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import math
import uuid

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request
from flask_jwt_extended.exceptions import JWTExtendedException
from jwt.exceptions import PyJWTError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.booking import Booking
from app.models.parking_location import ParkingLocation
from app.models.parking_slot import ParkingSlot
from app.models.user import User

booking_bp = Blueprint("booking_bp", __name__)

ACTIVE_BOOKING_STATUSES = ("Pending", "Confirmed", "Active", "pending", "confirmed", "active")


def _json_error(message: str, status: int):
    return jsonify({"error": message, "message": message}), status


def _positive_int(data, key: str, *, alias: str | None = None) -> int:
    value = data.get(key, data.get(alias) if alias else None)
    if isinstance(value, bool):
        raise ValueError(f"{key} must be a positive integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a positive integer")
    if parsed <= 0 or str(value).strip() not in (str(parsed), f"+{parsed}"):
        raise ValueError(f"{key} must be a positive integer")
    return parsed


def _optional_jwt_user_id() -> int | None:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    try:
        verify_jwt_in_request()
        identity = get_jwt_identity()
        return int(identity) if identity is not None else None
    except (JWTExtendedException, PyJWTError, ValueError):
        raise ValueError("Invalid or expired authorization token")


def _parse_window(data: dict):
    try:
        booking_date = date.fromisoformat(str(data["booking_date"]).strip())
        start_time = datetime.strptime(str(data["start_time"]).strip(), "%H:%M").time()
        end_time = datetime.strptime(str(data["end_time"]).strip(), "%H:%M").time()
    except (KeyError, TypeError, ValueError):
        raise ValueError("Use booking_date YYYY-MM-DD and start_time/end_time HH:MM")

    now = datetime.now()
    if booking_date < now.date():
        raise ValueError("Cannot book or check a date in the past")
    if booking_date == now.date() and start_time < now.time().replace(
        second=0, microsecond=0
    ):
        raise ValueError("Start time cannot be in the past for today")
    if start_time >= end_time:
        raise ValueError("end_time must be after start_time")

    starts_at = datetime.combine(booking_date, start_time, tzinfo=timezone.utc)
    ends_at = datetime.combine(booking_date, end_time, tzinfo=timezone.utc)
    return booking_date, start_time, end_time, starts_at, ends_at


def _overlapping_booking(slot_id: int, starts_at: datetime, ends_at: datetime):
    return db.session.scalar(
        select(Booking.id).where(
            Booking.slot_id == slot_id,
            Booking.status.in_(ACTIVE_BOOKING_STATUSES),
            Booking.starts_at < ends_at,
            Booking.ends_at > starts_at,
        )
    )


def _find_booking(booking_ref: str) -> Booking | None:
    booking = db.session.scalar(
        select(Booking).where(Booking.booking_code == booking_ref)
    )
    if booking is None and booking_ref.isdigit():
        booking = db.session.get(Booking, int(booking_ref))
    return booking


def _serialize_booking(booking: Booking) -> dict:
    slot = booking.slot
    return {
        "id": booking.id,
        "booking_id": booking.booking_code or f"BK-{booking.id:04d}",
        "user_id": booking.user_id,
        "parking_location_id": booking.parking_location_id
        or (slot.location_id if slot else None),
        "parking_location": booking.parking_location,
        "slot_id": booking.slot_id,
        "slot_code": slot.slot_code if slot else None,
        "booking_date": booking.starts_at.date().isoformat(),
        "start_time": booking.starts_at.strftime("%H:%M"),
        "end_time": booking.ends_at.strftime("%H:%M"),
        "status": booking.status,
        "total_amount": (
            float(booking.total_amount) if booking.total_amount is not None else 0.0
        ),
        "currency": booking.currency or "INR",
        "created_at": booking.created_at.isoformat() if booking.created_at else None,
    }


@booking_bp.post("")
def create_booking():
    """Create a new parking slot booking after checking time-window conflicts."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _json_error("A JSON booking object is required", 400)

    try:
        jwt_user_id = _optional_jwt_user_id()
        user_id = (
            jwt_user_id
            if jwt_user_id is not None and "user_id" not in data
            else _positive_int(data, "user_id")
        )
        location_id = _positive_int(data, "parking_location_id", alias="parking_id")
        slot_id = _positive_int(data, "slot_id")
        _booking_date, _start_t, _end_t, starts_at, ends_at = _parse_window(data)

        user = db.session.get(User, user_id)
        if user is None:
            return _json_error("User account not found", 404)
        if user.status == "Blocked":
            return _json_error("Blocked accounts cannot create bookings", 403)

        location = db.session.get(ParkingLocation, location_id)
        if location is None or location.status != "Active":
            return _json_error("Active parking location not found", 404)

        slot = db.session.get(ParkingSlot, slot_id)
        if slot is None or slot.location_id != location.id:
            return _json_error("Parking slot not found at this location", 404)
        if slot.status == "Maintenance":
            return _json_error("Selected slot is under maintenance", 409)

        if "total_amount" in data and data["total_amount"] not in (None, ""):
            try:
                amount = Decimal(str(data["total_amount"]))
            except (InvalidOperation, TypeError):
                return _json_error("total_amount must be a non-negative number", 400)
            if (
                not amount.is_finite()
                or amount < 0
                or amount.as_tuple().exponent < -2
            ):
                return _json_error(
                    "total_amount must be a non-negative amount with at most 2 decimals",
                    400,
                )
        else:
            hours = math.ceil((ends_at - starts_at).total_seconds() / 3600)
            amount = Decimal(str(round(hours * float(location.hourly_rate), 2)))

        if _overlapping_booking(slot.id, starts_at, ends_at) is not None:
            return _json_error("Slot is already booked for the selected time", 409)

        booking = Booking(
            booking_code=f"PK-{uuid.uuid4().hex[:12].upper()}",
            user_id=user.id,
            parking_location_id=location.id,
            slot_id=slot.id,
            parking_location=location.name,
            starts_at=starts_at,
            ends_at=ends_at,
            status="Confirmed",
            total_amount=amount,
            currency="INR",
        )
        if slot.status == "Available":
            slot.status = "Reserved"
        db.session.add(booking)
        db.session.commit()
        return (
            jsonify(
                {
                    "message": "Booking created successfully",
                    "booking_id": booking.booking_code,
                    "booking": _serialize_booking(booking),
                }
            ),
            201,
        )
    except ValueError as error:
        return _json_error(str(error), 400)
    except IntegrityError:
        db.session.rollback()
        return _json_error(
            "Booking could not be saved because of a conflicting record", 409
        )


@booking_bp.post("/check-availability")
def check_availability():
    """Check whether a parking slot is available for a date and time window."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _json_error("A JSON booking object is required", 400)

    try:
        location_id = _positive_int(data, "parking_location_id", alias="parking_id")
        slot_id = _positive_int(data, "slot_id")
        _booking_date, _start_t, _end_t, starts_at, ends_at = _parse_window(data)
    except ValueError as error:
        return _json_error(str(error), 400)

    location = db.session.get(ParkingLocation, location_id)
    slot = db.session.get(ParkingSlot, slot_id)
    if location is None or slot is None or slot.location_id != location.id:
        return _json_error("Parking slot not found at this location", 404)
    if slot.status == "Maintenance":
        return jsonify({"available": False, "message": "Slot is under maintenance"}), 200

    conflict = _overlapping_booking(slot.id, starts_at, ends_at) is not None
    available = not conflict
    return jsonify(
        {
            "available": available,
            "message": (
                "Slot is available"
                if available
                else "Slot is already booked for the selected time"
            ),
        }
    ), 200


@booking_bp.get("/my")
def get_my_bookings():
    """List bookings for a specific user_id or the authenticated JWT user."""
    try:
        jwt_user_id = _optional_jwt_user_id()
        user_id = (
            jwt_user_id
            if jwt_user_id is not None and "user_id" not in request.args
            else _positive_int(request.args, "user_id")
        )
    except ValueError as error:
        return _json_error(str(error), 400)

    bookings = db.session.scalars(
        select(Booking)
        .where(Booking.user_id == user_id)
        .order_by(Booking.created_at.desc())
    ).all()
    return jsonify(
        {
            "user_id": user_id,
            "count": len(bookings),
            "bookings": [_serialize_booking(item) for item in bookings],
        }
    ), 200


@booking_bp.get("/<string:booking_ref>")
def get_booking(booking_ref):
    """Fetch a single booking by booking_id code or numeric ID."""
    booking = _find_booking(booking_ref)
    if booking is None:
        return _json_error("Booking not found", 404)
    return jsonify({"booking": _serialize_booking(booking)}), 200


@booking_bp.put("/<string:booking_ref>/cancel")
def cancel_booking(booking_ref):
    """Cancel an active booking and release its slot if no other active booking holds it."""
    booking = _find_booking(booking_ref)
    if booking is None:
        return _json_error("Booking not found", 404)
    if booking.status.lower() == "cancelled":
        return _json_error("Booking is already cancelled", 400)
    if booking.status.lower() == "completed":
        return _json_error("Completed bookings cannot be cancelled", 400)

    booking.status = "Cancelled"
    if booking.slot_id is not None:
        slot = db.session.get(ParkingSlot, booking.slot_id)
        if slot is not None and slot.status == "Reserved":
            other_active = db.session.scalar(
                select(Booking.id).where(
                    Booking.slot_id == slot.id,
                    Booking.id != booking.id,
                    Booking.status.in_(ACTIVE_BOOKING_STATUSES),
                )
            )
            if other_active is None:
                slot.status = "Available"
    db.session.commit()
    return jsonify(
        {
            "message": "Booking cancelled successfully",
            "booking": _serialize_booking(booking),
        }
    ), 200


@booking_bp.get("/<string:booking_ref>/status")
def get_booking_status(booking_ref):
    """Return current status and total_amount for a booking."""
    booking = _find_booking(booking_ref)
    if booking is None:
        return _json_error("Booking not found", 404)
    return jsonify(
        {
            "booking_id": booking.booking_code or f"BK-{booking.id:04d}",
            "status": booking.status,
            "total_amount": (
                float(booking.total_amount) if booking.total_amount is not None else 0.0
            ),
        }
    ), 200
