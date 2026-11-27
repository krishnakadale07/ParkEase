from app.extensions import db


class WorkspaceSetting(db.Model):
    """Key-value workspace configuration persisted in the database."""

    __tablename__ = "settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.String(500), nullable=False)
