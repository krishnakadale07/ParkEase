from datetime import datetime, timezone
import random

from sqlalchemy import select

from app.extensions import db
from app.models.parking_rate import ParkingRate
from app.models.payment import (
    Payment,
    generate_receipt_number,
    generate_transaction_id,
)


DEFAULT_PARKING_RATES = [
    {"vehicle_type": "bike", "rate_per_hour": 10.0, "min_charge_hours": 1.0, "max_daily_rate": 60.0},
    {"vehicle_type": "car", "rate_per_hour": 20.0, "min_charge_hours": 1.0, "max_daily_rate": 150.0},
    {"vehicle_type": "suv", "rate_per_hour": 30.0, "min_charge_hours": 1.0, "max_daily_rate": 200.0},
]


class PaymentError(Exception):
    """Raised when a payment transition is invalid."""


def seed_default_rates() -> int:
    """Insert missing default parking rates and return the number of rows created."""
    added = 0
    for rate_data in DEFAULT_PARKING_RATES:
        exists = db.session.scalar(
            select(ParkingRate.id).where(
                ParkingRate.vehicle_type == rate_data["vehicle_type"]
            )
        )
        if exists is None:
            db.session.add(ParkingRate(**rate_data))
            added += 1
    if added:
        db.session.commit()
    return added


def create_pending_payment(
    booking_id: int,
    user_id: int,
    vehicle_type: str,
    duration_hours: float,
    amount: float,
    payment_method: str = "simulated_card",
) -> Payment:
    """Create a pending payment record before attempting to charge."""
    payment = Payment(
        booking_id=booking_id,
        user_id=user_id,
        vehicle_type=vehicle_type,
        duration_hours=duration_hours,
        amount=amount,
        transaction_id=generate_transaction_id(),
        payment_method=payment_method,
        payment_status="pending",
    )
    db.session.add(payment)
    db.session.commit()
    return payment


def simulate_payment_gateway(_amount: float, force_result: str | None = None) -> bool:
    """Simulate a payment gateway charge with an optional forced outcome."""
    if force_result == "success":
        return True
    if force_result == "fail":
        return False
    return random.random() < 0.95


def process_payment(payment: Payment, force_result: str | None = None) -> Payment:
    """Process a pending/failed payment via the simulated gateway."""
    if payment.payment_status == "success":
        raise PaymentError("Payment has already been completed")
    if payment.payment_status == "refunded":
        raise PaymentError("Refunded payments cannot be processed again")

    success = simulate_payment_gateway(payment.amount, force_result=force_result)
    if success:
        payment.payment_status = "success"
        payment.paid_at = datetime.now(timezone.utc)
        payment.receipt_number = generate_receipt_number()
    else:
        payment.payment_status = "failed"

    db.session.commit()
    return payment


def retry_payment(payment: Payment, force_result: str | None = None) -> Payment:
    """Retry a failed or pending payment with a new transaction ID."""
    if payment.payment_status == "success":
        raise PaymentError("Payment already succeeded; nothing to retry")
    if payment.payment_status == "refunded":
        raise PaymentError("Refunded payments cannot be retried")

    payment.transaction_id = generate_transaction_id()
    payment.payment_status = "pending"
    db.session.commit()
    return process_payment(payment, force_result=force_result)


def refund_payment(payment: Payment) -> Payment:
    """Mark a successful payment as refunded."""
    if payment.payment_status != "success":
        raise PaymentError("Only successful payments can be refunded")
    payment.payment_status = "refunded"
    db.session.commit()
    return payment
