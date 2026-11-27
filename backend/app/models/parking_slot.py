from app.extensions import db


class ParkingSlot(db.Model):
    """Individual parking bay belonging to a facility."""

    __tablename__ = "slots"
    __table_args__ = (
        db.UniqueConstraint("location_id", "slot_code", name="uq_slots_location_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    location_id = db.Column(
        db.Integer, db.ForeignKey("locations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    slot_code = db.Column(db.String(32), nullable=False)
    vehicle_type = db.Column(db.String(30), nullable=False, default="Car")
    status = db.Column(db.String(20), nullable=False, default="Available")

    location = db.relationship("ParkingLocation", back_populates="slots")
