from flask import Blueprint, jsonify, request
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.parking_location import ParkingLocation
from app.models.parking_rate import ParkingRate
from app.models.parking_slot import ParkingSlot

parking_bp = Blueprint("parking_bp", __name__)

ALLOWED_SLOT_STATUSES = {"Available", "Occupied", "Reserved", "Maintenance"}


def _slot_dict(slot: ParkingSlot) -> dict:
    return {
        "slot_id": slot.id,
        "parking_id": slot.location_id,
        "slot_number": slot.slot_code,
        "slot_type": slot.vehicle_type,
        "status": slot.status,
    }


def _location_dict(
    location: ParkingLocation,
    *,
    include_slots: bool = False,
    rates: list[ParkingRate] | None = None,
) -> dict:
    counts = {"Available": 0, "Occupied": 0, "Reserved": 0, "Maintenance": 0}
    for slot in location.slots:
        if slot.status in counts:
            counts[slot.status] += 1

    vehicle_types = sorted({slot.vehicle_type for slot in location.slots}) or ["Car"]
    data = {
        "parking_id": location.id,
        "name": location.name,
        "address": location.address,
        "city": location.city,
        "latitude": location.latitude,
        "longitude": location.longitude,
        "total_slots": location.total_slots,
        "price_per_hour": location.hourly_rate,
        "opening_time": location.opening_time,
        "closing_time": location.closing_time,
        "status": location.status,
        "vehicle_types": vehicle_types,
        "available_slots": counts["Available"],
        "occupied_slots": counts["Occupied"],
        "reserved_slots": counts["Reserved"],
        "maintenance_slots": counts["Maintenance"],
    }
    if include_slots:
        sorted_slots = sorted(location.slots, key=lambda s: s.slot_code)
        data["slots"] = [_slot_dict(slot) for slot in sorted_slots]
        data["rates"] = [
            {
                "rate_id": rate.id,
                "parking_id": location.id,
                "vehicle_type": rate.vehicle_type,
                "rate_per_hour": rate.rate_per_hour,
            }
            for rate in (rates or [])
        ]
    return data


@parking_bp.get("")
def get_parking():
    """List all active parking locations with live slot counts."""
    locations = db.session.scalars(
        select(ParkingLocation)
        .options(selectinload(ParkingLocation.slots))
        .where(ParkingLocation.status == "Active")
        .order_by(ParkingLocation.id.asc())
    ).all()
    return jsonify([_location_dict(loc) for loc in locations]), 200


@parking_bp.get("/search")
def search_parking():
    """Search active parking locations by name, address, or city."""
    q = request.args.get("q", "").strip()
    city = request.args.get("city", "").strip()

    query = (
        select(ParkingLocation)
        .options(selectinload(ParkingLocation.slots))
        .where(ParkingLocation.status == "Active")
    )
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                ParkingLocation.name.ilike(like),
                ParkingLocation.address.ilike(like),
                ParkingLocation.city.ilike(like),
            )
        )
    if city:
        query = query.filter(ParkingLocation.city.ilike(f"%{city}%"))

    locations = db.session.scalars(query.order_by(ParkingLocation.name.asc())).all()
    return jsonify([_location_dict(loc) for loc in locations]), 200


@parking_bp.get("/filter")
def filter_parking():
    """Filter active parking locations by hourly price, availability, and vehicle type."""
    min_raw = request.args.get("min_price")
    max_raw = request.args.get("max_price")
    try:
        min_price = float(min_raw) if min_raw not in (None, "") else None
        max_price = float(max_raw) if max_raw not in (None, "") else None
    except ValueError:
        return jsonify({"error": "min_price and max_price must be numeric."}), 400

    available_only = request.args.get("available_only", "false").lower() == "true"
    vehicle = request.args.get("vehicle_type", "").strip().lower()

    query = (
        select(ParkingLocation)
        .options(selectinload(ParkingLocation.slots))
        .where(ParkingLocation.status == "Active")
    )
    if min_price is not None:
        query = query.filter(ParkingLocation.hourly_rate >= min_price)
    if max_price is not None:
        query = query.filter(ParkingLocation.hourly_rate <= max_price)

    locations = db.session.scalars(query.order_by(ParkingLocation.hourly_rate.asc())).all()
    active_rates = {
        rate.vehicle_type.lower()
        for rate in db.session.scalars(
            select(ParkingRate).where(ParkingRate.is_active.is_(True))
        ).all()
    }

    results = []
    for loc in locations:
        data = _location_dict(loc)
        if available_only and data["available_slots"] <= 0:
            continue
        if vehicle:
            slot_match = any(s.vehicle_type.lower() == vehicle for s in loc.slots)
            rate_match = vehicle in active_rates
            if not (slot_match or rate_match):
                continue
        results.append(data)
    return jsonify(results), 200


@parking_bp.get("/<int:parking_id>")
def parking_details(parking_id):
    """Return details, slots, and active rates for one parking location."""
    location = db.session.scalar(
        select(ParkingLocation)
        .options(selectinload(ParkingLocation.slots))
        .where(ParkingLocation.id == parking_id)
    )
    if location is None:
        return jsonify({"error": "Parking location not found"}), 404
    rates = db.session.scalars(
        select(ParkingRate)
        .where(ParkingRate.is_active.is_(True))
        .order_by(ParkingRate.rate_per_hour.asc())
    ).all()
    return jsonify(_location_dict(location, include_slots=True, rates=rates)), 200


@parking_bp.get("/<int:parking_id>/slots")
def parking_slots(parking_id):
    """Return parking slots for a location, optionally filtered by status."""
    location = db.session.get(ParkingLocation, parking_id)
    if location is None:
        return jsonify({"error": "Parking location not found"}), 404

    status = request.args.get("status", "").strip()
    query = select(ParkingSlot).where(ParkingSlot.location_id == parking_id)
    if status:
        if status not in ALLOWED_SLOT_STATUSES:
            return (
                jsonify(
                    {
                        "error": "status must be Available, Occupied, Reserved, or Maintenance"
                    }
                ),
                400,
            )
        query = query.filter(ParkingSlot.status == status)

    slots = db.session.scalars(query.order_by(ParkingSlot.slot_code.asc())).all()
    return jsonify([_slot_dict(slot) for slot in slots]), 200


@parking_bp.get("/<int:parking_id>/availability")
def parking_availability(parking_id):
    """Return live slot availability counts for a parking location."""
    location = db.session.scalar(
        select(ParkingLocation)
        .options(selectinload(ParkingLocation.slots))
        .where(ParkingLocation.id == parking_id)
    )
    if location is None:
        return jsonify({"error": "Parking location not found"}), 404
    return jsonify(
        {
            "parking_id": parking_id,
            "parking_name": location.name,
            "total_slots": location.total_slots,
            "available_slots": sum(s.status == "Available" for s in location.slots),
            "occupied_slots": sum(s.status == "Occupied" for s in location.slots),
            "reserved_slots": sum(s.status == "Reserved" for s in location.slots),
            "maintenance_slots": sum(s.status == "Maintenance" for s in location.slots),
        }
    ), 200
