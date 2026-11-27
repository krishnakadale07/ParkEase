from datetime import datetime

from flask import Blueprint, jsonify, request
from sqlalchemy import select

from app.extensions import db
from app.models.parking_rate import ParkingRate
from app.models.payment import Payment
from app.services.fee_calculator import FeeCalculationError, calculate_parking_fee
from app.services.payment_service import (
    PaymentError,
    create_pending_payment,
    process_payment,
    refund_payment,
    retry_payment,
)

payment_bp = Blueprint("payment_bp", __name__)

ALLOWED_METHODS = {"simulated_card", "simulated_upi", "simulated_cash"}
ALLOWED_STATUS_FILTERS = {"pending", "success", "failed", "refunded"}
ALLOWED_FORCE_RESULTS = {None, "", "success", "fail"}


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _parse_dt(value: object) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Timestamp must be an ISO-8601 string.")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def _positive_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field} must be a positive integer.")
    return value


def _positive_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"{field} must be a positive number.")
    return float(value)


@payment_bp.post("/calculate-fee")
def calculate_fee():
    """Calculate billed hours and fee without creating a payment record."""
    data = _json_body()
    if data is None:
        return jsonify({"error": "A JSON object is required."}), 400

    try:
        vehicle_type = data["vehicle_type"]
        entry_time = _parse_dt(data["entry_time"])
        exit_time = _parse_dt(data["exit_time"])
    except (KeyError, ValueError) as exc:
        return jsonify({"error": f"Invalid input: {exc}"}), 400

    try:
        billed_hours, amount, rate = calculate_parking_fee(
            vehicle_type, entry_time, exit_time
        )
    except FeeCalculationError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(
        {
            "vehicle_type": rate.vehicle_type,
            "billed_hours": billed_hours,
            "rate_per_hour": rate.rate_per_hour,
            "amount": amount,
        }
    ), 200


@payment_bp.post("/simulate")
def simulate_payment():
    """Calculate fee, create a payment record, and simulate charging it."""
    data = _json_body()
    if data is None:
        return jsonify({"error": "A JSON object is required."}), 400

    required = ["booking_id", "user_id", "vehicle_type", "entry_time", "exit_time"]
    missing = [field for field in required if field not in data]
    if missing:
        return jsonify({"error": f"Missing fields: {missing}"}), 400

    try:
        booking_id = _positive_int(data["booking_id"], "booking_id")
        user_id = _positive_int(data["user_id"], "user_id")
        entry_time = _parse_dt(data["entry_time"])
        exit_time = _parse_dt(data["exit_time"])
        payment_method = data.get("payment_method") or "simulated_card"
        if payment_method not in ALLOWED_METHODS:
            raise ValueError("Unsupported payment_method.")
        force_result = data.get("force_result")
        if force_result not in ALLOWED_FORCE_RESULTS:
            raise ValueError("force_result must be 'success' or 'fail'.")
        billed_hours, amount, rate = calculate_parking_fee(
            data["vehicle_type"], entry_time, exit_time
        )
    except (FeeCalculationError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400

    payment = create_pending_payment(
        booking_id=booking_id,
        user_id=user_id,
        vehicle_type=rate.vehicle_type,
        duration_hours=billed_hours,
        amount=amount,
        payment_method=payment_method,
    )

    try:
        payment = process_payment(payment, force_result=force_result or None)
    except PaymentError as exc:
        return jsonify({"error": str(exc)}), 400

    status_code = 200 if payment.payment_status == "success" else 402
    return jsonify(payment.to_dict()), status_code


@payment_bp.post("/retry/<string:transaction_id>")
def retry(transaction_id):
    """Retry a failed or pending payment with a new transaction ID."""
    data = _json_body() or {}
    force_result = data.get("force_result")
    if force_result not in ALLOWED_FORCE_RESULTS:
        return jsonify({"error": "force_result must be 'success' or 'fail'."}), 400

    payment = db.session.scalar(
        select(Payment).where(Payment.transaction_id == transaction_id)
    )
    if not payment:
        return jsonify({"error": "Transaction not found"}), 404

    try:
        payment = retry_payment(payment, force_result=force_result or None)
    except PaymentError as exc:
        return jsonify({"error": str(exc)}), 400

    status_code = 200 if payment.payment_status == "success" else 402
    return jsonify(payment.to_dict()), status_code


@payment_bp.get("/status/<string:transaction_id>")
def payment_status(transaction_id):
    """Fetch the status of a payment transaction."""
    payment = db.session.scalar(
        select(Payment).where(Payment.transaction_id == transaction_id)
    )
    if not payment:
        return jsonify({"error": "Transaction not found"}), 404
    return jsonify(
        {
            "transaction_id": payment.transaction_id,
            "payment_status": payment.payment_status,
            "amount": payment.amount,
            "paid_at": payment.paid_at.isoformat() if payment.paid_at else None,
        }
    ), 200


@payment_bp.get("/receipt/<string:transaction_id>")
def get_receipt(transaction_id):
    """Return a receipt for a completed payment transaction."""
    payment = db.session.scalar(
        select(Payment).where(Payment.transaction_id == transaction_id)
    )
    if not payment:
        return jsonify({"error": "Transaction not found"}), 404
    if payment.payment_status != "success":
        return jsonify({"error": "Receipt only available for successful payments"}), 400

    return jsonify(
        {
            "receipt_number": payment.receipt_number,
            "transaction_id": payment.transaction_id,
            "booking_id": payment.booking_id,
            "user_id": payment.user_id,
            "vehicle_type": payment.vehicle_type,
            "duration_hours": payment.duration_hours,
            "amount": payment.amount,
            "payment_method": payment.payment_method,
            "paid_at": payment.paid_at.isoformat() if payment.paid_at else None,
        }
    ), 200


@payment_bp.get("/history/<int:user_id>")
def payment_history(user_id):
    """List payment transactions for a given user ID."""
    status_filter = request.args.get("status")
    if status_filter and status_filter not in ALLOWED_STATUS_FILTERS:
        return jsonify({"error": "Invalid status filter."}), 400

    query = select(Payment).where(Payment.user_id == user_id)
    if status_filter:
        query = query.where(Payment.payment_status == status_filter)

    payments = db.session.scalars(query.order_by(Payment.created_at.desc())).all()
    return jsonify([payment.to_dict() for payment in payments]), 200


@payment_bp.post("/refund/<string:transaction_id>")
def refund(transaction_id):
    """Issue a simulated refund for a successful payment."""
    payment = db.session.scalar(
        select(Payment).where(Payment.transaction_id == transaction_id)
    )
    if not payment:
        return jsonify({"error": "Transaction not found"}), 404
    try:
        payment = refund_payment(payment)
    except PaymentError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(payment.to_dict()), 200


@payment_bp.get("/rates")
def list_rates():
    """List all active parking rate cards."""
    rates = db.session.scalars(
        select(ParkingRate)
        .where(ParkingRate.is_active.is_(True))
        .order_by(ParkingRate.rate_per_hour.asc())
    ).all()
    return jsonify([rate.to_dict() for rate in rates]), 200


@payment_bp.post("/rates")
def add_rate():
    """Create a new active parking rate card."""
    data = _json_body()
    if data is None:
        return jsonify({"error": "A JSON object is required."}), 400

    vehicle_type = data.get("vehicle_type")
    if (
        not isinstance(vehicle_type, str)
        or not vehicle_type.strip()
        or len(vehicle_type.strip()) > 50
    ):
        return jsonify({"error": "vehicle_type must be a non-empty string."}), 400

    try:
        rate_per_hour = _positive_number(data.get("rate_per_hour"), "rate_per_hour")
        min_charge_hours = _positive_number(
            data.get("min_charge_hours", 1.0), "min_charge_hours"
        )
        max_daily_rate_raw = data.get("max_daily_rate")
        max_daily_rate = (
            None
            if max_daily_rate_raw is None
            else _positive_number(max_daily_rate_raw, "max_daily_rate")
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    normalized_type = vehicle_type.strip().lower()
    existing = db.session.scalar(
        select(ParkingRate.id).where(ParkingRate.vehicle_type == normalized_type)
    )
    if existing is not None:
        return jsonify({"error": "Rate for this vehicle_type already exists"}), 409

    rate = ParkingRate(
        vehicle_type=normalized_type,
        rate_per_hour=rate_per_hour,
        min_charge_hours=min_charge_hours,
        max_daily_rate=max_daily_rate,
    )
    db.session.add(rate)
    db.session.commit()
    return jsonify(rate.to_dict()), 201
