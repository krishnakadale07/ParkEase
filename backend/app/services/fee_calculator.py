from datetime import datetime, timezone
import math

from sqlalchemy import select

from app.extensions import db
from app.models.parking_rate import ParkingRate


class FeeCalculationError(Exception):
    """Raised when a parking fee cannot be calculated for the supplied inputs."""


def _normalize_dt(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def calculate_duration_hours(entry_time: datetime, exit_time: datetime) -> float:
    """Calculate billed parking hours, rounding partial hours up to the next hour."""
    start = _normalize_dt(entry_time)
    end = _normalize_dt(exit_time)
    if end <= start:
        raise FeeCalculationError("exit_time must be after entry_time")

    delta_seconds = (end - start).total_seconds()
    return float(math.ceil(delta_seconds / 3600))


def calculate_parking_fee(vehicle_type: str, entry_time: datetime, exit_time: datetime):
    """Return ``(billed_hours, amount, rate_used)`` for a vehicle type and time window."""
    if not isinstance(vehicle_type, str) or not vehicle_type.strip():
        raise FeeCalculationError("vehicle_type is required")

    normalized_type = vehicle_type.strip().lower()
    rate = db.session.scalar(
        select(ParkingRate).where(
            ParkingRate.vehicle_type == normalized_type,
            ParkingRate.is_active.is_(True),
        )
    )
    if not rate:
        raise FeeCalculationError(
            f"No active rate configured for vehicle type '{vehicle_type}'"
        )

    raw_hours = calculate_duration_hours(entry_time, exit_time)
    billed_hours = max(raw_hours, rate.min_charge_hours)
    amount = billed_hours * rate.rate_per_hour

    if rate.max_daily_rate:
        full_days = billed_hours // 24
        remaining_hours = billed_hours % 24
        capped_amount = (full_days * rate.max_daily_rate) + min(
            remaining_hours * rate.rate_per_hour, rate.max_daily_rate
        )
        amount = min(amount, capped_amount)

    return billed_hours, round(amount, 2), rate
