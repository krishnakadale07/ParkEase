from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from werkzeug.security import generate_password_hash

from app.extensions import db
from app.models.booking import Booking
from app.models.parking_location import ParkingLocation
from app.models.parking_slot import ParkingSlot
from app.models.payment import Payment
from app.models.user import User
from app.models.workspace_setting import WorkspaceSetting

DEFAULT_SETTINGS = {
    "site_name": "ParkEase",
    "support_email": "support@parkease.in",
    "currency": "INR",
    "booking_buffer": "15",
}


def ensure_default_settings() -> None:
    """Insert missing default workspace settings."""
    changed = False
    for key, value in DEFAULT_SETTINGS.items():
        if db.session.get(WorkspaceSetting, key) is None:
            db.session.add(WorkspaceSetting(key=key, value=value))
            changed = True
    if changed:
        db.session.commit()


def seed_admin_demo() -> dict[str, int]:
    """Seed sample locations, slots, customers, bookings, payments, and settings."""
    ensure_default_settings()
    counts = {"locations": 0, "slots": 0, "users": 0, "bookings": 0, "payments": 0}

    if db.session.scalar(select(ParkingLocation.id).limit(1)) is None:
        sample_locations = [
            ("Central Plaza Parking", "MG Road, near Metro Station", "Pune", 80, 30.0, "Active"),
            ("Phoenix Mall Parking", "Viman Nagar, Nagar Road", "Pune", 120, 40.0, "Active"),
            ("Tech Park Garage", "Hinjawadi Phase 1", "Pune", 60, 25.0, "Active"),
            ("Station Square", "Pune Railway Station Road", "Pune", 45, 20.0, "Active"),
        ]
        prefixes = ["A", "B", "C", "D"]
        for idx, (name, address, city, total_slots, hourly_rate, status) in enumerate(
            sample_locations
        ):
            loc = ParkingLocation(
                name=name,
                address=address,
                city=city,
                total_slots=total_slots,
                hourly_rate=hourly_rate,
                status=status,
            )
            db.session.add(loc)
            db.session.flush()
            counts["locations"] += 1
            prefix = prefixes[idx]
            for slot_num in range(1, total_slots + 1):
                db.session.add(
                    ParkingSlot(
                        location_id=loc.id,
                        slot_code=f"{prefix}-{slot_num:03d}",
                        vehicle_type="Car" if slot_num % 5 else "Bike",
                        status="Occupied" if slot_num % 7 == 0 else "Available",
                    )
                )
                counts["slots"] += 1
        db.session.commit()

    if db.session.scalar(select(Booking.id).limit(1)) is None:
        sample_people = [
            ("Aarav Sharma", "aarav@example.com", "9876543210"),
            ("Ananya Desai", "ananya@example.com", "9876501234"),
            ("Rohan Kulkarni", "rohan@example.com", "9898989898"),
            ("Isha Mehta", "isha@example.com", "9822001122"),
            ("Kabir Patil", "kabir@example.com", "9765432109"),
        ]
        customer_ids = []
        for name, email, phone in sample_people:
            existing = db.session.scalar(select(User).where(User.email == email))
            if existing is None:
                user = User(
                    name=name,
                    email=email,
                    phone=phone,
                    password_hash=generate_password_hash("parkease-demo-customer"),
                    role="user",
                    status="Active",
                )
                db.session.add(user)
                db.session.flush()
                customer_ids.append(user.id)
                counts["users"] += 1
            else:
                customer_ids.append(existing.id)

        available_slots = db.session.scalars(
            select(ParkingSlot).where(ParkingSlot.status == "Available").limit(5)
        ).all()
        now = datetime.now(timezone.utc)
        methods = ["simulated_upi", "simulated_card", "simulated_upi", "simulated_card", "simulated_cash"]
        for i, (uid, slot) in enumerate(zip(customer_ids, available_slots)):
            loc = db.session.get(ParkingLocation, slot.location_id)
            start = (now + timedelta(days=i - 1)).replace(
                hour=10, minute=0, second=0, microsecond=0
            )
            end = start + timedelta(hours=2)
            status = "Completed" if i == 0 else "Confirmed"
            amount = 60.0 + i * 20.0
            code = f"PK{now.strftime('%y%m')}{1001 + i}"
            booking = Booking(
                booking_code=code,
                user_id=uid,
                slot_id=slot.id,
                parking_location=loc.name if loc else "ParkEase Facility",
                starts_at=start,
                ends_at=end,
                status=status,
                total_amount=amount,
                currency="INR",
            )
            db.session.add(booking)
            db.session.flush()
            counts["bookings"] += 1
            if status == "Confirmed":
                slot.status = "Reserved"

            txn_code = f"TXN-{now.strftime('%Y%m%d')}-DEMO{1001 + i}"
            if db.session.scalar(select(Payment.id).where(Payment.transaction_id == txn_code)) is None:
                db.session.add(
                    Payment(
                        booking_id=booking.id,
                        user_id=uid,
                        vehicle_type=slot.vehicle_type.lower(),
                        duration_hours=2.0,
                        amount=amount,
                        transaction_id=txn_code,
                        receipt_number=f"RCPT-DEMO0000{1001 + i}",
                        payment_method=methods[i],
                        payment_status="success",
                        paid_at=now,
                    )
                )
                counts["payments"] += 1

        db.session.commit()

    return counts
