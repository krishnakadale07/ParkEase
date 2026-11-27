from app.extensions import db
from app.models.user import utc_now


class ParkingLocation(db.Model):
    """Parking facility managed in the admin console and searchable by drivers."""

    __tablename__ = "locations"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    address = db.Column(db.String(255), nullable=False)
    city = db.Column(db.String(80), nullable=False, default="Pune")
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    total_slots = db.Column(db.Integer, nullable=False, default=0)
    hourly_rate = db.Column(db.Float, nullable=False, default=0.0)
    opening_time = db.Column(db.String(10), nullable=False, default="06:00")
    closing_time = db.Column(db.String(10), nullable=False, default="23:00")
    status = db.Column(db.String(20), nullable=False, default="Active")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    slots = db.relationship(
        "ParkingSlot", back_populates="location", cascade="all, delete-orphan"
    )
