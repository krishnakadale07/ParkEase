from app.extensions import db
from app.models.user import utc_now


class ParkingRate(db.Model):
    """Rate card used for parking fee calculation."""

    __tablename__ = "parking_rates"

    id = db.Column(db.Integer, primary_key=True)
    vehicle_type = db.Column(db.String(50), nullable=False, unique=True)
    rate_per_hour = db.Column(db.Float, nullable=False)
    min_charge_hours = db.Column(db.Float, nullable=False, default=1.0)
    max_daily_rate = db.Column(db.Float, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    def to_dict(self):
        return {
            "id": self.id,
            "vehicle_type": self.vehicle_type,
            "rate_per_hour": self.rate_per_hour,
            "min_charge_hours": self.min_charge_hours,
            "max_daily_rate": self.max_daily_rate,
            "is_active": self.is_active,
        }
