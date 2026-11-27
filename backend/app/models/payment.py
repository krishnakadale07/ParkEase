from datetime import datetime, timezone
import secrets
import string
import uuid

from app.extensions import db
from app.models.user import utc_now


def generate_transaction_id():
    """Return a unique transaction identifier formatted as TXN-YYYYMMDD-XXXXXXXX."""
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    alphabet = string.ascii_uppercase + string.digits
    rand_part = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"TXN-{date_part}-{rand_part}"


def generate_receipt_number():
    """Return a unique receipt identifier formatted as RCPT-<12 hex chars>."""
    return f"RCPT-{uuid.uuid4().hex[:12].upper()}"


class Payment(db.Model):
    """Simulated parking payment transaction record."""

    __tablename__ = "payments"

    id = db.Column(db.Integer, primary_key=True)
    # Kept as plain indexed integers rather than hard FKs so standalone payment
    # demos can test arbitrary booking/user IDs before booking creation exists.
    booking_id = db.Column(db.Integer, nullable=False, index=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)
    vehicle_type = db.Column(db.String(50), nullable=False)
    duration_hours = db.Column(db.Float, nullable=False)
    amount = db.Column(db.Float, nullable=False)
    transaction_id = db.Column(
        db.String(64), unique=True, nullable=False, default=generate_transaction_id
    )
    receipt_number = db.Column(db.String(64), unique=True, nullable=True)
    payment_method = db.Column(db.String(30), nullable=False, default="simulated_card")
    payment_status = db.Column(db.String(20), nullable=False, default="pending")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    paid_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "booking_id": self.booking_id,
            "user_id": self.user_id,
            "vehicle_type": self.vehicle_type,
            "duration_hours": self.duration_hours,
            "amount": self.amount,
            "transaction_id": self.transaction_id,
            "receipt_number": self.receipt_number,
            "payment_method": self.payment_method,
            "payment_status": self.payment_status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "paid_at": self.paid_at.isoformat() if self.paid_at else None,
        }
