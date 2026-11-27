from decimal import Decimal

from app.extensions import db
from app.models.user import utc_now


class Booking(db.Model):
    __tablename__ = "bookings"

    id = db.Column(db.Integer, primary_key=True)
    booking_code = db.Column(db.String(32), unique=True, nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    parking_location_id = db.Column(
        db.Integer, db.ForeignKey("locations.id"), nullable=True, index=True
    )
    slot_id = db.Column(db.Integer, db.ForeignKey("slots.id"), nullable=True, index=True)
    parking_location = db.Column(db.String(200), nullable=False)
    starts_at = db.Column(db.DateTime(timezone=True), nullable=False)
    ends_at = db.Column(db.DateTime(timezone=True), nullable=False)
    status = db.Column(db.String(30), nullable=False, default="confirmed")
    total_amount = db.Column(db.Numeric(10, 2), nullable=True)
    currency = db.Column(db.String(3), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    user = db.relationship("User", back_populates="bookings")
    location = db.relationship("ParkingLocation")
    slot = db.relationship("ParkingSlot")

    def to_dict(self):
        return {
            "id": self.id,
            "booking_code": self.booking_code,
            "parking_location_id": self.parking_location_id,
            "slot_id": self.slot_id,
            "parking_location": self.parking_location,
            "starts_at": self.starts_at.isoformat(),
            "ends_at": self.ends_at.isoformat(),
            "status": self.status,
            "total_amount": (
                str(self.total_amount)
                if isinstance(self.total_amount, Decimal)
                else self.total_amount
            ),
            "currency": self.currency,
            "created_at": self.created_at.isoformat(),
        }
